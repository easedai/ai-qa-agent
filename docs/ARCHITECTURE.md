# Architecture — AI QA Agent

| | |
|---|---|
| Status | Living document |
| Version | 1.8.0 |
| Last updated | 2026-12-18 |
| Related | [Design](DESIGN.md) · [Agent & skills](AGENT.md) · [Integrations](INTEGRATIONS.md) · [ADRs](adr/README.md) |

## 1. System overview

A single FastAPI service serves the JSON API and the static frontend.
Persistence is SQLite via the standard library (`app/storage.py`,
ADR-0011), gated by `FEATURE_PERSISTENCE` (default on): projects, runs
and test cases with review state survive restarts. Browser local
storage still restores the last generated set, and feature-toggle
overrides remain in-memory. External systems are reached only through
toggled integration clients or the optional LLM provider.

```mermaid
flowchart TB
    subgraph Client
        UI[Web UI<br/>React + Astryx, vanilla fallback]
        APIClient[API clients / CI]
    end

    subgraph Service[FastAPI service]
        API[app/main.py<br/>routes + validation]
        Agent[app/agent/orchestrator.py<br/>QAAgent planner + trace]
        Skills[app/agent/skills.py<br/>9 QA skills]
        Gen[app/generator.py<br/>offline engine + LLM provider]
        Features[app/features.py<br/>feature toggles]
        Integrations[app/integrations/clients.py<br/>Jira · Azure · Slack · Figma]
    end

    LLM[LLM provider<br/>OpenAI · Claude · Foundry · Bedrock]
    Jira[Jira Cloud]
    Azure[Azure DevOps]
    Slack[Slack]
    Figma[Figma]

    UI --> API
    APIClient --> API
    API --> Agent
    API --> Gen
    API --> Features
    API --> Integrations
    Agent --> Skills
    Agent --> Gen
    Gen -. optional, toggle-free fallback .-> LLM
    Integrations -. FEATURE_JIRA .-> Jira
    Integrations -. FEATURE_AZURE_DEVOPS .-> Azure
    Integrations -. FEATURE_SLACK .-> Slack
    Integrations -. FEATURE_FIGMA .-> Figma
    Features -. gates .-> Integrations
    Features -. gates Playwright skill .-> Agent
```

## 2. Components

| Component | File | Responsibility | Depends on |
|---|---|---|---|
| API layer | `app/main.py` | Routes, request validation, error mapping, static files | agent, generator, features, integrations |
| Generator | `app/generator.py` | Offline rule engine, LLM provider with fallback, gap analysis, coverage | httpx (LLM only) |
| Agent | `app/agent/orchestrator.py` | Plan skills from goal, execute pipeline, trace, recommendations | skills, generator |
| Skills | `app/agent/skills.py` | One test-design technique each; pure functions over `AgentContext` | generator (gap analysis) |
| Feature toggles | `app/features.py` | Toggle registry and resolution (runtime → env → default) | — |
| Integrations | `app/integrations/clients.py` | Jira/Azure/Slack/Figma clients, response normalisation | httpx, env credentials |
| Frontend | `frontend/` (React + Astryx), `app/static/` (vanilla fallback) | Input form, results, agent trace, toggles panel, exports | API |
| E2E tests | `e2e/`, `playwright.config.ts` | Browser-level verification | running app |
| CI | `.github/workflows/ci.yml` | pytest always; Playwright/Slack jobs toggled | GitHub Actions |

Module boundaries are deliberate: skills never call the API layer,
integrations never call the agent, and the generator knows nothing
about HTTP. Each layer is unit-testable in isolation.

## 3. Key flows

### 3.1 Generate test cases

```mermaid
sequenceDiagram
    participant U as User/UI
    participant API as FastAPI
    participant G as Generator
    participant L as LLM (optional)
    U->>API: POST /api/generate
    API->>G: generate(feature, requirement, criteria, types)
    alt LLM provider enabled+configured and engine != demo
        G->>L: chat completions (JSON schema prompt)
        L-->>G: structured cases
    else offline or LLM failure
        G->>G: domain rules + generic cases + gap analysis
    end
    G-->>API: cases + coverage + risks (+ warning on fallback)
    API-->>U: JSON
```

### 3.2 Run the QA agent

1. `QAAgent.plan(goal, requested_skills)` builds the pipeline; goal
   keywords add skills (e.g. “security” → `security_testing`).
2. The API layer removes `playwright_generation` when
   `FEATURE_PLAYWRIGHT` is off.
3. Skills run in order over a shared `AgentContext`; before the first
   post-generation skill (`coverage_review`, `playwright_generation`)
   the orchestrator runs test generation and stores cases in context.
4. A failing skill is recorded in the trace and does not abort the run.
5. Result: plan, trace (step, skill, status, summary, duration),
   skill results, cases, coverage, risks, recommendations.

### 3.3 Integration call

1. API checks the feature toggle → `403` if disabled.
2. Client construction checks credentials → `503` naming missing env
   vars (never values).
3. Client calls the external API and normalises the response into the
   agent's input shape (imports) or a send confirmation (Slack).

## 4. Data model

SQLite tables (`app/storage.py`): `projects`, `runs` (inputs,
coverage, risks per generate/agent execution) and `test_cases`
(case fields plus `status` draft/approved/rejected, `reviewer`,
`version`, timestamps). Core in-memory models:

- `TestCase` — id, title, type, priority, preconditions, steps,
  test data, expected result, tags.
- `GenerationResult` — feature, engine, cases, coverage, risks, warning.
- `AgentContext` — inputs plus generated cases, shared across skills.
- `SkillResult` — skill, summary, findings, artefacts.
- `AgentResult` — goal, plan, trace, skill results, cases, coverage,
  risks, recommendations.
- `Feature` — name, title, description, default; state resolved at
  call time.

The `audit_log` table (ADR-0016) lives in the same database:
mutating API actions with timestamp/method/path/status/client/auth
outcome, no bodies or secrets, bounded retention. PostgreSQL behind
the same storage interface is the multi-user step; SQLite is
single-writer by design.

## 5. Configuration

All configuration is environment variables (see `.env.example`):

- LLM: `AI_PROVIDER` plus per-provider credentials (see LLM_PROVIDERS.md)
- Toggles: `FEATURE_PLAYWRIGHT`, `FEATURE_GITHUB_ACTIONS`,
  `FEATURE_JIRA`, `FEATURE_AZURE_DEVOPS`, `FEATURE_SLACK`,
  `FEATURE_FIGMA`, `FEATURE_PERSISTENCE`, plus hardening toggles
  `FEATURE_AUTH` / `FEATURE_RATE_LIMIT` (off by default),
  `FEATURE_AUDIT_LOG` / `FEATURE_METRICS` /
  `FEATURE_SECURITY_HEADERS` (on by default) — see ADR-0016
- Hardening: `QA_AGENT_ENV` (`local` default; `production` locks
  runtime toggle overrides to env-only), `QA_AGENT_API_KEY`,
  `QA_AGENT_RATE_LIMIT` + `QA_AGENT_RATE_LIMIT_WINDOW_SECONDS`,
  `QA_AGENT_AUDIT_LOG_MAX_ENTRIES`
- Persistence: `QA_AGENT_DB_PATH` or `DATABASE_URL`
  (default `data/ai_qa_agent.db`, gitignored)
- Integration credentials: `JIRA_*`, `AZURE_DEVOPS_*`, `SLACK_*`,
  `FIGMA_ACCESS_TOKEN`

## 6. Deployment

- **Local:** `uvicorn app.main:app --reload` (Python 3.12).
- **Docker:** `docker compose up --build` (single container, port 8000).
- **CI:** GitHub Actions — pytest job always; Playwright job gated by
  repository variable `FEATURE_PLAYWRIGHT` or manual dispatch input;
  Slack failure alert gated by `FEATURE_SLACK` + webhook secret.
- **Production:** `QA_AGENT_ENV=production` (env-only toggles),
  `FEATURE_AUTH=true` + `QA_AGENT_API_KEY`, `FEATURE_RATE_LIMIT=true`,
  TLS via reverse proxy (ADR-0016 checklist in the README). Rate
  limiting/metrics are in-memory per process, so multi-replica
  deployments count per instance until a shared store is added.

## 7. Failure modes and handling

| Failure | Behaviour |
|---|---|
| LLM unreachable / bad JSON | Fall back to offline engine, return `warning` |
| Integration disabled | `403` with the toggle name to enable |
| Integration unconfigured | `503` naming missing env vars |
| External API error | Propagated as an error response; no partial state |
| One skill throws | Trace records `failed`, remaining skills still run |
| Invalid request | `422` from Pydantic validation |
| Unknown skill/feature | `422` / `404` listing valid options |
| Auth on, key missing/wrong | `401`; auth on but `QA_AGENT_API_KEY` unset → `503` (fail closed) |
| Rate limit exceeded | `429` with `Retry-After` (health exempt) |
| Runtime toggle in production mode | `403` — toggles are env-only |

## 8. Extension points

- **New skill:** function + registry entry in `app/agent/skills.py`
  (see [AGENT.md](AGENT.md#adding-a-skill)).
- **New integration:** client in `app/integrations/clients.py`, toggle
  in `app/features.py`, guarded route in `app/main.py`, docs + tests.
- **New LLM provider:** subclass `BaseProvider` in `app/llm.py` (see LLM_PROVIDERS.md);
  a native provider would implement the same `generate_*` contract.
- **New export format:** branch in `POST /api/export` + UI button.
- **Persistence:** repository layer behind the API; models above map
  directly to tables.

## 9. Decisions

Significant choices are recorded as ADRs in [docs/adr/](adr/README.md).


## Multi-source inputs & execution tracking (ADR-0018, v1.5.0)

Generate view source panel (Manual/Jira/Azure DevOps/Figma) fetches,
previews and attaches sources; `app/sources.py` merges labelled context
blocks and derives per-case traceability. Cases carry execution fields
(actual result, status, bug id, executed by/at) persisted in SQLite,
shown with summary stats/filter in both UIs, and included in CSV/
Markdown/JSON exports and test-management push. Phase 2: create-bug,
CSV re-import, linked items/attachments, Figma thumbnails, re-sync.

## Multi-select sources, action row & user profile (ADR-0019, v1.6.0)

The Generate source panel is now multi-select: Jira, Azure DevOps and
Figma cards can be ticked simultaneously (selected styling, attached
count badge, removable chips), each with its own input/fetch/preview,
alongside the always-included manual requirement. Per case, Approve,
Reject and Save execution sit in one action row. A Profile view
(name, role, designation, timezone, optional email, avatar initials)
persists a single-user profile in SQLite (`GET/PUT /api/profile`,
`FEATURE_PROFILE` in Core); the profile name defaults reviewer and
executed-by, and timestamps render in the profile timezone. The top
bar shows avatar initials + name.

## Toggle wiring & persistence (ADR-0020, v1.7.0)

UI visibility is wired to feature toggles in both frontends: Jira/
Azure DevOps/Figma source cards, OpenAPI/Analytics/History/Profile
views and TestRail/Zephyr/Xray push buttons render only when their
toggle is on (with an "enable in Settings" hint when no source
integration is on, and fallback to Generate if the current view is
disabled). Settings always lists all toggles. Toggle changes are
persisted in the SQLite `settings` table and survive restart;
resolution is persisted override → `FEATURE_*` env → default, with
`source` reported per feature. Production
(`QA_AGENT_ENV=production`) remains env-only: persisted overrides
are ignored there and toggling/resetting returns 403.
`DELETE /api/features/overrides` resets to env/default. Toggling
updates the UI live without reload.

## Drafts, editing, enhance & integration settings (ADR-0021, v1.8.0)

- Unsaved-changes guard: navigating with unsaved generated/edited
  cases prompts Save as draft / Discard / Stay; Save draft persists
  via `POST /api/drafts` (localStorage fallback when persistence is
  off); dirty badge + `beforeunload` warning.
- Every case is editable inline (PATCH when saved, local otherwise);
  **Enhance** adds information and derives/enriches cases, **Generate
  more** appends deduped cases, **Add case manually** opens a blank
  case (`POST /api/cases/enhance`, honest engine labelling).
- Profile is always last in navigation, with a distinct person icon;
  all nav icons are distinct.
- Settings → Integrations edits connection fields for Jira, Azure
  DevOps, Slack, Figma, TestRail, Zephyr, Xray and LLM providers.
  Secrets are write-only (never returned), persisted in SQLite,
  resolution saved → env → default, production mode locks editing,
  and each integration has a Test connection ping.
