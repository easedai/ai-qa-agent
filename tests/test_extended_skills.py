"""Bundle E: accessibility, visual regression and k6 performance skills."""

from fastapi.testclient import TestClient

from app.agent.orchestrator import QAAgent
from app.agent.skills import SKILLS, AgentContext
from app.features import is_enabled, set_runtime_override
from app.main import app

client = TestClient(app)
CTX = AgentContext(feature="User login", requirement="Users sign in.")


def test_catalogue_has_22_skills_including_extended():
    assert len(SKILLS) == 22
    for name in ("accessibility_testing", "visual_regression",
                 "performance_testing_k6"):
        assert name in SKILLS


def test_accessibility_skill_generates_axe_spec():
    result = SKILLS["accessibility_testing"].run(CTX)
    code = result.artefacts["code"]
    assert "@axe-core/playwright" in code
    assert "AxeBuilder" in code and "wcag21aa" in code
    assert "@a11y" in code
    assert "page.goto('/')" in code  # env-driven baseURL, no hard-coded URL
    assert result.artefacts["files"]["tests/user-login.a11y.spec.ts"] == code
    assert any("npm install" in f for f in result.findings)


def test_visual_skill_generates_screenshot_spec():
    result = SKILLS["visual_regression"].run(CTX)
    code = result.artefacts["code"]
    assert "toHaveScreenshot" in code
    assert "mask:" in code and "maxDiffPixelRatio" in code
    assert "@visual" in code
    assert any("update-snapshots" in f for f in result.findings)


def test_k6_skill_generates_load_script():
    result = SKILLS["performance_testing_k6"].run(CTX)
    code = result.artefacts["code"]
    assert "k6/http" in code and "stages" in code
    assert "p(95)<500" in code and "check(" in code
    assert "__ENV.BASE_URL" in code and "__ENV.API_TOKEN" in code
    assert result.artefacts["filename"] == "perf/user-login.k6.js"


def test_goal_hints_route_to_extended_skills():
    plan = QAAgent().plan("Check accessibility, visual screenshot and k6 load")
    assert "accessibility_testing" in plan
    assert "visual_regression" in plan
    assert "performance_testing_k6" in plan


def test_toggles_default_on_and_remove_skills_from_pipeline():
    for toggle in ("accessibility", "visual_regression", "k6"):
        assert is_enabled(toggle) is True
    set_runtime_override("accessibility", False)
    set_runtime_override("k6", False)
    response = client.post("/api/agent/run", json={
        "feature": "User login",
        "requirement": "Users sign in with email and password.",
        "skills": ["accessibility_testing", "visual_regression",
                   "performance_testing_k6"],
    })
    assert response.status_code == 200
    ran = [r["skill"] for r in response.json()["skill_results"]]
    assert ran == ["visual_regression"]
