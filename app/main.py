"""FastAPI application: JSON API + static frontend.

Run locally:
    uvicorn app.main:app --reload
Then open http://127.0.0.1:8000
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .agent import QAAgent, list_skills
from .features import feature_status, is_enabled, set_runtime_override
from .generator import TEST_TYPES, generate
from .integrations import INTEGRATION_CLIENTS, IntegrationNotConfigured
from .llm import provider_status, selected_provider_name

STATIC_DIR = Path(__file__).parent / "static"
ASTRYX_DIST_DIR = Path(__file__).parent.parent / "frontend" / "dist"

app = FastAPI(
    title="AI QA Agent",
    description="QA agent with reusable skills: turn requirements into reviewed "
                "test cases, coverage analysis and Playwright automation.",
    version="1.2.0",
)


class GenerateRequest(BaseModel):
    feature: str = Field(..., min_length=2, max_length=120, examples=["User login"])
    requirement: str = Field(..., min_length=10, max_length=8000)
    acceptance_criteria: str = Field(default="", max_length=8000)
    test_types: list[str] = Field(default_factory=lambda: list(TEST_TYPES))
    max_cases: int = Field(default=20, ge=1, le=50)
    engine: str = Field(default="auto", pattern="^(auto|demo|llm)$")


class ExportRequest(BaseModel):
    format: str = Field(..., pattern="^(csv|markdown|json)$")
    feature: str = "Test cases"
    test_cases: list[dict]


class AgentRunRequest(GenerateRequest):
    goal: str = Field(
        default="Generate reviewed test cases with coverage analysis and Playwright automation",
        max_length=500,
    )
    skills: list[str] | None = Field(
        default=None,
        description="Explicit skill pipeline; omit to let the agent plan from the goal.",
    )
    failure_log: str = Field(
        default="",
        max_length=100_000,
        description="Optional Playwright failure output for the "
                    "failure_analysis and playwright_healer skills.",
    )
    code_under_review: str = Field(
        default="",
        max_length=100_000,
        description="Optional test/source code for the review skills; "
                    "defaults to reviewing the generated Playwright suite.",
    )


@app.get("/api/health")
def health() -> dict:
    provider = selected_provider_name()
    return {
        "status": "ok",
        "llm_configured": provider is not None,
        "llm_provider": provider,
        "engine": "llm" if provider else "demo",
        "test_types": list(TEST_TYPES),
    }


@app.get("/api/llm/providers")
def llm_providers() -> dict:
    """LLM provider status: toggle, configured, selected. No secrets."""
    return {"providers": provider_status(), "selected": selected_provider_name()}


@app.post("/api/generate")
def generate_test_cases(payload: GenerateRequest) -> dict:
    result = generate(
        feature=payload.feature.strip(),
        requirement=payload.requirement.strip(),
        criteria_text=payload.acceptance_criteria.strip(),
        test_types=payload.test_types,
        max_cases=payload.max_cases,
        engine=payload.engine,
    )
    return result.to_dict()


@app.get("/api/agent/skills")
def agent_skills() -> dict:
    """Catalogue of QA skills the agent can plan and run."""
    return {"skills": list_skills()}


@app.post("/api/agent/run")
def run_agent(payload: AgentRunRequest) -> dict:
    """Run the QA agent: plan skills, execute them, return trace + artefacts."""
    skills = payload.skills
    if not is_enabled("playwright"):
        # Feature toggle: the Playwright skill is removed from the pipeline.
        skills = [s for s in (skills or QAAgent().plan(payload.goal))
                  if s != "playwright_generation"]
    try:
        result = QAAgent().run(
            feature=payload.feature.strip(),
            requirement=payload.requirement.strip(),
            acceptance_criteria=payload.acceptance_criteria.strip(),
            goal=payload.goal.strip(),
            test_types=payload.test_types,
            max_cases=payload.max_cases,
            engine=payload.engine,
            code_under_review=payload.code_under_review,
            failure_log=payload.failure_log,
            requested_skills=skills,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return result.to_dict()


# ---------------------------------------------------------------------------
# Feature toggles and integrations
# ---------------------------------------------------------------------------

class FeatureToggleRequest(BaseModel):
    enabled: bool


class JiraImportRequest(BaseModel):
    issue_key: str = Field(..., pattern=r"^[A-Za-z][A-Za-z0-9_]*-\d+$", examples=["QA-123"])


class AzureImportRequest(BaseModel):
    work_item_id: int = Field(..., gt=0)


class SlackNotifyRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=3000)


class FigmaFileRequest(BaseModel):
    file_key: str = Field(..., min_length=5, max_length=100)


@app.get("/api/features")
def features() -> dict:
    """All feature toggles with their current state."""
    return {"features": feature_status()}


@app.post("/api/features/{name}")
def toggle_feature(name: str, payload: FeatureToggleRequest) -> dict:
    """Runtime toggle override (in-memory; use env vars for persistence)."""
    try:
        set_runtime_override(name, payload.enabled)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"name": name, "enabled": is_enabled(name)}


@app.get("/api/integrations")
def integrations() -> dict:
    """Integration status: toggle state + whether credentials are configured.

    Credential values are never returned.
    """
    return {"integrations": [
        {
            "name": name,
            "enabled": is_enabled(name),
            "configured": client.configured(),
            "toggle_env_var": f"FEATURE_{name.upper()}",
        }
        for name, client in INTEGRATION_CLIENTS.items()
    ]}


def _integration_client(name: str):
    if not is_enabled(name):
        raise HTTPException(
            status_code=403,
            detail=f"The {name} integration is disabled. "
                   f"Enable it with FEATURE_{name.upper()}=true or POST /api/features/{name}.",
        )
    try:
        return INTEGRATION_CLIENTS[name]()
    except IntegrationNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/integrations/jira/import")
def jira_import(payload: JiraImportRequest) -> dict:
    return _integration_client("jira").import_issue(payload.issue_key.upper())


@app.post("/api/integrations/azure-devops/import")
def azure_import(payload: AzureImportRequest) -> dict:
    return _integration_client("azure_devops").import_work_item(payload.work_item_id)


@app.post("/api/integrations/slack/notify")
def slack_notify(payload: SlackNotifyRequest) -> dict:
    return _integration_client("slack").notify(payload.message)


@app.post("/api/integrations/figma/file")
def figma_file(payload: FigmaFileRequest) -> dict:
    return _integration_client("figma").file_summary(payload.file_key)


@app.post("/api/export")
def export_test_cases(payload: ExportRequest) -> PlainTextResponse:
    """Server-side export, so the same formatting is available to API clients."""
    cases = payload.test_cases
    if payload.format == "json":
        import json

        return PlainTextResponse(json.dumps(cases, indent=2), media_type="application/json")

    if payload.format == "csv":
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["ID", "Title", "Type", "Priority", "Preconditions",
                         "Steps", "Test Data", "Expected Result", "Tags"])
        for c in cases:
            writer.writerow([
                c.get("id", ""), c.get("title", ""), c.get("type", ""), c.get("priority", ""),
                c.get("preconditions", ""), " | ".join(c.get("steps", [])),
                c.get("test_data", ""), c.get("expected_result", ""),
                ", ".join(c.get("tags", [])),
            ])
        return PlainTextResponse(buffer.getvalue(), media_type="text/csv")

    lines = [f"# Test cases: {payload.feature}", ""]
    for c in cases:
        lines += [
            f"## {c.get('id', '')} - {c.get('title', '')}",
            f"- **Type:** {c.get('type', '')}  |  **Priority:** {c.get('priority', '')}",
            f"- **Preconditions:** {c.get('preconditions', '')}",
            "- **Steps:**",
            *[f"  {i}. {step}" for i, step in enumerate(c.get("steps", []), 1)],
            f"- **Test data:** {c.get('test_data', '')}",
            f"- **Expected result:** {c.get('expected_result', '')}",
            "",
        ]
    return PlainTextResponse("\n".join(lines), media_type="text/markdown")


@app.get("/")
def index() -> FileResponse:
    """Astryx frontend when built and toggled on; vanilla otherwise."""
    astryx_index = ASTRYX_DIST_DIR / "index.html"
    if is_enabled("astryx_frontend") and astryx_index.exists():
        return FileResponse(astryx_index)
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
if ASTRYX_DIST_DIR.exists():
    app.mount("/assets", StaticFiles(directory=ASTRYX_DIST_DIR / "assets"),
              name="astryx-assets")
