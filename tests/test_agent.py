import pytest
from fastapi.testclient import TestClient

from app.agent import QAAgent, list_skills
from app.agent.skills import SKILLS, AgentContext, extract_limits
from app.main import app

client = TestClient(app)

LOGIN = dict(
    feature="User login",
    requirement=("Registered users log in with email and password. The account locks "
                 "after 5 failed attempts. Password must be at least 8 characters."),
    acceptance_criteria=("Valid credentials log the user in\n"
                         "Invalid password shows an error\n"
                         "Account locks after 5 failed attempts"),
    engine="demo",
)


def test_skill_catalogue_is_complete():
    names = {skill["name"] for skill in list_skills()}
    assert {"requirement_analysis", "boundary_value_analysis",
            "equivalence_partitioning", "decision_table", "coverage_review",
            "playwright_generation", "security_testing", "api_testing",
            "test_data_generation"} <= names
    assert names == set(SKILLS)


def test_boundary_skill_extracts_limits():
    limits = extract_limits("Lock after 5 failed attempts; password at least 8 characters; "
                           "age between 18 and 65; maximum 100 items")
    sources = " ".join(limit["source"] for limit in limits)
    assert "5" in sources and "8" in sources
    range_limit = next(limit for limit in limits if limit["kind"] == "range")
    assert range_limit["boundary_values"] == [17, 18, 19, 64, 65, 66]


def test_agent_plans_and_runs_full_pipeline():
    result = QAAgent().run(goal="Generate cases with security and API checks "
                                "and Playwright automation", **LOGIN)
    assert result.test_cases
    traced = [step.skill for step in result.trace]
    assert traced[0] == "requirement_analysis"
    assert "test_generation" in traced
    # Coverage and Playwright skills run after generation.
    assert traced.index("test_generation") < traced.index("coverage_review")
    assert traced.index("test_generation") < traced.index("playwright_generation")
    assert "security_testing" in result.plan
    assert "api_testing" in result.plan
    assert all(step.status == "completed" for step in result.trace)
    assert result.recommendations


def test_playwright_skill_generates_spec():
    result = QAAgent().run(requested_skills=["playwright_generation"], **LOGIN)
    playwright = result.skill_results[0]
    code = playwright.artefacts["code"]
    assert "import { test, expect } from '../fixtures';" in code
    assert "Page } from '../pages/" in code  # Page Object Model
    assert "test.describe" in code
    assert "TC-001" in code
    assert playwright.artefacts["filename"].endswith(".spec.ts")


def test_coverage_review_scores_criteria():
    result = QAAgent().run(requested_skills=["coverage_review"], **LOGIN)
    coverage = result.skill_results[0].artefacts
    assert coverage["coverage_score"] > 0
    assert len(coverage["covered"]) + len(coverage["uncovered"]) == 3


def test_unknown_skill_is_rejected():
    with pytest.raises(ValueError, match="Unknown skill"):
        QAAgent().plan("anything", requested_skills=["teleportation"])


def test_agent_api_endpoints():
    skills = client.get("/api/agent/skills")
    assert skills.status_code == 200
    assert len(skills.json()["skills"]) >= 9

    run = client.post("/api/agent/run", json={**LOGIN, "goal": "security coverage"})
    assert run.status_code == 200
    data = run.json()
    assert data["plan"] and data["trace"] and data["test_cases"]
    assert data["skill_results"]

    bad = client.post("/api/agent/run", json={**LOGIN, "skills": ["nope"]})
    assert bad.status_code == 422
