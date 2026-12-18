"""Playwright standard agents (planner/generator/healer) + failure analysis."""

from fastapi.testclient import TestClient

from app.agent.orchestrator import QAAgent
from app.agent.skills import SKILLS, AgentContext
from app.main import app

client = TestClient(app)

LOCATOR_FAILURE = (
    "Error: expect(locator).toBeVisible() failed\n"
    "Locator: getByTestId('login-btn')\n"
    "Timeout 5000ms exceeded.\n"
    "Call log: waiting for getByTestId('login-btn')"
)
ASSERTION_FAILURE = "Error: expect(received).toHaveText(expected) failed"
ENV_FAILURE = "page.goto: net::ERR_CONNECTION_REFUSED at http://localhost:8000/"


def test_catalogue_has_standard_agents_and_failure_analysis():
    for name in ("playwright_planner", "playwright_generation",
                 "playwright_healer", "failure_analysis"):
        assert name in SKILLS
    assert SKILLS["playwright_generation"].title == "Playwright generator"


def test_planner_produces_markdown_plan():
    ctx = AgentContext(
        feature="User login", requirement="Users sign in with email.",
        acceptance_criteria="- Valid login reaches dashboard",
        test_cases=[{
            "title": "Valid login", "type": "functional", "priority": "high",
            "preconditions": ["Account exists"], "steps": ["Enter credentials"],
            "expected_result": "Dashboard shown", "tags": ["smoke"],
        }],
    )
    result = SKILLS["playwright_planner"].run(ctx)
    plan = result.artefacts["test_plan_markdown"]
    assert "# Test plan: User login" in plan
    assert "Valid login" in plan and "@smoke" in plan
    assert result.artefacts["suggested_path"] == "specs/user-login.md"


def test_failure_analysis_classifies_locator_and_assertion():
    ctx = AgentContext(feature="Login", requirement="x",
                       failure_log=LOCATOR_FAILURE)
    result = SKILLS["failure_analysis"].run(ctx)
    categories = [c["category"] for c in result.artefacts["classifications"]]
    assert "locator" in categories

    ctx.failure_log = ASSERTION_FAILURE
    result = SKILLS["failure_analysis"].run(ctx)
    assert result.artefacts["classifications"][0]["category"] == "assertion/product"

    ctx.failure_log = ENV_FAILURE
    result = SKILLS["failure_analysis"].run(ctx)
    categories = [c["category"] for c in result.artefacts["classifications"]]
    assert "environment" in categories


def test_failure_analysis_without_log_asks_for_one():
    result = SKILLS["failure_analysis"].run(
        AgentContext(feature="Login", requirement="x"))
    assert result.artefacts["classifications"] == []
    assert "failure_log" in result.summary


def test_healer_proposes_guarded_repairs():
    ctx = AgentContext(feature="Login", requirement="x",
                       failure_log=LOCATOR_FAILURE)
    result = SKILLS["playwright_healer"].run(ctx)
    proposals = result.artefacts["repair_proposals"]
    assert proposals
    assert "Never skip" in proposals[0]["guardrail"]


def test_agent_goal_hints_route_to_healer_and_failure_analysis():
    agent = QAAgent()
    plan = agent.plan("Heal the failing test and do failure analysis")
    assert "playwright_healer" in plan
    assert "failure_analysis" in plan


def test_api_accepts_failure_log():
    response = client.post("/api/agent/run", json={
        "feature": "User login",
        "requirement": "Users sign in with email and password.",
        "skills": ["failure_analysis", "playwright_healer"],
        "failure_log": LOCATOR_FAILURE,
    })
    assert response.status_code == 200
    results = {r["skill"]: r for r in response.json()["skill_results"]}
    assert results["failure_analysis"]["artefacts"]["classifications"]
    assert results["playwright_healer"]["artefacts"]["repair_proposals"]
