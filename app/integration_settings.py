"""Saved integration / LLM-provider settings (credentials from the UI).

Registry of every external integration and LLM provider, mapping each
configurable field to the environment variable the clients already used
(``app.integrations.clients`` / ``app.llm``). Values saved through
``PUT /api/integration-settings/{name}`` persist in the SQLite
``settings`` table (same database as :mod:`app.storage`, key prefix
``integration:``) and win over the environment:

    resolution: saved value -> environment variable -> caller default

Secrets are never returned: status payloads carry only
``configured``/``source`` for secret fields, with ``value`` blank.
Non-secret fields return their effective (saved or env) value so a
settings form can pre-fill them. Saving is locked in deployed mode
(``QA_AGENT_ENV=production``) at the API layer, like feature toggles;
there credentials are managed through the environment.

Note: saved values (including secrets) are stored in the local SQLite
database in plain text, like the rest of this single-user app's data.
The database file is gitignored; protect it like a ``.env`` file.
"""

from __future__ import annotations

import base64
import os
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import quote

import httpx

from . import storage
from .features import deployed_mode, is_enabled

_KEY_PREFIX = "integration:"
_MAX_VALUE_LENGTH = 4096
_PING_TIMEOUT = 5.0


class UnknownIntegration(ValueError):
    """Raised for an integration name that is not in the registry."""


class UnknownField(ValueError):
    """Raised for a field key that does not belong to the integration."""


@dataclass(frozen=True)
class SettingField:
    key: str  # environment variable name
    label: str
    secret: bool = False
    placeholder: str = ""
    required: bool = False


@dataclass(frozen=True)
class IntegrationDef:
    name: str  # matches the feature-toggle name in app.features
    label: str
    fields: tuple[SettingField, ...]
    # Env vars that must all resolve for `configured`. Integrations with
    # alternatives (Slack, GitHub Models) override via _missing_for().
    required: tuple[str, ...] = ()


def _field(key: str, label: str, *, secret: bool = False,
           placeholder: str = "", required: bool = False) -> SettingField:
    return SettingField(key=key, label=label, secret=secret,
                        placeholder=placeholder, required=required)


INTEGRATIONS: dict[str, IntegrationDef] = {
    definition.name: definition
    for definition in [
        IntegrationDef(
            "jira", "Jira",
            fields=(
                _field("JIRA_BASE_URL", "Base URL", required=True,
                       placeholder="https://your-domain.atlassian.net"),
                _field("JIRA_EMAIL", "Email", required=True,
                       placeholder="you@example.com"),
                _field("JIRA_API_TOKEN", "API token", secret=True,
                       required=True, placeholder="Atlassian API token"),
                _field("JIRA_ACCEPTANCE_CRITERIA_FIELD",
                       "Acceptance criteria field (optional)",
                       placeholder="customfield_10020"),
            ),
            required=("JIRA_BASE_URL", "JIRA_EMAIL", "JIRA_API_TOKEN"),
        ),
        IntegrationDef(
            "azure_devops", "Azure DevOps",
            fields=(
                _field("AZURE_DEVOPS_ORG", "Organisation", required=True,
                       placeholder="your-organisation"),
                _field("AZURE_DEVOPS_PROJECT", "Project", required=True,
                       placeholder="Your Project"),
                _field("AZURE_DEVOPS_PAT", "Personal access token",
                       secret=True, required=True,
                       placeholder="Azure DevOps PAT"),
            ),
            required=("AZURE_DEVOPS_ORG", "AZURE_DEVOPS_PROJECT",
                      "AZURE_DEVOPS_PAT"),
        ),
        IntegrationDef(
            "slack", "Slack",
            fields=(
                _field("SLACK_WEBHOOK_URL", "Incoming webhook URL",
                       secret=True,
                       placeholder="https://hooks.slack.com/services/..."),
                _field("SLACK_BOT_TOKEN", "Bot token", secret=True,
                       placeholder="xoxb-..."),
                _field("SLACK_CHANNEL", "Channel", placeholder="#qa-alerts"),
            ),
            # Webhook, or bot token + channel (see _missing_for).
            required=(),
        ),
        IntegrationDef(
            "figma", "Figma",
            fields=(
                _field("FIGMA_ACCESS_TOKEN", "Access token", secret=True,
                       required=True, placeholder="figd_..."),
            ),
            required=("FIGMA_ACCESS_TOKEN",),
        ),
        IntegrationDef(
            "testrail", "TestRail",
            fields=(
                _field("TESTRAIL_BASE_URL", "Base URL", required=True,
                       placeholder="https://your-domain.testrail.io"),
                _field("TESTRAIL_EMAIL", "Email", required=True,
                       placeholder="you@example.com"),
                _field("TESTRAIL_API_KEY", "API key", secret=True,
                       required=True, placeholder="TestRail API key"),
                _field("TESTRAIL_PROJECT_ID", "Project ID", required=True,
                       placeholder="1"),
                _field("TESTRAIL_SECTION_ID", "Section ID (optional)",
                       placeholder="Leave blank to use the first section"),
            ),
            required=("TESTRAIL_BASE_URL", "TESTRAIL_EMAIL",
                      "TESTRAIL_API_KEY", "TESTRAIL_PROJECT_ID"),
        ),
        IntegrationDef(
            "zephyr", "Zephyr Scale",
            fields=(
                _field("ZEPHYR_BASE_URL", "Base URL", required=True,
                       placeholder="https://api.zephyrscale.smartbear.com/v2"),
                _field("ZEPHYR_API_TOKEN", "API token", secret=True,
                       required=True, placeholder="Zephyr Scale API token"),
                _field("ZEPHYR_PROJECT_KEY", "Project key", required=True,
                       placeholder="PROJ"),
            ),
            required=("ZEPHYR_BASE_URL", "ZEPHYR_API_TOKEN",
                      "ZEPHYR_PROJECT_KEY"),
        ),
        IntegrationDef(
            "xray", "Xray",
            fields=(
                _field("XRAY_BASE_URL", "Base URL", required=True,
                       placeholder="https://xray.cloud.getxray.app"),
                _field("XRAY_CLIENT_ID", "Client ID", required=True,
                       placeholder="Xray API client ID"),
                _field("XRAY_CLIENT_SECRET", "Client secret", secret=True,
                       required=True, placeholder="Xray API client secret"),
                _field("XRAY_PROJECT_KEY", "Project key", required=True,
                       placeholder="PROJ"),
            ),
            required=("XRAY_BASE_URL", "XRAY_CLIENT_ID",
                      "XRAY_CLIENT_SECRET", "XRAY_PROJECT_KEY"),
        ),
        IntegrationDef(
            "llm_openai", "LLM: OpenAI",
            fields=(
                _field("AI_API_KEY", "API key", secret=True, required=True,
                       placeholder="sk-..."),
                _field("AI_BASE_URL", "Base URL",
                       placeholder="https://api.openai.com/v1"),
                _field("AI_MODEL", "Model", placeholder="gpt-4o-mini"),
            ),
            required=("AI_API_KEY",),
        ),
        IntegrationDef(
            "llm_anthropic", "LLM: Anthropic Claude",
            fields=(
                _field("ANTHROPIC_API_KEY", "API key", secret=True,
                       required=True, placeholder="sk-ant-..."),
                _field("ANTHROPIC_MODEL", "Model",
                       placeholder="claude-sonnet-4-5"),
                _field("ANTHROPIC_BASE_URL", "Base URL",
                       placeholder="https://api.anthropic.com"),
                _field("ANTHROPIC_VERSION", "API version",
                       placeholder="2023-06-01"),
            ),
            required=("ANTHROPIC_API_KEY",),
        ),
        IntegrationDef(
            "llm_azure_foundry", "LLM: Microsoft Foundry",
            fields=(
                _field("AZURE_OPENAI_ENDPOINT", "Endpoint", required=True,
                       placeholder="https://your-resource.openai.azure.com"),
                _field("AZURE_OPENAI_API_KEY", "API key", secret=True,
                       required=True, placeholder="Azure OpenAI API key"),
                _field("AZURE_OPENAI_DEPLOYMENT", "Deployment",
                       required=True, placeholder="your-deployment"),
                _field("AZURE_OPENAI_API_VERSION", "API version",
                       placeholder="2024-10-21"),
            ),
            required=("AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY",
                      "AZURE_OPENAI_DEPLOYMENT"),
        ),
        IntegrationDef(
            "llm_bedrock", "LLM: Amazon Bedrock",
            fields=(
                _field("AWS_ACCESS_KEY_ID", "Access key ID", required=True,
                       placeholder="AKIA..."),
                _field("AWS_SECRET_ACCESS_KEY", "Secret access key",
                       secret=True, required=True,
                       placeholder="AWS secret access key"),
                _field("AWS_SESSION_TOKEN", "Session token (optional)",
                       secret=True, placeholder="Temporary session token"),
                _field("AWS_REGION", "Region", required=True,
                       placeholder="us-east-1"),
                _field("BEDROCK_MODEL_ID", "Model ID", required=True,
                       placeholder="anthropic.claude-..."),
            ),
            required=("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY",
                      "AWS_REGION", "BEDROCK_MODEL_ID"),
        ),
        IntegrationDef(
            "llm_github_models", "LLM: GitHub Models",
            fields=(
                _field("GITHUB_MODELS_TOKEN", "GitHub token (models:read)",
                       secret=True, placeholder="github_pat_..."),
                _field("GITHUB_TOKEN", "GitHub token (fallback)",
                       secret=True, placeholder="Used if the token above is unset"),
                _field("GITHUB_MODEL", "Model",
                       placeholder="openai/gpt-4o-mini"),
                _field("GITHUB_MODELS_ENDPOINT", "Endpoint",
                       placeholder="https://models.github.ai/inference/chat/completions"),
            ),
            # GITHUB_MODELS_TOKEN or GITHUB_TOKEN (see _missing_for).
            required=(),
        ),
    ]
}

# Saved values cached per database path (same approach as the feature
# toggle overrides in app.features); refreshed on every write here.
_saved_cache: dict[str, str] | None = None
_saved_cache_path: str | None = None


def _saved_values() -> dict[str, str]:
    """All saved integration values (env-var name -> value), cached."""
    global _saved_cache, _saved_cache_path
    path = str(storage.db_path())
    if _saved_cache is not None and _saved_cache_path == path:
        return dict(_saved_cache)
    values: dict[str, str] = {}
    try:
        with storage._connect() as connection:
            rows = connection.execute(
                "SELECT key, value FROM settings WHERE key LIKE ?",
                (f"{_KEY_PREFIX}%",)).fetchall()
    except (sqlite3.Error, OSError):
        # An unreadable database must never break credential
        # resolution - fall back to the environment, uncached.
        return {}
    for row in rows:
        env_name = row["key"][len(_KEY_PREFIX):]
        if env_name and row["value"]:
            values[env_name] = row["value"]
    _saved_cache = values
    _saved_cache_path = path
    return dict(values)


def reload_saved_settings() -> None:
    """Drop the in-memory cache (simulates a process restart in tests)."""
    global _saved_cache, _saved_cache_path
    _saved_cache = None
    _saved_cache_path = None


def get_setting(env_name: str, default: str = "") -> str:
    """Resolve one setting: saved value -> env var -> ``default``."""
    saved = _saved_values().get(env_name, "").strip()
    if saved:
        return saved
    env_value = os.getenv(env_name, "").strip()
    if env_value:
        return env_value
    return default


def _definition(name: str) -> IntegrationDef:
    try:
        return INTEGRATIONS[name]
    except KeyError:
        raise UnknownIntegration(
            f"Unknown integration: {name}. "
            f"Available: {', '.join(INTEGRATIONS)}") from None


def missing_fields(name: str) -> list[str]:
    """Required env vars that do not resolve, by name (never values)."""
    definition = _definition(name)
    if name == "slack":
        if get_setting("SLACK_WEBHOOK_URL"):
            return []
        if get_setting("SLACK_BOT_TOKEN") and get_setting("SLACK_CHANNEL"):
            return []
        if get_setting("SLACK_BOT_TOKEN"):
            return ["SLACK_CHANNEL (or SLACK_WEBHOOK_URL)"]
        if get_setting("SLACK_CHANNEL"):
            return ["SLACK_BOT_TOKEN (or SLACK_WEBHOOK_URL)"]
        return ["SLACK_WEBHOOK_URL (or SLACK_BOT_TOKEN + SLACK_CHANNEL)"]
    if name == "llm_github_models":
        if get_setting("GITHUB_MODELS_TOKEN") or get_setting("GITHUB_TOKEN"):
            return []
        return ["GITHUB_MODELS_TOKEN (or GITHUB_TOKEN)"]
    return [env_name for env_name in definition.required
            if not get_setting(env_name)]


def is_configured(name: str) -> bool:
    return not missing_fields(name)


def _field_status(field: SettingField, saved: dict[str, str]) -> dict:
    if saved.get(field.key, "").strip():
        source, value = "saved", saved[field.key].strip()
    elif os.getenv(field.key, "").strip():
        source, value = "env", os.getenv(field.key, "").strip()
    else:
        source, value = "none", ""
    return {
        "key": field.key,
        "label": field.label,
        "secret": field.secret,
        "required": field.required,
        "placeholder": field.placeholder,
        "configured": source != "none",
        "source": source,
        # Secrets are never returned, only their configured/source state.
        "value": "" if field.secret else value,
    }


def integration_status(name: str) -> dict:
    """Status for one integration. Never contains secret values."""
    definition = _definition(name)
    saved = _saved_values()
    return {
        "name": definition.name,
        "label": definition.label,
        "enabled": is_enabled(definition.name),
        "configured": is_configured(definition.name),
        "locked": deployed_mode(),
        "fields": [_field_status(field, saved)
                   for field in definition.fields],
    }


def all_integration_status() -> list[dict]:
    return [integration_status(name) for name in INTEGRATIONS]


def save_settings(name: str, fields: dict[str, str] | None = None,
                  clear: list[str] | None = None) -> dict:
    """Persist field values for one integration; returns its status.

    ``fields`` maps env-var names to new values. A blank secret keeps
    the current saved value (so a form can submit untouched secret
    inputs); a blank non-secret removes the saved value, falling back
    to the environment. ``clear`` explicitly removes saved values.
    When a key is in both, the ``fields`` value wins.
    """
    definition = _definition(name)
    fields = fields or {}
    clear = clear or []
    known = {field.key: field for field in definition.fields}
    unknown = sorted({*fields, *clear} - set(known))
    if unknown:
        raise UnknownField(
            f"Unknown field(s) for {name}: {', '.join(unknown)}. "
            f"Available: {', '.join(known)}")
    for key, value in fields.items():
        if len(str(value)) > _MAX_VALUE_LENGTH:
            raise UnknownField(
                f"Value for {key} is too long "
                f"(max {_MAX_VALUE_LENGTH} characters).")

    now = datetime.now(UTC).isoformat(timespec="seconds")
    with storage._connect() as connection:
        for key in clear:
            connection.execute(
                "DELETE FROM settings WHERE key = ?",
                (f"{_KEY_PREFIX}{key}",))
        for key, raw_value in fields.items():
            value = str(raw_value).strip()
            if not value:
                if known[key].secret:
                    continue  # blank secret = keep current saved value
                connection.execute(
                    "DELETE FROM settings WHERE key = ?",
                    (f"{_KEY_PREFIX}{key}",))
                continue
            connection.execute(
                "INSERT INTO settings (key, value, updated_at) "
                "VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
                "updated_at = excluded.updated_at",
                (f"{_KEY_PREFIX}{key}", value, now))
    reload_saved_settings()
    return integration_status(name)


# ---------------------------------------------------------------------------
# Connection test ("ping"): one cheap authenticated request where feasible.
# Patchable for tests: monkeypatch app.integration_settings.ping_integration
# (the API layer calls it through this module), or pass an httpx transport.
# Details never contain secrets, headers, response bodies or URLs (a Slack
# webhook URL is itself a secret).
# ---------------------------------------------------------------------------

def _basic_auth(user: str, password: str) -> str:
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    return f"Basic {token}"


def _ping_request(name: str) -> tuple[str, str, dict, dict | None] | None:
    """(method, url, headers, json) for the ping, or None for
    presence-only checks (Slack webhook)."""
    get = get_setting
    if name == "jira":
        return ("GET", f"{get('JIRA_BASE_URL').rstrip('/')}/rest/api/3/myself",
                {"Authorization": _basic_auth(get("JIRA_EMAIL"),
                                              get("JIRA_API_TOKEN")),
                 "Accept": "application/json"}, None)
    if name == "azure_devops":
        org = quote(get("AZURE_DEVOPS_ORG"), safe="")
        return ("GET",
                f"https://dev.azure.com/{org}/_apis/projects?api-version=7.1",
                {"Authorization": _basic_auth("", get("AZURE_DEVOPS_PAT")),
                 "Accept": "application/json"}, None)
    if name == "slack":
        if get("SLACK_BOT_TOKEN"):
            return ("POST", "https://slack.com/api/auth.test",
                    {"Authorization": f"Bearer {get('SLACK_BOT_TOKEN')}"},
                    None)
        return None  # webhook: presence only, never send a message
    if name == "figma":
        return ("GET", "https://api.figma.com/v1/me",
                {"X-Figma-Token": get("FIGMA_ACCESS_TOKEN")}, None)
    if name == "testrail":
        return ("GET",
                f"{get('TESTRAIL_BASE_URL').rstrip('/')}"
                "/index.php?/api/v2/get_projects",
                {"Authorization": _basic_auth(get("TESTRAIL_EMAIL"),
                                              get("TESTRAIL_API_KEY")),
                 "Accept": "application/json"}, None)
    if name == "zephyr":
        return ("GET", f"{get('ZEPHYR_BASE_URL').rstrip('/')}/projects",
                {"Authorization": f"Bearer {get('ZEPHYR_API_TOKEN')}",
                 "Accept": "application/json"}, None)
    if name == "xray":
        return ("POST",
                f"{get('XRAY_BASE_URL').rstrip('/')}/api/v2/authenticate",
                {"Content-Type": "application/json"},
                {"client_id": get("XRAY_CLIENT_ID"),
                 "client_secret": get("XRAY_CLIENT_SECRET")})
    if name == "llm_openai":
        base = get("AI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        return ("GET", f"{base}/models",
                {"Authorization": f"Bearer {get('AI_API_KEY')}"}, None)
    if name == "llm_anthropic":
        base = get("ANTHROPIC_BASE_URL",
                   "https://api.anthropic.com").rstrip("/")
        return ("GET", f"{base}/v1/models",
                {"x-api-key": get("ANTHROPIC_API_KEY"),
                 "anthropic-version": get("ANTHROPIC_VERSION", "2023-06-01")},
                None)
    if name == "llm_azure_foundry":
        endpoint = get("AZURE_OPENAI_ENDPOINT").rstrip("/")
        version = get("AZURE_OPENAI_API_VERSION", "2024-10-21")
        return ("GET", f"{endpoint}/openai/models?api-version={version}",
                {"api-key": get("AZURE_OPENAI_API_KEY")}, None)
    if name == "llm_bedrock":
        # Signed ListFoundationModels on the Bedrock control plane,
        # reusing the provider's SigV4 signer (lazy import: app.llm
        # imports this module).
        from .llm import _sigv4_headers

        region = get("AWS_REGION")
        url = f"https://bedrock.{region}.amazonaws.com/foundation-models"
        headers = _sigv4_headers(
            method="GET", url=url, body=b"", region=region,
            service="bedrock", access_key=get("AWS_ACCESS_KEY_ID"),
            secret_key=get("AWS_SECRET_ACCESS_KEY"),
            session_token=get("AWS_SESSION_TOKEN") or None)
        return ("GET", url, headers, None)
    if name == "llm_github_models":
        token = get("GITHUB_MODELS_TOKEN") or get("GITHUB_TOKEN")
        return ("GET", "https://models.github.ai/catalog/models",
                {"Authorization": f"Bearer {token}",
                 "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28"}, None)
    raise UnknownIntegration(f"Unknown integration: {name}")


def ping_integration(name: str,
                     transport: httpx.BaseTransport | None = None) -> dict:
    """Lightweight connection test. Returns ``{ok, detail}`` only.

    Assumes the caller checked enabled/configured. Network and HTTP
    failures are reported as ``ok: False`` with a sanitized detail
    (status code or exception type - never headers, bodies or URLs).
    """
    definition = _definition(name)
    request = _ping_request(name)
    if request is None:
        return {"ok": True,
                "detail": f"{definition.label} webhook is configured "
                          "(presence only; no message was sent)."}
    method, url, headers, payload = request
    try:
        with httpx.Client(transport=transport,
                          timeout=_PING_TIMEOUT) as client:
            response = client.request(method, url, headers=headers,
                                      json=payload)
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        return {"ok": False,
                "detail": f"{definition.label} connection failed "
                          f"({type(exc).__name__}). Check the configured "
                          "base URL / endpoint and network access."}
    if name == "slack":
        # Slack reports auth failures as HTTP 200 with {"ok": false}.
        try:
            body = response.json()
        except ValueError:
            body = {}
        if response.is_success and body.get("ok"):
            return {"ok": True, "detail": "Slack auth.test succeeded."}
        error = str(body.get("error", "")).strip()
        safe_error = "".join(ch for ch in error
                             if ch.isalnum() or ch == "_")[:64]
        detail = f"Slack auth.test failed (HTTP {response.status_code}"
        detail += f", error: {safe_error})." if safe_error else ")."
        return {"ok": False, "detail": detail}
    if response.is_success:
        if name == "xray" and not response.text.strip().strip('"'):
            return {"ok": False,
                    "detail": "Xray authentication returned no token."}
        return {"ok": True,
                "detail": f"{definition.label} responded "
                          f"HTTP {response.status_code}."}
    return {"ok": False,
            "detail": f"{definition.label} responded "
                      f"HTTP {response.status_code}. Check the saved "
                      "credentials and permissions."}
