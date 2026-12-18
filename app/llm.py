"""Multi-provider LLM layer.

Providers (each behind a feature toggle in ``app.features``):

===========  ==========================  =====================================
Provider     Toggle                      Credentials (environment only)
===========  ==========================  =====================================
openai       FEATURE_LLM_OPENAI          AI_API_KEY (+ AI_BASE_URL, AI_MODEL)
anthropic    FEATURE_LLM_ANTHROPIC       ANTHROPIC_API_KEY (+ ANTHROPIC_MODEL)
azure        FEATURE_LLM_AZURE_FOUNDRY   AZURE_OPENAI_ENDPOINT,
             (Microsoft Foundry /        AZURE_OPENAI_API_KEY,
              Azure OpenAI)              AZURE_OPENAI_DEPLOYMENT
bedrock      FEATURE_LLM_BEDROCK         AWS_ACCESS_KEY_ID,
             (Amazon Bedrock)            AWS_SECRET_ACCESS_KEY, AWS_REGION,
                                         BEDROCK_MODEL_ID
===========  ==========================  =====================================

Selection: ``AI_PROVIDER`` (openai | anthropic | azure | bedrock | auto).
In auto mode the first enabled + configured provider wins, in the order
above. Every provider returns parsed JSON for the same prompt, so the
generator does not care which one answered. Any provider failure falls
back to the offline engine in ``app.generator``.

No provider SDKs are required: Anthropic and Azure are plain HTTPS JSON
APIs, and Bedrock uses the Converse API with SigV4 signing implemented
with the standard library.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import quote

import httpx

from .features import is_enabled
from .integration_settings import get_setting

PROVIDER_FEATURES = {
    "openai": "llm_openai",
    "anthropic": "llm_anthropic",
    "azure": "llm_azure_foundry",
    "bedrock": "llm_bedrock",
    "github": "llm_github_models",
}

PROVIDER_TITLES = {
    "openai": "OpenAI (or OpenAI-compatible)",
    "anthropic": "Anthropic Claude",
    "azure": "Microsoft Foundry / Azure OpenAI",
    "bedrock": "Amazon Bedrock",
    "github": "GitHub Models (Copilot-adjacent)",
}


@dataclass
class LLMResponse:
    provider: str
    model: str
    data: dict


def _missing(*names: str) -> list[str]:
    return [name for name in names if not get_setting(name)]


class BaseProvider:
    name = "base"
    required_env: tuple[str, ...] = ()

    def __init__(self, transport: httpx.BaseTransport | None = None):
        self._client = httpx.Client(transport=transport, timeout=60)

    @classmethod
    def configured(cls) -> bool:
        return not _missing(*cls.required_env)

    @property
    def model(self) -> str:  # pragma: no cover - overridden
        return ""

    def generate_json(self, prompt: str) -> LLMResponse:  # pragma: no cover
        raise NotImplementedError


class OpenAICompatibleProvider(BaseProvider):
    """OpenAI and any OpenAI-compatible chat-completions endpoint."""

    name = "openai"
    required_env = ("AI_API_KEY",)

    @property
    def model(self) -> str:
        return get_setting("AI_MODEL", "gpt-4o-mini")

    def generate_json(self, prompt: str) -> LLMResponse:
        base_url = get_setting("AI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        response = self._client.post(
            f"{base_url}/chat/completions",
            headers={"Authorization": f"Bearer {get_setting('AI_API_KEY')}"},
            json={
                "model": self.model,
                "messages": [{"role": "user", "content": prompt}],
                "response_format": {"type": "json_object"},
                "temperature": 0.3,
            },
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        return LLMResponse(self.name, self.model, json.loads(content))


class AnthropicProvider(BaseProvider):
    """Anthropic Claude via the Messages API."""

    name = "anthropic"
    required_env = ("ANTHROPIC_API_KEY",)

    @property
    def model(self) -> str:
        return get_setting("ANTHROPIC_MODEL", "claude-sonnet-4-5")

    def generate_json(self, prompt: str) -> LLMResponse:
        base_url = get_setting("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/")
        response = self._client.post(
            f"{base_url}/v1/messages",
            headers={
                "x-api-key": get_setting("ANTHROPIC_API_KEY"),
                "anthropic-version": get_setting("ANTHROPIC_VERSION", "2023-06-01"),
                "content-type": "application/json",
            },
            json={
                "model": self.model,
                "max_tokens": 8192,
                "temperature": 0.3,
                "system": "Respond with valid JSON only. No markdown fences, no commentary.",
                "messages": [{"role": "user", "content": prompt}],
            },
        )
        response.raise_for_status()
        blocks = response.json().get("content", [])
        text = "".join(block.get("text", "") for block in blocks
                       if block.get("type") == "text")
        return LLMResponse(self.name, self.model, _parse_json_text(text))


class AzureFoundryProvider(BaseProvider):
    """Microsoft Foundry / Azure OpenAI deployment chat completions."""

    name = "azure"
    required_env = ("AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY",
                    "AZURE_OPENAI_DEPLOYMENT")

    @property
    def model(self) -> str:
        return get_setting("AZURE_OPENAI_DEPLOYMENT")

    def generate_json(self, prompt: str) -> LLMResponse:
        endpoint = get_setting("AZURE_OPENAI_ENDPOINT").rstrip("/")
        deployment = quote(get_setting("AZURE_OPENAI_DEPLOYMENT"), safe="")
        api_version = get_setting("AZURE_OPENAI_API_VERSION", "2024-10-21")
        response = self._client.post(
            f"{endpoint}/openai/deployments/{deployment}/chat/completions"
            f"?api-version={api_version}",
            headers={"api-key": get_setting("AZURE_OPENAI_API_KEY")},
            json={
                "messages": [{"role": "user", "content": prompt}],
                "response_format": {"type": "json_object"},
                "temperature": 0.3,
            },
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        return LLMResponse(self.name, self.model, json.loads(content))


def _sigv4_headers(*, method: str, url: str, body: bytes, region: str,
                   service: str, access_key: str, secret_key: str,
                   session_token: str = "") -> dict:
    """AWS Signature Version 4 headers (standard library only)."""
    from urllib.parse import urlparse

    parsed = urlparse(url)
    now = datetime.now(UTC)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    payload_hash = hashlib.sha256(body).hexdigest()

    headers = {
        "content-type": "application/json",
        "host": parsed.netloc,
        "x-amz-content-sha256": payload_hash,
        "x-amz-date": amz_date,
    }
    if session_token:
        headers["x-amz-security-token"] = session_token

    signed_headers = ";".join(sorted(headers))
    canonical_headers = "".join(f"{k}:{headers[k].strip()}\n" for k in sorted(headers))
    canonical_request = "\n".join([
        method, parsed.path or "/", parsed.query,
        canonical_headers, signed_headers, payload_hash,
    ])
    scope = f"{date_stamp}/{region}/{service}/aws4_request"
    string_to_sign = "\n".join([
        "AWS4-HMAC-SHA256", amz_date, scope,
        hashlib.sha256(canonical_request.encode()).hexdigest(),
    ])

    def sign(key: bytes, message: str) -> bytes:
        return hmac.new(key, message.encode(), hashlib.sha256).digest()

    k_date = sign(f"AWS4{secret_key}".encode(), date_stamp)
    k_region = sign(k_date, region)
    k_service = sign(k_region, service)
    k_signing = sign(k_service, "aws4_request")
    signature = hmac.new(k_signing, string_to_sign.encode(), hashlib.sha256).hexdigest()

    headers["Authorization"] = (
        f"AWS4-HMAC-SHA256 Credential={access_key}/{scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    return headers


class BedrockProvider(BaseProvider):
    """Amazon Bedrock via the Converse API (SigV4, no boto3 needed)."""

    name = "bedrock"
    required_env = ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY",
                    "AWS_REGION", "BEDROCK_MODEL_ID")

    @property
    def model(self) -> str:
        return get_setting("BEDROCK_MODEL_ID")

    def generate_json(self, prompt: str) -> LLMResponse:
        region = get_setting("AWS_REGION")
        model_id = quote(get_setting("BEDROCK_MODEL_ID"), safe="")
        url = f"https://bedrock-runtime.{region}.amazonaws.com/model/{model_id}/converse"
        body = json.dumps({
            "system": [{"text": "Respond with valid JSON only. "
                                 "No markdown fences, no commentary."}],
            "messages": [{"role": "user", "content": [{"text": prompt}]}],
            "inferenceConfig": {"temperature": 0.3, "maxTokens": 8192},
        }).encode()
        headers = _sigv4_headers(
            method="POST", url=url, body=body, region=region, service="bedrock",
            access_key=get_setting("AWS_ACCESS_KEY_ID"),
            secret_key=get_setting("AWS_SECRET_ACCESS_KEY"),
            session_token=get_setting("AWS_SESSION_TOKEN"),
        )
        response = self._client.post(url, headers=headers, content=body)
        response.raise_for_status()
        blocks = (response.json().get("output", {}).get("message", {})
                  .get("content", []))
        text = "".join(block.get("text", "") for block in blocks)
        return LLMResponse(self.name, self.model, _parse_json_text(text))


def _parse_json_text(text: str) -> dict:
    """Parse JSON from a model reply, tolerating markdown fences."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:]
        cleaned = cleaned.strip()
    return json.loads(cleaned)


class GitHubModelsProvider(BaseProvider):
    """GitHub Models inference API (the API behind GitHub's model catalogue).

    Note: GitHub Copilot itself has no public API for third-party apps;
    GitHub Models is the supported way to call GitHub-hosted models
    (GPT, Claude, Llama, ...) from an application, using a GitHub token
    with the `models: read` permission. In VS Code, Copilot Chat can
    also generate test cases/Playwright scripts interactively - see
    .github/prompts/.
    """

    name = "github"
    required_env = ("GITHUB_MODELS_TOKEN",)

    @classmethod
    def configured(cls) -> bool:
        return bool(get_setting("GITHUB_MODELS_TOKEN") or get_setting("GITHUB_TOKEN"))

    @property
    def model(self) -> str:
        return get_setting("GITHUB_MODEL", "openai/gpt-4o-mini")

    def generate_json(self, prompt: str) -> LLMResponse:
        token = get_setting("GITHUB_MODELS_TOKEN") or get_setting("GITHUB_TOKEN")
        endpoint = get_setting(
            "GITHUB_MODELS_ENDPOINT",
            "https://models.github.ai/inference/chat/completions")
        response = self._client.post(
            endpoint,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            json={
                "model": self.model,
                "messages": [
                    {"role": "system",
                     "content": "Respond with valid JSON only. No markdown fences."},
                    {"role": "user", "content": prompt},
                ],
                "response_format": {"type": "json_object"},
                "temperature": 0.3,
            },
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        return LLMResponse(self.name, self.model, _parse_json_text(content))


PROVIDERS: dict[str, type[BaseProvider]] = {
    "openai": OpenAICompatibleProvider,
    "anthropic": AnthropicProvider,
    "azure": AzureFoundryProvider,
    "bedrock": BedrockProvider,
    "github": GitHubModelsProvider,
}


def provider_status() -> list[dict]:
    """Toggle + configured state per provider. Never returns secrets."""
    selected = selected_provider_name()
    return [
        {
            "name": name,
            "title": PROVIDER_TITLES[name],
            "enabled": is_enabled(PROVIDER_FEATURES[name]),
            "configured": provider.configured(),
            "toggle_env_var": f"FEATURE_{PROVIDER_FEATURES[name].upper()}",
            "selected": name == selected,
        }
        for name, provider in PROVIDERS.items()
    ]


def selected_provider_name() -> str | None:
    """Resolve AI_PROVIDER + toggles + credentials to a provider name."""
    requested = os.getenv("AI_PROVIDER", "auto").strip().lower()
    aliases = {"claude": "anthropic", "foundry": "azure",
               "microsoft_foundry": "azure", "azure_openai": "azure",
               "aws": "bedrock", "amazon_bedrock": "bedrock",
               "github_models": "github", "copilot": "github"}
    requested = aliases.get(requested, requested)
    if requested in PROVIDERS:
        provider = PROVIDERS[requested]
        if is_enabled(PROVIDER_FEATURES[requested]) and provider.configured():
            return requested
        return None
    if requested not in ("auto", ""):
        return None
    for name, provider in PROVIDERS.items():
        if is_enabled(PROVIDER_FEATURES[name]) and provider.configured():
            return name
    return None


def get_provider(transport: httpx.BaseTransport | None = None) -> BaseProvider | None:
    name = selected_provider_name()
    return PROVIDERS[name](transport=transport) if name else None
