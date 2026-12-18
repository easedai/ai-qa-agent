import httpx
import pytest
from fastapi.testclient import TestClient

from app.features import clear_runtime_overrides, is_enabled, set_runtime_override
from app.integrations import (
    AzureDevOpsClient,
    FigmaClient,
    IntegrationNotConfigured,
    JiraClient,
    SlackClient,
)
from app.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_toggles(monkeypatch):
    clear_runtime_overrides()
    for name in ("FEATURE_JIRA", "FEATURE_AZURE_DEVOPS", "FEATURE_SLACK",
                 "FEATURE_FIGMA", "FEATURE_PLAYWRIGHT"):
        monkeypatch.delenv(name, raising=False)
    yield
    clear_runtime_overrides()


def test_external_integrations_default_off():
    assert is_enabled("jira") is False
    assert is_enabled("azure_devops") is False
    assert is_enabled("slack") is False
    assert is_enabled("figma") is False
    assert is_enabled("playwright") is True
    assert is_enabled("github_actions") is True


def test_env_and_runtime_toggles(monkeypatch):
    monkeypatch.setenv("FEATURE_JIRA", "true")
    assert is_enabled("jira") is True
    set_runtime_override("jira", False)
    assert is_enabled("jira") is False  # runtime override wins
    with pytest.raises(ValueError):
        is_enabled("teleportation")


def test_disabled_integration_returns_403():
    response = client.post("/api/integrations/jira/import", json={"issue_key": "QA-1"})
    assert response.status_code == 403
    assert "FEATURE_JIRA" in response.json()["detail"]


def test_enabled_but_unconfigured_returns_503(monkeypatch):
    for name in ("JIRA_BASE_URL", "JIRA_EMAIL", "JIRA_API_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    set_runtime_override("jira", True)
    response = client.post("/api/integrations/jira/import", json={"issue_key": "QA-1"})
    assert response.status_code == 503
    assert "JIRA_API_TOKEN" in response.json()["detail"]


def test_features_and_integrations_endpoints():
    features = client.get("/api/features").json()["features"]
    assert {f["name"] for f in features} == {
        "playwright", "github_actions", "jira", "azure_devops", "slack", "figma",
        "testrail", "zephyr", "xray",
        "llm_openai", "llm_anthropic", "llm_azure_foundry", "llm_bedrock", "llm_github_models",
        "persistence", "profile", "openapi", "analytics", "accessibility",
        "visual_regression", "k6", "auth", "rate_limit", "audit_log",
        "metrics", "security_headers", "astryx_frontend"}

    # Every toggle belongs to exactly one logical Settings group.
    payload = client.get("/api/features").json()
    groups = payload["groups"]
    assert [g["name"] for g in groups] == [
        "core", "llm_providers", "integrations", "quality_skills",
        "platform_security"]
    assert all(g["title"] and g["description"] for g in groups)
    assert {f["group"] for f in features} == {g["name"] for g in groups}
    by_group = {}
    for feature in features:
        by_group.setdefault(feature["group"], set()).add(feature["name"])
    assert by_group["integrations"] == {
        "jira", "azure_devops", "slack", "figma", "testrail", "zephyr", "xray"}
    assert by_group["core"] == {
        "playwright", "github_actions", "persistence", "profile",
        "astryx_frontend"}

    toggled = client.post("/api/features/slack", json={"enabled": True})
    assert toggled.json() == {"name": "slack", "enabled": True,
                              "source": "persisted", "persisted": True}
    assert client.post("/api/features/nope", json={"enabled": True}).status_code == 404

    integrations = client.get("/api/integrations").json()["integrations"]
    assert {i["name"] for i in integrations} == {
        "jira", "azure_devops", "slack", "figma", "testrail", "zephyr", "xray"}
    assert all("configured" in i for i in integrations)


def test_playwright_toggle_removes_skill_from_agent():
    set_runtime_override("playwright", False)
    response = client.post("/api/agent/run", json={
        "feature": "User login",
        "requirement": "Registered users log in with email and password; errors are shown.",
        "acceptance_criteria": "Valid credentials log the user in",
        "engine": "demo",
    })
    assert response.status_code == 200
    assert "playwright_generation" not in response.json()["plan"]


def _transport(handler):
    return httpx.MockTransport(handler)


def test_jira_import_normalises_issue(monkeypatch):
    monkeypatch.setenv("JIRA_BASE_URL", "https://example.atlassian.net")
    monkeypatch.setenv("JIRA_EMAIL", "qa@example.com")
    monkeypatch.setenv("JIRA_API_TOKEN", "secret-token")

    def handler(request):
        assert request.headers["authorization"].startswith("Basic ")
        return httpx.Response(200, json={"fields": {
            "summary": "User login",
            "description": {"type": "doc", "content": [
                {"type": "paragraph", "content": [
                    {"type": "text", "text": "Users log in with email."}]}]},
        }})

    result = JiraClient(transport=_transport(handler)).import_issue("QA-123")
    assert result["feature"] == "User login"
    assert "Users log in" in result["requirement"]
    assert result["url"].endswith("/browse/QA-123")


def test_azure_import_normalises_work_item(monkeypatch):
    monkeypatch.setenv("AZURE_DEVOPS_ORG", "org")
    monkeypatch.setenv("AZURE_DEVOPS_PROJECT", "proj")
    monkeypatch.setenv("AZURE_DEVOPS_PAT", "pat")

    def handler(request):
        return httpx.Response(200, json={"fields": {
            "System.Title": "Checkout",
            "System.Description": "<p>Pay by <b>card</b></p>",
            "Microsoft.VSTS.Common.AcceptanceCriteria": "<p>Order confirmed</p>",
        }})

    result = AzureDevOpsClient(transport=_transport(handler)).import_work_item(42)
    assert result["feature"] == "Checkout"
    assert result["requirement"] == "Pay by card"
    assert result["acceptance_criteria"] == "Order confirmed"


def test_slack_webhook_notify(monkeypatch):
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.com/services/x")
    sent = {}

    def handler(request):
        sent["body"] = request.content.decode()
        return httpx.Response(200, text="ok")

    result = SlackClient(transport=_transport(handler)).notify("Coverage 100%")
    assert result == {"sent": True, "via": "webhook"}
    assert "Coverage 100%" in sent["body"]


def test_figma_file_summary(monkeypatch):
    monkeypatch.setenv("FIGMA_ACCESS_TOKEN", "figd_secret")

    def handler(request):
        assert request.headers["x-figma-token"] == "figd_secret"
        return httpx.Response(200, json={
            "name": "Checkout designs", "lastModified": "2026-12-18T00:00:00Z",
            "document": {"children": [
                {"name": "Page 1", "children": [
                    {"name": "Cart", "type": "FRAME"},
                    {"name": "Payment", "type": "FRAME"},
                    {"name": "Notes", "type": "TEXT"},
                ]},
            ]},
        })

    result = FigmaClient(transport=_transport(handler)).file_summary("abc123")
    assert result["pages"] == ["Page 1"]
    assert result["frames"] == ["Cart", "Payment"]


def test_unconfigured_client_names_missing_env(monkeypatch):
    for name in ("FIGMA_ACCESS_TOKEN",):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(IntegrationNotConfigured) as excinfo:
        FigmaClient()
    assert excinfo.value.missing == ["FIGMA_ACCESS_TOKEN"]
