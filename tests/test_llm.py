import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.features import clear_runtime_overrides, set_runtime_override
from app.llm import (
    AnthropicProvider,
    AzureFoundryProvider,
    BedrockProvider,
    GitHubModelsProvider,
    OpenAICompatibleProvider,
    provider_status,
    selected_provider_name,
)
from app.main import app

client = TestClient(app)

LLM_ENV = (
    "AI_PROVIDER", "AI_API_KEY", "AI_BASE_URL", "AI_MODEL",
    "ANTHROPIC_API_KEY", "ANTHROPIC_MODEL",
    "AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY", "AZURE_OPENAI_DEPLOYMENT",
    "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN",
    "AWS_REGION", "BEDROCK_MODEL_ID",
    "FEATURE_LLM_OPENAI", "FEATURE_LLM_ANTHROPIC",
    "FEATURE_LLM_AZURE_FOUNDRY", "FEATURE_LLM_BEDROCK", "FEATURE_LLM_GITHUB_MODELS",
    "GITHUB_MODELS_TOKEN", "GITHUB_TOKEN", "GITHUB_MODEL",
)

PAYLOAD = {"test_cases": [{"title": "Valid login", "type": "functional",
                           "priority": "High", "preconditions": "Registered user",
                           "steps": ["Log in"], "test_data": "Valid credentials",
                           "expected_result": "Dashboard shown", "tags": ["login"]}],
           "risks_and_gaps": []}


@pytest.fixture(autouse=True)
def clean_llm_env(monkeypatch):
    clear_runtime_overrides()
    for name in LLM_ENV:
        monkeypatch.delenv(name, raising=False)
    yield
    clear_runtime_overrides()


def test_no_provider_configured_by_default():
    assert selected_provider_name() is None
    status = {p["name"]: p for p in provider_status()}
    assert status["openai"]["enabled"] is True
    assert status["anthropic"]["enabled"] is False
    assert status["azure"]["enabled"] is False
    assert status["bedrock"]["enabled"] is False
    assert status["github"]["enabled"] is False
    assert not any(p["configured"] for p in status.values())


def test_openai_provider(monkeypatch):
    monkeypatch.setenv("AI_API_KEY", "sk-test")
    monkeypatch.setenv("AI_MODEL", "gpt-test")
    assert selected_provider_name() == "openai"

    def handler(request):
        assert request.headers["authorization"] == "Bearer sk-test"
        assert str(request.url).endswith("/chat/completions")
        return httpx.Response(200, json={"choices": [
            {"message": {"content": json.dumps(PAYLOAD)}}]})

    result = OpenAICompatibleProvider(
        transport=httpx.MockTransport(handler)).generate_json("prompt")
    assert result.provider == "openai"
    assert result.model == "gpt-test"
    assert result.data["test_cases"][0]["title"] == "Valid login"


def test_anthropic_claude_provider(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-test")
    # Toggle off by default: not selected until enabled.
    assert selected_provider_name() is None
    set_runtime_override("llm_anthropic", True)
    assert selected_provider_name() == "anthropic"

    def handler(request):
        assert request.headers["x-api-key"] == "sk-ant-test"
        assert request.headers["anthropic-version"]
        body = json.loads(request.content)
        assert body["model"] == "claude-test"
        return httpx.Response(200, json={"content": [
            {"type": "text", "text": "```json\n" + json.dumps(PAYLOAD) + "\n```"}]})

    result = AnthropicProvider(
        transport=httpx.MockTransport(handler)).generate_json("prompt")
    assert result.provider == "anthropic"
    assert result.data["test_cases"]


def test_azure_foundry_provider(monkeypatch):
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://example.openai.azure.com")
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "azure-key")
    monkeypatch.setenv("AZURE_OPENAI_DEPLOYMENT", "gpt-deployment")
    monkeypatch.setenv("AI_PROVIDER", "foundry")  # alias
    set_runtime_override("llm_azure_foundry", True)
    assert selected_provider_name() == "azure"

    def handler(request):
        assert request.headers["api-key"] == "azure-key"
        assert "/openai/deployments/gpt-deployment/chat/completions" in str(request.url)
        assert "api-version=" in str(request.url)
        return httpx.Response(200, json={"choices": [
            {"message": {"content": json.dumps(PAYLOAD)}}]})

    result = AzureFoundryProvider(
        transport=httpx.MockTransport(handler)).generate_json("prompt")
    assert result.provider == "azure"
    assert result.model == "gpt-deployment"


def test_bedrock_provider_signs_request(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIDEXAMPLE")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "secret")
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    monkeypatch.setenv("BEDROCK_MODEL_ID", "anthropic.claude-test-v1:0")
    monkeypatch.setenv("AI_PROVIDER", "bedrock")
    set_runtime_override("llm_bedrock", True)
    assert selected_provider_name() == "bedrock"

    def handler(request):
        auth = request.headers["authorization"]
        assert auth.startswith("AWS4-HMAC-SHA256 Credential=AKIDEXAMPLE/")
        assert "/us-east-1/bedrock/aws4_request" in auth
        assert "Signature=" in auth
        assert "bedrock-runtime.us-east-1.amazonaws.com" in str(request.url)
        assert "/converse" in str(request.url)
        return httpx.Response(200, json={"output": {"message": {"content": [
            {"text": json.dumps(PAYLOAD)}]}}})

    result = BedrockProvider(
        transport=httpx.MockTransport(handler)).generate_json("prompt")
    assert result.provider == "bedrock"
    assert result.data["test_cases"]


def test_provider_toggle_blocks_selection(monkeypatch):
    monkeypatch.setenv("AI_API_KEY", "sk-test")
    set_runtime_override("llm_openai", False)
    assert selected_provider_name() is None


def test_llm_providers_endpoint():
    response = client.get("/api/llm/providers")
    assert response.status_code == 200
    data = response.json()
    assert {p["name"] for p in data["providers"]} == {
        "openai", "anthropic", "azure", "bedrock", "github"}
    assert data["selected"] is None
    health = client.get("/api/health").json()
    assert health["llm_provider"] is None
    assert health["engine"] == "demo"


def test_github_models_provider(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "github_pat_test")
    monkeypatch.setenv("GITHUB_MODEL", "openai/gpt-4o-mini")
    monkeypatch.setenv("AI_PROVIDER", "copilot")  # alias -> GitHub Models
    assert selected_provider_name() is None  # toggle off by default
    set_runtime_override("llm_github_models", True)
    assert selected_provider_name() == "github"

    def handler(request):
        assert request.headers["authorization"] == "Bearer github_pat_test"
        assert str(request.url) == "https://models.github.ai/inference/chat/completions"
        body = json.loads(request.content)
        assert body["model"] == "openai/gpt-4o-mini"
        return httpx.Response(200, json={"choices": [
            {"message": {"content": json.dumps(PAYLOAD)}}]})

    result = GitHubModelsProvider(
        transport=httpx.MockTransport(handler)).generate_json("prompt")
    assert result.provider == "github"
    assert result.data["test_cases"]
