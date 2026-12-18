"""Bundle D production hardening (ADR-0016)."""

import pytest
from fastapi.testclient import TestClient

from app import hardening
from app.features import clear_runtime_overrides, is_enabled, set_runtime_override
from app.main import app

client = TestClient(app)
KEY = "test-secret-key"


@pytest.fixture(autouse=True)
def reset_hardening(monkeypatch):
    for name in ("FEATURE_AUTH", "FEATURE_RATE_LIMIT", "FEATURE_AUDIT_LOG",
                 "FEATURE_METRICS", "FEATURE_SECURITY_HEADERS",
                 "QA_AGENT_API_KEY", "QA_AGENT_ENV",
                 "QA_AGENT_RATE_LIMIT", "QA_AGENT_RATE_LIMIT_WINDOW_SECONDS",
                 "QA_AGENT_AUDIT_LOG_MAX_ENTRIES"):
        monkeypatch.delenv(name, raising=False)
    clear_runtime_overrides()
    hardening.reset_metrics()
    hardening.reset_rate_limits()
    yield
    clear_runtime_overrides()
    hardening.reset_metrics()
    hardening.reset_rate_limits()


def test_auth_defaults_off_zero_config():
    assert is_enabled("auth") is False
    assert client.get("/api/features").status_code == 200
    health = client.get("/api/health").json()
    assert health["auth_enabled"] is False
    assert health["deployed"] is False
    assert health["environment"] == "local"


def test_auth_on_requires_key_and_health_stays_public(monkeypatch):
    monkeypatch.setenv("FEATURE_AUTH", "true")
    monkeypatch.setenv("QA_AGENT_API_KEY", KEY)
    assert client.get("/api/health").status_code == 200
    assert client.get("/").status_code == 200
    assert client.get("/api/features").status_code == 401
    wrong = client.get("/api/features", headers={"X-API-Key": "nope"})
    assert wrong.status_code == 401
    assert KEY not in wrong.text
    ok = client.get("/api/features", headers={"X-API-Key": KEY})
    assert ok.status_code == 200
    assert KEY not in ok.text


def test_auth_on_without_key_fails_closed(monkeypatch):
    monkeypatch.setenv("FEATURE_AUTH", "true")
    response = client.get("/api/features")
    assert response.status_code == 503
    assert "QA_AGENT_API_KEY" in response.json()["detail"]
    assert client.get("/api/health").status_code == 200


def test_rate_limit_429_with_retry_after(monkeypatch):
    monkeypatch.setenv("FEATURE_RATE_LIMIT", "true")
    monkeypatch.setenv("QA_AGENT_RATE_LIMIT", "3")
    monkeypatch.setenv("QA_AGENT_RATE_LIMIT_WINDOW_SECONDS", "60")
    for _ in range(3):
        assert client.get("/api/features").status_code == 200
    limited = client.get("/api/features")
    assert limited.status_code == 429
    assert int(limited.headers["Retry-After"]) >= 1
    # Health probes are exempt.
    assert client.get("/api/health").status_code == 200


def test_production_locks_runtime_toggles(monkeypatch):
    set_runtime_override("slack", True)
    monkeypatch.setenv("QA_AGENT_ENV", "production")
    # Runtime override is ignored in deployed mode; env/default wins.
    assert is_enabled("slack") is False
    response = client.post("/api/features/slack", json={"enabled": True})
    assert response.status_code == 403
    assert "environment" in response.json()["detail"]
    features = client.get("/api/features").json()
    assert features["locked"] is True
    assert features["deployed"] is True
    assert all(f["locked"] for f in features["features"])
    health = client.get("/api/health").json()
    assert health["environment"] == "production"
    assert health["deployed"] is True


def test_local_toggle_still_works():
    response = client.post("/api/features/slack", json={"enabled": True})
    assert response.status_code == 200
    assert response.json() == {"name": "slack", "enabled": True,
                               "source": "persisted", "persisted": True}


def test_audit_log_records_mutations_without_secrets(monkeypatch):
    monkeypatch.setenv("FEATURE_AUTH", "true")
    monkeypatch.setenv("QA_AGENT_API_KEY", KEY)
    headers = {"X-API-Key": KEY}
    created = client.post("/api/projects", headers=headers,
                          json={"name": "Audit project"})
    assert created.status_code == 201
    rejected = client.post("/api/projects", json={"name": "Nope project"})
    assert rejected.status_code == 401
    # Audit endpoint itself is protected when auth is on.
    assert client.get("/api/audit").status_code == 401
    entries = client.get("/api/audit", headers=headers).json()["entries"]
    paths = [(e["method"], e["path"], e["status"], e["auth_outcome"])
             for e in entries]
    assert ("POST", "/api/projects", 201, "ok") in paths
    assert ("POST", "/api/projects", 401, "rejected") in paths
    assert KEY not in str(entries)
    assert all("body" not in e for e in entries)


def test_audit_log_toggle_off():
    set_runtime_override("audit_log", False)
    assert client.get("/api/audit").status_code == 403


def test_audit_retention_bounded(monkeypatch):
    monkeypatch.setenv("QA_AGENT_AUDIT_LOG_MAX_ENTRIES", "2")
    for i in range(4):
        client.post("/api/projects", json={"name": f"Project {i}"})
    entries = client.get("/api/audit?limit=100").json()["entries"]
    assert len(entries) == 2


def test_metrics_endpoint_and_toggle():
    client.get("/api/health")
    client.get("/api/features")
    client.get("/api/nope")
    metrics = client.get("/api/metrics").json()
    assert metrics["uptime_seconds"] >= 0
    assert metrics["requests_total"] >= 3
    assert metrics["by_status"]["200"] >= 2
    assert metrics["by_status"]["404"] >= 1
    assert "/api/health" in metrics["by_path_group"]
    assert metrics["error_rate"] == 0.0
    set_runtime_override("metrics", False)
    assert client.get("/api/metrics").status_code == 403


def test_security_headers_present_and_toggleable():
    response = client.get("/api/health")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    set_runtime_override("security_headers", False)
    response = client.get("/api/health")
    assert "X-Frame-Options" not in response.headers
