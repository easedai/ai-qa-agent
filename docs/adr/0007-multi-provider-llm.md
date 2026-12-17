# ADR-0007: Multi-provider LLM layer (OpenAI, Claude, Foundry, Bedrock)

- Status: Accepted
- Date: 2026-12-18

## Context

The first version spoke only the OpenAI chat-completions dialect.
That excludes teams standardised on Anthropic Claude, Microsoft
Foundry / Azure OpenAI, or Amazon Bedrock — common in enterprise QA
organisations with cloud commitments and data-residency rules. Each
has a different auth scheme (Bearer, x-api-key, api-key + deployment
URL, AWS SigV4) and response shape.

## Decision

Introduce `app/llm.py`: one `BaseProvider` contract
(`generate_json(prompt) -> LLMResponse`) with four implementations —
OpenAI-compatible, Anthropic Messages API, Azure Foundry deployment
endpoint, and Bedrock Converse with standard-library SigV4 signing
(no provider SDKs). Selection is by `AI_PROVIDER` plus a per-provider
feature toggle (`FEATURE_LLM_*`); `auto` picks the first enabled and
configured provider. All providers return the same parsed JSON, and
failure still falls back to the offline engine (ADR-0001).

## Consequences

- No vendor lock-in; cloud-standardised teams can use their platform.
- No SDK dependencies to maintain; each client is small and testable
  with mocked transports.
- Provider API changes must be tracked manually per client.
- Model names/deployments are configuration, not code, so new models
  need no release.
