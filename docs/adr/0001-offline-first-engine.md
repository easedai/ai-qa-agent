# ADR-0001: Offline-first generation engine with optional LLM and fallback

- Status: Accepted
- Date: 2026-12-18

## Context

The tool must be demoable and useful immediately, including by users
with no API key and no budget. At the same time, an LLM produces richer,
more contextual cases than rules. LLM calls can also fail, time out, or
return malformed output, and a hard failure in front of a user destroys
trust in the tool.

## Decision

Ship two engines behind one schema:

1. A deterministic, offline rule-based engine (domain rules + generic
   per-criterion cases + gap analysis) that always works.
2. An optional OpenAI-compatible LLM provider, enabled by `AI_API_KEY`.

`engine=auto` prefers the LLM when configured and **falls back to the
offline engine on any failure**, returning a `warning` so the fallback
is visible, never silent.

## Consequences

- First run succeeds with zero setup; tests are deterministic offline.
- Rule-based output is shallower than LLM output; domain rules need
  maintenance as new feature areas are added.
- Both engines must keep producing the identical `TestCase` schema.
- Provider lock-in is avoided: any OpenAI-compatible endpoint works.
