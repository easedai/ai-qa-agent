# ADR-0012: OpenAPI input for API contract test generation

- Status: Accepted
- Date: 2026-12-18

## Context

API checks were planned from requirement text (`api_testing` skill).
Teams already have a machine-readable contract — an OpenAPI spec —
from which contract tests (status codes, schema, auth, validation,
idempotency, pagination) can be derived deterministically, without an
LLM and without guessing endpoints.

## Decision

Add OpenAPI 3.x input (`app/openapi.py`), feature-toggled with
`FEATURE_OPENAPI` (**default on**; local capability, no credentials):

- `POST /api/openapi/generate` accepts `{spec, max_cases}` where
  `spec` is a JSON object or JSON string. **JSON only**: YAML would
  need a third-party parser and the project prefers no new
  dependencies; YAML input returns a clear 422 telling the user to
  convert (most frameworks serve `/openapi.json`). Swagger 2.0 is
  rejected with the same clarity.
- Per operation it generates structured cases in the standard schema:
  happy path + response-schema contract, missing/invalid parameters,
  missing/invalid body fields, malformed JSON, 401 (and 403 where
  documented) when security is defined, 404 for path parameters,
  documented error-body shape, idempotency for PUT/DELETE, and
  pagination where parameters suggest it. Local `$ref`s are resolved;
  example payloads are derived from schemas.
- It also emits a runnable Playwright **API** suite artefact
  (`request` fixture): env-driven `API_BASE_URL`, token from
  `API_TOKEN` only, `@api` + `@smoke`/`@regression` tags,
  data-independent unique emails, plus an API-only Playwright config.
- The same engine backs the `openapi_testing` agent skill
  (`openapi_spec` on the agent context/request; goal hints
  “openapi”/“swagger” route to it).
- Runs persist via the existing storage when persistence is on
  (`kind=openapi`), so review/approve/export work unchanged.
- Both frontends get a paste-spec panel with `openapi-panel`,
  `openapi-spec` and `openapi-btn` test hooks.
- Spec-quality gaps are reported as risks (no servers, undocumented
  security/4xx, missing operationIds).

## Consequences

- Contract coverage is derived from the spec itself: fast, offline,
  reviewable, and traceable operation-by-operation.
- Example payloads are best-effort from schemas; seeded data and real
  identifiers still need QA review before running against staging.
- YAML users must convert first; adding a YAML parser later is a
  one-function change in `parse_spec` if a dependency is accepted.
