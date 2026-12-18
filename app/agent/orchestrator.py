"""The QA agent: plans a pipeline of skills and executes it step by step.

The agent is deliberately transparent rather than magical:

1. **Plan** - choose skills from the goal (or an explicit skill list).
2. **Execute** - run each skill in order, recording a trace entry with the
   step, status, summary and duration. The test-generation step uses the
   existing generator (offline engine or LLM, with fallback).
3. **Report** - return the plan, trace, skill results, test cases,
   coverage, risks and next-step recommendations.

Nothing is executed against a real product and no external system is
modified: the agent produces reviewable artefacts for a QA engineer.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field

from ..generator import generate
from .skills import SKILLS, AgentContext, SkillResult

# Skills that only make sense once test cases exist; the planner always
# schedules them after the generation step.
_POST_GENERATION_SKILLS = ("coverage_review", "duplicate_detection",
                          "playwright_planner",
                          "playwright_generation",
                          "test_code_review", "security_review",
                          "performance_review")

_DEFAULT_PIPELINE = [
    "requirement_analysis",
    "equivalence_partitioning",
    "boundary_value_analysis",
    "decision_table",
    "test_data_generation",
    "coverage_review",
    "coding_standards",
    "playwright_planner",
    "playwright_generation",
    "test_code_review",
    "security_review",
    "performance_review",
]

_GOAL_HINTS = {
    "openapi": "openapi_testing",
    "swagger": "openapi_testing",
    "api": "api_testing",
    "security": "security_testing",
    "playwright": "playwright_generation",
    "automation": "playwright_generation",
    "coverage": "coverage_review",
    "boundary": "boundary_value_analysis",
    "data": "test_data_generation",
    "review": "test_code_review",
    "performance": "performance_review",
    "standards": "coding_standards",
    "page object": "playwright_generation",
    "planner": "playwright_planner",
    "plan": "playwright_planner",
    "generator": "playwright_generation",
    "healer": "playwright_healer",
    "heal": "playwright_healer",
    "failure": "failure_analysis",
    "flaky": "flaky_analysis",
    "duplicate": "duplicate_detection",
    "dedupe": "duplicate_detection",
    "dedup": "duplicate_detection",
    "analytics": "flaky_analysis",
    "quarantine": "flaky_analysis",
    "triage": "failure_analysis",
    "accessibility": "accessibility_testing",
    "a11y": "accessibility_testing",
    "wcag": "accessibility_testing",
    "visual": "visual_regression",
    "screenshot": "visual_regression",
    "k6": "performance_testing_k6",
    "load": "performance_testing_k6",
}


@dataclass
class TraceStep:
    step: int
    skill: str
    status: str  # completed | failed
    summary: str
    duration_ms: int


@dataclass
class AgentResult:
    goal: str
    feature: str
    engine: str
    plan: list[str]
    trace: list[TraceStep]
    skill_results: list[SkillResult]
    test_cases: list[dict]
    coverage: dict
    risks_and_gaps: list[str]
    recommendations: list[str]
    warning: str | None = None
    sources: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


class QAAgent:
    """Plans and runs QA skills against a requirement."""

    def plan(self, goal: str, requested_skills: list[str] | None = None) -> list[str]:
        if requested_skills:
            unknown = [s for s in requested_skills if s not in SKILLS]
            if unknown:
                raise ValueError(
                    f"Unknown skill(s): {', '.join(unknown)}. "
                    f"Available: {', '.join(sorted(SKILLS))}"
                )
            # Preserve the caller's order, de-duplicated.
            return list(dict.fromkeys(requested_skills))

        pipeline = list(_DEFAULT_PIPELINE)
        goal_text = (goal or "").lower()
        for hint, skill in _GOAL_HINTS.items():
            if hint in goal_text and skill not in pipeline:
                pipeline.insert(pipeline.index("coverage_review"), skill)
        return pipeline

    def run(self, *, feature: str, requirement: str, acceptance_criteria: str = "",
            goal: str = "Generate reviewed test cases with coverage analysis",
            test_types: list[str] | None = None, max_cases: int = 20,
            engine: str = "auto", code_under_review: str = "",
            failure_log: str = "", openapi_spec: dict | str | None = None,
            existing_cases: list[dict] | None = None,
            sources: list[dict] | None = None,
            requested_skills: list[str] | None = None) -> AgentResult:
        from ..sources import combine_inputs, normalise_sources

        plan = self.plan(goal, requested_skills)
        normalised_sources = normalise_sources(sources)
        manual = (feature, requirement, acceptance_criteria)
        if normalised_sources:
            # Requirement analysis and every skill see the combined input.
            feature, requirement, acceptance_criteria = combine_inputs(
                feature, requirement, acceptance_criteria, normalised_sources)
        ctx = AgentContext(
            feature=feature, requirement=requirement,
            acceptance_criteria=acceptance_criteria,
            sources=normalised_sources,
            test_types=test_types or [], max_cases=max_cases, engine=engine,
            code_under_review=code_under_review, failure_log=failure_log,
            openapi_spec=openapi_spec,
            existing_cases=existing_cases or [],
        )

        trace: list[TraceStep] = []
        skill_results: list[SkillResult] = []
        generation = None
        generated = False

        def run_generation(step_number: int) -> None:
            nonlocal generation, generated
            started = time.perf_counter()
            # Requirement already combined above; pass sources only for
            # traceability/Figma frame cases, avoiding double-merging by
            # sending the manual parts through generate's own combine:
            generation = generate(
                feature=manual[0], requirement=manual[1],
                criteria_text=manual[2],
                test_types=test_types, max_cases=max_cases, engine=engine,
                sources=normalised_sources,
            )
            ctx.test_cases = [case.__dict__ for case in generation.test_cases]
            generated = True
            trace.append(TraceStep(
                step=step_number, skill="test_generation", status="completed",
                summary=(f"Generated {len(ctx.test_cases)} test case(s) "
                         f"with the {generation.engine} engine."),
                duration_ms=round((time.perf_counter() - started) * 1000),
            ))

        step = 0
        for skill_name in plan:
            if skill_name in _POST_GENERATION_SKILLS and not generated:
                step += 1
                run_generation(step)
            step += 1
            started = time.perf_counter()
            try:
                result = SKILLS[skill_name].run(ctx)
                status = "completed"
            except Exception as exc:  # one bad skill must not kill the run
                result = SkillResult(skill_name, f"Skill failed: {exc}", [], {})
                status = "failed"
            ctx.artefacts[skill_name] = result.artefacts
            skill_results.append(result)
            trace.append(TraceStep(
                step=step, skill=skill_name, status=status,
                summary=result.summary,
                duration_ms=round((time.perf_counter() - started) * 1000),
            ))

        if not generated:
            step += 1
            run_generation(step)

        recommendations = self._recommendations(skill_results, generation)
        return AgentResult(
            goal=goal, feature=feature, engine=generation.engine,
            plan=plan, trace=trace, skill_results=skill_results,
            test_cases=ctx.test_cases, coverage=generation.coverage,
            risks_and_gaps=generation.risks_and_gaps,
            recommendations=recommendations, warning=generation.warning,
            sources=normalised_sources,
        )

    @staticmethod
    def _recommendations(skill_results: list[SkillResult], generation) -> list[str]:
        recommendations: list[str] = []
        by_skill = {result.skill: result for result in skill_results}
        analysis = by_skill.get("requirement_analysis")
        if analysis and analysis.artefacts.get("quality_score", 100) < 70:
            recommendations.append(
                "Clarify the flagged requirement gaps with the product owner "
                "before finalising these cases.")
        coverage = by_skill.get("coverage_review")
        if coverage and coverage.artefacts.get("uncovered"):
            recommendations.append(
                "Add or refine cases for the uncovered acceptance criteria.")
        if "playwright_generation" in by_skill:
            recommendations.append(
                "Replace the Playwright TODO locators with data-testid "
                "selectors and run the spec in CI.")
        recommendations.append(
            "Review every generated case against real product behaviour "
            "before adding it to the regression suite.")
        return recommendations


def list_skills() -> list[dict]:
    return [skill.catalogue_entry() for skill in SKILLS.values()]
