# LLM Providers

The QA agent is not tied to one model vendor. Four providers are
supported behind a common interface (`app/llm.py`), each with its own
feature toggle. With no provider enabled and configured, the offline
demo engine is used; if a provider call fails, generation falls back to
the offline engine with a visible warning.

| Provider | `AI_PROVIDER` | Toggle | Default |
|---|---|---|---|
| OpenAI / OpenAI-compatible | `openai` | `FEATURE_LLM_OPENAI` | on |
| Anthropic Claude | `anthropic` (alias `claude`) | `FEATURE_LLM_ANTHROPIC` | off |
| Microsoft Foundry / Azure OpenAI | `azure` (alias `foundry`) | `FEATURE_LLM_AZURE_FOUNDRY` | off |
| Amazon Bedrock | `bedrock` (alias `aws`) | `FEATURE_LLM_BEDROCK` | off |
| GitHub Models | `github` (aliases `github_models`, `copilot`) | `FEATURE_LLM_GITHUB_MODELS` | off |

Selection: set `AI_PROVIDER` to a provider name, or leave it `auto` to
use the first enabled + configured provider in the order above. Check
state at `GET /api/llm/providers` (never returns secrets) or in the
web UI toggles panel. The active provider/model is reported in the
generation result, e.g. `llm:anthropic:claude-sonnet-4-5`.

## OpenAI / OpenAI-compatible

```bash
FEATURE_LLM_OPENAI=true
AI_PROVIDER=openai
AI_API_KEY=sk-...
AI_BASE_URL=https://api.openai.com/v1   # or any compatible endpoint
AI_MODEL=gpt-4o-mini
```

Uses chat completions with JSON response format. Pointing
`AI_BASE_URL` at another compatible gateway (local models, proxies)
works without code changes.

## Anthropic Claude

```bash
FEATURE_LLM_ANTHROPIC=true
AI_PROVIDER=anthropic
ANTHROPIC_API_KEY=sk-ant-...
ANTHROPIC_MODEL=claude-sonnet-4-5
```

Uses the native Messages API (`x-api-key` + `anthropic-version`
headers), not an OpenAI shim, so Claude-specific behaviour is preserved.

## Microsoft Foundry / Azure OpenAI

```bash
FEATURE_LLM_AZURE_FOUNDRY=true
AI_PROVIDER=azure
AZURE_OPENAI_ENDPOINT=https://your-resource.openai.azure.com
AZURE_OPENAI_API_KEY=...
AZURE_OPENAI_DEPLOYMENT=your-deployment-name
AZURE_OPENAI_API_VERSION=2024-10-21
```

Calls the deployment-scoped chat-completions endpoint with the
`api-key` header, as Azure/Foundry requires. The deployment name is
reported as the model.

## Amazon Bedrock

```bash
FEATURE_LLM_BEDROCK=true
AI_PROVIDER=bedrock
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...
AWS_SESSION_TOKEN=          # optional, for temporary credentials
AWS_REGION=us-east-1
BEDROCK_MODEL_ID=anthropic.claude-...   # or another Converse model id
```

Uses the Bedrock Converse API with AWS Signature Version 4 signing
implemented in the standard library — no boto3 dependency. Any
Converse-supported model (Claude, Llama, Nova, …) can be selected by
model id, subject to your AWS account's model access.

## GitHub Models (and Copilot)

GitHub Copilot itself has **no public API** for third-party apps, so an
application cannot call "Copilot" to generate test cases. There are two
supported routes, and this project implements both:

1. **In the app — GitHub Models API.** GitHub-hosted models (GPT,
   Claude, Llama, …) behind an OpenAI-compatible inference endpoint.
   Create a fine-grained personal access token with the
   **Models: read-only** account permission, then:

   ```bash
   FEATURE_LLM_GITHUB_MODELS=true
   AI_PROVIDER=github
   GITHUB_MODELS_TOKEN=github_pat_...
   GITHUB_MODEL=openai/gpt-4o-mini
   ```

   `GITHUB_TOKEN` is also accepted (e.g. in GitHub Actions with
   `permissions: models: read`). Free-tier rate limits apply.

2. **In VS Code — Copilot Chat prompt files.** `.github/prompts/`
   contains reusable prompts (`/generate-test-cases`,
   `/generate-playwright-tests`, `/review-test-code`) that make
   Copilot follow this repo's instructions and testing standards when
   generating test cases or Playwright scripts interactively.

## Adding a provider

1. Subclass `BaseProvider` in `app/llm.py`: `name`, `required_env`,
   `model`, and `generate_json(prompt) -> LLMResponse`.
2. Register it in `PROVIDERS`, `PROVIDER_FEATURES` and
   `PROVIDER_TITLES`, and add its toggle in `app/features.py`.
3. Add mocked-transport tests in `tests/test_llm.py` and document the
   environment variables here and in `.env.example`.

See also [ADR-0007](adr/0007-multi-provider-llm.md).
