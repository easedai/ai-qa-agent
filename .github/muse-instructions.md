# Muse instructions — AI QA Agent

Read `docs/DESIGN.md`, `docs/ARCHITECTURE.md` and `docs/TESTING_STANDARDS.md`
before making changes. Decisions are recorded in `docs/adr/`; do not
contradict an accepted ADR without adding a superseding one.

## Project shape

- `app/` — FastAPI backend: `main.py` (API), `generator.py` (offline
  engine), `llm.py` (OpenAI / Claude / Microsoft Foundry / Bedrock),
  `agent/` (orchestrator + 19 QA skills incl. planner/generator/healer
  and failure analysis; official Playwright agent definitions in
  `.github/agents/`, seed test `e2e/seed.spec.ts`, plans in `specs/`), `features.py` (toggles),
  `integrations/` (Jira, Azure DevOps, Slack, Figma), `static/` (vanilla UI).
- `frontend/` — React 19 + Vite + Astryx design system. Read
  `frontend/AGENTS.md` and use `npx astryx component <Name>` for props.
- `e2e/` — Playwright suite (Page Object Model, fixtures, tags).
- `tests/` — pytest suite. `docs/` — design, architecture, ADRs.

## Rules

1. **Every integration has a feature toggle** (`app/features.py`,
   `FEATURE_*` env vars). External integrations default off.
2. **Credentials from environment variables only.** Never hard-code,
   log, return or commit secrets. Status endpoints report configured
   yes/no, never values.
3. **Offline-first:** everything must work with no API key; LLM
   failures fall back to the offline engine with a warning.
4. **Testing standards** (`docs/TESTING_STANDARDS.md`): Page Object
   Model, data independence, no hard-coding, environment-driven config
   (`TEST_ENV`/`BASE_URL`), tags (`@smoke`, `@regression`, `@<type>`),
   web-first assertions, no `waitForTimeout`, no `test.only`.
5. Keep both frontends at feature parity with the same `data-testid`
   hooks (`generate-btn`, `agent-btn`, `features-panel`, `feature-*`,
   `summary`, `agent-panel`, `results`).
6. New skill = function in `app/agent/skills.py` + registry entry +
   tests + `docs/AGENT.md` catalogue row.
7. Update README/docs/ADRs in the same change as behaviour changes.

## Verify before finishing

```bash
pytest -q
ruff check . && bandit -r app -c pyproject.toml
npm run lint
cd frontend && npm run build   # when frontend changed
npx playwright test --project=chromium --grep @smoke
```
