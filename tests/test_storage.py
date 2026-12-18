"""Persistence: projects, run history, edit/approve workflow, toggle."""

from fastapi.testclient import TestClient

from app import storage
from app.features import set_runtime_override
from app.main import app

client = TestClient(app)

LOGIN = {
    "feature": "User login",
    "requirement": "Registered users log in with email and password; "
                   "invalid password shows an error.",
    "acceptance_criteria": "Valid credentials log the user in",
    "test_types": ["functional", "negative"],
    "max_cases": 5,
    "engine": "demo",
}


def test_generate_auto_saves_run_and_cases():
    response = client.post("/api/generate", json=LOGIN)
    assert response.status_code == 200
    data = response.json()
    assert data["run_id"] and data["project_id"]
    assert data["test_cases"][0]["db_id"]
    assert data["test_cases"][0]["status"] == "draft"
    assert data["test_cases"][0]["version"] == 1

    runs = client.get("/api/runs").json()["runs"]
    assert runs and runs[0]["id"] == data["run_id"]
    assert runs[0]["kind"] == "generate"
    assert runs[0]["case_count"] == len(data["test_cases"])

    run = client.get(f"/api/runs/{data['run_id']}").json()
    assert run["feature"] == "User login"
    assert len(run["test_cases"]) == len(data["test_cases"])


def test_agent_run_auto_saves():
    response = client.post("/api/agent/run", json={**LOGIN, "goal": "coverage"})
    assert response.status_code == 200
    data = response.json()
    assert data["run_id"]
    run = client.get(f"/api/runs/{data['run_id']}").json()
    assert run["kind"] == "agent"
    assert run["goal"] == "coverage"


def test_projects_crud():
    created = client.post("/api/projects", json={
        "name": "Checkout", "description": "Payments"})
    assert created.status_code == 201
    project = created.json()
    assert project["name"] == "Checkout"

    projects = client.get("/api/projects").json()["projects"]
    assert any(p["id"] == project["id"] for p in projects)

    fetched = client.get(f"/api/projects/{project['id']}").json()
    assert fetched["description"] == "Payments"

    # Generate into an explicit project.
    data = client.post("/api/generate",
                       json={**LOGIN, "project_id": project["id"]}).json()
    assert data["project_id"] == project["id"]
    runs = client.get(f"/api/runs?project_id={project['id']}").json()["runs"]
    assert len(runs) == 1

    deleted = client.delete(f"/api/projects/{project['id']}")
    assert deleted.status_code == 200
    assert client.get(f"/api/projects/{project['id']}").status_code == 404
    # Cascade: its runs are gone too.
    assert client.get(f"/api/runs/{data['run_id']}").status_code == 404


def test_edit_and_approve_case_bumps_version():
    data = client.post("/api/generate", json=LOGIN).json()
    case = data["test_cases"][0]

    approved = client.patch(f"/api/cases/{case['db_id']}", json={
        "status": "approved", "reviewer": "Md",
        "title": "Edited title for review",
    })
    assert approved.status_code == 200
    updated = approved.json()
    assert updated["status"] == "approved"
    assert updated["reviewer"] == "Md"
    assert updated["title"] == "Edited title for review"
    assert updated["version"] == 2
    assert updated["updated_at"] >= updated["created_at"]

    rejected = client.patch(f"/api/cases/{case['db_id']}",
                            json={"status": "rejected", "reviewer": "QA Lead"})
    assert rejected.json()["status"] == "rejected"
    assert rejected.json()["version"] == 3

    # Persisted state is visible through the run.
    run = client.get(f"/api/runs/{data['run_id']}").json()
    saved = next(c for c in run["test_cases"] if c["db_id"] == case["db_id"])
    assert saved["status"] == "rejected" and saved["version"] == 3


def test_patch_validation_and_missing_case():
    data = client.post("/api/generate", json=LOGIN).json()
    case_id = data["test_cases"][0]["db_id"]
    assert client.patch(f"/api/cases/{case_id}",
                        json={"status": "maybe"}).status_code == 422
    assert client.patch("/api/cases/999999",
                        json={"status": "approved"}).status_code == 404
    assert client.get("/api/runs/999999").status_code == 404


def test_persistence_toggle_off():
    set_runtime_override("persistence", False)
    data = client.post("/api/generate", json=LOGIN).json()
    # Generation still works, just unsaved (backwards compatible).
    assert data["test_cases"]
    assert data["run_id"] is None and data["project_id"] is None
    assert "db_id" not in data["test_cases"][0]

    for method, path in [("GET", "/api/projects"), ("GET", "/api/runs"),
                         ("GET", "/api/runs/1")]:
        response = client.request(method, path)
        assert response.status_code == 403
        assert "FEATURE_PERSISTENCE" in response.json()["detail"]
    assert client.post("/api/projects",
                       json={"name": "Nope"}).status_code == 403
    assert client.patch("/api/cases/1",
                        json={"status": "approved"}).status_code == 403


def test_storage_layer_directly(tmp_path, monkeypatch):
    monkeypatch.setenv("QA_AGENT_DB_PATH", str(tmp_path / "direct.db"))
    saved = storage.save_run(
        kind="generate", feature="Search", engine="demo",
        coverage={"total": 1}, risks_and_gaps=[],
        test_cases=[{"id": "TC-001", "title": "Search works",
                     "type": "functional", "priority": "High",
                     "preconditions": "", "steps": ["Type query"],
                     "test_data": "", "expected_result": "Results shown",
                     "tags": ["smoke"]}],
    )
    assert saved["run_id"] and saved["project_id"]
    assert storage.list_runs()[0]["case_count"] == 1
    case = storage.update_case(saved["test_cases"][0]["db_id"],
                               {"status": "approved", "reviewer": "Md"})
    assert case["version"] == 2 and case["status"] == "approved"
