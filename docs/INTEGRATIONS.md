# Integrations and Feature Toggles

Every optional capability sits behind a feature toggle, so it can be
shipped dark, enabled per environment, and switched off instantly.

| Feature | Toggle | Default | What it enables |
|---|---|---|---|
| Playwright | `FEATURE_PLAYWRIGHT` | on | Playwright generation skill + e2e suite |
| GitHub Actions | `FEATURE_GITHUB_ACTIONS` | on | CI workflow (see below for job toggles) |
| Jira | `FEATURE_JIRA` | off | Import a Jira issue as a requirement |
| Azure DevOps | `FEATURE_AZURE_DEVOPS` | off | Import a work item as a requirement |
| Slack | `FEATURE_SLACK` | off | Send summaries/alerts to Slack |
| Figma | `FEATURE_FIGMA` | off | Read Figma file structure for UI test design |
| TestRail | `FEATURE_TESTRAIL` | off | Push approved cases to TestRail |
| Zephyr Scale | `FEATURE_ZEPHYR` | off | Push approved cases to Zephyr Scale |
| Xray | `FEATURE_XRAY` | off | Push approved cases to Xray |
| API-key authentication | `FEATURE_AUTH` | off | Require `X-API-Key` (`QA_AGENT_API_KEY`) on API routes; health + static shell public |
| Rate limiting | `FEATURE_RATE_LIMIT` | off | Per-IP limit on API routes (`QA_AGENT_RATE_LIMIT` per window); in-memory |
| Audit log | `FEATURE_AUDIT_LOG` | on | Mutating API actions to SQLite (no bodies/secrets); `GET /api/audit` |
| Metrics | `FEATURE_METRICS` | on | Request counters at `GET /api/metrics`; in-memory |
| Security headers | `FEATURE_SECURITY_HEADERS` | on | nosniff / frame-options / referrer-policy headers |

In the Settings UI the toggles are grouped logically — Core, LLM
providers, Integrations, Quality skills, Platform & security — from
group metadata in `app/features.py`, exposed via `GET /api/features`
(`groups` plus a `group` field per feature).

Toggle resolution: **persisted override** (`POST /api/features/{name}`,
also the Settings UI; stored in the SQLite `settings` table, so changes
survive restart) → environment variable → built-in default.
`GET /api/features` reports each feature's `source`
(`persisted`/`env`/`default`). `DELETE /api/features/overrides` resets
all toggles to env/default. External integrations default to **off**
and still need credentials after enabling. In deployed mode
(`QA_AGENT_ENV=production`) toggle changes are locked (`403`) and
persisted overrides are ignored — toggles are environment-only
(ADR-0016/0020).

The UI is wired to the toggles: source cards (Jira/Azure DevOps/Figma),
the OpenAPI/Analytics/History/Profile views and the
TestRail/Zephyr/Xray push buttons render only when their toggle is on;
Settings always lists every toggle. Toggling updates the UI live.

Check status (never returns credential values):

```bash
curl http://127.0.0.1:8000/api/features
curl http://127.0.0.1:8000/api/integrations
```

A disabled integration returns `403`; an enabled but unconfigured one
returns `503` naming the missing environment variables.

## Playwright

Real Playwright setup, not just generated code:

```bash
npm install
npx playwright install chromium
npm run test:e2e
```

`playwright.config.ts` starts the FastAPI app automatically (or uses
`BASE_URL`), and `e2e/agent.spec.ts` covers the home page, generation,
the agent trace and the feature-toggle panel. Turning
`FEATURE_PLAYWRIGHT=false` removes the Playwright generation skill from
agent pipelines.

## GitHub Actions

`.github/workflows/ci.yml` runs on pushes to `main` and pull requests:

- **Python tests** — always runs (`pytest -q`).
- **Playwright e2e** — toggle: set repository variable
  `FEATURE_PLAYWRIGHT=true`, or run the workflow manually with
  *run_playwright* enabled. Uploads the HTML report on failure.
- **Slack failure alert** — toggle: repository variable
  `FEATURE_SLACK=true` plus secret `SLACK_WEBHOOK_URL`.

Repository variables/secrets live in GitHub → Settings → Secrets and
variables → Actions.

## Jira

```bash
FEATURE_JIRA=true
JIRA_BASE_URL=https://your-domain.atlassian.net
JIRA_EMAIL=you@example.com
JIRA_API_TOKEN=...        # Atlassian account API token
```

```bash
curl -X POST http://127.0.0.1:8000/api/integrations/jira/import \
  -H "Content-Type: application/json" -d '{"issue_key": "QA-123"}'
# -> {source, id, feature, requirement, acceptance_criteria, url}
```

Acceptance criteria come from `JIRA_ACCEPTANCE_CRITERIA_FIELD`
(optional custom field id, e.g. `customfield_10020`) or the
description's Acceptance Criteria section. In the UI, fetch from the
Generate view's Sources panel and use as requirement or attach as
context (ADR-0018); or pass the normalised object in `sources[]` to
`POST /api/generate` / `POST /api/agent/run`.

## Azure DevOps

```bash
FEATURE_AZURE_DEVOPS=true
AZURE_DEVOPS_ORG=your-org
AZURE_DEVOPS_PROJECT=your-project
AZURE_DEVOPS_PAT=...      # personal access token with Work Items (read)
```

```bash
curl -X POST http://127.0.0.1:8000/api/integrations/azure-devops/import \
  -H "Content-Type: application/json" -d '{"work_item_id": 42}'
```

Title, description and acceptance criteria are mapped to the agent input.

## Slack

```bash
FEATURE_SLACK=true
SLACK_WEBHOOK_URL=https://hooks.slack.com/services/...   # option A
# or
SLACK_BOT_TOKEN=xoxb-...
SLACK_CHANNEL=#qa-alerts
```

```bash
curl -X POST http://127.0.0.1:8000/api/integrations/slack/notify \
  -H "Content-Type: application/json" \
  -d '{"message": "QA agent: 20 cases generated, coverage 100%"}'
```

## Figma

```bash
FEATURE_FIGMA=true
FIGMA_ACCESS_TOKEN=...    # Figma personal access token
```

```bash
curl -X POST http://127.0.0.1:8000/api/integrations/figma/file \
  -H "Content-Type: application/json" -d '{"file_key": "abc123..."}'
# file_key also accepts a full figma.com file/design URL
# -> name, pages, frames, extracted design text (labels/buttons/errors),
#    and a UI-test hint; attach as a source for per-frame UI cases
```

## Test-management push: TestRail / Zephyr Scale / Xray

Push generated cases into the suite of record. Each integration is
toggled separately, defaults off, and reads credentials from the
environment only. Verified against mocked HTTP transports — live use
needs your own account.

```bash
# TestRail
FEATURE_TESTRAIL=true
TESTRAIL_BASE_URL=https://your-domain.testrail.io
TESTRAIL_EMAIL=you@example.com
TESTRAIL_API_KEY=...
TESTRAIL_PROJECT_ID=1
TESTRAIL_SECTION_ID=        # optional; defaults to the first section

# Zephyr Scale
FEATURE_ZEPHYR=true
ZEPHYR_BASE_URL=https://api.zephyrscale.smartbear.com/v2
ZEPHYR_API_TOKEN=...
ZEPHYR_PROJECT_KEY=QA

# Xray
FEATURE_XRAY=true
XRAY_BASE_URL=https://xray.cloud.getxray.app
XRAY_CLIENT_ID=...
XRAY_CLIENT_SECRET=...
XRAY_PROJECT_KEY=QA
```

```bash
# Push approved cases from a saved run (drafts excluded unless include_draft)
curl -X POST http://127.0.0.1:8000/api/integrations/testrail/push \
  -H "Content-Type: application/json" -d '{"run_id": 3}'
curl -X POST http://127.0.0.1:8000/api/integrations/zephyr/push \
  -H "Content-Type: application/json" -d '{"run_id": 3, "include_draft": true}'
# Or push an ad-hoc set
curl -X POST http://127.0.0.1:8000/api/integrations/xray/push \
  -H "Content-Type: application/json" -d '{"test_cases": [...]}'
```

Rejected cases never push. Push is create-only — re-pushing creates new
external cases, so run the duplicate check first:

```bash
curl -X POST http://127.0.0.1:8000/api/cases/duplicates \
  -H "Content-Type: application/json" \
  -d '{"test_cases": [...], "project_id": 1}'
# -> duplicate/near-duplicate pairs with similarity score + recommendation
```

## Security notes

- Credentials resolve saved (Settings → Integrations, ADR-0021) →
  environment variables; secrets are write-only and never returned by
  the API, and production mode locks editing. Originally
  environment-only (ADR-0006); see ADR-0021 for the change and its
  plaintext-local-DB caveat. Credentials are never accepted
  in API requests, never returned by status endpoints, never logged.
- Persisted toggle overrides are intended for local/demo use; set
  `QA_AGENT_ENV=production` when deployed so toggles are env-only
  (saved overrides ignored), enable `FEATURE_AUTH` with a strong
  `QA_AGENT_API_KEY`,
  and serve over TLS (see the README production checklist, ADR-0016).

## Integration settings UI (ADR-0021, v1.8.0)

`GET /api/integration-settings` lists every integration and LLM
provider with editable fields; secret values are never returned
(only `configured` + `source`). `PUT /api/integration-settings/{name}`
saves fields (blank secret keeps the current value; `clear` removes
saved values), locked with 403 in production mode.
`POST /api/integration-settings/{name}/test` runs a lightweight
authenticated ping and returns `{ok, detail}` with no secrets.
Resolution everywhere is saved → environment → default.
