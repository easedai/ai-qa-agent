# ADR-0021: Unsaved-changes guard, case editing, enhance/append, integration settings UI

Status: Accepted (2026-12-18) · Version 1.8.0

## Context

User feedback on v1.7.0: (1) generated cases silently stayed on screen
across navigation with no save-as-draft/discard choice; (2) cases could
not be edited in the UI (API only); (3) there was no way to add more
information to enhance cases or append more cases; (4) Profile was not
last in the navigation and shared Generate's icon; (5) integration
connection strings could not be changed in the UI — credentials were
environment-only (ADR-0006).

## Decision

- **Unsaved-changes guard** (both frontends). Dirty state is a set of
  reasons: fresh generate/agent/OpenAPI results are an unsaved draft
  until **Save draft** or **Discard** (even though the run auto-saves
  when persistence is on); enhance/append/manual-add/local-edit/remove
  add the same reason; execution input changes add per-case reasons. A
  PATCH save (edit/execution/approve/reject) clears only that change's
  reason. Navigating while dirty opens a dialog: Save as draft /
  Discard / Stay. `beforeunload` warns. An "Unsaved changes" badge and
  Save draft button sit in the results toolbar. Save draft posts to
  `POST /api/drafts` (run kind `draft`, cases status draft); when
  persistence is off it falls back to a `localStorage` draft restored
  on load. History-load and Save draft clear dirty state.
- **Edit each test case** inline (title, type, priority,
  preconditions, steps one-per-line, test data, expected result,
  tags), validated (title + expected result required), persisted via
  `PATCH /api/cases/{id}` when the case has a `db_id`, otherwise local
  with a version bump. Version and origin badges are shown.
- **Enhance / append** via `POST /api/cases/enhance`. *Enhance* takes
  additional information, enriches existing cases referencing the most
  relevant clause, and derives new cases per clause (type inferred by
  keywords); an LLM is attempted for added cases when configured, with
  deterministic fallback and honest `engine`/`note` labelling.
  *Append* ("Generate more cases") generates a pool and dedupes
  against existing cases (Jaccard ≥ 0.6) before adding. "Add case
  manually" creates a blank case in the edit form. New cases carry
  `origin` (`enhanced` / `appended` / `manual`), persisted on save.
- **Navigation**: Profile is always the last item (after Settings);
  every nav item has a distinct icon (sparkles Generate, robot QA
  Agent, braces OpenAPI, chart Analytics, history-clock, sliders
  Settings, person Profile).
- **Integration settings UI** (supersedes ADR-0006's env-only rule for
  connection settings). Settings gains an Integrations section for
  Jira, Azure DevOps, Slack, Figma, TestRail, Zephyr, Xray and the
  five LLM providers. Non-secret fields (base URL, email, org,
  project, …) are editable and shown; secret fields are password
  inputs, "leave blank to keep current", and are **never returned by
  the API** — only `configured` + `source` (`saved`/`env`/`none`).
  Values persist in the SQLite `settings` table; resolution is
  **saved → environment → default**, and all integration/LLM clients
  read through it. A per-integration **Test connection** button runs a
  lightweight authenticated ping (5 s timeout; errors report status
  code / exception type only). Production mode
  (`QA_AGENT_ENV=production`) locks editing (403), like toggles.
  Audit entries never contain values.

## Consequences

- Users can configure integrations without editing `.env`, at the cost
  of secrets living (plaintext) in the local, gitignored SQLite DB.
  This is a local/single-user tool; production deployments should use
  environment variables and the production lock. Encryption at rest
  remains future work.
- Drafts are explicit: auto-saved runs remain in History, and Save
  draft stores the current (possibly edited) set as its own draft run.
- Enhance quality is bounded by the deterministic clause derivation
  when no LLM is configured; the response note says which engine ran.
- Live integration pings are verified against mocked HTTP transports
  only, not against real accounts.
