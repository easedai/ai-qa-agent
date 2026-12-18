# ADR-0020: Feature toggles wired to UI visibility and persisted

Status: Accepted (2026-12-18) · Version 1.7.0

## Context

User feedback on v1.6.0: integration/feature toggles were not really
wired. The Jira/Azure DevOps/Figma source cards, the OpenAPI /
Analytics / History / Profile views and the TestRail/Zephyr/Xray push
buttons were always shown, with only an "integration is off" note
inside; and toggle changes made in Settings were in-memory runtime
overrides that reset on restart, so "if user makes any such changes
then it should get saved" did not hold.

## Decision

- **Visibility follows the toggle** (both frontends). A
  feature/integration appears in the UI only when its toggle is on:
  - Generate source cards: Jira only if `FEATURE_JIRA` is on, Azure
    DevOps only if `FEATURE_AZURE_DEVOPS` is on, Figma only if
    `FEATURE_FIGMA` is on. If none is on, a subtle hint says
    "Enable integrations in Settings to fetch from Jira, Azure
    DevOps or Figma" instead of the cards.
  - Nav/views: OpenAPI only if `FEATURE_OPENAPI`, Analytics only if
    `FEATURE_ANALYTICS`, History only if `FEATURE_PERSISTENCE`,
    Profile only if `FEATURE_PROFILE`. If the current view's toggle
    is switched off, the UI falls back to Generate.
  - Push buttons: TestRail/Zephyr/Xray each only if its toggle is
    on. There is no Slack notify UI; the endpoint stays toggle-gated.
  - Agent skills: `GET /api/agent/skills` omits skills behind a
    disabled toggle (openapi/playwright/accessibility/
    visual_regression/k6/analytics), matching the run pipeline.
  - Settings always lists **all** toggles (grouped, with configured
    state) — that is where they are enabled.
  - First paint uses the built-in defaults, replaced by
    `GET /api/features` on load, so disabled items never flash.
- **Toggle changes are saved.** `POST /api/features/{name}` persists
  the override in a SQLite `settings` key/value table
  (`feature:<name>` → `true`/`false`, migration-safe
  `CREATE TABLE IF NOT EXISTS`, same database as storage/profile).
  Resolution order: **persisted override → `FEATURE_<NAME>` env →
  built-in default**. `GET /api/features` reports each feature's
  `source` (`persisted` | `env` | `default`), `persisted_override`
  (plus the backwards-compatible `runtime_override` alias) and
  `locked`; Settings labels each toggle saved/env/default.
- **Production stays env-only** (ADR-0016): with
  `QA_AGENT_ENV=production`, toggling and resetting return 403, the
  environment wins, and any persisted override saved earlier is
  **ignored** (still reported as `persisted_override` so operators
  can see it). This keeps a stray local/demo setting from silently
  changing a deployed instance.
- **Reset**: `DELETE /api/features/overrides` clears every persisted
  override (back to env/default); Settings has a "Reset toggles to
  defaults" button (`features-reset`).
- **Live update**: toggling in Settings refetches the shared
  features state, so nav items, source cards and push buttons
  appear/disappear immediately without a reload, in both UIs.
- **Audit**: toggle and reset calls are mutating API actions, so the
  audit middleware records them when `FEATURE_AUDIT_LOG` is on.
- Attached sources already fetched stay attached if their
  integration is later disabled (the data is already in hand);
  only the fetch card disappears.

## Consequences

- Persisted overrides are cached per database path in-process;
  another process writing the same DB is picked up on restart
  (single-instance assumption, as with rate limiting/metrics).
- E2E runs against an isolated `data/e2e-test.db`
  (`playwright.config.ts`) so toggle tests never mutate a
  developer's saved settings.
- Screenshots: `docs/screenshots/desktop-generate-jira-figma.png`,
  `desktop-settings.png` (regenerated).
