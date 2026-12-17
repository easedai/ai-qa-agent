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
from dataclasses import asdict, dataclass, field
from typing import Callable


@dataclass
class AgentContext:
    feature: str
    requirement: str
    acceptance_criteria: str = ""
    test_types: list[str] = field(default_factory=list)
    max_cases: int = 20
    engine: str = "auto"
    # Filled in by the orchestrator once test cases exist.
    test_cases: list[dict] = field(default_factory=list)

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
            elif kind == "max":
                values = [numbers[0] - 1, numbers[0], numbers[0] + 1]
            elif kind == "min":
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


def playwright_generation(ctx: AgentContext) -> SkillResult:
    """Turn generated cases into a Playwright (TypeScript) spec skeleton."""
    cases = ctx.test_cases[:10]
    lines = [
        "import { test, expect } from '@playwright/test';",
        "",
        f"// Generated by the QA agent for: {ctx.feature}",
        "// TODO: replace the TODO locators with your app's real selectors,",
        "// ideally data-testid attributes. Review before committing.",
        "",
        f"test.describe({json.dumps(ctx.feature)}, () => {{",
        "  test.beforeEach(async ({ page }) => {",
        "    await page.goto(process.env.BASE_URL ?? '/');",
        "  });",
        "",
    ]
    for case in cases:
        lines.append(f"  test({json.dumps(case['id'] + ' - ' + case['title'])}, async ({{ page }}) => {{")
        if case.get("preconditions"):
            lines.append(f"    // Preconditions: {case['preconditions']}")
        for step in case.get("steps", []):
            lines.append(f"    // Step: {step}")
            lines.append("    // TODO: await page.getByTestId('...').click();")
        lines.append(f"    // Expected: {case.get('expected_result', '')}")
        lines.append("    await expect(page).toHaveURL(/.*/); // TODO: assert the expected result")
        lines.append("  });")
        lines.append("")
    lines.append("});")
    code = "\n".join(lines) + "\n"
    return SkillResult(
        "playwright_generation",
        f"Generated a Playwright spec skeleton with {len(cases)} test(s).",
        [f"File: tests/{_slug(ctx.feature)}.spec.ts",
         "Locators are TODO placeholders - replace them with real selectors."],
        {"filename": f"tests/{_slug(ctx.feature)}.spec.ts", "code": code},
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
        Skill("api_testing", "API testing",
              "Plans API contract, error-handling, auth and idempotency checks.",
              api_testing),
        Skill("security_testing", "Security testing",
              "Plans feature-specific security checks (lockout, IDOR, XSS, ...).",
              security_testing),
        Skill("coverage_review", "Coverage review",
              "Maps acceptance criteria to generated cases and flags gaps.",
              coverage_review),
        Skill("playwright_generation", "Playwright generation",
              "Turns generated test cases into a Playwright TypeScript spec skeleton.",
              playwright_generation),
    ]
}
