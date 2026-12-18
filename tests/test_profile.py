"""User profile (ADR-0019): CRUD, validation, toggle, defaults."""

from fastapi.testclient import TestClient

from app import storage
from app.main import app

client = TestClient(app)

PROFILE = {"name": "Md Moeen", "role": "QA Lead",
           "designation": "Senior QA Architect",
           "timezone": "Asia/Kolkata", "email": "md@example.com"}


def test_profile_defaults_then_put_get_round_trip():
    default = client.get("/api/profile")
    assert default.status_code == 200
    assert default.json()["name"] == ""
    assert default.json()["timezone"] == "UTC"
    assert default.json()["initials"] == "?"

    saved = client.put("/api/profile", json=PROFILE)
    assert saved.status_code == 200
    body = saved.json()
    assert body["name"] == "Md Moeen"
    assert body["initials"] == "MM"
    assert body["updated_at"]

    fetched = client.get("/api/profile").json()
    assert fetched["role"] == "QA Lead"
    assert fetched["designation"] == "Senior QA Architect"
    assert fetched["timezone"] == "Asia/Kolkata"

    # Single row: a second PUT replaces, never duplicates.
    client.put("/api/profile", json={**PROFILE, "name": "Ada"})
    assert client.get("/api/profile").json()["name"] == "Ada"
    assert storage.get_profile()["initials"] == "A"


def test_profile_validation():
    for payload in (
        {**PROFILE, "timezone": "Mars/Olympus"},
        {**PROFILE, "role": "Wizard"},
        {**PROFILE, "email": "not-an-email"},
        {**PROFILE, "name": "x" * 121},
    ):
        assert client.put("/api/profile", json=payload).status_code == 422
    # Email is optional.
    assert client.put(
        "/api/profile", json={**PROFILE, "email": ""}).status_code == 200


def test_profile_feature_toggle():
    features = client.get("/api/features").json()
    profile = next(f for f in features["features"] if f["name"] == "profile")
    assert profile["group"] == "core" and profile["enabled"] is True
    assert profile["env_var"] == "FEATURE_PROFILE"

    client.post("/api/features/profile", json={"enabled": False})
    assert client.get("/api/profile").status_code == 403
    assert client.put("/api/profile", json=PROFILE).status_code == 403
    assert "FEATURE_PROFILE" in client.get("/api/profile").json()["detail"]


def test_profile_name_defaults_reviewer_and_executed_by():
    client.put("/api/profile", json=PROFILE)
    generated = client.post("/api/generate", json={
        "feature": "User login",
        "requirement": "Registered users log in with email and password; "
                       "invalid password shows an error.",
        "acceptance_criteria": "Valid credentials log the user in",
        "engine": "demo",
    }).json()
    case = generated["test_cases"][0]

    approved = client.patch(
        f"/api/cases/{case['db_id']}", json={"status": "approved"}).json()
    assert approved["reviewer"] == "Md Moeen"

    executed = client.patch(
        f"/api/cases/{case['db_id']}",
        json={"execution_status": "pass",
              "actual_result": "Logged in"}).json()
    assert executed["executed_by"] == "Md Moeen"

    # Explicit values still win over the profile default.
    explicit = client.patch(
        f"/api/cases/{case['db_id']}",
        json={"status": "approved", "reviewer": "Someone Else"}).json()
    assert explicit["reviewer"] == "Someone Else"


def test_profile_accepts_legacy_timezone_alias():
    # Browsers may report Asia/Calcutta; it must normalise, not fail.
    resp = client.put("/api/profile", json={
        "name": "Md", "role": "QA Lead", "designation": "",
        "timezone": "Asia/Calcutta", "email": ""})
    assert resp.status_code == 200, resp.text
    assert resp.json()["timezone"] == "Asia/Kolkata"
