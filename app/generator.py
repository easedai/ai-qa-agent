"""Core test-case generation logic.

Two engines are provided:

* ``demo``  - a deterministic, offline rule-based engine. It needs no API key,
  so the project runs and can be demoed immediately. It analyses the
  requirement text, acceptance criteria and domain keywords (login, payment,
  search, upload, ...) and produces structured, reviewable test cases.
* ``llm``   - a multi-provider LLM layer (OpenAI, Anthropic Claude,
  Microsoft Foundry / Azure OpenAI, Amazon Bedrock), selected with
  ``AI_PROVIDER`` and gated by feature toggles (see ``app/llm.py`` and
  ``docs/LLM_PROVIDERS.md``). If the provider call fails for any reason
  the demo engine is used instead and a warning is returned, so
  generation never hard-fails in front of a user.

Both engines return the same schema, so the API and UI do not care which one
produced the result.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import asdict, dataclass, field

TEST_TYPES = (
    "functional",
    "negative",
    "boundary",
    "ui",
    "api",
    "security",
    "performance",
    "accessibility",
)


@dataclass
class TestCase:
    id: str
    title: str
    type: str
    priority: str  # High | Medium | Low
    preconditions: str
    steps: list[str]
    test_data: str
    expected_result: str
    tags: list[str] = field(default_factory=list)
    # Traceability to attached sources, e.g. ["JIRA:PROJ-123", "FIGMA:abc"].
    sources: list[str] = field(default_factory=list)
    # Execution recording (ADR-0018); blank/not_run until executed.
    actual_result: str = ""
    execution_status: str = "not_run"  # not_run|pass|fail|blocked|skipped
    bug_id: str = ""
    executed_by: str = ""
    executed_at: str = ""


@dataclass
class GenerationResult:
    feature: str
    engine: str
    test_cases: list[TestCase]
    coverage: dict
    risks_and_gaps: list[str]
    warning: str | None = None
    sources: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        data = asdict(self)
        return data


# ---------------------------------------------------------------------------
# Requirement analysis helpers
# ---------------------------------------------------------------------------

_VAGUE_WORDS = ("fast", "quickly", "easy", "user-friendly", "soon", "etc", "appropriate", "properly")

# Domain keyword -> extra, specific test ideas. Each entry is
# (title, type, priority, steps, test_data, expected_result).
_DOMAIN_RULES: dict[str, list[tuple]] = {
    "login": [
        ("Login with valid credentials", "functional", "High",
         ["Open the login page", "Enter a registered email and correct password", "Submit the form"],
         "Registered user credentials", "User is authenticated and redirected to the dashboard."),
        ("Login with incorrect password", "negative", "High",
         ["Open the login page", "Enter a registered email and a wrong password", "Submit the form"],
         "Registered email, wrong password", "Login is rejected with a clear error and no session is created."),
        ("Account lockout after repeated failed logins", "security", "High",
         ["Attempt to log in with a wrong password repeatedly", "Observe the response after the limit is reached"],
         "Registered email, wrong password x5+",
         "Further attempts are blocked or challenged (e.g. CAPTCHA/lockout) and the event is logged."),
        ("Password field masks input and blocks paste of credentials into logs", "security", "Medium",
         ["Open the login page", "Type in the password field", "Check the field type and network payload"],
         "Any password", "Password is masked on screen and only sent over HTTPS."),
    ],
    "password": [
        ("Password reset link expires and is single-use", "security", "High",
         ["Request a password reset", "Use the link once", "Try to reuse the same link"],
         "Registered email", "First use succeeds; reuse is rejected with an expiry/used-link message."),
        ("Weak password is rejected by policy", "negative", "Medium",
         ["Open the set-password form", "Enter a password below the policy (too short / no number)", "Submit"],
         "e.g. 'abc'", "Validation explains the policy and the password is not saved."),
    ],
    "otp": [
        ("Expired OTP is rejected", "negative", "High",
         ["Request an OTP", "Wait for it to expire", "Enter the expired code"],
         "Expired OTP", "Verification fails with an expiry message and a resend option is offered."),
        ("OTP attempts are rate-limited", "security", "High",
         ["Request an OTP", "Enter wrong codes repeatedly"],
         "Wrong OTP x5+", "Further attempts are blocked for a cooldown period."),
    ],
    "payment": [
        ("Successful payment with a valid card", "functional", "High",
         ["Add an item and proceed to checkout", "Enter valid payment details", "Confirm payment"],
         "Test card 4242 4242 4242 4242", "Payment succeeds, order is confirmed and a receipt is issued."),
        ("Declined card shows a recoverable error", "negative", "High",
         ["Proceed to checkout", "Enter a card that will be declined", "Confirm payment"],
         "Decline test card", "User sees a clear decline message, is not charged, and can retry with another method."),
        ("Double-submit does not create a duplicate charge", "boundary", "High",
         ["Proceed to checkout", "Submit payment twice in quick succession (double-click / refresh)"],
         "Valid test card", "Only one charge and one order are created (idempotency)."),
        ("Amount tampering in the request is rejected", "security", "High",
         ["Intercept the payment request", "Modify the amount to a lower value", "Send the request"],
         "Tampered amount", "Server recalculates the amount and rejects or corrects the tampered value."),
    ],
    "checkout": [
        ("Checkout total includes taxes and delivery correctly", "functional", "High",
         ["Add items with known prices", "Proceed to checkout", "Compare subtotal, tax, delivery and total"],
         "Items with known prices/tax rates", "All amounts are calculated correctly to 2 decimal places."),
    ],
    "cart": [
        ("Cart quantity cannot go below 1 or above stock", "boundary", "Medium",
         ["Add an item to the cart", "Decrease quantity to 0", "Increase quantity beyond available stock"],
         "Item with limited stock", "Quantity is clamped/validated and the user is informed."),
        ("Cart persists after login", "functional", "Medium",
         ["Add items as a guest", "Log in", "Open the cart"],
         "Guest cart items", "Guest items are merged into the account cart without duplication."),
    ],
    "search": [
        ("Search returns relevant results for an exact term", "functional", "High",
         ["Enter an exact product/keyword", "Submit the search"],
         "Known keyword", "Matching results are shown, ranked sensibly."),
        ("Search with no matches shows an empty state", "negative", "Medium",
         ["Search for a nonsense term"],
         "e.g. 'asdfqwer123'", "A helpful empty state is shown with suggestions, not an error page."),
        ("Search input is safe against script injection", "security", "High",
         ["Enter a script payload in the search box", "Submit and view results"],
         "<script>alert(1)</script>", "Payload is escaped; no script executes."),
    ],
    "upload": [
        ("Upload a file of an allowed type and size", "functional", "High",
         ["Choose an allowed file within the size limit", "Upload it"],
         "Valid file (e.g. PDF/PNG)", "File uploads successfully and is retrievable."),
        ("Upload rejects disallowed type and oversized files", "negative", "High",
         ["Try to upload an executable or oversized file"],
         ".exe file / file over limit", "Upload is rejected with a clear reason; nothing is stored."),
    ],
    "email": [
        ("Invalid email format is rejected with inline validation", "negative", "Medium",
         ["Enter a malformed email address", "Submit the form"],
         "e.g. 'user@', 'user.com'", "Inline validation explains the problem and submission is blocked."),
        ("Duplicate email registration is handled", "negative", "High",
         ["Register with an email that already has an account"],
         "Existing email",
         "User is told the account exists and offered login/reset, without leaking extra account data."),
    ],
    "register": [
        ("Successful registration with valid details", "functional", "High",
         ["Fill all required fields with valid data", "Submit"],
         "New user details", "Account is created and the next step (verification/login) is clear."),
        ("Required fields cannot be submitted empty", "negative", "Medium",
         ["Leave required fields empty", "Submit"],
         "Empty form", "Each missing field is highlighted; no account is created."),
    ],
}


def _clean_lines(text: str) -> list[str]:
    lines = []
    for raw in (text or "").splitlines():
        line = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", raw).strip()
        if line:
            lines.append(line)
    return lines


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", (text or "").strip())
    return [p.strip(" .") for p in parts if len(p.strip()) > 12]


def analyse_gaps(requirement: str, criteria: list[str]) -> list[str]:
    """Flag ambiguity a QA engineer would raise before writing tests."""
    gaps: list[str] = []
    text = (requirement or "").lower()
    vague = [w for w in _VAGUE_WORDS if w in text]
    if vague:
        gaps.append(
            "Requirement uses vague wording (" + ", ".join(sorted(set(vague))) +
            ") - agree measurable criteria before sign-off."
        )
    if not criteria:
        gaps.append("No acceptance criteria supplied - generated cases are inferred from the requirement text only.")
    if not any(k in text for k in ("error", "fail", "invalid", "reject", "message")):
        gaps.append("Error/empty-state behaviour is not described - confirm messages and recovery paths.")
    if not any(k in text for k in ("permission", "role", "admin", "access", "authoris", "authoriz")):
        gaps.append("Permissions/roles are not mentioned - confirm who may perform this action.")
    if not any(k in text for k in ("limit", "maximum", "minimum", "max ", "min ", "character")):
        gaps.append("No limits (length, quantity, size) specified - boundary cases use assumed limits.")
    return gaps


# ---------------------------------------------------------------------------
# Demo (offline, rule-based) engine
# ---------------------------------------------------------------------------

def _generic_cases(feature: str, criteria: list[str], wanted: set[str]) -> list[tuple]:
    cases: list[tuple] = []
    subjects = criteria or [feature]
    for criterion in subjects:
        short = criterion.rstrip(".")
        if "functional" in wanted:
            cases.append((
                f"Verify: {short}", "functional", "High",
                [f"Navigate to the {feature} feature", "Perform the action described in the requirement",
                 "Observe the result"],
                "Valid, representative data",
                f"The behaviour matches the requirement: {short}.",
            ))
        if "negative" in wanted:
            cases.append((
                f"Invalid input is rejected - {short}", "negative", "Medium",
                [f"Navigate to the {feature} feature", "Provide invalid or incomplete input", "Submit"],
                "Invalid / missing values",
                "Input is rejected with a clear, specific error and no partial data is saved.",
            ))
        if "boundary" in wanted:
            cases.append((
                f"Boundary values - {short}", "boundary", "Medium",
                ["Enter the minimum allowed value and submit", "Enter the maximum allowed value and submit",
                 "Enter one step beyond each limit and submit"],
                "Min, max, min-1, max+1 values",
                "Min/max are accepted; out-of-range values are rejected with a clear message.",
            ))
    if "ui" in wanted:
        cases.append((
            f"{feature} UI states (loading, empty, error, success)", "ui", "Medium",
            ["Open the feature on a slow connection", "Trigger empty, error and success states in turn"],
            "Throttled network / empty dataset",
            "Each state is shown clearly, layout does not break, and actions remain usable.",
        ))
        cases.append((
            f"{feature} is responsive on mobile and desktop", "ui", "Low",
            ["Open the feature at mobile, tablet and desktop widths", "Complete the main flow at each width"],
            "Viewports: 360px, 768px, 1440px",
            "No overlapping/clipped content; the main flow completes at every width.",
        ))
    if "api" in wanted:
        cases.append((
            f"{feature} API contract and status codes", "api", "High",
            ["Send a valid request and inspect the response schema", "Send malformed/missing-field requests",
             "Send a request without authentication"],
            "Valid payload, malformed payload, no token",
            "Valid request returns 2xx with the documented schema; invalid returns 4xx "
            "with a useful error body; unauthenticated returns 401/403.",
        ))
    if "security" in wanted:
        cases.append((
            f"{feature} authorisation - other users' data is not accessible", "security", "High",
            ["Log in as user A and note a resource ID", "Log in as user B and request user A's resource directly"],
            "Two test accounts",
            "Access is denied (403/404) and no data leaks in the response.",
        ))
    if "performance" in wanted:
        cases.append((
            f"{feature} responds within the agreed budget under load", "performance", "Medium",
            ["Measure response time for the main action", "Repeat under expected peak concurrent users"],
            "Peak-load test data",
            "p95 response time stays within the agreed budget with no error-rate increase.",
        ))
    if "accessibility" in wanted:
        cases.append((
            f"{feature} is keyboard- and screen-reader accessible", "accessibility", "Medium",
            ["Complete the main flow using only the keyboard", "Repeat with a screen reader",
             "Check focus order, labels and colour contrast"],
            "Keyboard only / screen reader",
            "All actions are reachable and labelled; focus is visible; contrast meets WCAG AA.",
        ))
    return cases


def generate_demo(feature: str, requirement: str, criteria_text: str,
                  test_types: list[str], max_cases: int,
                  sources: list[dict] | None = None) -> GenerationResult:
    wanted = {t for t in test_types if t in TEST_TYPES} or set(TEST_TYPES)
    criteria = _clean_lines(criteria_text) or _sentences(requirement)[:4]
    text = f"{feature} {requirement} {criteria_text}".lower()

    raw: list[tuple] = []
    if "ui" in wanted:
        for source in sources or []:
            if source.get("type") != "figma":
                continue
            texts = source.get("texts") or []
            for frame in (source.get("frames") or [])[:10]:
                raw.append((
                    f"Figma frame '{frame}' matches the design", "ui", "High",
                    [f"Open the '{frame}' screen",
                     "Compare layout, labels and actions with the Figma frame"
                     + (f" (design text: {', '.join(texts[:8])})" if texts else ""),
                     "Trigger empty, error and success states"],
                    "Figma frame as reference",
                    "Screen matches the design frame; labels/buttons/errors "
                    "match the design text and states are handled.",
                ))
    for keyword, ideas in _DOMAIN_RULES.items():
        if keyword in text:
            raw.extend(i for i in ideas if i[1] in wanted)
    raw.extend(_generic_cases(feature, criteria, wanted))

    # De-duplicate by title, keeping order.
    seen: set[str] = set()
    unique: list[tuple] = []
    for item in raw:
        key = item[0].lower()
        if key not in seen:
            seen.add(key)
            unique.append(item)

    # Cap the count, but guarantee every selected test type is represented
    # at least once before filling the remaining slots in order.
    representatives: list[int] = []
    for wanted_type in TEST_TYPES:
        if wanted_type in wanted:
            for index, item in enumerate(unique):
                if item[1] == wanted_type:
                    representatives.append(index)
                    break
    chosen: set[int] = set(representatives[:max_cases])
    for index in range(len(unique)):
        if len(chosen) >= max_cases:
            break
        chosen.add(index)
    selected = [item for index, item in enumerate(unique) if index in chosen]

    cases = [
        TestCase(
            id=f"TC-{number:03d}",
            title=title,
            type=ctype,
            priority=priority,
            preconditions=f"User is on the {feature} feature with test data available.",
            steps=steps,
            test_data=data,
            expected_result=expected,
            tags=[feature.lower().replace(" ", "-"), ctype],
        )
        for number, (title, ctype, priority, steps, data, expected) in enumerate(selected, 1)
    ]

    return GenerationResult(
        feature=feature,
        engine="demo",
        test_cases=cases,
        coverage=_coverage(cases, criteria),
        risks_and_gaps=analyse_gaps(requirement, _clean_lines(criteria_text)),
    )


def _coverage(cases: list[TestCase], criteria: list[str]) -> dict:
    return {
        "total": len(cases),
        "by_type": dict(Counter(c.type for c in cases)),
        "by_priority": dict(Counter(c.priority for c in cases)),
        "acceptance_criteria_considered": len(criteria),
    }


# ---------------------------------------------------------------------------
# LLM engine (multi-provider: OpenAI, Claude, Microsoft Foundry, Bedrock),
# with demo fallback. Provider selection and toggles live in app.llm.
# ---------------------------------------------------------------------------

def _llm_prompt(feature: str, requirement: str, criteria_text: str,
                test_types: list[str], max_cases: int) -> str:
    return (
        "You are a senior QA engineer. Generate structured test cases as JSON only, "
        'in the form {"test_cases":[{"title":str,"type":str,"priority":"High|Medium|Low",'
        '"preconditions":str,"steps":[str],"test_data":str,"expected_result":str,"tags":[str]}],'
        '"risks_and_gaps":[str]}. '
        f"Generate at most {max_cases} cases covering these types: {', '.join(test_types)}. "
        "Include positive, negative and boundary cases where relevant. Be specific; "
        "do not invent product behaviour that contradicts the requirement.\n\n"
        f"Feature: {feature}\nRequirement: {requirement}\nAcceptance criteria:\n{criteria_text or '(none supplied)'}"
    )


def generate_llm(feature: str, requirement: str, criteria_text: str,
                 test_types: list[str], max_cases: int,
                 sources: list[dict] | None = None) -> GenerationResult:
    from .llm import get_provider

    provider = get_provider()
    if provider is None:
        raise RuntimeError("No LLM provider is enabled and configured")
    llm_response = provider.generate_json(
        _llm_prompt(feature, requirement, criteria_text, test_types, max_cases))
    parsed = llm_response.data

    cases: list[TestCase] = []
    for item in parsed.get("test_cases", [])[:max_cases]:
        cases.append(TestCase(
            id=f"TC-{len(cases) + 1:03d}",
            title=str(item.get("title", "Untitled test case")),
            type=str(item.get("type", "functional")).lower(),
            priority=str(item.get("priority", "Medium")).title(),
            preconditions=str(item.get("preconditions", "")),
            steps=[str(s) for s in item.get("steps", [])],
            test_data=str(item.get("test_data", "")),
            expected_result=str(item.get("expected_result", "")),
            tags=[str(t) for t in item.get("tags", [])],
        ))
    if not cases:
        raise ValueError("LLM returned no test cases")

    criteria = _clean_lines(criteria_text)
    return GenerationResult(
        feature=feature,
        engine=f"llm:{llm_response.provider}:{llm_response.model}",
        test_cases=cases,
        coverage=_coverage(cases, criteria),
        risks_and_gaps=[str(r) for r in parsed.get("risks_and_gaps", [])]
        or analyse_gaps(requirement, criteria),
    )


def generate(feature: str, requirement: str, criteria_text: str = "",
             test_types: list[str] | None = None, max_cases: int = 20,
             engine: str = "auto",
             sources: list[dict] | None = None) -> GenerationResult:
    """Generate test cases, preferring the selected LLM provider.

    ``sources`` are normalised multi-source inputs (Jira/Azure/Figma);
    they are merged into labelled context blocks and each case gets
    deterministic traceability (see app.sources, ADR-0018).
    """
    from .llm import selected_provider_name
    from .sources import combine_inputs, normalise_sources, traceability_for

    normalised = normalise_sources(sources)
    if normalised:
        feature, requirement, criteria_text = combine_inputs(
            feature, requirement, criteria_text, normalised)
    test_types = test_types or list(TEST_TYPES)
    max_cases = max(1, min(max_cases, 50))
    if engine in ("auto", "llm") and selected_provider_name():
        try:
            result = generate_llm(feature, requirement, criteria_text,
                                  test_types, max_cases, normalised)
        except Exception as exc:  # never hard-fail in front of the user
            result = generate_demo(feature, requirement, criteria_text,
                                   test_types, max_cases, normalised)
            result.warning = f"LLM generation failed ({type(exc).__name__}); demo engine used instead."
    else:
        result = generate_demo(feature, requirement, criteria_text,
                               test_types, max_cases, normalised)
    result.sources = normalised
    for case in result.test_cases:
        case.sources = traceability_for(case.type, normalised)
    return result
