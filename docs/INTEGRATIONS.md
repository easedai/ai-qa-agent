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

Toggle resolution: runtime override (`POST /api/features/{name}`, also in
the web UI) → environment variable → built-in default. External
integrations default to **off** and still need credentials after enabling.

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

Feed `feature` / `requirement` straight into `POST /api/agent/run`.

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
# -> file name, pages, frames and a UI-test hint for the agent
```

## Security notes

- Credentials are read from environment variables only — never accepted
  in API requests, never returned by status endpoints, never logged.
- Runtime toggle overrides are in-memory and intended for local/demo
  use; in a deployed environment, control toggles with environment
  variables and put the app behind authentication before exposing it.
