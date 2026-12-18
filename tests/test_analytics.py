"""Flaky-test analytics: ingest, scoring, clusters, trends, toggle."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import analytics
from app.agent.orchestrator import QAAgent
from app.agent.skills import SKILLS, AgentContext
from app.features import set_runtime_override
from app.main import app

client = TestClient(app)
SAMPLE = json.loads(
    (Path(__file__).parent.parent / "examples"
     / "sample_playwright_report.json").read_text())


def ingest_sample(label="ci-1"):
    response = client.post("/api/analytics/ingest",
                           json={"report": SAMPLE, "run_label": label})
    assert response.status_code == 201, response.text
    return response.json()


def test_ingest_sample_report():
    result = ingest_sample()
    assert result["ingested"] == 4
    assert result["by_status"] == {
        "flaky": 1, "passed": 1, "failed": 1, "skipped": 1}
    summary = client.get("/api/analytics/summary").json()
    assert summary["total_results"] == 4
    assert summary["distinct_tests"] == 4
    assert summary["pass_rate"] == pytest.approx(33.3)
    assert summary["flaky"] == 1


def test_ingest_rejects_non_report():
    response = client.post("/api/analytics/ingest", json={"report": {"x": 1}})
    assert response.status_code == 422


def test_flaky_scoring_and_quarantine():
    for label in ("ci-1", "ci-2", "ci-3"):
        ingest_sample(label)
    data = client.get("/api/analytics/flaky").json()
    assert data["quarantine_threshold"] == analytics.QUARANTINE_THRESHOLD
    top = data["tests"][0]
    assert top["test_id"] == "login-valid"
    assert top["flaky"] == 3 and top["runs"] == 3
    assert top["flakiness_score"] == 100
    assert top["quarantine_recommended"] is True
    # Consistently failing is not flaky.
    assert all(t["test_id"] != "checkout-total" for t in data["tests"])


def test_failed_after_pass_counts_as_flaky():
    report = {"suites": [{"file": "a.spec.ts", "specs": [{
        "id": "t1", "title": "sometimes", "file": "a.spec.ts",
        "tests": [{"projectName": "chromium", "status": "expected",
                   "results": [{"status": "passed", "duration": 10,
                                "retry": 0}]}]}]}]}
    client.post("/api/analytics/ingest", json={"report": report})
    report["suites"][0]["specs"][0]["tests"][0] = {
        "projectName": "chromium", "status": "unexpected",
        "results": [{"status": "failed", "duration": 10, "retry": 0,
                     "error": {"message": "waiting for locator('.x')"}}]}
    client.post("/api/analytics/ingest", json={"report": report})
    tests = client.get("/api/analytics/flaky").json()["tests"]
    assert tests and tests[0]["failed_after_pass"] == 1
    assert tests[0]["transitions"] == 1
    assert tests[0]["flakiness_score"] > 0


def test_failure_clusters_and_trends():
    ingest_sample("ci-1")
    ingest_sample("ci-2")
    clusters = client.get("/api/analytics/failures").json()["clusters"]
    categories = {cluster["category"]: cluster["count"]
                  for cluster in clusters}
    assert categories["locator"] == 2
    assert categories["assertion/product"] == 2
    trends = client.get("/api/analytics/trends").json()
    labels = {item["run_label"]: item for item in trends["by_run_label"]}
    assert labels["ci-1"]["total"] == 4
    assert trends["by_day"] and trends["by_day"][0]["pass_rate"] is not None


def test_toggle_off_returns_403():
    set_runtime_override("analytics", False)
    assert client.get("/api/analytics/summary").status_code == 403
    assert client.post("/api/analytics/ingest",
                       json={"report": SAMPLE}).status_code == 403


def test_flaky_analysis_skill_and_hints():
    assert "flaky_analysis" in SKILLS
    empty = SKILLS["flaky_analysis"].run(
        AgentContext(feature="Login", requirement="x"))
    assert "No Playwright results" in empty.summary
    ingest_sample()
    ingest_sample("ci-2")
    result = SKILLS["flaky_analysis"].run(
        AgentContext(feature="Login", requirement="x"))
    assert result.artefacts["summary"]["total_results"] == 8
    assert result.artefacts["flaky_tests"]
    plan = QAAgent().plan("Show flaky analytics and quarantine candidates")
    assert "flaky_analysis" in plan
