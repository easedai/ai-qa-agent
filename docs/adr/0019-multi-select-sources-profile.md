# ADR-0019: Multi-select sources, single action row, user profile

Status: Accepted (2026-12-18) · Version 1.6.0

## Context

User feedback on v1.5.0: (1) the source panel's tabs made it look
like only one of Jira/Azure DevOps/Figma could be used at a time,
even though combining already worked; (2) Approve/Reject and Save
execution sat in separate rows on each case card; (3) there was no
user profile — reviewer/executed-by were retyped and timestamps
rendered raw (UTC ISO).

## Decision

- **Multi-select source cards** (both frontends): heading "Sources
  (select any combination)", one checkbox card per source (Jira,
  Azure DevOps, Figma) that can be enabled simultaneously, each with
  its own input, fetch, preview and error state; selected/attached
  styling, an "N attached" count badge and removable chips. Manual
  requirement is always included. Backend combine/traceability is
  unchanged (ADR-0018); hooks extended (`source-card-*`,
  `source-toggle-*`, `source-preview-*`, `source-count`) while
  keeping `source-panel`, `source-jira-key`, `source-azure-id`,
  `source-figma-key`, `source-fetch-*`, `source-preview`,
  `source-chip-*`.
- **One action row per case**: Approve, Reject and Save execution in
  a single wrapping row (`case-actions-<id>`), with bug link and
  executed-by/at inline; execution inputs stay above it.
- **User profile**: Profile view in the sidebar (both frontends)
  with name, role (QA Engineer/QA Lead/SDET/Manager/Developer/
  Other), designation/title, IANA timezone (common list plus
  browser-detected default), optional email and avatar initials.
  Persisted as a single-row SQLite `profile` table (migration-safe:
  `CREATE TABLE IF NOT EXISTS`), `GET/PUT /api/profile`, validation
  for role, timezone (`zoneinfo`) and email shape. Toggle
  `FEATURE_PROFILE` (Core group, default on); off → 403 naming the
  toggle and the view explains how to enable it.
- **Profile is used, not decorative**: reviewer and executed-by
  default to the profile name (UI prefill and API-side default on
  `PATCH /api/cases/{id}`; explicit values win), timestamps
  (executed-at, history, profile saved-at) render in the profile
  timezone, and the top bar shows avatar initials + name.

## Consequences

- Single-user by design: one profile row, no accounts/OAuth (that
  remains the multi-user roadmap item with PostgreSQL). Profile
  storage works even if `FEATURE_PERSISTENCE` is off, since it has
  its own toggle.
- Timezone list is a curated common set in the UI; the API accepts
  any valid IANA zone, and an unknown saved zone is re-added to the
  selector.
- Screenshots: `docs/screenshots/desktop-sources-multiselect.png`,
  `desktop-case-actions.png`, `desktop-profile.png`.
