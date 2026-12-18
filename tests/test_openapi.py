"""Bundle B: OpenAPI input + API test generation."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.agent.skills import SKILLS, AgentContext
from app.features import set_runtime_override
from app.main import app
from app.openapi import OpenAPIError, generate_from_openapi, parse_spec

client = TestClient(app)
SAMPLE = json.loads(
    (Path(__file__).parent.parent / "examples" / "sample_openapi.json")
    .read_text())


def test_generate_cases_per_operation():
    result = generate_from_openapi(SAMPLE)
    assert result["api_title"] == "Users API"
    assert len(result["operations"]) == 5
    titles = [case["title"] for case in result["test_cases"]]
    # Happy path, auth, not-found, idempotency, pagination, validation.
    assert any("GET /users — happy path" in title for title in titles)
    assert any("unauthenticated" in title for title in titles)
    assert any("insufficient permissions" in title for title in titles)
    assert any("unknown id returns not found" in title for title in titles)
    assert any("PUT is idempotent" in title for title in titles)
    assert any("DELETE is idempotent" in title for title in titles)
    assert any("pagination" in title for title in titles)
    assert any("missing required body field 'email'" in title for title in titles)
    assert any("malformed JSON" in title for title in titles)
    assert any("error shape" in title for title in titles)
    assert all("api" in case["tags"] for case in result["test_cases"])
    assert result["coverage"]["operations"] == 5


def test_playwright_api_suite_artefact():
    result = generate_from_openapi(SAMPLE)
    playwright = result["playwright"]
    code = playwright["code"]
    assert "request.get" in code and "request.post" in code
    assert "API_BASE_URL" in code and "API_TOKEN" in code
    assert "@api @smoke" in code and "@api @regression" in code
    assert "uniqueEmail()" in code  # data independence
    assert "Bearer ${token}" in code
    assert "playwright.api.config.ts" in playwright["files"]


def test_parse_spec_rejects_yaml_and_v2():
    with pytest.raises(OpenAPIError, match="YAML"):
        parse_spec("openapi: 3.0.0\npaths: {}")
    with pytest.raises(OpenAPIError, match="3.x"):
        parse_spec({"swagger": "2.0", "paths": {"/x": {}}})
    with pytest.raises(OpenAPIError, match="no paths"):
        parse_spec({"openapi": "3.0.0", "paths": {}})


def test_endpoint_accepts_object_and_string_and_persists():
    response = client.post("/api/openapi/generate", json={"spec": SAMPLE})
    assert response.status_code == 200
    data = response.json()
    assert data["test_cases"] and data["run_id"] is not None
    assert data["test_cases"][0]["db_id"]  # enriched by persistence
    run = client.get(f"/api/runs/{data['run_id']}").json()
    assert run["kind"] == "openapi"

    response = client.post("/api/openapi/generate",
                           json={"spec": json.dumps(SAMPLE), "max_cases": 5})
    assert response.status_code == 200
    assert len(response.json()["test_cases"]) == 5


def test_endpoint_toggle_off_returns_403():
    set_runtime_override("openapi", False)
    response = client.post("/api/openapi/generate", json={"spec": SAMPLE})
    assert response.status_code == 403
    assert "FEATURE_OPENAPI" in response.json()["detail"]


def test_endpoint_invalid_spec_returns_422():
    response = client.post("/api/openapi/generate",
                           json={"spec": "openapi: 3.0.0"})
    assert response.status_code == 422
    assert "YAML" in response.json()["detail"]


def test_openapi_skill_with_and_without_spec():
    assert "openapi_testing" in SKILLS
    ctx = AgentContext(feature="Users", requirement="x", openapi_spec=SAMPLE)
    result = SKILLS["openapi_testing"].run(ctx)
    assert result.artefacts["test_cases"]
    assert result.artefacts["playwright"]["code"]

    ctx = AgentContext(feature="Users", requirement="x")
    result = SKILLS["openapi_testing"].run(ctx)
    assert "No OpenAPI spec" in result.summary


def test_agent_run_accepts_openapi_spec():
    response = client.post("/api/agent/run", json={
        "feature": "Users API",
        "requirement": "Users API contract tests from the OpenAPI spec.",
        "skills": ["openapi_testing"],
        "openapi_spec": SAMPLE,
        "engine": "demo",
    })
    assert response.status_code == 200
    results = {r["skill"]: r for r in response.json()["skill_results"]}
    assert results["openapi_testing"]["artefacts"]["operations"]
