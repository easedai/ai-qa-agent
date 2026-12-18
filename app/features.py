"""Feature toggles for optional capabilities and integrations.

Every integration sits behind a toggle so it can be shipped dark, enabled
per environment, and switched off instantly without a code change.

Resolution order (highest first):
1. Persisted override set through ``POST /api/features/{name}`` (stored
   in the SQLite ``settings`` table, so UI toggle changes survive a
   restart; ADR-0020). Ignored in deployed mode
   (``QA_AGENT_ENV=production``), where toggles are env-only (ADR-0016):
   in production the environment wins and any persisted override saved
   earlier is not applied (it is still reported, as ``persisted_override``,
   so operators can see it).
2. Environment variable ``FEATURE_<NAME>`` (``true``/``false``).
3. The built-in default below.

``DELETE /api/features/overrides`` clears every persisted override,
returning all toggles to env/default resolution.

External integrations default to **off**: enabling one is an explicit
decision, and credentials are still required before it can be used.
"""

from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path


@dataclass(frozen=True)
class Feature:
    name: str
    title: str
    description: str
    default: bool
    group: str = "core"

    @property
    def env_var(self) -> str:
        return f"FEATURE_{self.name.upper()}"


FEATURES: dict[str, Feature] = {
    feature.name: feature
    for feature in [
        Feature("playwright", "Playwright",
                "Playwright spec generation skill and the e2e test suite.", True, "core"),
        Feature("github_actions", "GitHub Actions",
                "CI workflow (Python tests, optional Playwright and Slack jobs).", True, "core"),
        Feature("jira", "Jira",
                "Import a Jira issue as a requirement for the QA agent.", False, "integrations"),
        Feature("azure_devops", "Azure DevOps",
                "Import an Azure DevOps work item as a requirement.", False, "integrations"),
        Feature("slack", "Slack",
                "Send QA agent summaries and CI alerts to Slack.", False, "integrations"),
        Feature("figma", "Figma",
                "Read Figma file structure to inform UI test design.", False, "integrations"),
        Feature("testrail", "TestRail",
                "Push approved test cases to TestRail (add_case).", False, "integrations"),
        Feature("zephyr", "Zephyr Scale",
                "Push approved test cases to Zephyr Scale.", False, "integrations"),
        Feature("xray", "Xray",
                "Push approved test cases to Xray (test import).", False, "integrations"),
        Feature("llm_openai", "LLM: OpenAI",
                "OpenAI / OpenAI-compatible LLM provider.", True, "llm_providers"),
        Feature("llm_anthropic", "LLM: Anthropic Claude",
                "Anthropic Claude LLM provider.", False, "llm_providers"),
        Feature("llm_azure_foundry", "LLM: Microsoft Foundry",
                "Microsoft Foundry / Azure OpenAI LLM provider.", False, "llm_providers"),
        Feature("llm_bedrock", "LLM: Amazon Bedrock",
                "Amazon Bedrock LLM provider.", False, "llm_providers"),
        Feature("llm_github_models", "LLM: GitHub Models",
                "GitHub Models inference API (GitHub token, models:read).", False, "llm_providers"),
        Feature("persistence", "Persistence",
                "Save projects, runs and test cases to SQLite with an "
                "edit/approve review workflow.", True, "core"),
        Feature("openapi", "OpenAPI input",
                "Generate API test cases + Playwright API suite from an "
                "OpenAPI 3.x JSON spec.", True, "quality_skills"),
        Feature("analytics", "Flaky-test analytics",
                "Ingest Playwright JSON reports; flakiness scoring, "
                "failure clusters and pass-rate trends.", True, "quality_skills"),
        Feature("accessibility", "Accessibility testing",
                "WCAG/axe-core accessibility skill and e2e @a11y spec.", True, "quality_skills"),
        Feature("visual_regression", "Visual regression",
                "Playwright screenshot visual-regression skill/spec.", True, "quality_skills"),
        Feature("k6", "Performance testing (k6)",
                "k6 load-test script generation skill.", True, "quality_skills"),
        Feature("auth", "API-key authentication",
                "Require X-API-Key (QA_AGENT_API_KEY) on API routes; "
                "health and the static shell stay public. Off by "
                "default for the zero-config local demo.", False, "platform_security"),
        Feature("rate_limit", "Rate limiting",
                "Per-client-IP request limit on API routes "
                "(QA_AGENT_RATE_LIMIT per window). In-memory, "
                "single-instance.", False, "platform_security"),
        Feature("audit_log", "Audit log",
                "Record mutating API actions (no bodies/secrets) to "
                "SQLite with bounded retention; GET /api/audit.", True, "platform_security"),
        Feature("metrics", "Metrics",
                "In-memory request counters at GET /api/metrics "
                "(single-instance).", True, "platform_security"),
        Feature("security_headers", "Security headers",
                "X-Content-Type-Options, X-Frame-Options and "
                "Referrer-Policy response headers.", True, "platform_security"),
        Feature("profile", "User profile",
                "Local user profile (name, role, designation, timezone) "
                "used for reviewer/executed-by defaults and timestamp "
                "display. Single-user, stored in SQLite.", True, "core"),
        Feature("astryx_frontend", "Astryx frontend",
                "Serve the React + Astryx design-system frontend "
                "(frontend/dist) instead of the vanilla frontend.", True, "core"),
    ]
}

# Logical groups for the Settings UI, in display order. Every feature
# belongs to exactly one group; the frontends render one section per
# group from this metadata (exposed additively via GET /api/features).
FEATURE_GROUPS: list[dict] = [
    {"name": "core", "title": "Core",
     "description": "The app itself: frontend, storage, automation and CI."},
    {"name": "llm_providers", "title": "LLM providers",
     "description": "Optional AI providers for generation. With none "
                    "configured, the offline engine is used."},
    {"name": "integrations", "title": "Integrations",
     "description": "External tools. Off by default; enabling one also "
                    "needs its credentials in environment variables."},
    {"name": "quality_skills", "title": "Quality skills",
     "description": "Specialist QA skills the agent can run."},
    {"name": "platform_security", "title": "Platform & security",
     "description": "Authentication, rate limiting, audit, metrics and "
                    "response hardening for deployed instances."},
]

# Persisted overrides (ADR-0020). Stored in the same SQLite database as
# app.storage (QA_AGENT_DB_PATH / DATABASE_URL / data/ai_qa_agent.db) in
# a ``settings`` key/value table, created migration-safely. Values are
# cached per database path; the cache is refreshed on every write through
# this module. A database that cannot be read/written never breaks toggle
# resolution - it just falls back to env/default.
_persisted_cache: dict[str, bool] | None = None
_persisted_cache_path: str | None = None


def _db_path() -> Path:
    explicit = os.getenv("QA_AGENT_DB_PATH", "").strip()
    if explicit:
        return Path(explicit)
    database_url = os.getenv("DATABASE_URL", "").strip()
    if database_url:
        path = database_url
        for prefix in ("sqlite:////", "sqlite:///", "sqlite://"):
            if path.startswith(prefix):
                path = path[len(prefix):]
                if prefix == "sqlite:////":
                    path = "/" + path
                break
        return Path(path)
    return Path(__file__).parent.parent / "data" / "ai_qa_agent.db"


def _connect() -> sqlite3.Connection:
    path = _db_path()
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.execute(
        "CREATE TABLE IF NOT EXISTS settings ("
        "key TEXT PRIMARY KEY, value TEXT NOT NULL, "
        "updated_at TEXT NOT NULL DEFAULT '')")
    return connection


def _setting_key(name: str) -> str:
    return f"feature:{name}"


def persisted_overrides() -> dict[str, bool]:
    """All persisted toggle overrides (name -> enabled), cached per DB."""
    global _persisted_cache, _persisted_cache_path
    path = str(_db_path())
    if _persisted_cache is not None and _persisted_cache_path == path:
        return dict(_persisted_cache)
    overrides: dict[str, bool] = {}
    try:
        with _connect() as connection:
            rows = connection.execute(
                "SELECT key, value FROM settings WHERE key LIKE 'feature:%'"
            ).fetchall()
        for key, value in rows:
            name = key.split(":", 1)[1]
            parsed = _parse_bool(value)
            if name in FEATURES and parsed is not None:
                overrides[name] = parsed
    except (sqlite3.Error, OSError):
        overrides = {}
    _persisted_cache = overrides
    _persisted_cache_path = path
    return dict(overrides)


def reload_persisted_overrides() -> None:
    """Drop the in-memory cache (simulates a process restart in tests)."""
    global _persisted_cache, _persisted_cache_path
    _persisted_cache = None
    _persisted_cache_path = None


def _parse_bool(value: str) -> bool | None:
    lowered = value.strip().lower()
    if lowered in ("1", "true", "yes", "on"):
        return True
    if lowered in ("0", "false", "no", "off"):
        return False
    return None


def deployed_mode() -> bool:
    """True when QA_AGENT_ENV=production (aliases prod/deployed)."""
    return os.getenv("QA_AGENT_ENV", "local").strip().lower() in (
        "production", "prod", "deployed")


def _env_value(name: str) -> bool | None:
    env_value = os.getenv(FEATURES[name].env_var)
    return _parse_bool(env_value) if env_value is not None else None


def resolution_source(name: str) -> str:
    """Where the effective value comes from: persisted | env | default."""
    if name not in FEATURES:
        raise ValueError(f"Unknown feature: {name}. Available: {', '.join(sorted(FEATURES))}")
    if not deployed_mode() and name in persisted_overrides():
        return "persisted"
    if _env_value(name) is not None:
        return "env"
    return "default"


def is_enabled(name: str) -> bool:
    if name not in FEATURES:
        raise ValueError(f"Unknown feature: {name}. Available: {', '.join(sorted(FEATURES))}")
    overrides = persisted_overrides()
    if name in overrides and not deployed_mode():
        return overrides[name]
    env_value = _env_value(name)
    if env_value is not None:
        return env_value
    return FEATURES[name].default


def set_runtime_override(name: str, enabled: bool) -> bool:
    """Persist a toggle override (survives restart; ADR-0020).

    The historical name is kept for callers; the override is now durable.
    In deployed mode it is stored but not applied (env wins) - the API
    layer refuses the write there with 403.
    """
    if name not in FEATURES:
        raise ValueError(f"Unknown feature: {name}. Available: {', '.join(sorted(FEATURES))}")
    now = datetime.now(UTC).isoformat(timespec="seconds")
    with _connect() as connection:
        connection.execute(
            "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
            "updated_at = excluded.updated_at",
            (_setting_key(name), "true" if enabled else "false", now))
    reload_persisted_overrides()
    return enabled


def clear_runtime_overrides() -> int:
    """Delete every persisted override; returns how many were removed."""
    try:
        with _connect() as connection:
            cursor = connection.execute(
                "DELETE FROM settings WHERE key LIKE 'feature:%'")
            removed = cursor.rowcount
    except (sqlite3.Error, OSError):
        removed = 0
    reload_persisted_overrides()
    return removed


def feature_status() -> list[dict]:
    overrides = persisted_overrides()
    return [
        {
            "name": feature.name,
            "title": feature.title,
            "description": feature.description,
            "group": feature.group,
            "enabled": is_enabled(feature.name),
            "env_var": feature.env_var,
            "default": feature.default,
            # Backwards-compatible alias of persisted_override.
            "runtime_override": overrides.get(feature.name),
            "persisted_override": overrides.get(feature.name),
            "source": resolution_source(feature.name),
            "locked": deployed_mode(),
        }
        for feature in FEATURES.values()
    ]
