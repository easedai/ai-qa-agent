"""Feature toggles for optional capabilities and integrations.

Every integration sits behind a toggle so it can be shipped dark, enabled
per environment, and switched off instantly without a code change.

Resolution order (highest first):
1. Runtime override set through ``POST /api/features/{name}`` (in-memory,
   for local/demo use; resets on restart). Ignored in deployed mode
   (``QA_AGENT_ENV=production``), where toggles are env-only (ADR-0016).
2. Environment variable ``FEATURE_<NAME>`` (``true``/``false``).
3. The built-in default below.

External integrations default to **off**: enabling one is an explicit
decision, and credentials are still required before it can be used.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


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

_runtime_overrides: dict[str, bool] = {}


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


def is_enabled(name: str) -> bool:
    if name not in FEATURES:
        raise ValueError(f"Unknown feature: {name}. Available: {', '.join(sorted(FEATURES))}")
    if name in _runtime_overrides and not deployed_mode():
        return _runtime_overrides[name]
    env_value = os.getenv(FEATURES[name].env_var)
    if env_value is not None:
        parsed = _parse_bool(env_value)
        if parsed is not None:
            return parsed
    return FEATURES[name].default


def set_runtime_override(name: str, enabled: bool) -> bool:
    if name not in FEATURES:
        raise ValueError(f"Unknown feature: {name}. Available: {', '.join(sorted(FEATURES))}")
    _runtime_overrides[name] = enabled
    return enabled


def clear_runtime_overrides() -> None:
    _runtime_overrides.clear()


def feature_status() -> list[dict]:
    return [
        {
            "name": feature.name,
            "title": feature.title,
            "description": feature.description,
            "group": feature.group,
            "enabled": is_enabled(feature.name),
            "env_var": feature.env_var,
            "default": feature.default,
            "runtime_override": _runtime_overrides.get(feature.name),
            "locked": deployed_mode(),
        }
        for feature in FEATURES.values()
    ]
