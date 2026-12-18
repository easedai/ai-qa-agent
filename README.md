# AI QA Agent

A QA agent with reusable skills that turns a user story / requirement plus
acceptance criteria into reviewed test cases, coverage analysis and
Playwright automation — with optional, feature-toggled integrations for
Jira, Azure DevOps, Slack and Figma.

It works **immediately with no API key** using a built-in offline engine that
analyses the requirement and domain keywords (login, payment, search, upload,
cart, OTP, …). Add an API key to switch to real LLM generation through any
LLM provider — OpenAI, Anthropic Claude, Microsoft Foundry / Azure OpenAI,
Amazon Bedrock or GitHub Models, each feature-toggled (see
[docs/LLM_PROVIDERS.md](docs/LLM_PROVIDERS.md)). If the LLM call fails, the
app falls back to the
offline engine instead of erroring.

## Features

- Generate test cases from a feature name, requirement and acceptance criteria
- Eight test types: functional, negative, boundary, UI, API, security,
  performance, accessibility
- Domain-aware cases (e.g. declined card, duplicate charge, account lockout,
  OTP expiry, upload restrictions, search injection)
- Each case has ID, title, type, priority, preconditions, steps, test data,
  expected result and tags
- Coverage summary (by type and priority)
- **Risks & gaps analysis** — flags vague wording, missing acceptance
  criteria, undescribed error handling, permissions and limits, like a QA
  engineer reviewing a story before writing tests
- Search, filter by type/priority, remove cases
- Export to CSV (for TestRail/Zephyr/Excel import), Markdown or JSON
- **Persistence + review workflow** — projects, runs and cases auto-save
  to SQLite (`FEATURE_PERSISTENCE`, on by default); history panel in both
  UIs, edit/approve/reject cases with reviewer and version tracking
- Last generated set is also restored from local storage
- **QA agent with 19 skills** — requirement analysis, equivalence
  partitioning, boundary value analysis, decision tables, test-data
  generation, API/security checks, coverage review, coding-standards /
  code-review / security / performance review, **failure analysis**, and
  the standard Playwright **planner → generator → healer** workflow,
  with a full execution trace (see [docs/AGENT.md](docs/AGENT.md)).
  The official Playwright Test Agent definitions for VS Code/Copilot
  are in `.github/agents/` (`npx playwright init-agents --loop=vscode`)
- **OpenAPI input** — paste an OpenAPI 3.x JSON spec (UI panel or
  `POST /api/openapi/generate`) to generate API contract cases per
  operation (happy path/schema, validation, 401/403, 404, error shape,
  PUT/DELETE idempotency, pagination) plus a runnable Playwright API
  suite (`request` fixture, `API_BASE_URL`/`API_TOKEN` from env,
  `@api` tags). Toggle `FEATURE_OPENAPI`, on by default; JSON only
  (convert YAML first). Sample: `examples/sample_openapi.json`, ADR-0012
- **Flaky-test analytics** — ingest Playwright JSON reports
  (`npx playwright test --reporter=json`) via the UI panel or
  `POST /api/analytics/ingest`; per-test flakiness scores with
  quarantine recommendations, failure clusters by category, and
  pass-rate trends (`FEATURE_ANALYTICS`, on by default).
  Sample: `examples/sample_playwright_report.json`, ADR-0013
- **Playwright e2e suite** — `playwright.config.ts` + `e2e/agent.spec.ts`,
  run locally with `npm run test:e2e`
- **GitHub Actions CI** — Python tests on every push/PR, with toggled
  Playwright and Slack-alert jobs (`.github/workflows/ci.yml`)
- **Feature-toggled integrations** — Jira and Azure DevOps requirement
  import, Slack notifications and Figma file summaries, each behind its
  own `FEATURE_*` toggle and off by default
  (see [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md))
- **Test-management export + duplicate detection** — push approved cases
  to TestRail, Zephyr Scale or Xray (each toggled, off by default,
  credentials via env; mocked-HTTP verified, ADR-0014), and check
  duplicate/near-duplicate cases within a set or against a saved
  project suite (`POST /api/cases/duplicates`, `duplicate_detection`
  skill) before pushing
- **Multi-provider LLM** — OpenAI, Anthropic Claude, Microsoft Foundry /
  Azure OpenAI and Amazon Bedrock, each behind its own feature toggle
- REST API with interactive docs at `/docs`

## Tech stack

- **Backend:** Python 3.12, FastAPI, Pydantic, httpx
- **Frontend:** React 19 + Vite + Astryx design system (`frontend/`),
  with a zero-build vanilla JS fallback (`app/static/`)
- **Tests:** pytest + FastAPI TestClient, Playwright for e2e (POM, tags, env config)
- **Quality:** ESLint, Ruff, Bandit, CodeQL SAST
- **CI:** GitHub Actions (tests, lint/SAST, toggled Playwright + Slack)
- **Deployment:** Docker / docker-compose

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open <http://127.0.0.1:8000>, click **Load sample**, then
**Generate test cases**. That serves the zero-build vanilla frontend;
for the React + [Astryx](https://astryx.atmeta.com) design-system frontend:

```bash
cd frontend && npm ci && npm run build && cd ..
uvicorn app.main:app --reload   # now serves the Astryx UI at /
```

`FEATURE_ASTRYX_FRONTEND=false` switches back to the vanilla UI.
For frontend development, `cd frontend && npm run dev` proxies `/api`
to FastAPI on port 8000.

## VS Code + GitHub Copilot

Yes — the repo is set up for it:

1. Clone and open the folder in VS Code; accept the recommended
   extensions (`.vscode/extensions.json`: Copilot, Python, Ruff,
   ESLint, Playwright, GitHub Actions).
2. Create the venv and install deps (Quick start above), plus
   `npm ci` at the root and in `frontend/` for JS tooling.
3. Press **F5** with “AI QA Agent: FastAPI” (`.vscode/launch.json`)
   to run/debug, or use the tasks in `.vscode/tasks.json`
   (tests, lint, build frontend, Playwright).
4. To generate test cases / Playwright scripts with Copilot Chat, use
   the prompt files in `.github/prompts/` (`/generate-test-cases`,
   `/generate-playwright-tests`, `/review-test-code`). Copilot also
   picks up `.github/muse-instructions.md` and `AGENTS.md`
   automatically, so it follows the project rules: feature toggles,
   env-only credentials, testing standards, docs/ADR updates.
5. Prefer zero local setup? Open in a dev container
   (`.devcontainer/devcontainer.json`) or GitHub Codespaces — Python,
   Node and Playwright are installed for you.

## Enable LLM generation (optional)

```bash
cp .env.example .env   # then set AI_PROVIDER and that provider's credentials
export $(grep -v '^#' .env | xargs)
uvicorn app.main:app --reload
```

| Variable      | Meaning                                             | Default                     |
|---------------|-----------------------------------------------------|-----------------------------|
| `AI_PROVIDER` | `openai` \| `anthropic` \| `azure` \| `bedrock` \| `github` \| `auto` | `auto` |
| Provider credentials | See [docs/LLM_PROVIDERS.md](docs/LLM_PROVIDERS.md) | *(unset → offline engine)* |

The key is read from the environment only; it is never stored by the app or
sent to the browser.

## API

```bash
curl -X POST http://127.0.0.1:8000/api/generate \
  -H "Content-Type: application/json" \
  -d '{
        "feature": "User login",
        "requirement": "Registered users log in with email and password; invalid password shows an error.",
        "acceptance_criteria": "Valid credentials log the user in\nAccount locks after 5 failed attempts",
        "test_types": ["functional", "negative", "security"],
        "max_cases": 20,
        "engine": "auto"
      }'
```

- `GET  /api/health` — status and which engine is active
- `POST /api/generate` — generate test cases (`engine`: `auto` | `demo` | `llm`)
- `GET  /api/agent/skills` — catalogue of QA skills
- `POST /api/agent/run` — run the QA agent (plans skills from the goal, or
  takes an explicit `skills` pipeline) and return trace + artefacts
- `GET  /api/llm/providers` — LLM provider toggle/configured/selected status
- `GET  /api/features` / `POST /api/features/{name}` — feature toggles
- `GET  /api/integrations` — integration toggle + configured status
- `POST /api/integrations/jira/import` — import a Jira issue (toggle: `FEATURE_JIRA`)
- `POST /api/integrations/azure-devops/import` — import a work item (`FEATURE_AZURE_DEVOPS`)
- `POST /api/integrations/slack/notify` — send a Slack message (`FEATURE_SLACK`)
- `POST /api/integrations/figma/file` — Figma file summary (`FEATURE_FIGMA`)
- `POST /api/integrations/testrail/push` / `zephyr/push` / `xray/push` —
  push `{test_cases}` or approved cases from `{run_id}` (`include_draft`
  optional); toggles `FEATURE_TESTRAIL` / `FEATURE_ZEPHYR` / `FEATURE_XRAY`
- `POST /api/cases/duplicates` — duplicate pairs within `{test_cases}` and
  vs `{existing}` or saved `{project_id}` cases
- `POST /api/openapi/generate` — API contract cases + Playwright API
  suite from an OpenAPI 3.x JSON spec (`FEATURE_OPENAPI`; persists as
  `kind=openapi` when persistence is on)
- `POST /api/analytics/ingest` — ingest a Playwright JSON report
  (`{report, run_label?}`); `GET /api/analytics/summary|flaky|failures|trends`
  — pass rate, flakiness ranking + quarantine, failure clusters, trends
  (`FEATURE_ANALYTICS`)
- `POST /api/export` — export cases as `csv`, `markdown` or `json`
- `POST/GET /api/projects`, `GET/DELETE /api/projects/{id}` — saved projects
- `GET  /api/runs` / `GET /api/runs/{id}` — run history with saved cases
- `PATCH /api/cases/{id}` — edit a case and/or set status
  (`draft|approved|rejected`) + reviewer; bumps `version`

Generate/agent responses include `run_id`/`project_id` and each case
carries `db_id`/`status`/`reviewer`/`version` when persistence is on
(toggle `FEATURE_PERSISTENCE`, DB at `QA_AGENT_DB_PATH`/`DATABASE_URL`,
default `data/ai_qa_agent.db`). See ADR-0011.

## Run the tests

```bash
pip install -r requirements-dev.txt
pytest -q

# Playwright e2e (feature toggle: FEATURE_PLAYWRIGHT)
npm install && npx playwright install chromium
npm run test:e2e
```

## Docker

```bash
cp .env.example .env
docker compose up --build
```

## Project structure

```text
app/
  main.py          FastAPI app: API routes + static frontend
  generator.py     Offline rule-based engine + gap analysis
  openapi.py       OpenAPI 3.x -> API contract cases + Playwright API suite
  storage.py       SQLite persistence: projects, runs, review workflow
  analytics.py     Playwright report ingestion, flakiness, clusters, trends
  llm.py           Multi-provider LLM layer (OpenAI/Claude/Foundry/Bedrock)
  features.py      Feature toggles for every optional capability
  agent/
    orchestrator.py  QA agent: plans skills, executes them, records a trace
    skills.py        Reusable QA skills (boundary, coverage, Playwright, ...)
  integrations/
    clients.py       Jira, Azure DevOps, Slack and Figma clients
  static/          Vanilla frontend fallback (index.html, styles.css, app.js)
frontend/          React 19 + Vite + Astryx design-system frontend
tests/
  test_generator.py
  test_api.py
  test_agent.py
  test_integrations.py
  test_llm.py
  test_review_skills.py
e2e/
  agent.spec.ts    Playwright end-to-end tests
.github/workflows/
  ci.yml           GitHub Actions: pytest + toggled Playwright/Slack jobs
docs/
  README.md        Documentation index
  DESIGN.md        Product/system design, principles, quality strategy
  ARCHITECTURE.md  Components, diagrams, flows, deployment, failure modes
  AGENT.md         Agent architecture and skill catalogue
  INTEGRATIONS.md  Feature toggles and integration setup
  LLM_PROVIDERS.md OpenAI, Claude, Microsoft Foundry, Bedrock
  adr/             Architecture Decision Records (0001-0014)
examples/
  sample_requirement.md
  sample_output.json
  sample_agent_output.json
```

## Documentation

- [Design document](docs/DESIGN.md) — problem, goals, flows, principles
- [Architecture](docs/ARCHITECTURE.md) — components, diagrams, deployment
- [Agent & skills](docs/AGENT.md) — skill catalogue and how to add one
- [Integrations & feature toggles](docs/INTEGRATIONS.md) — setup per integration
- [LLM providers](docs/LLM_PROVIDERS.md) — OpenAI, Claude, Foundry, Bedrock setup
- [Testing standards](docs/TESTING_STANDARDS.md) — POM, data independence, environments, tags, review skills
- [Architecture Decision Records](docs/adr/README.md) — why key choices were made

## Roadmap ideas

- Push generated cases directly to TestRail or Zephyr
- Duplicate detection against an existing test suite
- Requirement-change impact analysis (which cases need updating)

## Note on quality

Generated cases are a **draft for QA review**, not a replacement for it.
Check expected results against the real product behaviour before adding cases
to a regression suite.
