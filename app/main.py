"""FastAPI application: JSON API + static frontend.

Run locally:
    uvicorn app.main:app --reload
Then open http://127.0.0.1:8000
"""

from __future__ import annotations

import csv
import io
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .agent import QAAgent, list_skills
from .generator import TEST_TYPES, generate

STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI(
    title="AI Test-Case Generator",
    description="Turn requirements and acceptance criteria into structured, exportable test cases.",
    version="1.1.0",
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


@app.get("/api/health")
def health() -> dict:
    return {
        "status": "ok",
        "llm_configured": bool(os.getenv("AI_API_KEY")),
        "engine": "llm" if os.getenv("AI_API_KEY") else "demo",
        "test_types": list(TEST_TYPES),
    }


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
    try:
        result = QAAgent().run(
            feature=payload.feature.strip(),
            requirement=payload.requirement.strip(),
            acceptance_criteria=payload.acceptance_criteria.strip(),
            goal=payload.goal.strip(),
            test_types=payload.test_types,
            max_cases=payload.max_cases,
            engine=payload.engine,
            requested_skills=payload.skills,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return result.to_dict()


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
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
