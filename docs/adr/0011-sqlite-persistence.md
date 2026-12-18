# ADR-0011: SQLite persistence with edit/approve workflow

- Status: Accepted
- Date: 2026-12-18

## Context

Generated test cases lived only in browser local storage: closing the
tab or switching machines lost them, there was no run history, and no
way to record a review decision (approved/rejected, by whom) or edits.
Persistence was the largest missing layer for real QA use.

## Decision

Add SQLite persistence via the Python standard library (`sqlite3`,
`app/storage.py`) — no new dependency, no server to run:

- Tables: `projects`, `runs` (one generate/agent execution with its
  inputs and coverage/risks), `test_cases` (with `status`
  draft/approved/rejected, `reviewer`, `version` bumped on every edit,
  and timestamps).
- Feature toggle `FEATURE_PERSISTENCE`, **default on** (it is local,
  not an external integration). Off = previous behaviour exactly:
  generation works, nothing is saved, persistence endpoints return 403.
- Database location from `QA_AGENT_DB_PATH` or `DATABASE_URL`
  (`sqlite:///...`), default `data/ai_qa_agent.db` (gitignored).
- Generate/agent runs auto-save; responses add `run_id`/`project_id`
  and enrich cases with `db_id`/`status`/`reviewer`/`version`
  (backwards compatible additions only). A persistence failure never
  breaks generation.
- API: `POST/GET /api/projects`, `GET/DELETE /api/projects/{id}`,
  `GET /api/runs`, `GET /api/runs/{id}`, `PATCH /api/cases/{id}`.
- Both frontends get a saved-run history panel, reviewer input and
  approve/reject buttons on saved cases.

## Consequences

- Cases survive restarts; review decisions and edit versions are
  recorded; history is reloadable from either UI.
- SQLite is single-writer: fine for local/single-instance use. A
  multi-user deployment should move to PostgreSQL behind the same
  `app/storage.py` interface (bundle D: auth + hardening).
- The database file contains requirement text — treat `data/` as
  local data, never commit it (gitignored).
