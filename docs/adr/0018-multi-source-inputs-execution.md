# ADR-0018: Multi-source inputs and execution tracking

Status: Accepted (2026-12-18) · Version 1.5.0

## Context

The Jira, Azure DevOps and Figma integration endpoints existed but had
no UI, so a requirement could only be typed manually. Generated cases
also had nowhere to record execution: no actual result, status or bug
id in the app or in CSV/Markdown/JSON exports, so the tool stopped at
test design.

## Decision

- **Source panel** on the Generate view (both frontends):
  Manual | Jira | Azure DevOps | Figma. Fetch by issue key, work item
  ID, or Figma file key/URL (key parsed from the URL), preview the
  normalised result, then **Use as requirement** (fills the form) or
  **Add as context** (attaches a removable chip). Multiple sources
  plus manual text combine in one generation/agent run.
- **Backend combine**: `sources[]` on `POST /api/generate` and
  `POST /api/agent/run`, plus `POST /api/sources/combine` preview.
  `app/sources.py` merges sources into labelled context blocks
  (`[JIRA:PROJ-123] …`, design frames/text for Figma) and derives
  deterministic traceability per case type: UI/accessibility cases
  trace to Figma, other types to the story sources. Figma frames also
  produce explicit per-frame UI cases in the demo engine.
- **Extraction**: Jira acceptance criteria from
  `JIRA_ACCEPTANCE_CRITERIA_FIELD` (optional env) or the description's
  Acceptance Criteria section; Azure `AcceptanceCriteria` field;
  Figma TEXT nodes (labels/buttons/errors, capped at 100, de-duplicated).
- **Saved runs** record source refs (`runs.sources`); cases record
  `sources` traceability. Migration-safe `ALTER TABLE` additions.
- **Execution fields** on every case: `actual_result`,
  `execution_status` (`not_run|pass|fail|blocked|skipped`, validated),
  `bug_id`, `executed_by`, `executed_at` (auto-stamped on first
  non-`not_run` save). Persisted in SQLite, editable via
  `PATCH /api/cases/{id}`, recorded in-app per case with execution
  summary stats (pass/fail/blocked/not-run, pass %) and a status filter.
- **Exports everywhere**: CSV and Markdown gain Sources, Actual
  Result, Status, Bug ID, Executed By, Executed At; JSON carries the
  fields. TestRail/Zephyr/Xray push maps execution text, source refs
  and bug id where the target shape allows.
- **Bug links** are built only from configured environment base URLs
  (`JIRA_BASE_URL`, `AZURE_DEVOPS_ORG`/`PROJECT`); otherwise the bug id
  is plain text. Credentials remain env-only, never entered in the UI;
  integration off/unconfigured states are shown inline.

## Consequences

- Traceability is a deterministic type-based mapping, not semantic
  per-criterion linking; it is honest about which source family a case
  came from, and labelled context blocks keep provenance visible.
- Phase 2 (not implemented): create-bug from a failed case, CSV
  re-import of execution results, linked Jira/Azure items and
  attachments, Figma frame thumbnails, source re-sync/diff.
- Integrations remain verified against mocked HTTP only; live
  verification needs the user's own Jira/Azure/Figma credentials.
