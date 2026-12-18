"""Multi-source inputs + execution tracking helpers (ADR-0018).

Sources (Jira issue, Azure DevOps work item, Figma file) are fetched via
the toggled integration clients, previewed in the UI, then attached to a
generation request as normalised dicts::

    {"type": "jira"|"azure_devops"|"figma", "id": "PROJ-123",
     "title": ..., "requirement": ..., "acceptance_criteria": ...,
     "context": ..., "frames": [...], "texts": [...], "url": ...}

This module merges them with the manual requirement into labelled
context blocks for the generator, derives honest deterministic
traceability per case type, and builds bug links from configured
(saved or environment) base URLs (never from request data).
"""

from __future__ import annotations

import re

from .integration_settings import get_setting

SOURCE_TYPES = ("jira", "azure_devops", "figma")
SOURCE_LABELS = {"jira": "JIRA", "azure_devops": "AZURE", "figma": "FIGMA"}
EXECUTION_STATUSES = ("not_run", "pass", "fail", "blocked", "skipped")
EXECUTION_LABELS = {
    "not_run": "Not Run", "pass": "Pass", "fail": "Fail",
    "blocked": "Blocked", "skipped": "Skipped",
}

_FIGMA_URL = re.compile(
    r"figma\.com/(?:file|design|proto|board)/([A-Za-z0-9]+)", re.I)
_JIRA_KEY = re.compile(r"^[A-Za-z][A-Za-z0-9_]*-\d+$")


def parse_figma_key(value: str) -> str:
    """Accept a raw Figma file key or any figma.com file/design URL."""
    text = (value or "").strip()
    match = _FIGMA_URL.search(text)
    if match:
        return match.group(1)
    return text.split("?")[0].strip("/").split("/")[-1]


def source_ref(source: dict) -> str:
    label = SOURCE_LABELS.get(str(source.get("type", "")).lower(), "SOURCE")
    return f"{label}:{source.get('id', '')}".rstrip(":")


def normalise_sources(sources: list[dict] | None) -> list[dict]:
    """Keep only well-formed sources, capped, with string fields."""
    normalised = []
    for source in (sources or [])[:10]:
        if not isinstance(source, dict):
            continue
        stype = str(source.get("type") or source.get("source") or "").lower()
        if stype not in SOURCE_TYPES:
            continue
        normalised.append({
            "type": stype,
            "id": str(source.get("id", ""))[:120],
            "title": str(source.get("title") or source.get("feature")
                         or source.get("name") or "")[:300],
            "requirement": str(source.get("requirement", ""))[:8000],
            "acceptance_criteria": str(
                source.get("acceptance_criteria", ""))[:8000],
            "context": str(source.get("context", ""))[:8000],
            "frames": [str(f)[:200] for f in (source.get("frames") or [])][:50],
            "texts": [str(t)[:200] for t in (source.get("texts") or [])][:100],
            "url": str(source.get("url", ""))[:500],
        })
    return normalised


def combine_inputs(feature: str, requirement: str, criteria: str,
                   sources: list[dict]) -> tuple[str, str, str]:
    """Merge manual input + sources into (feature, requirement, criteria).

    Each source becomes a labelled block so the generator (demo keyword
    rules or LLM prompt) sees where every fact came from.
    """
    blocks = []
    if requirement.strip():
        blocks.append(requirement.strip())
    criteria_lines = [criteria.strip()] if criteria.strip() else []
    for source in sources:
        ref = source_ref(source)
        parts = [f"[{ref}] {source['title']}".strip()]
        if source["requirement"]:
            parts.append(source["requirement"])
        if source["frames"]:
            parts.append("Design frames: " + ", ".join(source["frames"]))
        if source["texts"]:
            parts.append("Design text (labels/buttons/errors): "
                         + " | ".join(source["texts"]))
        if source["context"]:
            parts.append(source["context"])
        blocks.append("\n".join(parts))
        if source["acceptance_criteria"]:
            criteria_lines.append(source["acceptance_criteria"])
        if not feature.strip() and source["title"]:
            feature = source["title"][:120]
    return feature.strip(), "\n\n".join(blocks), "\n".join(criteria_lines)


def traceability_for(case_type: str, sources: list[dict]) -> list[str]:
    """Deterministic, honest source mapping per case type.

    UI/accessibility cases trace to Figma design sources when present;
    everything else traces to the story sources (Jira/Azure). With no
    matching source the case traces to all attached sources.
    """
    if not sources:
        return []
    design = [source_ref(s) for s in sources if s["type"] == "figma"]
    story = [source_ref(s) for s in sources if s["type"] != "figma"]
    if case_type in ("ui", "accessibility"):
        return design or story
    return story or design


def bug_url(bug_id: str) -> str:
    """Link a bug id using configured env base URLs, else '' (plain text).

    Jira-style keys link to ``{JIRA_BASE_URL}/browse/{key}``; purely
    numeric ids link to the Azure DevOps work item when org/project are
    configured. No URL is ever built from request-supplied hosts.
    """
    value = (bug_id or "").strip()
    if not value:
        return ""
    if _JIRA_KEY.match(value):
        base = get_setting("JIRA_BASE_URL").rstrip("/")
        return f"{base}/browse/{value.upper()}" if base else ""
    if value.isdigit():
        org = get_setting("AZURE_DEVOPS_ORG").strip()
        project = get_setting("AZURE_DEVOPS_PROJECT").strip()
        if org and project:
            return (f"https://dev.azure.com/{org}/{project}"
                    f"/_workitems/edit/{value}")
    return ""


def execution_summary(test_cases: list[dict]) -> dict:
    """Pass/fail/blocked/not-run counts + pass % of executed cases."""
    counts = {status: 0 for status in EXECUTION_STATUSES}
    for case in test_cases or []:
        status = str(case.get("execution_status") or "not_run").lower()
        counts[status if status in counts else "not_run"] += 1
    executed = counts["pass"] + counts["fail"] + counts["blocked"]
    return {
        **counts,
        "total": sum(counts.values()),
        "executed": executed,
        "pass_rate": round(counts["pass"] * 100 / executed) if executed else None,
    }
