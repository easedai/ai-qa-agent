# ADR-0013: Flaky-test analytics from Playwright JSON reports

- Status: Accepted
- Date: 2026-12-18

## Context

`failure_analysis` classifies one failure log at a time. Teams also
need the longitudinal view: which tests are flaky across runs, what
failure categories dominate, whether pass rate is trending up, and
which tests should be quarantined. Playwright's JSON reporter already
emits everything needed (suites/specs/tests/results, retries,
durations, errors).

## Decision

Add analytics (`app/analytics.py`), feature-toggled with
`FEATURE_ANALYTICS` (**default on**; local capability, no credentials;
off returns 403):

- `POST /api/analytics/ingest {report, run_label?}` parses Playwright
  JSON reporter output into per-test rows in a `test_results` SQLite
  table (same database as ADR-0011 persistence): test id/title/file/
  project, derived status (passed/failed/flaky/skipped — `flaky` when
  Playwright says so or a retry passes after a failure), total
  duration, retries, run label, ingestion time, and error category
  from the existing failure classification.
- `GET /api/analytics/summary` — totals, pass rate, flaky/failed
  counts, quarantine candidates.
- `GET /api/analytics/flaky` — per-test flakiness score (0–100 from
  flaky runs weighted double plus pass/fail transitions, including
  failed-after-pass), ranked, with `quarantine_recommended` at
  score ≥ 50 over ≥ 2 runs. Consistently failing tests score 0:
  broken is not flaky.
- `GET /api/analytics/failures` — failure clusters by error category
  with counts, distinct tests and an example error.
- `GET /api/analytics/trends` — pass rate by day and by run label.
- The `flaky_analysis` agent skill (18th skill; goal hints
  “flaky”/“analytics”/“quarantine”) summarises stored analytics.
- Both frontends get an analytics panel (`analytics-panel`): paste a
  report, ingest, see summary + flaky table. Sample:
  `examples/sample_playwright_report.json`.

## Consequences

- Flakiness becomes measurable and quarantine decisions evidence-based
  instead of anecdotal; clusters reuse failure-analysis categories so
  the healer workflow lines up.
- Ingestion is manual/API-driven (paste or CI POST); there is no
  scheduled collection or retention policy yet — rows accumulate in
  SQLite until pruned manually.
- Scores are a heuristic over ingested history; sparse history means
  noisy scores, hence the ≥ 2-run quarantine guard.
