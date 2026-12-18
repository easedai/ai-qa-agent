# ADR-0014: Test-management export and duplicate detection

- Status: Accepted
- Date: 2026-12-18

## Context

Generated cases could only leave the app as CSV/Markdown/JSON files.
Teams keep their suite of record in TestRail, Zephyr Scale or Xray, and
pushing generated cases blindly creates duplicates against the existing
suite. The edit/approve workflow (ADR-0011) gives a natural gate:
only reviewed cases should be pushed.

## Decision

- **Duplicate detection** (`app/duplicates.py`, stdlib only): token
  Jaccard similarity over normalised title + steps + expected result
  (stopwords removed, exact-title boost). `POST /api/cases/duplicates`
  takes `{test_cases, existing? | project_id?, threshold?}` and returns
  pairs (within the set and vs the existing/saved project suite) with
  score and a merge/keep recommendation. The `duplicate_detection`
  agent skill (19th; goal hints “duplicate”/“dedupe”) runs the same
  check over generated cases plus an optional `existing_cases` input.
  It is a review aid — nothing is auto-deleted or auto-merged.
- **Push integrations**, each feature-toggled **default off**,
  credentials from environment variables only, following the existing
  integration contract (disabled → 403 naming the toggle; enabled but
  unconfigured → 503 naming missing env vars only):
  - TestRail (`FEATURE_TESTRAIL`): `TESTRAIL_BASE_URL/EMAIL/API_KEY/
    PROJECT_ID` (+ optional `TESTRAIL_SECTION_ID`, else first section);
    `add_case` per case with priority, preconditions, steps, expected.
  - Zephyr Scale (`FEATURE_ZEPHYR`): `ZEPHYR_BASE_URL/API_TOKEN/
    PROJECT_KEY`; creates test cases with step-by-step scripts.
  - Xray (`FEATURE_XRAY`): `XRAY_BASE_URL/CLIENT_ID/CLIENT_SECRET/
    PROJECT_KEY`; client-credentials auth, then test import per case.
- Endpoints `POST /api/integrations/{testrail,zephyr,xray}/push` accept
  `{test_cases}` or `{run_id, include_draft?}`. From a saved run only
  **approved** cases push by default; `include_draft` also allows
  drafts; rejected cases never push.
- Both frontends get Push to TestRail/Zephyr/Xray and Check duplicates
  buttons in the export actions, reporting status inline.

## Consequences

- Cases can reach the suite of record without file round-trips, gated
  by human approval and a duplicate check.
- Clients are verified against **mocked HTTP transports only**; live
  verification needs the user's own TestRail/Zephyr/Xray accounts and
  may surface API-version differences (field names, section/folder
  requirements) that mocks cannot.
- Similarity is lexical, not semantic: paraphrases with disjoint
  vocabulary score low. Threshold is tunable per request.
- Push is create-only: no update/delete sync, and re-pushing the same
  run creates new external cases (duplicate check first).
