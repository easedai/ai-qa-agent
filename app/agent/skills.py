"""QA skills: small, reusable, individually testable capabilities.

A *skill* is one test-design or analysis technique the QA agent can call.
Each skill receives the shared :class:`AgentContext`, does one job, and
returns a :class:`SkillResult` with a human-readable summary, findings and
machine-readable artefacts. Skills are deterministic and work offline, so
the agent is useful with no API key; the optional LLM is used only by the
test-generation step in the orchestrator.

Add a skill by writing a function with the same signature and registering
it in :data:`SKILLS` - the agent, API and UI pick it up automatically.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, field

from ..duplicates import find_duplicates


@dataclass
class AgentContext:
    feature: str
    requirement: str
    acceptance_criteria: str = ""
    test_types: list[str] = field(default_factory=list)
    max_cases: int = 20
    engine: str = "auto"
    # Optional source/test code supplied for review skills.
    code_under_review: str = ""
    # Optional Playwright failure output (error/log) for failure
    # analysis and healer skills.
    failure_log: str = ""
    # Optional OpenAPI 3.x spec (dict or JSON string) for openapi_testing.
    openapi_spec: dict | str | None = None
    # Optional existing suite for duplicate_detection.
    existing_cases: list[dict] = field(default_factory=list)
    # Attached multi-source inputs (Jira/Azure/Figma), ADR-0018.
    sources: list[dict] = field(default_factory=list)
    # Filled in by the orchestrator once test cases exist.
    test_cases: list[dict] = field(default_factory=list)
    # Artefacts produced by earlier skills, keyed by skill name, so
    # review skills can inspect e.g. the generated Playwright files.
    artefacts: dict = field(default_factory=dict)

    @property
    def text(self) -> str:
        return f"{self.feature} {self.requirement} {self.acceptance_criteria}".lower()

    @property
    def criteria(self) -> list[str]:
        lines = []
        for raw in self.acceptance_criteria.splitlines():
            line = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", raw).strip()
            if line:
                lines.append(line)
        return lines


@dataclass
class SkillResult:
    skill: str
    summary: str
    findings: list[str] = field(default_factory=list)
    artefacts: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class Skill:
    name: str
    title: str
    description: str
    run: Callable[[AgentContext], SkillResult]

    def catalogue_entry(self) -> dict:
        return {"name": self.name, "title": self.title, "description": self.description}


# ---------------------------------------------------------------------------
# Individual skills
# ---------------------------------------------------------------------------

def requirement_analysis(ctx: AgentContext) -> SkillResult:
    """Score requirement quality and flag ambiguity before test design."""
    from ..generator import analyse_gaps

    gaps = analyse_gaps(ctx.requirement, ctx.criteria)
    score = max(0, 100 - 15 * len(gaps))
    findings = gaps or ["Requirement is specific enough to design tests against."]
    return SkillResult(
        skill="requirement_analysis",
        summary=f"Requirement quality score: {score}/100 ({len(gaps)} gap(s) found).",
        findings=findings,
        artefacts={"quality_score": score, "gaps": gaps,
                   "acceptance_criteria_count": len(ctx.criteria)},
    )


_LIMIT_PATTERNS = [
    (re.compile(r"between\s+(\d+)\s+and\s+(\d+)", re.I), "range"),
    (re.compile(r"(?:maximum|max|up to|at most|no more than)\s+(?:of\s+)?(\d+)", re.I), "max"),
    (re.compile(r"(?:minimum|min|at least|no fewer than)\s+(?:of\s+)?(\d+)", re.I), "min"),
    (re.compile(r"(\d+)\s+(?:failed\s+)?(?:attempts|tries|characters|items|days|minutes|seconds)", re.I), "limit"),
]


def extract_limits(text: str) -> list[dict]:
    """Pull numeric limits out of requirement text for boundary testing."""
    limits: list[dict] = []
    seen: set[tuple] = set()
    for pattern, kind in _LIMIT_PATTERNS:
        for match in pattern.finditer(text):
            numbers = [int(g) for g in match.groups()]
            key = (kind, tuple(numbers))
            if key in seen:
                continue
            seen.add(key)
            if kind == "range":
                low, high = numbers
                values = [low - 1, low, low + 1, high - 1, high, high + 1]
            elif kind == "max" or kind == "min":
                values = [numbers[0] - 1, numbers[0], numbers[0] + 1]
            else:
                values = [numbers[0] - 1, numbers[0], numbers[0] + 1]
            limits.append({"kind": kind, "source": match.group(0),
                           "boundary_values": sorted(set(values))})
    return limits


def boundary_value_analysis(ctx: AgentContext) -> SkillResult:
    limits = extract_limits(f"{ctx.requirement} {ctx.acceptance_criteria}")
    if limits:
        findings = [
            f"Test boundary values {limit['boundary_values']} for '{limit['source']}'."
            for limit in limits
        ]
        summary = f"Found {len(limits)} numeric limit(s) to boundary-test."
    else:
        findings = ["No numeric limits found in the requirement - confirm length, "
                    "quantity and size limits, then test min-1, min, min+1, max-1, max, max+1."]
        summary = "No explicit numeric limits found; boundary values need agreed limits."
    return SkillResult("boundary_value_analysis", summary, findings, {"limits": limits})


_FIELD_PARTITIONS = {
    "email": ["valid email", "missing @", "missing domain", "empty", "very long local part"],
    "password": ["meets policy", "too short", "no number/symbol", "empty", "spaces only"],
    "age": ["below minimum", "minimum", "typical adult", "maximum", "above maximum", "non-numeric"],
    "amount": ["zero", "smallest unit (0.01)", "typical amount", "very large amount", "negative", "non-numeric"],
    "quantity": ["zero", "one", "available stock", "stock + 1", "negative"],
    "file": ["allowed type within size limit", "disallowed type", "oversized", "empty file", "corrupted file"],
    "date": ["today", "past date", "future date", "invalid date (31 Feb)", "empty"],
    "search": ["exact match", "partial match", "no match", "empty query", "special characters"],
    "otp": ["correct code", "wrong code", "expired code", "reused code", "empty"],
    "phone": ["valid number", "too short", "letters included", "missing country code", "empty"],
}


def equivalence_partitioning(ctx: AgentContext) -> SkillResult:
    partitions = {name: values for name, values in _FIELD_PARTITIONS.items()
                  if name in ctx.text}
    if not partitions:
        partitions = {"input": ["valid value", "invalid value", "empty value",
                                "maximum-length value"]}
    findings = [f"{name}: test one value from each partition - {', '.join(values)}."
                for name, values in partitions.items()]
    return SkillResult(
        "equivalence_partitioning",
        f"Identified {len(partitions)} input field(s) and their equivalence partitions.",
        findings, {"partitions": partitions},
    )


def decision_table(ctx: AgentContext) -> SkillResult:
    conditions = [c for c in ctx.criteria
                  if re.search(r"\b(if|when|only|unless|must|should)\b", c, re.I)]
    if not conditions:
        conditions = ctx.criteria[:3]
    rows = []
    for index, condition in enumerate(conditions[:4]):
        rows.append({"rule": f"R{index + 1}", "condition": condition,
                     "condition_met": "Yes", "expected": "Behaviour described in the criterion",
                     "condition_not_met": "No",
                     "expected_when_not_met": "Action blocked or alternative path shown"})
    findings = [f"{row['rule']}: {row['condition']} -> test both the met and not-met paths."
                for row in rows] or ["No conditional rules found in the acceptance criteria."]
    return SkillResult("decision_table",
                       f"Built a decision table with {len(rows)} rule(s).",
                       findings, {"rows": rows})


def api_testing(ctx: AgentContext) -> SkillResult:
    endpoints = re.findall(r"\b(GET|POST|PUT|PATCH|DELETE)\s+(/[\w\-/{}]+)", ctx.requirement)
    findings = [
        "Verify status codes and response schema for valid requests.",
        "Verify 4xx error bodies for missing/malformed fields.",
        "Verify 401/403 for unauthenticated and unauthorised requests.",
        "Verify idempotency for retried write requests.",
    ]
    if endpoints:
        findings.insert(0, "Endpoints mentioned: " +
                        ", ".join(f"{method} {path}" for method, path in endpoints))
    return SkillResult("api_testing",
                       "API contract, error-handling and auth checks planned.",
                       findings, {"endpoints": [list(e) for e in endpoints]})


def security_testing(ctx: AgentContext) -> SkillResult:
    checks = {
        "login": "Account lockout / rate limiting after repeated failed logins.",
        "password": "Password policy, masked input, reset-link expiry and single use.",
        "payment": "Server-side amount recalculation; no card data in logs.",
        "upload": "File-type allow-list, size limits and malware scanning.",
        "search": "Output encoding to prevent script injection (XSS).",
        "otp": "OTP expiry, single use and attempt rate limiting.",
        "email": "No account-enumeration leakage in error messages.",
    }
    findings = [check for keyword, check in checks.items() if keyword in ctx.text]
    findings.append("Authorisation: users cannot access other users' resources by ID (IDOR).")
    findings.append("All sensitive traffic over HTTPS; secrets never logged.")
    return SkillResult("security_testing",
                       f"Planned {len(findings)} security check(s) for this feature.",
                       findings, {"checks": findings})


def test_data_generation(ctx: AgentContext) -> SkillResult:
    datasets: dict[str, list] = {}
    if "email" in ctx.text:
        datasets["emails"] = ["valid.user@example.com", "invalid@", "user@.com", ""]
    if "password" in ctx.text:
        datasets["passwords"] = ["Str0ng!Pass", "abc", "password", ""]
    if "payment" in ctx.text or "card" in ctx.text:
        datasets["test_cards"] = ["4242 4242 4242 4242 (success)",
                                  "4000 0000 0000 0002 (declined)",
                                  "4000 0000 0000 9995 (insufficient funds)"]
    if "quantity" in ctx.text or "cart" in ctx.text:
        datasets["quantities"] = [0, 1, 2, 999]
    if not datasets:
        datasets["generic"] = ["valid value", "invalid value", "", "x" * 256]
    findings = [f"{name}: {values}" for name, values in datasets.items()]
    return SkillResult("test_data_generation",
                       f"Generated {len(datasets)} test-data set(s).",
                       findings, {"datasets": datasets})


_STOP_WORDS = {"the", "a", "an", "is", "are", "to", "of", "and", "or", "with",
               "user", "users", "should", "must", "when", "then", "that", "this"}


def _keywords(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{3,}", text.lower()) if w not in _STOP_WORDS}


def coverage_review(ctx: AgentContext) -> SkillResult:
    """Map acceptance criteria to generated cases and flag weak coverage."""
    cases = ctx.test_cases
    covered, uncovered = [], []
    for criterion in ctx.criteria:
        words = _keywords(criterion)
        matched = [c["id"] for c in cases
                   if len(words & _keywords(c.get("title", "") + " " +
                                             c.get("expected_result", ""))) >= 2]
        (covered if matched else uncovered).append(
            {"criterion": criterion, "matched_cases": matched})
    total = len(ctx.criteria)
    score = round(100 * len(covered) / total) if total else 0
    types_present = sorted({c.get("type", "") for c in cases})
    findings = []
    if uncovered:
        findings += [f"Weak/no coverage for criterion: {item['criterion']}"
                     for item in uncovered]
    else:
        findings.append("Every acceptance criterion maps to at least one test case.")
    findings.append(f"Test types covered: {', '.join(types_present) or 'none yet'}.")
    return SkillResult(
        "coverage_review",
        f"Acceptance-criteria coverage: {score}% ({len(covered)}/{total}).",
        findings,
        {"coverage_score": score, "covered": covered, "uncovered": uncovered,
         "types_present": types_present},
    )


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "feature"


def _pascal_case(text: str) -> str:
    return "".join(word.capitalize() for word in re.findall(r"[a-zA-Z0-9]+", text)) or "Feature"


def _tags_for(case: dict) -> list[str]:
    tags = ["@regression", f"@{case.get('type', 'functional')}"]
    if str(case.get("priority", "")).lower() == "high":
        tags.insert(0, "@smoke")
    return tags


def playwright_generation(ctx: AgentContext) -> SkillResult:
    """Generate Playwright tests following docs/TESTING_STANDARDS.md.

    Page Object Model, externalised test data, environment-driven config,
    tags, web-first assertions, no hard-coded secrets/URLs/waits. Locators
    remain TODO placeholders because the agent has not seen the real DOM
    (ADR-0005); everything else is production-shaped.
    """
    cases = ctx.test_cases[:10]
    slug = _slug(ctx.feature)
    page_class = f"{_pascal_case(ctx.feature)}Page"

    page_object = f"""import {{ expect, type Locator, type Page }} from '@playwright/test';

/**
 * Page Object for {ctx.feature}.
 * Locators live here and only here; specs describe behaviour, not selectors.
 * TODO: replace TODO test ids with the app's real data-testid attributes.
 */
export class {page_class} {{
  readonly heading: Locator;
  readonly primaryAction: Locator;
  readonly errorMessage: Locator;

  constructor(private readonly page: Page) {{
    this.heading = page.getByRole('heading', {{ name: /{re.escape(ctx.feature)}/i }});
    this.primaryAction = page.getByTestId('TODO-primary-action');
    this.errorMessage = page.getByTestId('TODO-error-message');
  }}

  async goto(): Promise<void> {{
    // Relative path: baseURL comes from playwright.config.ts / BASE_URL env.
    await this.page.goto('/');
  }}

  async expectLoaded(): Promise<void> {{
    await expect(this.heading).toBeVisible();
  }}

  async submit(): Promise<void> {{
    await this.primaryAction.click();
  }}

  async expectError(message: string | RegExp): Promise<void> {{
    await expect(this.errorMessage).toContainText(message);
  }}
}}
"""

    test_data = {
        "feature": ctx.feature,
        "cases": [
            {"id": case["id"], "title": case["title"], "type": case.get("type"),
             "priority": case.get("priority"), "tags": _tags_for(case),
             "testData": case.get("test_data", ""),
             "expectedResult": case.get("expected_result", "")}
            for case in cases
        ],
        "note": "Non-secret data only. Credentials come from environment "
                "variables (TEST_USER_EMAIL / TEST_USER_PASSWORD).",
    }

    spec_lines = [
        "import { test, expect } from '../fixtures';",
        f"import {{ {page_class} }} from '../pages/{page_class}';",
        f"import testData from '../data/{slug}.json';",
        "",
        f"// Generated by the QA agent for: {ctx.feature}",
        "// Standards: Page Object Model, externalised data, env config, tags,",
        "// web-first assertions, no hard-coded secrets/URLs/waits.",
        "// See docs/TESTING_STANDARDS.md. Review TODO locators before committing.",
        "",
        "// Credentials are environment-driven, never hard-coded.",
        "const credentials = {",
        "  email: process.env.TEST_USER_EMAIL ?? '',",
        "  password: process.env.TEST_USER_PASSWORD ?? '',",
        "};",
        "",
        "// Data independence: unique values per run so tests can run in parallel",
        "// and in any order, against any environment.",
        "const uniqueEmail = (testInfo) =>",
        "  `qa+${testInfo.workerIndex}-${Date.now()}@${process.env.TEST_EMAIL_DOMAIN ?? 'example.com'}`;",
        "",
        f"test.describe({json.dumps(ctx.feature)}, () => {{",
    ]
    for index, case in enumerate(cases):
        tags = " ".join(_tags_for(case))
        spec_lines.append(
            f"  test({json.dumps(case['id'] + ' - ' + case['title'] + ' ' + tags)}, "
            f"async ({{ page }}, testInfo) => {{")
        spec_lines.append(f"    const featurePage = new {page_class}(page);")
        spec_lines.append(f"    const data = testData.cases[{index}];")
        if case.get("preconditions"):
            spec_lines.append(f"    // Preconditions: {case['preconditions']}")
        spec_lines.append("    await featurePage.goto();")
        spec_lines.append("    await featurePage.expectLoaded();")
        for step in case.get("steps", []):
            spec_lines.append(f"    // Step: {step}")
            spec_lines.append("    // TODO: call a page-object method for this step, e.g.")
            spec_lines.append("    // await featurePage.submit();")
        spec_lines.append("    void credentials; void uniqueEmail(testInfo); void data;")
        spec_lines.append(f"    // Expected: {case.get('expected_result', '')}")
        spec_lines.append("    await expect(page).toHaveURL(/.*/); // TODO: assert via page object")
        spec_lines.append("  });")
        spec_lines.append("")
    spec_lines.append("});")
    spec = "\n".join(spec_lines) + "\n"

    fixtures = """import { test as base, expect } from '@playwright/test';

/**
 * Shared fixtures: one place for cross-cutting setup so specs stay
 * declarative. Extend with authenticated pages, API clients, etc.
 * Environment is selected with TEST_ENV / BASE_URL (see playwright.config.ts).
 */
export const test = base.extend({
  // Example: an API-ready request context could be added here.
});

export { expect };
"""

    config = """import { defineConfig, devices } from '@playwright/test';

/**
 * Environment-driven config: the same suite runs against local, staging
 * or production by changing environment variables, never by editing code.
 *   TEST_ENV=staging BASE_URL=https://staging.example.com npx playwright test --grep @smoke
 */
const environments = {
  local: 'http://127.0.0.1:8000',
  staging: process.env.STAGING_BASE_URL ?? '',
  production: process.env.PRODUCTION_BASE_URL ?? '',
};
const testEnv = process.env.TEST_ENV ?? 'local';

export default defineConfig({
  testDir: './tests',
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : 0,
  workers: process.env.CI ? 2 : undefined,
  reporter: process.env.CI ? [['github'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL: process.env.BASE_URL ?? environments[testEnv],
    trace: 'on-first-retry',
    screenshot: 'only-on-failure',
    video: 'retain-on-failure',
  },
  projects: [
    { name: 'chromium', use: { ...devices['Desktop Chrome'] } },
    { name: 'mobile-chrome', use: { ...devices['Pixel 7'] } },
  ],
});
"""

    files = {
        f"tests/{slug}.spec.ts": spec,
        f"pages/{page_class}.ts": page_object,
        f"data/{slug}.json": json.dumps(test_data, indent=2) + "\n",
        "fixtures.ts": fixtures,
        "playwright.config.ts": config,
    }
    return SkillResult(
        "playwright_generation",
        f"Generated a Page-Object-Model Playwright suite with {len(cases)} "
        f"tagged test(s) across {len(files)} files.",
        [f"Spec: tests/{slug}.spec.ts",
         f"Page object: pages/{page_class}.ts (locators live only there)",
         f"Test data: data/{slug}.json (externalised, non-secret)",
         "Config: playwright.config.ts (TEST_ENV / BASE_URL, tags via --grep)",
         "TODO locators must be replaced with real data-testid selectors."],
        {"filename": f"tests/{slug}.spec.ts", "code": spec, "files": files},
    )


# ---------------------------------------------------------------------------
# Coding-practice, review, security and performance skills
# ---------------------------------------------------------------------------

CODING_STANDARDS = [
    "Page Object Model: locators and page actions in page objects; specs describe behaviour.",
    "Data independence: tests create/unique their own data, run in any order and in parallel.",
    "No hard-coding: URLs, credentials and environment values come from env/config; test data is externalised.",
    "Tags on every test (@smoke, @regression, @<type>) so suites can be sliced with --grep.",
    "Web-first assertions (expect(locator).toBeVisible()) - never fixed sleeps or waitForTimeout.",
    "Resilient locators: getByRole/getByTestId over CSS/XPath; no nth-child chains.",
    "One behaviour per test, descriptive names, arrange/act/assert structure.",
    "No test.only, no committed secrets, no console.log debugging in committed tests.",
    "TypeScript strictness: no implicit any; type page-object methods and fixtures.",
    "Review gate: generated code is reviewed against this list before merging (test_code_review skill).",
]


def coding_standards(ctx: AgentContext) -> SkillResult:
    """Publish the standards generated test code must follow."""
    return SkillResult(
        "coding_standards",
        f"Applied {len(CODING_STANDARDS)} coding-practice standards to generated test code.",
        CODING_STANDARDS,
        {"standards": CODING_STANDARDS},
    )


def _code_to_review(ctx: AgentContext) -> tuple[str, str]:
    if ctx.code_under_review.strip():
        return ctx.code_under_review, "supplied code"
    files = ctx.artefacts.get("playwright_generation", {}).get("files", {})
    if files:
        return "\n".join(files.values()), "generated Playwright suite"
    return "", "no code available"


def _review(ctx: AgentContext, skill: str, title: str,
            checks: list[tuple[str, str, str]]) -> SkillResult:
    """checks: (regex, severity, message) applied to the code under review."""
    code, source = _code_to_review(ctx)
    if not code:
        return SkillResult(skill, f"{title}: no code to review yet.",
                           ["Run playwright_generation first or supply code_under_review."],
                           {"score": None, "issues": []})
    issues = []
    for pattern, severity, message in checks:
        for match in re.finditer(pattern, code):
            line = code[:match.start()].count("\n") + 1
            issues.append({"severity": severity, "message": message, "line": line})
    penalty = sum(25 if i["severity"] == "high" else 10 if i["severity"] == "medium" else 3
                  for i in issues)
    score = max(0, 100 - penalty)
    findings = [f"[{i['severity']}] line {i['line']}: {i['message']}" for i in issues] or \
        [f"No issues found in the {source}."]
    return SkillResult(
        skill,
        f"{title} of {source}: score {score}/100, {len(issues)} issue(s).",
        findings,
        {"score": score, "issues": issues, "source": source},
    )


def test_code_review(ctx: AgentContext) -> SkillResult:
    """Review test code against coding practices (POM, data, tags, waits)."""
    code, _ = _code_to_review(ctx)
    result = _review(ctx, "test_code_review", "Test code review", [
        (r"waitForTimeout|setTimeout\s*\(|sleep\s*\(", "high",
         "Fixed sleep - use web-first assertions/auto-waiting instead."),
        (r"test\.only|describe\.only", "high",
         "test.only committed - it silently skips the rest of the suite."),
        (r"page\.locator\(\s*['\"]xpath=|page\.locator\(\s*['\"]//", "medium",
         "XPath locator - prefer getByRole/getByTestId."),
        (r"page\.locator\(", "low",
         "Raw page.locator in spec - move locators into a page object."),
        (r"https?://(?![\w.-]*example\.com|127\.0\.0\.1|localhost)[\w.-]+", "medium",
         "Hard-coded URL - use baseURL from environment config."),
        (r"console\.log\(", "low", "console.log left in test code."),
        (r":\s*any\b|as any\b", "low", "Implicit/explicit any weakens type safety."),
    ])
    if code:
        extra = []
        if "Page" not in code or "class" not in code:
            extra.append({"severity": "medium", "line": 1,
                          "message": "No page object found - follow the Page Object Model."})
        if "@smoke" not in code and "@regression" not in code:
            extra.append({"severity": "medium", "line": 1,
                          "message": "No test tags (@smoke/@regression) found."})
        if "expect(" not in code:
            extra.append({"severity": "high", "line": 1,
                          "message": "No assertions found."})
        if extra:
            issues = result.artefacts["issues"] + extra
            penalty = sum(25 if i["severity"] == "high" else 10 for i in extra)
            result.artefacts["issues"] = issues
            result.artefacts["score"] = max(0, result.artefacts["score"] - penalty)
            result.findings = [f"[{i['severity']}] line {i['line']}: {i['message']}"
                               for i in issues]
            result.summary = (f"Test code review of {result.artefacts['source']}: "
                              f"score {result.artefacts['score']}/100, {len(issues)} issue(s).")
    return result


def security_review(ctx: AgentContext) -> SkillResult:
    """Review code for secrets and unsafe patterns (not product security)."""
    return _review(ctx, "security_review", "Security review", [
        (r"(?i)(password|passwd|secret|api[_-]?key|token)\s*[:=]\s*['\"][^'\"]{4,}['\"]",
         "high", "Possible hard-coded secret - use environment variables/secret store."),
        (r"AKIA[0-9A-Z]{16}", "high", "AWS access key id in code."),
        (r"-----BEGIN (RSA |EC )?PRIVATE KEY-----", "high", "Private key in code."),
        (r"\beval\s*\(|new Function\s*\(", "high", "eval/Function constructor - code injection risk."),
        (r"\.innerHTML\s*=", "medium", "innerHTML assignment - XSS risk; use textContent/sanitisation."),
        (r"http://(?!127\.0\.0\.1|localhost)", "medium",
         "Plain HTTP URL - use HTTPS outside local development."),
        (r"rejectUnauthorized\s*:\s*false|verify\s*=\s*False", "high",
         "TLS verification disabled."),
    ])


def performance_review(ctx: AgentContext) -> SkillResult:
    """Review test code for performance and flakiness anti-patterns."""
    return _review(ctx, "performance_review", "Performance review", [
        (r"waitForTimeout", "high",
         "Fixed wait slows the suite and flakes - rely on auto-waiting."),
        (r"waitForLoadState\(\s*['\"]networkidle", "medium",
         "networkidle is slow/flaky - wait for a specific element instead."),
        (r"mode:\s*['\"]serial|test\.describe\.serial", "medium",
         "Serial mode blocks parallel execution - make tests independent."),
        (r"for\s*\([^)]*\)\s*\{[^}]*await page\.", "low",
         "Sequential page actions in a loop - consider Promise.all where safe."),
        (r"page\.goto\([^)]*waitUntil:\s*['\"]load", "low",
         "Waiting for full load - domcontentloaded plus element assertion is faster."),
    ])


# ---------------------------------------------------------------------------
# Playwright standard agents (planner / generator / healer) + failure analysis
#
# Playwright ships three Test Agents for AI coding tools (VS Code/Copilot,
# Claude Code, Codex): planner explores the app and writes a Markdown test
# plan, generator turns the plan into Playwright tests, healer replays and
# repairs failing tests. Their definitions live in .github/agents/ (created
# by `npx playwright init-agents --loop=vscode`). The skills below are the
# in-app equivalents so the same workflow runs through this agent's API:
# planner -> markdown plan, generator -> playwright_generation suite,
# healer -> repair proposals from a failure log, plus failure analysis.
# ---------------------------------------------------------------------------

def playwright_planner(ctx: AgentContext) -> SkillResult:
    """Planner: produce a Markdown test plan (specs/<feature>.md shape)."""
    cases = ctx.test_cases
    lines = [
        f"# Test plan: {ctx.feature}",
        "",
        "## Overview",
        ctx.requirement.strip() or "(no requirement supplied)",
        "",
        "## Acceptance criteria",
    ]
    lines += [f"- {criterion}" for criterion in ctx.criteria] or ["- (none supplied)"]
    lines += ["", "## Scenarios", ""]
    for index, case in enumerate(cases, start=1):
        lines += [
            f"### {index}. {case['title']}",
            f"- Type: {case['type']} | Priority: {case['priority']} | "
            f"Tags: {' '.join('@' + tag for tag in case.get('tags', []))}",
            f"- Preconditions: {'; '.join(case.get('preconditions', [])) or 'none'}",
            "- Steps:",
        ]
        lines += [f"  {step_no}. {step}"
                  for step_no, step in enumerate(case.get("steps", []), start=1)]
        lines += [f"- Expected: {case['expected_result']}", ""]
    lines += [
        "## Automation notes",
        "- Page Object Model, data independence, env-driven config, tags",
        "  (docs/TESTING_STANDARDS.md).",
        "- Seed test: e2e/seed.spec.ts gets the app into a ready state.",
        "- Human gate: approve this plan before generation.",
    ]
    plan = "\n".join(lines)
    return SkillResult(
        "playwright_planner",
        f"Markdown test plan with {len(cases)} scenario(s) for the generator.",
        findings=["Approve the plan before generating tests (planner gate)."],
        artefacts={"test_plan_markdown": plan,
                   "suggested_path": f"specs/{_slug(ctx.feature)}.md"},
    )


_FAILURE_PATTERNS: list[tuple[str, str, str, str]] = [
    # (regex, category, likely cause, recommended action)
    (r"strict mode violation|resolved to \d+ elements", "locator",
     "Locator matches multiple elements (ambiguous selector).",
     "Scope the locator (filter/hasText) or add a data-testid in the page object."),
    (r"waiting for (locator|getBy)|element.*not found|no element matching",
     "locator",
     "Element not found - locator drift, wrong page state, or feature removed.",
     "Compare with a fresh snapshot; update the page-object locator, do not add waits."),
    (r"Timeout \d+ms exceeded|Test timeout|waiting for expect",
     "timing/flakiness",
     "Assertion or action timed out - slow backend, race, or missing element.",
     "Check trace/network; assert on the real readiness signal, never waitForTimeout."),
    (r"expect\(received\)|toHaveText|toContainText|Expected:.*Received:",
     "assertion/product",
     "Content assertion failed - product behaviour or copy changed, or a real bug.",
     "Verify expected behaviour with the requirement before touching the test; "
     "file a defect if the product is wrong."),
    (r"net::ERR_|ECONNREFUSED|ERR_CONNECTION|502|503|504",
     "environment",
     "Environment/network failure - app or dependency unavailable.",
     "Check TEST_ENV/BASE_URL and service health; re-run before changing tests."),
    (r"401|403|unauthori[sz]ed|forbidden|login.*failed",
     "auth/data",
     "Authentication or test-data problem - expired credentials or seeded data.",
     "Refresh TEST_USER_* credentials / seed data; keep secrets in env vars."),
    (r"already exists|duplicate|unique constraint|409",
     "test data",
     "Data collision - tests are not data-independent.",
     "Generate unique data per run (worker index + timestamp) and clean up."),
    (r"page\.goto.*timeout|navigation.*timeout|net::ERR_ABORTED",
     "navigation/environment",
     "Navigation did not complete - slow page, redirect loop, or wrong base URL.",
     "Verify BASE_URL for the environment; use domcontentloaded + element assertion."),
    (r"browser.*closed|Target closed|crash",
     "infrastructure",
     "Browser/runner crash, not a test-logic failure.",
     "Re-run; check runner memory and Playwright/browser version match."),
]


def _classify_failure(log: str) -> list[dict]:
    findings = []
    for pattern, category, cause, action in _FAILURE_PATTERNS:
        match = re.search(pattern, log, flags=re.IGNORECASE)
        if match:
            findings.append({
                "category": category,
                "evidence": match.group(0)[:160],
                "likely_cause": cause,
                "recommended_action": action,
            })
    return findings


def failure_analysis(ctx: AgentContext) -> SkillResult:
    """Classify a Playwright failure log: root cause + next action."""
    log = ctx.failure_log.strip()
    if not log:
        return SkillResult(
            "failure_analysis",
            "No failure log supplied - pass failure_log to analyse a failure.",
            findings=["Provide the Playwright error output (and ideally the "
                      "trace summary) as failure_log."],
            artefacts={"classifications": []},
        )
    classifications = _classify_failure(log)
    if not classifications:
        classifications = [{
            "category": "unknown",
            "evidence": log.splitlines()[0][:160],
            "likely_cause": "No known failure signature matched.",
            "recommended_action": "Open the trace (npx playwright show-trace), "
                                  "check screenshot/video, then classify manually.",
        }]
    primary = classifications[0]
    flaky_hint = bool(re.search(r"flaky|retry|passed on retry", log, re.IGNORECASE))
    return SkillResult(
        "failure_analysis",
        f"Primary category: {primary['category']} - {primary['likely_cause']}",
        findings=[f"[{c['category']}] {c['likely_cause']} Action: "
                  f"{c['recommended_action']}" for c in classifications]
        + (["Log mentions retries/flakiness - quarantine and fix the race; "
            "do not just raise retries."] if flaky_hint else []),
        artefacts={"classifications": classifications,
                   "flaky_signal": flaky_hint,
                   "triage_checklist": [
                       "Reproduce locally with --repeat-each=5",
                       "Inspect trace, screenshot and video artefacts",
                       "Decide: product bug vs test bug vs environment vs data",
                       "Fix at the right layer; never weaken assertions to pass",
                   ]},
    )


def playwright_healer(ctx: AgentContext) -> SkillResult:
    """Healer: propose bounded repairs from a failure log (human-approved)."""
    analysis = failure_analysis(ctx)
    classifications = analysis.artefacts["classifications"]
    proposals = []
    for item in classifications:
        proposals.append({
            "category": item["category"],
            "patch_proposal": item["recommended_action"],
            "guardrail": "Apply in the page object/fixtures, re-run the single "
                         "test, then the @smoke slice. Never skip the test or "
                         "weaken the assertion to make it pass; if the product "
                         "is broken, file a defect instead.",
        })
    return SkillResult(
        "playwright_healer",
        f"{len(proposals)} repair proposal(s); human approval required "
        "before applying (healer gate).",
        findings=analysis.findings,
        artefacts={"repair_proposals": proposals,
                   "classifications": classifications},
    )


def flaky_analysis(ctx: AgentContext) -> SkillResult:
    """Summarise stored Playwright analytics: flaky tests + clusters."""
    from .. import analytics

    summary = analytics.summary()
    if not summary["total_results"]:
        return SkillResult(
            "flaky_analysis",
            "No Playwright results ingested yet - POST a JSON report to "
            "/api/analytics/ingest first.",
            findings=["Generate one with: npx playwright test "
                      "--reporter=json > report.json"],
            artefacts={"summary": summary, "flaky_tests": [],
                       "failure_clusters": []},
        )
    flaky_tests = analytics.flaky(limit=10)["tests"]
    clusters = analytics.failures()["clusters"]
    findings = [
        f"Pass rate {summary['pass_rate']}% over "
        f"{summary['total_results']} result(s), "
        f"{summary['flaky']} flaky, {summary['failed']} failed.",
    ]
    findings += [
        f"[{item['flakiness_score']}/100] {item['title']} "
        f"({item['file']}) - {item['flaky']} flaky / {item['runs']} run(s)"
        + (" - QUARANTINE recommended" if item["quarantine_recommended"] else "")
        for item in flaky_tests[:5]
    ]
    findings += [
        f"Failure cluster '{cluster['category']}': {cluster['count']} "
        f"result(s) across {cluster['distinct_tests']} test(s)."
        for cluster in clusters[:3]
    ]
    return SkillResult(
        "flaky_analysis",
        f"{len(flaky_tests)} flaky test(s); "
        f"{summary['quarantine_candidates']} quarantine candidate(s); "
        f"pass rate {summary['pass_rate']}%.",
        findings=findings,
        artefacts={"summary": summary, "flaky_tests": flaky_tests,
                   "failure_clusters": clusters,
                   "trends": analytics.trends()},
    )


def openapi_testing(ctx: AgentContext) -> SkillResult:
    """OpenAPI skill: contract cases + Playwright API suite from a spec."""
    if not ctx.openapi_spec:
        return SkillResult(
            "openapi_testing",
            "No OpenAPI spec supplied - pass openapi_spec to generate "
            "API contract tests from a spec.",
            findings=["Provide an OpenAPI 3.x JSON spec as openapi_spec "
                      "(object or JSON string). YAML needs converting "
                      "to JSON first."],
            artefacts={"operations": [], "test_cases": []},
        )
    from ..openapi import OpenAPIError, generate_from_openapi

    try:
        result = generate_from_openapi(ctx.openapi_spec,
                                       max_cases=max(ctx.max_cases, 50))
    except OpenAPIError as exc:
        return SkillResult(
            "openapi_testing",
            f"OpenAPI spec could not be used: {exc}",
            findings=[str(exc)],
            artefacts={"operations": [], "test_cases": []},
        )
    return SkillResult(
        "openapi_testing",
        f"Generated {len(result['test_cases'])} API test case(s) for "
        f"{len(result['operations'])} operation(s) in "
        f"{result['api_title']}, plus a Playwright API suite.",
        findings=result["risks_and_gaps"] or [
            "Spec documents security, error responses and operationIds."],
        artefacts={
            "operations": result["operations"],
            "test_cases": result["test_cases"],
            "coverage": result["coverage"],
            "playwright": result["playwright"],
        },
    )


def duplicate_detection(ctx: AgentContext) -> SkillResult:
    """Flag duplicate/near-duplicate cases within the set and vs existing."""
    result = find_duplicates(ctx.test_cases, existing=ctx.existing_cases)
    pairs = result["duplicate_pairs"]
    findings = [
        f"{pair['left_title']!r} ~ {pair['right_title']!r} "
        f"(score {pair['score']}, {pair['source']}): {pair['recommendation']}"
        for pair in pairs[:10]
    ] or ["No duplicate or near-duplicate cases above the similarity threshold."]
    return SkillResult(
        "duplicate_detection",
        f"{len(pairs)} duplicate/near-duplicate pair(s) across "
        f"{result['checked']} case(s)"
        + (f" vs {result['existing_checked']} existing." if ctx.existing_cases else "."),
        findings=findings,
        artefacts=result,
    )


# ---------------------------------------------------------------------------
# Extended test-type skills: accessibility, visual regression, k6 load
# ---------------------------------------------------------------------------

def accessibility_testing(ctx: AgentContext) -> SkillResult:
    """Plan WCAG checks and generate a Playwright + axe-core spec."""
    slug = _slug(ctx.feature)
    checks = [
        "WCAG 2.1 AA automated scan with axe-core (tags wcag2a, wcag2aa, wcag21aa)",
        "Keyboard-only journey: visible focus, logical tab order, no keyboard trap",
        "Screen-reader names/roles for interactive elements (getByRole locators)",
        "Colour contrast >= 4.5:1 for normal text, 3:1 for large text/UI components",
        "Form labels, error identification and instructions announced to AT",
        "Images/icons have text alternatives; decorative content hidden from AT",
        "200% zoom / 320px reflow without loss of content or horizontal scroll",
        "Motion: prefers-reduced-motion respected; no flashing content",
    ]
    spec = f"""import {{ test, expect }} from '../fixtures';
import AxeBuilder from '@axe-core/playwright';

// Generated by the QA agent for: {ctx.feature}
// Accessibility checks (WCAG 2.1 AA). Install the dependency first:
//   npm install --save-dev @axe-core/playwright
// Environment-driven: baseURL comes from TEST_ENV / BASE_URL in
// playwright.config.ts - no hard-coded URLs. Tags: @a11y @regression
// Note: automated scans catch ~30-40% of issues; pair with keyboard and
// screen-reader manual checks (see findings in the agent trace).

test.describe('{ctx.feature} accessibility @a11y @regression', () => {{
  test('has no automatically detectable WCAG 2.1 AA violations @a11y', async ({{ page }}) => {{
    await page.goto('/'); // relative: uses configured baseURL
    const results = await new AxeBuilder({{ page }})
      .withTags(['wcag2a', 'wcag2aa', 'wcag21aa'])
      .analyze();
    expect(results.violations).toEqual([]);
  }});

  test('primary actions are keyboard reachable with visible focus @a11y', async ({{ page }}) => {{
    await page.goto('/');
    await page.keyboard.press('Tab');
    const focused = page.locator(':focus');
    await expect(focused).toBeVisible();
    // TODO: extend to the full keyboard journey for this feature and
    // assert focus order matches the visual order.
  }});
}});
"""
    files = {f"tests/{slug}.a11y.spec.ts": spec}
    return SkillResult(
        "accessibility_testing",
        f"WCAG 2.1 AA plan ({len(checks)} checks) + axe-core Playwright "
        f"spec tests/{slug}.a11y.spec.ts (@a11y).",
        findings=checks + [
            "Dependency: npm install --save-dev @axe-core/playwright",
            "Run: npx playwright test --grep @a11y",
            "Automated scans are necessary, not sufficient: keep manual "
            "keyboard/screen-reader checks in the test plan.",
        ],
        artefacts={"filename": f"tests/{slug}.a11y.spec.ts", "code": spec,
                   "files": files, "checks": checks,
                   "dependency": "@axe-core/playwright"},
    )


def visual_regression(ctx: AgentContext) -> SkillResult:
    """Generate a Playwright screenshot (visual regression) spec."""
    slug = _slug(ctx.feature)
    spec = f"""import {{ test, expect }} from '../fixtures';

// Generated by the QA agent for: {ctx.feature}
// Visual regression with Playwright screenshots. Tags: @visual @regression
// Environment-driven: baseURL from TEST_ENV / BASE_URL in config.
// Baselines are per-project (chromium, mobile-chrome, ...) and stored
// next to the spec in <spec>-snapshots/. First run creates them:
//   npx playwright test --grep @visual --update-snapshots
// Review baseline diffs like code; never update blindly in CI.

test.describe('{ctx.feature} visual @visual @regression', () => {{
  test('home page matches baseline @visual', async ({{ page }}) => {{
    await page.goto('/');
    await expect(page.getByRole('heading').first()).toBeVisible();
    await expect(page).toHaveScreenshot('{slug}-home.png', {{
      fullPage: true,
      // Mask dynamic content so it cannot flake the comparison.
      mask: [
        page.getByTestId('summary'),
        page.getByTestId('results'),
        // TODO: add clocks, avatars, ads, randomised content.
      ],
      maxDiffPixelRatio: 0.01,
      animations: 'disabled',
    }});
  }});
}});
"""
    files = {f"tests/{slug}.visual.spec.ts": spec}
    return SkillResult(
        "visual_regression",
        f"Visual-regression spec tests/{slug}.visual.spec.ts (@visual) "
        "with masking and 1% diff threshold.",
        findings=[
            "Baselines are per-project; generate on first run with "
            "--update-snapshots and commit them after review.",
            "Mask dynamic regions (timestamps, generated results) instead "
            "of raising thresholds.",
            "Run: npx playwright test --grep @visual",
            "Keep visual tests out of @smoke; they are slower and "
            "environment-sensitive (fonts/OS rendering).",
        ],
        artefacts={"filename": f"tests/{slug}.visual.spec.ts", "code": spec,
                   "files": files},
    )


def performance_testing_k6(ctx: AgentContext) -> SkillResult:
    """Generate a k6 load-test script with stages, checks, thresholds."""
    slug = _slug(ctx.feature)
    script = f"""// Generated by the QA agent for: {ctx.feature}
// k6 load test - install k6 (https://k6.io/docs/get-started/installation/)
// Run: BASE_URL=https://staging.example.com k6 run perf/{slug}.k6.js
// No hard-coded secrets: token/credentials come from environment variables.
import http from 'k6/http';
import {{ check, sleep }} from 'k6';

const BASE_URL = __ENV.BASE_URL || 'http://127.0.0.1:8000';
const TOKEN = __ENV.API_TOKEN || '';

export const options = {{
  stages: [
    {{ duration: '1m', target: 20 }},  // ramp up
    {{ duration: '3m', target: 20 }},  // steady load
    {{ duration: '1m', target: 50 }},  // spike
    {{ duration: '1m', target: 0 }},   // ramp down
  ],
  thresholds: {{
    http_req_duration: ['p(95)<500', 'p(99)<1000'],
    http_req_failed: ['rate<0.01'],
    checks: ['rate>0.99'],
  }},
}};

export default function () {{
  const params = {{
    headers: TOKEN ? {{ Authorization: `Bearer ${{TOKEN}}` }} : {{}},
    tags: {{ feature: '{slug}' }},
  }};
  const res = http.get(`${{BASE_URL}}/api/health`, params);
  check(res, {{
    'status is 200': (r) => r.status === 200,
    'responds within 500ms': (r) => r.timings.duration < 500,
  }});
  // TODO: add the feature's key user journey endpoints with unique
  // per-VU data (__VU / __ITER) so runs are data-independent.
  sleep(1);
}}
"""
    files = {f"perf/{slug}.k6.js": script}
    return SkillResult(
        "performance_testing_k6",
        f"k6 load script perf/{slug}.k6.js: staged ramp/spike, p95<500ms "
        "and error-rate thresholds, env-driven BASE_URL.",
        findings=[
            "Run against staging, never production without approval and "
            "rate-limit coordination.",
            "Thresholds fail the run (non-zero exit) so CI can gate on them.",
            "Add the real user-journey endpoints; /api/health is a placeholder.",
            "Credentials via API_TOKEN env var only - never in the script.",
        ],
        artefacts={"filename": f"perf/{slug}.k6.js", "code": script,
                   "files": files},
    )


SKILLS: dict[str, Skill] = {
    skill.name: skill
    for skill in [
        Skill("requirement_analysis", "Requirement analysis",
              "Scores requirement quality and flags ambiguity, missing error "
              "handling, permissions and limits.", requirement_analysis),
        Skill("equivalence_partitioning", "Equivalence partitioning",
              "Splits each input field into valid/invalid partitions to test.",
              equivalence_partitioning),
        Skill("boundary_value_analysis", "Boundary value analysis",
              "Extracts numeric limits and produces boundary test values.",
              boundary_value_analysis),
        Skill("decision_table", "Decision table",
              "Turns conditional acceptance criteria into decision-table rules.",
              decision_table),
        Skill("test_data_generation", "Test data generation",
              "Produces realistic valid/invalid test-data sets for the feature.",
              test_data_generation),
        Skill("openapi_testing", "OpenAPI testing",
              "Generates API contract test cases (happy path, validation, "
              "auth, not-found, idempotency, pagination) and a Playwright "
              "API suite from an OpenAPI 3.x JSON spec.",
              openapi_testing),
        Skill("api_testing", "API testing",
              "Plans API contract, error-handling, auth and idempotency checks.",
              api_testing),
        Skill("security_testing", "Security testing",
              "Plans feature-specific security checks (lockout, IDOR, XSS, ...).",
              security_testing),
        Skill("coverage_review", "Coverage review",
              "Maps acceptance criteria to generated cases and flags gaps.",
              coverage_review),
        Skill("coding_standards", "Coding standards",
              "Publishes the coding-practice standards generated test code "
              "must follow (POM, data independence, tags, no hard-coding).",
              coding_standards),
        Skill("playwright_planner", "Playwright planner",
              "Planner agent: turns requirement + cases into a Markdown "
              "test plan (specs/<feature>.md) for human approval.",
              playwright_planner),
        Skill("playwright_generation", "Playwright generator",
              "Generates a Page-Object-Model Playwright suite: spec, page "
              "object, externalised data, fixtures and env-driven config.",
              playwright_generation),
        Skill("test_code_review", "Test code review",
              "Reviews generated/supplied test code against coding practices "
              "and scores it (waits, locators, POM, tags, assertions).",
              test_code_review),
        Skill("security_review", "Security review",
              "Reviews code for hard-coded secrets and unsafe patterns "
              "(eval, innerHTML, disabled TLS, plain HTTP).",
              security_review),
        Skill("performance_review", "Performance review",
              "Reviews test code for performance/flakiness anti-patterns "
              "(fixed waits, networkidle, serial execution).",
              performance_review),
        Skill("failure_analysis", "Failure analysis",
              "Classifies a Playwright failure log (locator, timing, "
              "assertion/product, environment, auth/data, infrastructure) "
              "with root cause and next action.",
              failure_analysis),
        Skill("playwright_healer", "Playwright healer",
              "Healer agent: proposes bounded, human-approved repairs "
              "from a failure log; never skips or weakens assertions.",
              playwright_healer),
        Skill("flaky_analysis", "Flaky-test analysis",
              "Summarises ingested Playwright results: flakiness scores, "
              "quarantine candidates, failure clusters and trends.",
              flaky_analysis),
        Skill("duplicate_detection", "Duplicate detection",
              "Token-similarity duplicate/near-duplicate detection within "
              "the generated set and against an existing suite, with "
              "merge/keep recommendations.",
              duplicate_detection),
        Skill("accessibility_testing", "Accessibility testing",
              "WCAG 2.1 AA plan + Playwright axe-core spec (@a11y, "
              "@axe-core/playwright). Toggle FEATURE_ACCESSIBILITY.",
              accessibility_testing),
        Skill("visual_regression", "Visual regression",
              "Playwright toHaveScreenshot spec with masking, thresholds "
              "and per-project baselines (@visual). "
              "Toggle FEATURE_VISUAL_REGRESSION.",
              visual_regression),
        Skill("performance_testing_k6", "Performance testing (k6)",
              "k6 load script with stages, checks and p95 thresholds, "
              "env-driven BASE_URL. Toggle FEATURE_K6.",
              performance_testing_k6),
    ]
}
