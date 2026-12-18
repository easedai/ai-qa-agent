# ADR-0016: Production hardening (auth, rate limiting, audit, metrics)

- Status: Accepted
- Date: 2026-12-18

## Context

The app was local-first with no authentication (ADR-0006): anyone who
could reach it could call every API route and flip feature toggles at
runtime. That blocks any deployed/shared use. At the same time the
zero-config local demo (no key, offline engine) is a core product
property that must not regress, and every capability in this project
sits behind its own feature toggle (ADR-0003).

## Decision

Add `app/hardening.py` middleware plus two read endpoints, each
capability behind its own toggle:

- **Auth** (`FEATURE_AUTH`, default **off**): when on, API routes
  require `X-API-Key` matching `QA_AGENT_API_KEY` (env-only,
  constant-time comparison, never returned or logged). Auth on with no
  key configured fails closed: `503` naming the env var. Public paths
  are `GET /api/health` (probes) and the static frontend shell (`/`,
  `/static/*`, `/assets/*`) so the UI can load and prompt for a key;
  both UIs have an API-key field kept in `sessionStorage` only.
  `/docs`, `/redoc` and `/openapi.json` are protected when auth is on.
- **Rate limiting** (`FEATURE_RATE_LIMIT`, default off): per-client-IP
  fixed window, `QA_AGENT_RATE_LIMIT` (default 300) per
  `QA_AGENT_RATE_LIMIT_WINDOW_SECONDS` (default 60) on `/api/*` except
  health; `429` with `Retry-After`. In-memory, single-instance.
- **Deployed mode** (`QA_AGENT_ENV=production`, aliases `prod` /
  `deployed`; anything else is `local`): runtime toggle overrides are
  locked — `POST /api/features/{name}` returns `403` and overrides are
  ignored in resolution, so toggles are env-only. Feature status and
  health expose `environment` / `deployed` / `locked`.
- **Audit log** (`FEATURE_AUDIT_LOG`, default on): mutating API actions
  recorded to the SQLite `audit_log` table (timestamp, method, path
  without query string, status, client IP, auth outcome — never bodies
  or credentials), bounded to `QA_AGENT_AUDIT_LOG_MAX_ENTRIES`
  (default 1000) newest rows; `GET /api/audit` reads recent entries
  and is auth-protected when auth is on.
- **Metrics** (`FEATURE_METRICS`, default on): `GET /api/metrics` with
  uptime, request counts by status and path group, client/server error
  counts and server error rate. In-memory, single-instance.
- **Security headers** (`FEATURE_SECURITY_HEADERS`, default on):
  `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
  `Referrer-Policy: no-referrer` on every response.
- Health (`GET /api/health`) stays public and reports hardening status
  booleans (auth/rate-limit/audit/metrics/headers, environment) with no
  secrets.
- GitHub Actions bumped off deprecated Node 20 majors: checkout,
  setup-node, setup-python and upload-artifact to v6 (matching
  `copilot-setup-steps.yml`), CodeQL action v3 → v4, CI Node 20 → 22.

This supersedes the "no auth yet" part of ADR-0006; env-only
credentials still stand.

## Consequences

- Local demo unchanged: auth and rate limiting default off.
- API-key auth is a single shared key, not user accounts/OAuth/SSO;
  per-user identity, key rotation and scopes are future work. Put the
  app behind TLS (reverse proxy) before exposing it — the key is a
  bearer credential.
- Rate limiting and metrics are per-process: behind multiple replicas
  each instance counts separately; a shared store (e.g. Redis) is the
  scale-out step. Audit log is durable in SQLite but single-writer,
  like the rest of persistence (ADR-0011).
- Production checklist: `QA_AGENT_ENV=production`,
  `FEATURE_AUTH=true` + strong `QA_AGENT_API_KEY`,
  `FEATURE_RATE_LIMIT=true`, toggles set via env, TLS in front.
