# ADR-0003: Every integration behind a feature toggle

- Status: Accepted
- Date: 2026-12-18

## Context

Integrations (Jira, Azure DevOps, Slack, Figma) and optional
capabilities (Playwright, GitHub Actions jobs) carry credentials,
external side effects and failure modes. Users must be able to adopt
them one at a time, and operators must be able to switch one off
instantly without a deploy.

## Decision

Every optional capability gets a named toggle in `app/features.py`
(`FEATURE_PLAYWRIGHT`, `FEATURE_GITHUB_ACTIONS`, `FEATURE_JIRA`,
`FEATURE_AZURE_DEVOPS`, `FEATURE_SLACK`, `FEATURE_FIGMA`), resolved as
runtime override → environment variable → default. External
integrations default **off**. Disabled calls return `403`;
enabled-but-unconfigured calls return `503` naming the missing env
vars. CI jobs use the same toggle names as repository variables.

## Consequences

- Safe defaults: a fresh clone makes no external calls.
- Toggles are visible in the API and UI, so state is never a mystery.
- Runtime overrides are in-memory (demo/local); production control is
  by environment, documented in INTEGRATIONS.md.
- Each new integration must add its toggle, guard, docs and tests —
  a small, deliberate tax.
