"""Multi-source inputs + execution columns (ADR-0018), mocked HTTP."""

import httpx
import pytest
from fastapi.testclient import TestClient

from app.features import clear_runtime_overrides, set_runtime_override
from app.integrations import AzureDevOpsClient, FigmaClient, JiraClient
from app.main import app
from app.sources import bug_url, execution_summary, parse_figma_key

client = TestClient(app)

JIRA_SOURCE = {
    "type": "jira", "id": "PROJ-123", "title": "User login",
    "requirement": "Registered users log in with email and password; "
                   "invalid password shows an error.",
    "acceptance_criteria": "Valid credentials log the user in",
    "url": "https://example.atlassian.net/browse/PROJ-123",
}
FIGMA_SOURCE = {
    "type": "figma", "id": "abc123", "title": "Login design",
    "requirement": "Figma design 'Login design' with frames: Login, Error state",
    "frames": ["Login", "Error state"],
    "texts": ["Sign in", "Invalid password"],
    "url": "https://www.figma.com/file/abc123",
}


@pytest.fixture(autouse=True)
def reset_toggles():
    clear_runtime_overrides()
    yield
    clear_runtime_overrides()


def test_combine_sources_merges_labelled_blocks():
    response = client.post("/api/sources/combine", json={
        "feature": "User login", "requirement": "Manual note about login.",
        "sources": [JIRA_SOURCE, FIGMA_SOURCE]})
    assert response.status_code == 200
    data = response.json()
    assert data["source_refs"] == ["JIRA:PROJ-123", "FIGMA:abc123"]
    assert "[JIRA:PROJ-123]" in data["requirement"]
    assert "Design frames: Login, Error state" in data["requirement"]
    assert "Valid credentials" in data["acceptance_criteria"]


def test_generate_with_combined_sources_traceability():
    response = client.post("/api/generate", json={
        "feature": "User login", "requirement": "",
        "sources": [JIRA_SOURCE, FIGMA_SOURCE], "engine": "demo"})
    assert response.status_code == 200
    data = response.json()
    assert data["sources"][0]["id"] == "PROJ-123"
    ui_cases = [c for c in data["test_cases"] if c["type"] == "ui"]
    functional = [c for c in data["test_cases"] if c["type"] == "functional"]
    assert ui_cases and all(c["sources"] == ["FIGMA:abc123"] for c in ui_cases)
    assert any("Figma frame 'Login'" in c["title"] for c in ui_cases)
    assert functional and all(
        c["sources"] == ["JIRA:PROJ-123"] for c in functional)
    assert all(c["execution_status"] == "not_run" for c in data["test_cases"])
    assert data["execution_summary"]["not_run"] == len(data["test_cases"])


def test_generate_without_input_is_422():
    response = client.post("/api/generate", json={
        "feature": "Login", "requirement": "short"})
    assert response.status_code == 422


def test_agent_accepts_sources():
    response = client.post("/api/agent/run", json={
        "feature": "User login", "requirement": "",
        "sources": [JIRA_SOURCE], "engine": "demo",
        "skills": ["requirement_analysis"]})
    assert response.status_code == 200
    data = response.json()
    assert data["sources"][0]["type"] == "jira"
    assert data["test_cases"][0]["sources"] == ["JIRA:PROJ-123"]


def test_jira_acceptance_criteria_extraction(monkeypatch):
    monkeypatch.setenv("JIRA_BASE_URL", "https://example.atlassian.net")
    monkeypatch.setenv("JIRA_EMAIL", "qa@example.com")
    monkeypatch.setenv("JIRA_API_TOKEN", "secret")

    def handler(request):
        return httpx.Response(200, json={"fields": {
            "summary": "Login",
            "description": {"type": "doc", "content": [
                {"type": "paragraph", "content": [
                    {"type": "text", "text": "Users log in."}]},
                {"type": "paragraph", "content": [
                    {"type": "text", "text": "Acceptance Criteria:"}]},
                {"type": "paragraph", "content": [
                    {"type": "text", "text": "Valid login works"}]},
                {"type": "paragraph", "content": [
                    {"type": "text", "text": "Invalid login errors"}]},
            ]}}})

    issue = JiraClient(transport=httpx.MockTransport(handler)).import_issue("QA-1")
    assert "Valid login works" in issue["acceptance_criteria"]
    assert issue["title"] == "Login"


def test_azure_acceptance_criteria_field(monkeypatch):
    monkeypatch.setenv("AZURE_DEVOPS_ORG", "org")
    monkeypatch.setenv("AZURE_DEVOPS_PROJECT", "proj")
    monkeypatch.setenv("AZURE_DEVOPS_PAT", "pat")

    def handler(request):
        return httpx.Response(200, json={"fields": {
            "System.Title": "Login",
            "System.Description": "<p>Users log in.</p>",
            "Microsoft.VSTS.Common.AcceptanceCriteria":
                "<p>Valid login works</p>"}})

    item = AzureDevOpsClient(
        transport=httpx.MockTransport(handler)).import_work_item(42)
    assert item["acceptance_criteria"] == "Valid login works"
    assert item["type"] == "azure_devops"


def test_figma_text_extraction_and_url_parsing(monkeypatch):
    monkeypatch.setenv("FIGMA_ACCESS_TOKEN", "token")
    assert parse_figma_key(
        "https://www.figma.com/design/AbC123/Login?node-id=1") == "AbC123"
    assert parse_figma_key("AbC123") == "AbC123"

    def handler(request):
        return httpx.Response(200, json={
            "name": "Login design", "lastModified": "2026-12-18",
            "document": {"children": [{"name": "Page 1", "children": [
                {"type": "FRAME", "name": "Login", "children": [
                    {"type": "TEXT", "characters": "Sign in"},
                    {"type": "TEXT", "characters": "Invalid password"},
                    {"type": "TEXT", "characters": "Sign in"},
                ]}]}]}})

    summary = FigmaClient(
        transport=httpx.MockTransport(handler)).file_summary("AbC123")
    assert summary["frames"] == ["Login"]
    assert summary["texts"] == ["Sign in", "Invalid password"]
    assert summary["title"] == "Login design"


def test_execution_fields_patch_and_summary():
    generated = client.post("/api/generate", json={
        "feature": "User login",
        "requirement": "Registered users log in with email and password.",
        "engine": "demo"}).json()
    case = generated["test_cases"][0]
    assert case["db_id"]
    patched = client.patch(f"/api/cases/{case['db_id']}", json={
        "actual_result": "Login failed with 500",
        "execution_status": "fail", "bug_id": "PROJ-999",
        "executed_by": "Md"})
    assert patched.status_code == 200
    data = patched.json()
    assert data["execution_status"] == "fail"
    assert data["bug_id"] == "PROJ-999"
    assert data["executed_at"]  # auto-stamped
    bad = client.patch(f"/api/cases/{case['db_id']}",
                       json={"execution_status": "passed"})
    assert bad.status_code == 422
    run = client.get(f"/api/runs/{generated['run_id']}").json()
    assert run["execution_summary"]["fail"] == 1
    assert run["execution_summary"]["pass_rate"] == 0


def test_export_columns_all_formats():
    cases = [{
        "id": "TC-001", "title": "Login", "type": "functional",
        "priority": "High", "preconditions": "User exists",
        "steps": ["Log in"], "test_data": "creds",
        "expected_result": "Dashboard", "tags": ["login"],
        "sources": ["JIRA:PROJ-123"], "actual_result": "500 error",
        "execution_status": "fail", "bug_id": "PROJ-999",
        "executed_by": "Md", "executed_at": "2026-12-18T10:00:00+00:00",
    }]
    csv_text = client.post("/api/export", json={
        "format": "csv", "feature": "Login", "test_cases": cases}).text
    header = csv_text.splitlines()[0]
    for column in ("Actual Result", "Status", "Bug ID",
                   "Executed By", "Executed At", "Sources"):
        assert column in header
    assert "500 error" in csv_text and "Fail" in csv_text
    assert "PROJ-999" in csv_text and "JIRA:PROJ-123" in csv_text

    markdown = client.post("/api/export", json={
        "format": "markdown", "feature": "Login", "test_cases": cases}).text
    assert "**Actual result:** 500 error" in markdown
    assert "**Status:** Fail" in markdown
    assert "**Bug ID:** PROJ-999" in markdown

    json_cases = client.post("/api/export", json={
        "format": "json", "feature": "Login", "test_cases": cases}).json()
    assert json_cases[0]["execution_status"] == "fail"
    assert json_cases[0]["bug_id"] == "PROJ-999"


def test_bug_url_from_env_only(monkeypatch):
    monkeypatch.delenv("JIRA_BASE_URL", raising=False)
    assert bug_url("PROJ-999") == ""
    monkeypatch.setenv("JIRA_BASE_URL", "https://example.atlassian.net/")
    assert bug_url("proj-999") == "https://example.atlassian.net/browse/PROJ-999"
    monkeypatch.setenv("AZURE_DEVOPS_ORG", "org")
    monkeypatch.setenv("AZURE_DEVOPS_PROJECT", "proj")
    assert bug_url("123") == "https://dev.azure.com/org/proj/_workitems/edit/123"
    assert bug_url("not a bug") == ""


def test_execution_summary_counts():
    summary = execution_summary([
        {"execution_status": "pass"}, {"execution_status": "pass"},
        {"execution_status": "fail"}, {"execution_status": "blocked"},
        {"execution_status": "skipped"}, {}])
    assert summary["pass"] == 2 and summary["not_run"] == 1
    assert summary["pass_rate"] == 50


def test_figma_endpoint_accepts_url_when_enabled(monkeypatch):
    set_runtime_override("figma", True)
    monkeypatch.delenv("FIGMA_ACCESS_TOKEN", raising=False)
    response = client.post("/api/integrations/figma/file", json={
        "file_key": "https://www.figma.com/design/AbC123/Login"})
    assert response.status_code == 503  # unconfigured, not a validation error
    assert "FIGMA_ACCESS_TOKEN" in response.json()["detail"]


def test_storage_migration_adds_columns_to_old_db(tmp_path, monkeypatch):
    import sqlite3

    from app import storage

    db = tmp_path / "old.db"
    connection = sqlite3.connect(db)
    connection.executescript("""
        CREATE TABLE projects (id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE, description TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE runs (id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id INTEGER NOT NULL, kind TEXT NOT NULL,
            feature TEXT NOT NULL, requirement TEXT NOT NULL DEFAULT '',
            acceptance_criteria TEXT NOT NULL DEFAULT '',
            goal TEXT NOT NULL DEFAULT '', engine TEXT NOT NULL DEFAULT '',
            coverage TEXT NOT NULL DEFAULT '{}',
            risks_and_gaps TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL);
        CREATE TABLE test_cases (id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id INTEGER NOT NULL, case_key TEXT NOT NULL,
            title TEXT NOT NULL, type TEXT NOT NULL DEFAULT '',
            priority TEXT NOT NULL DEFAULT '',
            preconditions TEXT NOT NULL DEFAULT '',
            steps TEXT NOT NULL DEFAULT '[]',
            test_data TEXT NOT NULL DEFAULT '',
            expected_result TEXT NOT NULL DEFAULT '',
            tags TEXT NOT NULL DEFAULT '[]',
            status TEXT NOT NULL DEFAULT 'draft',
            reviewer TEXT NOT NULL DEFAULT '',
            version INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
    """)
    connection.commit()
    connection.close()
    monkeypatch.setenv("QA_AGENT_DB_PATH", str(db))
    saved = storage.save_run(
        kind="generate", feature="Login",
        test_cases=[{"id": "TC-001", "title": "Login",
                     "sources": ["JIRA:PROJ-1"]}],
        sources=[{"type": "jira", "id": "PROJ-1"}])
    run = storage.get_run(saved["run_id"])
    assert run["sources"][0]["id"] == "PROJ-1"
    assert run["test_cases"][0]["execution_status"] == "not_run"
    assert run["test_cases"][0]["sources"] == ["JIRA:PROJ-1"]
