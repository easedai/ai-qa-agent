"""Integration settings, enhance/append and draft-save endpoints."""

import httpx
import pytest
from fastapi.testclient import TestClient

from app import integration_settings
from app.features import clear_runtime_overrides, set_runtime_override
from app.integrations import JiraClient
from app.main import app
from app.sources import bug_url

client = TestClient(app)

ALL_ENV = [
    field.key
    for definition in integration_settings.INTEGRATIONS.values()
    for field in definition.fields
] + [
    "AI_PROVIDER", "QA_AGENT_ENV",
    "FEATURE_JIRA", "FEATURE_SLACK", "FEATURE_FIGMA",
    "FEATURE_LLM_OPENAI", "FEATURE_PERSISTENCE",
]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    clear_runtime_overrides()
    integration_settings.reload_saved_settings()
    for name in ALL_ENV:
        monkeypatch.delenv(name, raising=False)
    yield
    clear_runtime_overrides()
    integration_settings.reload_saved_settings()


def _integration(payload, name):
    return next(item for item in payload["integrations"]
                if item["name"] == name)


def _field(integration, key):
    return next(field for field in integration["fields"]
                if field["key"] == key)


def _save_jira(value="saved-secret-token"):
    return client.put("/api/integration-settings/jira", json={"fields": {
        "JIRA_BASE_URL": "https://saved.example.net",
        "JIRA_EMAIL": "qa@example.com",
        "JIRA_API_TOKEN": value,
    }})


# ---------------------------------------------------------------------------
# Integration settings: registry, masking, resolution, clear, locks
# ---------------------------------------------------------------------------

def test_settings_list_registry_and_secret_masking(monkeypatch):
    monkeypatch.setenv("JIRA_BASE_URL", "https://env.example.net")
    monkeypatch.setenv("JIRA_API_TOKEN", "env-secret-token")
    response = client.get("/api/integration-settings")
    assert response.status_code == 200
    assert "env-secret-token" not in response.text
    payload = response.json()
    assert [item["name"] for item in payload["integrations"]] == [
        "jira", "azure_devops", "slack", "figma", "testrail", "zephyr",
        "xray", "llm_openai", "llm_anthropic", "llm_azure_foundry",
        "llm_bedrock", "llm_github_models"]
    jira = _integration(payload, "jira")
    assert jira["label"] == "Jira"
    assert jira["enabled"] is False
    assert jira["configured"] is False  # JIRA_EMAIL still missing
    token = _field(jira, "JIRA_API_TOKEN")
    assert token["secret"] is True
    assert token["configured"] is True
    assert token["source"] == "env"
    assert token["value"] == ""  # secret never returned
    base = _field(jira, "JIRA_BASE_URL")
    assert base["source"] == "env"
    assert base["value"] == "https://env.example.net"
    assert _field(jira, "JIRA_EMAIL")["source"] == "none"


def test_save_settings_masks_secret_and_configures_client():
    response = _save_jira()
    assert response.status_code == 200
    assert "saved-secret-token" not in response.text
    jira = response.json()
    assert jira["name"] == "jira"
    assert jira["configured"] is True
    token = _field(jira, "JIRA_API_TOKEN")
    assert token["source"] == "saved"
    assert token["value"] == ""
    assert _field(jira, "JIRA_BASE_URL")["value"] == \
        "https://saved.example.net"
    # configured() / clients reflect saved values with no env at all.
    assert JiraClient.configured() is True
    assert JiraClient(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={}))).base_url == \
        "https://saved.example.net"
    # And GET reflects the saved state, still masked.
    fetched = client.get("/api/integration-settings")
    assert "saved-secret-token" not in fetched.text
    assert _integration(fetched.json(), "jira")["configured"] is True


def test_saved_value_wins_over_env(monkeypatch):
    monkeypatch.setenv("JIRA_BASE_URL", "https://env.example.net")
    monkeypatch.setenv("JIRA_EMAIL", "env@example.com")
    monkeypatch.setenv("JIRA_API_TOKEN", "env-token")
    _save_jira()
    assert integration_settings.get_setting("JIRA_BASE_URL") == \
        "https://saved.example.net"
    assert integration_settings.get_setting("JIRA_API_TOKEN") == \
        "saved-secret-token"
    assert JiraClient(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={}))).base_url == \
        "https://saved.example.net"
    # bug_url resolution also uses saved settings.
    assert bug_url("QA-123") == "https://saved.example.net/browse/QA-123"


def test_blank_secret_keeps_current_and_clear_removes(monkeypatch):
    monkeypatch.setenv("JIRA_BASE_URL", "https://env.example.net")
    _save_jira()
    # Blank secret in a form submit keeps the saved token.
    response = client.put("/api/integration-settings/jira", json={
        "fields": {"JIRA_API_TOKEN": "",
                   "JIRA_BASE_URL": "https://other.example.net"}})
    assert response.status_code == 200
    assert _field(response.json(), "JIRA_API_TOKEN")["source"] == "saved"
    assert integration_settings.get_setting("JIRA_API_TOKEN") == \
        "saved-secret-token"
    # Explicit clear removes saved values; env fallback applies again.
    response = client.put("/api/integration-settings/jira", json={
        "fields": {}, "clear": ["JIRA_API_TOKEN", "JIRA_BASE_URL"]})
    assert response.status_code == 200
    assert _field(response.json(), "JIRA_API_TOKEN")["source"] == "none"
    base = _field(response.json(), "JIRA_BASE_URL")
    assert base["source"] == "env"
    assert base["value"] == "https://env.example.net"
    assert response.json()["configured"] is False
    assert JiraClient.configured() is False


def test_unknown_integration_and_unknown_field():
    assert client.put("/api/integration-settings/nope",
                      json={"fields": {}}).status_code == 404
    assert client.post(
        "/api/integration-settings/nope/test").status_code == 404
    response = client.put("/api/integration-settings/jira",
                          json={"fields": {"JIRA_NOPE": "x"}})
    assert response.status_code == 422
    assert "JIRA_NOPE" in response.json()["detail"]
    response = client.put("/api/integration-settings/jira",
                          json={"clear": ["SLACK_CHANNEL"]})
    assert response.status_code == 422


def test_production_locks_saving(monkeypatch):
    monkeypatch.setenv("QA_AGENT_ENV", "production")
    response = _save_jira()
    assert response.status_code == 403
    assert "deployed" in response.json()["detail"]
    # Reading status still works and reports the lock.
    payload = client.get("/api/integration-settings").json()
    assert payload["locked"] is True
    assert _integration(payload, "jira")["locked"] is True


def test_audit_log_never_contains_saved_secret():
    _save_jira(value="audit-secret-token")
    response = client.get("/api/audit")
    assert response.status_code == 200
    assert "audit-secret-token" not in response.text
    entries = response.json()["entries"]
    assert any(entry["path"] == "/api/integration-settings/jira"
               and entry["method"] == "PUT" for entry in entries)
    assert all("body" not in entry for entry in entries)


# ---------------------------------------------------------------------------
# Connection test
# ---------------------------------------------------------------------------

def test_test_connection_disabled_and_unconfigured():
    # Toggle off -> 403.
    assert client.post(
        "/api/integration-settings/figma/test").status_code == 403
    # Enabled but not configured -> 503 naming the missing vars.
    set_runtime_override("slack", True)
    response = client.post("/api/integration-settings/slack/test")
    assert response.status_code == 503
    assert "SLACK_WEBHOOK_URL" in response.json()["detail"]


def test_test_connection_mocked_ping(monkeypatch):
    set_runtime_override("jira", True)
    _save_jira()
    calls = []

    def fake_ping(name):
        calls.append(name)
        return {"ok": True, "detail": "Jira responded HTTP 200."}

    monkeypatch.setattr(integration_settings, "ping_integration", fake_ping)
    response = client.post("/api/integration-settings/jira/test")
    assert response.status_code == 200
    assert response.json() == {"ok": True,
                               "detail": "Jira responded HTTP 200."}
    assert calls == ["jira"]


def test_ping_jira_uses_saved_credentials_and_sanitizes_errors():
    _save_jira()

    def handler(request):
        assert str(request.url) == \
            "https://saved.example.net/rest/api/3/myself"
        assert request.headers["authorization"].startswith("Basic ")
        return httpx.Response(200, json={"displayName": "QA"})

    result = integration_settings.ping_integration(
        "jira", transport=httpx.MockTransport(handler))
    assert result["ok"] is True
    assert "saved-secret-token" not in result["detail"]

    def failing(request):
        raise httpx.ConnectError(
            "boom https://saved.example.net saved-secret-token",
            request=request)

    result = integration_settings.ping_integration(
        "jira", transport=httpx.MockTransport(failing))
    assert result["ok"] is False
    assert "saved-secret-token" not in result["detail"]
    assert "saved.example.net" not in result["detail"]


def test_ping_slack_webhook_is_presence_only():
    client.put("/api/integration-settings/slack", json={"fields": {
        "SLACK_WEBHOOK_URL": "https://hooks.slack.com/services/T/B/secret"}})
    result = integration_settings.ping_integration("slack")
    assert result["ok"] is True
    assert "presence only" in result["detail"]
    assert "hooks.slack.com" not in result["detail"]


# ---------------------------------------------------------------------------
# Enhance / append
# ---------------------------------------------------------------------------

EXISTING_CASE = {
    "id": "TC-001", "title": "Login with valid credentials",
    "type": "functional", "priority": "High",
    "preconditions": "Registered user", "steps": ["Open login", "Submit"],
    "test_data": "Valid credentials",
    "expected_result": "Dashboard is shown.", "tags": ["login"],
}

ADDITIONAL_INFO = (
    "Password reset tokens expire after 15 minutes. "
    "The API endpoint returns 429 after too many requests. "
    "Invalid email shows an error message on the form."
)


def test_enhance_enriches_existing_and_adds_clause_cases():
    response = client.post("/api/cases/enhance", json={
        "feature": "User login",
        "requirement": "Users can log in with email and password.",
        "test_cases": [EXISTING_CASE],
        "additional_info": ADDITIONAL_INFO,
        "mode": "enhance",
    })
    assert response.status_code == 200
    payload = response.json()
    assert payload["engine"] == "demo"
    assert payload["note"]
    assert len(payload["added_cases"]) == 3
    assert len(payload["test_cases"]) == 4

    enriched = payload["test_cases"][0]
    assert enriched["id"] == "TC-001"
    assert enriched["origin"] == "original"
    assert any("additional information" in step.lower()
               for step in enriched["steps"])
    assert "Additional information" in enriched["expected_result"]

    added = payload["added_cases"]
    assert [case["id"] for case in added] == ["TC-002", "TC-003", "TC-004"]
    assert all(case["origin"] == "enhanced" for case in added)
    assert all(case["sources"] == ["enhanced"] for case in added)
    assert [case["type"] for case in added] == ["security", "api", "ui"]
    assert "15 minutes" in added[0]["title"] + added[0]["expected_result"]
    assert all(case["steps"] and case["expected_result"] for case in added)


def test_enhance_requires_additional_info():
    response = client.post("/api/cases/enhance", json={
        "feature": "User login", "test_cases": [EXISTING_CASE],
        "additional_info": "  ", "mode": "enhance"})
    assert response.status_code == 422
    assert "additional_info" in response.json()["detail"]


def test_append_generates_only_new_cases_up_to_count():
    body = {
        "feature": "User login",
        "requirement": "Users can log in with email and password and "
                       "reset a forgotten password.",
        "additional_info": "Accounts lock after repeated failures.",
        "mode": "append", "count": 3,
    }
    first = client.post("/api/cases/enhance",
                        json={**body, "test_cases": []})
    assert first.status_code == 200
    first_payload = first.json()
    assert len(first_payload["added_cases"]) == 3
    assert all(case["origin"] == "appended"
               for case in first_payload["added_cases"])

    # Appending again against those cases must not repeat them.
    second = client.post("/api/cases/enhance", json={
        **body, "test_cases": first_payload["test_cases"]})
    assert second.status_code == 200
    second_payload = second.json()
    assert 1 <= len(second_payload["added_cases"]) <= 3
    existing_titles = {case["title"]
                       for case in first_payload["test_cases"]}
    assert not ({case["title"] for case in second_payload["added_cases"]}
                & existing_titles)
    assert len(second_payload["test_cases"]) == \
        3 + len(second_payload["added_cases"])
    new_ids = {case["id"] for case in second_payload["added_cases"]}
    assert not (new_ids
                & {case["id"] for case in first_payload["test_cases"]})


# ---------------------------------------------------------------------------
# Draft save
# ---------------------------------------------------------------------------

def test_draft_save_persists_run_and_case_fields():
    case = {**EXISTING_CASE, "origin": "enhanced",
            "sources": ["enhanced"], "execution_status": "pass",
            "actual_result": "Worked", "bug_id": "QA-9"}
    response = client.post("/api/drafts", json={
        "feature": "User login",
        "requirement": "Users can log in.",
        "acceptance_criteria": "Valid login reaches the dashboard.",
        "test_cases": [case],
        "sources": [],
    })
    assert response.status_code == 201
    payload = response.json()
    assert payload["run_id"] and payload["project_id"]
    assert payload["kind"] == "draft"
    saved = payload["test_cases"][0]
    assert saved["db_id"]
    assert saved["status"] == "draft"
    assert saved["origin"] == "enhanced"
    assert saved["sources"] == ["enhanced"]
    assert saved["execution_status"] == "pass"

    # Round-trip through storage keeps origin/sources/execution.
    run = client.get(f"/api/runs/{payload['run_id']}").json()
    assert run["kind"] == "draft"
    stored = run["test_cases"][0]
    assert stored["origin"] == "enhanced"
    assert stored["sources"] == ["enhanced"]
    assert stored["execution_status"] == "pass"
    assert stored["actual_result"] == "Worked"
    assert stored["status"] == "draft"


def test_draft_save_requires_persistence():
    set_runtime_override("persistence", False)
    response = client.post("/api/drafts", json={
        "feature": "User login", "test_cases": [EXISTING_CASE]})
    assert response.status_code == 403


def test_version_bumped():
    assert app.version == "1.8.0"


@pytest.mark.parametrize("name,fields,path_part", [
    ("azure_devops",
     {"AZURE_DEVOPS_ORG": "org", "AZURE_DEVOPS_PROJECT": "proj",
      "AZURE_DEVOPS_PAT": "pat"}, "/_apis/projects"),
    ("figma", {"FIGMA_ACCESS_TOKEN": "figd_x"}, "api.figma.com/v1/me"),
    ("testrail",
     {"TESTRAIL_BASE_URL": "https://tr.example.net",
      "TESTRAIL_EMAIL": "qa@example.com", "TESTRAIL_API_KEY": "key",
      "TESTRAIL_PROJECT_ID": "1"}, "get_projects"),
    ("zephyr",
     {"ZEPHYR_BASE_URL": "https://zephyr.example.net/v2",
      "ZEPHYR_API_TOKEN": "tok", "ZEPHYR_PROJECT_KEY": "QA"},
     "/projects"),
    ("xray",
     {"XRAY_BASE_URL": "https://xray.example.net",
      "XRAY_CLIENT_ID": "cid", "XRAY_CLIENT_SECRET": "csecret",
      "XRAY_PROJECT_KEY": "QA"}, "/api/v2/authenticate"),
    ("slack", {"SLACK_BOT_TOKEN": "xoxb-x", "SLACK_CHANNEL": "#qa"},
     "slack.com/api/auth.test"),
    ("llm_openai", {"AI_API_KEY": "sk-x"}, "/models"),
    ("llm_anthropic", {"ANTHROPIC_API_KEY": "sk-ant-x"}, "/v1/models"),
    ("llm_azure_foundry",
     {"AZURE_OPENAI_ENDPOINT": "https://res.example.net",
      "AZURE_OPENAI_API_KEY": "key", "AZURE_OPENAI_DEPLOYMENT": "dep"},
     "/openai/models"),
    ("llm_bedrock",
     {"AWS_ACCESS_KEY_ID": "AKIAX", "AWS_SECRET_ACCESS_KEY": "secret",
      "AWS_REGION": "us-east-1", "BEDROCK_MODEL_ID": "model"},
     "foundation-models"),
    ("llm_github_models", {"GITHUB_MODELS_TOKEN": "ghp_x"},
     "catalog/models"),
])
def test_ping_each_integration_mocked(name, fields, path_part):
    integration_settings.save_settings(name, fields=fields)
    assert integration_settings.is_configured(name) is True
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization", "")
        if name == "xray":
            return httpx.Response(200, json="token-value")
        return httpx.Response(200, json={"ok": True})

    result = integration_settings.ping_integration(
        name, transport=httpx.MockTransport(handler))
    assert result["ok"] is True, result
    assert path_part in seen["url"]
    for value in fields.values():
        assert value not in result["detail"]
    if name == "llm_bedrock":
        assert seen["auth"].startswith("AWS4-HMAC-SHA256")
