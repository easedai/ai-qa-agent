"""Bundle C: duplicate detection + TestRail/Zephyr/Xray push (mocked HTTP)."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app import storage
from app.duplicates import find_duplicates, similarity
from app.features import is_enabled, set_runtime_override
from app.integrations import (
    IntegrationNotConfigured,
    TestRailClient,
    XrayClient,
    ZephyrClient,
)
from app.main import app

client = TestClient(app)

CASE = {
    "id": "TC-001", "title": "Valid login with correct credentials",
    "type": "functional", "priority": "high",
    "preconditions": ["Account exists"],
    "steps": ["Enter valid email", "Enter correct password", "Submit login form"],
    "expected_result": "Dashboard is displayed", "tags": ["smoke"],
}
NEAR_DUP = {
    **CASE, "id": "TC-002",
    "title": "Valid login using correct credentials",
    "steps": ["Enter valid email", "Enter correct password", "Click login"],
}
DIFFERENT = {
    "id": "TC-003", "title": "Password reset email expiry",
    "steps": ["Request reset link", "Wait 31 minutes", "Open link"],
    "expected_result": "Link expired message shown", "tags": [],
}

ENV = {
    "testrail": {"TESTRAIL_BASE_URL": "https://example.testrail.io",
                 "TESTRAIL_EMAIL": "qa@example.com",
                 "TESTRAIL_API_KEY": "key", "TESTRAIL_PROJECT_ID": "1",
                 "TESTRAIL_SECTION_ID": "7"},
    "zephyr": {"ZEPHYR_BASE_URL": "https://api.zephyrscale.example.com/v2",
               "ZEPHYR_API_TOKEN": "token", "ZEPHYR_PROJECT_KEY": "QA"},
    "xray": {"XRAY_BASE_URL": "https://xray.example.com",
             "XRAY_CLIENT_ID": "cid", "XRAY_CLIENT_SECRET": "secret",
             "XRAY_PROJECT_KEY": "QA"},
}


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for values in ENV.values():
        for name in values:
            monkeypatch.delenv(name, raising=False)
    for name in ("FEATURE_TESTRAIL", "FEATURE_ZEPHYR", "FEATURE_XRAY"):
        monkeypatch.delenv(name, raising=False)


def _set_env(monkeypatch, name):
    for key, value in ENV[name].items():
        monkeypatch.setenv(key, value)


# --- duplicate detection ----------------------------------------------------

def test_similarity_and_find_duplicates():
    assert similarity(CASE, NEAR_DUP) >= 0.6
    assert similarity(CASE, DIFFERENT) < 0.6
    result = find_duplicates([CASE, NEAR_DUP, DIFFERENT], existing=[CASE])
    sources = {pair["source"] for pair in result["duplicate_pairs"]}
    assert sources == {"within", "existing"}
    assert all(pair["recommendation"] for pair in result["duplicate_pairs"])


def test_duplicates_endpoint_with_existing_and_project():
    response = client.post("/api/cases/duplicates", json={
        "test_cases": [CASE, NEAR_DUP], "existing": [DIFFERENT]})
    assert response.status_code == 200
    assert response.json()["duplicate_count"] == 1

    project = storage.create_project("Login suite")
    storage.save_run(kind="generate", feature="Login", requirement="x" * 12,
                     test_cases=[CASE], project_id=project["id"])
    response = client.post("/api/cases/duplicates", json={
        "test_cases": [NEAR_DUP], "project_id": project["id"]})
    assert response.status_code == 200
    assert response.json()["duplicate_pairs"][0]["source"] == "existing"
    assert client.post("/api/cases/duplicates", json={
        "test_cases": [CASE], "project_id": 9999}).status_code == 404


def test_duplicate_detection_skill_and_goal_hint():
    response = client.post("/api/agent/run", json={
        "feature": "User login",
        "requirement": "Users sign in with email and password securely.",
        "goal": "Generate cases and dedupe duplicates",
        "existing_cases": [CASE],
    })
    assert response.status_code == 200
    assert "duplicate_detection" in response.json()["plan"]
    skills = client.get("/api/agent/skills").json()["skills"]
    assert len(skills) == 19
    assert "duplicate_detection" in {s["name"] for s in skills}


# --- toggles / configuration -------------------------------------------------

def test_push_integrations_default_off_and_403_503(monkeypatch):
    for name in ("testrail", "zephyr", "xray"):
        assert is_enabled(name) is False
        response = client.post(f"/api/integrations/{name}/push",
                               json={"test_cases": [CASE]})
        assert response.status_code == 403
        assert f"FEATURE_{name.upper()}" in response.json()["detail"]
        set_runtime_override(name, True)
        response = client.post(f"/api/integrations/{name}/push",
                               json={"test_cases": [CASE]})
        assert response.status_code == 503
    assert "TESTRAIL_API_KEY" in client.post(
        "/api/integrations/testrail/push",
        json={"test_cases": [CASE]}).json()["detail"]


def test_clients_raise_not_configured():
    for cls in (TestRailClient, ZephyrClient, XrayClient):
        with pytest.raises(IntegrationNotConfigured):
            cls()


# --- mocked pushes ------------------------------------------------------------

def test_testrail_push_mocked(monkeypatch):
    _set_env(monkeypatch, "testrail")

    def handler(request):
        assert "add_case/7" in str(request.url)
        body = json.loads(request.content)
        assert body["title"] == CASE["title"]
        assert body["priority_id"] == 3
        assert "Enter valid email" in body["custom_steps"]
        return httpx.Response(200, json={"id": 101, "title": body["title"]})

    result = TestRailClient(
        transport=httpx.MockTransport(handler)).push_cases([CASE])
    assert result == {"integration": "testrail", "pushed": 1, "cases": [
        {"case_id": "TC-001", "external_id": 101, "title": CASE["title"]}]}


def test_zephyr_push_mocked(monkeypatch):
    _set_env(monkeypatch, "zephyr")

    def handler(request):
        assert request.headers["authorization"] == "Bearer token"
        body = json.loads(request.content)
        assert body["projectKey"] == "QA"
        assert body["testScript"]["steps"][0]["description"] == "Enter valid email"
        return httpx.Response(201, json={"key": "QA-T1", "id": 5})

    result = ZephyrClient(
        transport=httpx.MockTransport(handler)).push_cases([CASE])
    assert result["cases"][0]["external_id"] == "QA-T1"


def test_xray_push_mocked_auth_then_import(monkeypatch):
    _set_env(monkeypatch, "xray")
    calls = []

    def handler(request):
        calls.append(str(request.url))
        if request.url.path.endswith("/authenticate"):
            body = json.loads(request.content)
            assert body["client_id"] == "cid"
            return httpx.Response(200, json="bearer-token")
        assert request.headers["authorization"] == "Bearer bearer-token"
        body = json.loads(request.content)
        assert body["fields"]["project"]["key"] == "QA"
        assert body["steps"][0]["action"] == "Enter valid email"
        return httpx.Response(200, json={"key": "QA-42", "id": "10042"})

    result = XrayClient(
        transport=httpx.MockTransport(handler)).push_cases([CASE])
    assert result["cases"][0]["external_id"] == "QA-42"
    assert len(calls) == 2


def test_push_from_run_only_approved(monkeypatch):
    _set_env(monkeypatch, "zephyr")
    set_runtime_override("zephyr", True)
    saved = storage.save_run(
        kind="generate", feature="Login", requirement="x" * 12,
        test_cases=[CASE, DIFFERENT])
    run_id = saved["run_id"]
    # Nothing approved yet -> 422
    assert client.post("/api/integrations/zephyr/push",
                       json={"run_id": run_id}).status_code == 422
    approved_id = saved["test_cases"][0]["db_id"]
    storage.update_case(approved_id, {"status": "approved", "reviewer": "Md"})

    pushed_titles = []

    def fake_push(self, cases):
        pushed_titles.extend(case["title"] for case in cases)
        return {"integration": "zephyr", "pushed": len(cases), "cases": []}

    monkeypatch.setattr(ZephyrClient, "push_cases", fake_push)
    response = client.post("/api/integrations/zephyr/push",
                           json={"run_id": run_id})
    assert response.status_code == 200
    assert pushed_titles == [CASE["title"]]  # draft excluded
    response = client.post("/api/integrations/zephyr/push",
                           json={"run_id": run_id, "include_draft": True})
    assert response.json()["pushed"] == 2
    assert client.post("/api/integrations/zephyr/push",
                       json={"run_id": 9999}).status_code == 404
    assert client.post("/api/integrations/zephyr/push",
                       json={}).status_code == 422
