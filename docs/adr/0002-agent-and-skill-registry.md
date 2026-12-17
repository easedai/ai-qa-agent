# ADR-0002: Transparent agent orchestrator with a skill registry

- Status: Accepted
- Date: 2026-12-18

## Context

"AI agent" can mean anything from a prompt chain to an autonomous
browser operator. For QA work, trust comes from seeing *which*
techniques were applied and *why*. Heavy agent frameworks add
dependencies, opaque control flow and nondeterminism that make the
system hard to test and explain.

## Decision

Implement a small, explicit orchestrator (`QAAgent`) plus a registry of
named skills. Each skill is a pure function over a shared
`AgentContext` returning summary, findings and artefacts. The agent
plans a pipeline from the goal (keyword hints) or an explicit list,
executes it in order, records a trace, and never modifies external
systems. No agent framework is used.

## Consequences

- Every run is explainable and reproducible; skills are unit-testable.
- Adding a capability is one function plus a registry entry.
- Planning is keyword-based, not LLM-reasoned; acceptable while skills
  are few, revisit if the catalogue grows large.
- The agent cannot yet explore a live product; that is a roadmap item
  behind its own toggle and review gate.
