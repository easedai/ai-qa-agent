"""Persisted feature toggles + UI wiring contract (ADR-0020)."""

from fastapi.testclient import TestClient

from app.features import (
    clear_runtime_overrides,
    is_enabled,
    reload_persisted_overrides,
    resolution_source,
    set_runtime_override,
)
from app.main import app

client = TestClient(app)


def _feature(name):
    data = client.get("/api/features").json()
    return next(item for item in data["features"] if item["name"] == name)


def test_toggle_change_is_saved_and_survives_restart():
    assert _feature("jira")["enabled"] is False
    assert _feature("jira")["source"] == "default"
    response = client.post("/api/features/jira", json={"enabled": True})
    assert response.status_code == 200
    assert response.json() == {"name": "jira", "enabled": True,
                               "source": "persisted", "persisted": True}
    # Simulate a process restart: drop the in-memory cache, new client,
    # same database file.
    reload_persisted_overrides()
    restarted = TestClient(app)
    data = restarted.get("/api/features").json()
    jira = next(item for item in data["features"] if item["name"] == "jira")
    assert jira["enabled"] is True
    assert jira["source"] == "persisted"
    assert jira["persisted_override"] is True
    assert jira["runtime_override"] is True  # backwards-compatible alias
    assert is_enabled("jira") is True


def test_resolution_order_persisted_then_env_then_default(monkeypatch):
    monkeypatch.setenv("FEATURE_FIGMA", "true")
    assert is_enabled("figma") is True
    assert resolution_source("figma") == "env"
    set_runtime_override("figma", False)
    assert is_enabled("figma") is False  # persisted beats env
    assert resolution_source("figma") == "persisted"
    clear_runtime_overrides()
    assert is_enabled("figma") is True  # back to env
    monkeypatch.delenv("FEATURE_FIGMA")
    assert is_enabled("figma") is False  # built-in default
    assert resolution_source("figma") == "default"


def test_production_env_wins_and_toggles_locked(monkeypatch):
    set_runtime_override("jira", True)
    monkeypatch.setenv("QA_AGENT_ENV", "production")
    monkeypatch.setenv("FEATURE_JIRA", "false")
    # Persisted override from before is ignored in production.
    assert is_enabled("jira") is False
    jira = _feature("jira")
    assert jira["enabled"] is False
    assert jira["source"] == "env"
    assert jira["persisted_override"] is True  # still reported
    assert jira["locked"] is True
    assert client.post("/api/features/jira",
                       json={"enabled": True}).status_code == 403
    assert client.delete("/api/features/overrides").status_code == 403


def test_reset_to_defaults():
    client.post("/api/features/jira", json={"enabled": True})
    client.post("/api/features/openapi", json={"enabled": False})
    assert _feature("openapi")["enabled"] is False
    response = client.delete("/api/features/overrides")
    assert response.status_code == 200
    assert response.json()["removed"] == 2
    assert _feature("jira")["enabled"] is False
    assert _feature("jira")["source"] == "default"
    assert _feature("openapi")["enabled"] is True
    # Resetting again is a no-op.
    assert client.delete("/api/features/overrides").json()["removed"] == 0


def test_unknown_feature_still_404():
    assert client.post("/api/features/nope",
                       json={"enabled": True}).status_code == 404


def test_toggle_change_is_audited():
    client.post("/api/features/figma", json={"enabled": True})
    entries = client.get("/api/audit").json()["entries"]
    assert any(entry["method"] == "POST"
               and entry["path"] == "/api/features/figma"
               and entry["status"] == 200 for entry in entries)


def test_disabled_skill_leaves_catalogue_and_pipeline():
    names = {s["name"] for s in client.get("/api/agent/skills").json()["skills"]}
    assert "openapi_testing" in names
    assert "flaky_analysis" in names
    client.post("/api/features/openapi", json={"enabled": False})
    client.post("/api/features/analytics", json={"enabled": False})
    names = {s["name"] for s in client.get("/api/agent/skills").json()["skills"]}
    assert "openapi_testing" not in names
    assert "flaky_analysis" not in names
