# ADR-0017: Product UI redesign (app shell + views)

Status: Accepted (2026-12-18)

## Context

The frontend was one long monolithic page: requirement form, OpenAPI,
analytics, history and feature toggles stacked in a single column.
Users called it out as not following design principles.

## Decision

- **App shell**: Astryx `AppShell` + `SideNav` (collapsible, mobile
  nav) + `TopNav` with engine/provider status pill.
- **Information architecture**: one view per task — Generate, QA
  Agent, OpenAPI, Analytics, History, Settings. API key and toggles
  live in Settings, not on the main screen.
- **Visual system**: Astryx tokens/theme only (no raw hex/px in the
  React app), typography hierarchy, stat cards, coverage `ProgressBar`s,
  `EmptyState` with CTA, indeterminate progress while busy, semantic
  badges for type/priority/status.
- **Vanilla fallback** mirrors the same IA and visual language with
  CSS custom-property design tokens (light/dark via
  `prefers-color-scheme`), sidebar collapsing to a top nav on mobile.
- All `data-testid` hooks preserved; e2e page object gained
  `openSettings()` for the toggles view.

## Consequences

- Each task has one focused screen; adding a feature means adding a
  view, not lengthening the page.
- Axe WCAG 2.1 AA spec stays green; screenshots in
  `docs/screenshots/`.
- Visual-regression baselines need regeneration after this change.

## Update (2026-12-18): grouped feature toggles

Settings toggles are no longer one flat list: they are grouped as
Core, LLM providers, Integrations, Quality skills, and Platform &
security, each group with a heading/description and each toggle with
its description and env var. Group metadata is defined once in
`app/features.py` and served additively by `GET /api/features`;
both frontends render sections from it (`feature-group-<name>`
test hooks; existing `feature-<name>` hooks unchanged).
