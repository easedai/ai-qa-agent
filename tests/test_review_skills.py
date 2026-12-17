from app.agent import QAAgent, list_skills
from app.agent.skills import AgentContext
from app.agent.skills import performance_review as run_performance_review
from app.agent.skills import security_review as run_security_review
from app.agent.skills import test_code_review as run_test_code_review

LOGIN = {
    "feature": "User login",
    "requirement": "As a registered user, I want to log in with email and password.",
    "acceptance_criteria": "- Valid credentials log the user in\n"
                           "- Account locks after 5 failed attempts",
    "engine": "demo",
}


def test_skill_catalogue_includes_review_skills():
    names = {skill["name"] for skill in list_skills()}
    assert {"coding_standards", "test_code_review", "security_review",
            "performance_review"} <= names
    assert len(names) == 13


def test_generated_playwright_follows_standards():
    result = QAAgent().run(**LOGIN)
    playwright = next(r for r in result.skill_results
                      if r.skill == "playwright_generation")
    files = playwright.artefacts["files"]
    assert any(name.startswith("pages/") and name.endswith("Page.ts") for name in files)
    assert any(name.startswith("data/") and name.endswith(".json") for name in files)
    assert "fixtures.ts" in files and "playwright.config.ts" in files
    spec = playwright.artefacts["code"]
    assert "@smoke" in spec and "@regression" in spec
    assert "process.env.TEST_USER_PASSWORD" in spec
    assert "waitForTimeout" not in spec
    assert "test.only" not in spec
    config = files["playwright.config.ts"]
    assert "TEST_ENV" in config and "BASE_URL" in config


def test_review_skills_score_generated_suite():
    result = QAAgent().run(**LOGIN)
    by_skill = {r.skill: r for r in result.skill_results}
    for name in ("test_code_review", "security_review", "performance_review"):
        assert by_skill[name].artefacts["score"] is not None
        assert by_skill[name].artefacts["score"] >= 70


def test_review_skills_catch_bad_code():
    bad = """
    test.only('login @regression', async ({ page }) => {
      await page.goto('https://staging.example.com/login');
      await page.waitForTimeout(5000);
      const password = "hunter2-secret";
      await page.locator('xpath=//button[1]').click();
      eval(userInput);
      element.innerHTML = userInput;
      await page.waitForLoadState('networkidle');
    });
    """
    ctx = AgentContext(feature="Login", requirement="x" * 20, code_under_review=bad)
    code_review = run_test_code_review(ctx)
    assert code_review.artefacts["score"] < 70
    messages = " ".join(i["message"] for i in code_review.artefacts["issues"])
    assert "sleep" in messages and "test.only" in messages

    security = run_security_review(ctx)
    assert security.artefacts["score"] < 70
    assert any("secret" in i["message"] for i in security.artefacts["issues"])

    performance = run_performance_review(ctx)
    assert performance.artefacts["score"] < 100
    assert any("wait" in i["message"].lower() for i in performance.artefacts["issues"])
