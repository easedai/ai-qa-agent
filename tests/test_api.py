from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health():
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_generate_endpoint():
    response = client.post("/api/generate", json={
        "feature": "User login",
        "requirement": "Registered users log in with email and password; invalid password shows an error.",
        "acceptance_criteria": "Valid credentials log the user in",
        "test_types": ["functional", "negative", "security"],
        "max_cases": 10,
        "engine": "demo",
    })
    assert response.status_code == 200
    data = response.json()
    assert data["test_cases"]
    assert data["coverage"]["total"] == len(data["test_cases"])


def test_generate_validation_rejects_short_requirement():
    response = client.post("/api/generate", json={"feature": "Login", "requirement": "short"})
    assert response.status_code == 422


def test_export_csv_and_markdown():
    cases = [{
        "id": "TC-001", "title": "Valid login", "type": "functional", "priority": "High",
        "preconditions": "Registered user", "steps": ["Open login", "Submit"],
        "test_data": "Valid credentials", "expected_result": "Dashboard is shown", "tags": ["login"],
    }]
    csv_response = client.post("/api/export", json={"format": "csv", "feature": "Login", "test_cases": cases})
    assert csv_response.status_code == 200
    assert "TC-001,Valid login" in csv_response.text

    md_response = client.post("/api/export", json={"format": "markdown", "feature": "Login", "test_cases": cases})
    assert md_response.status_code == 200
    assert "## TC-001 - Valid login" in md_response.text
