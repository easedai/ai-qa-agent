# QA Agent and Skills

The project includes a transparent QA agent on top of the test-case
generator. It does not act on a real product or modify external systems:
it plans a pipeline of QA skills, executes them in order, and returns
reviewable artefacts with a full trace.

## How it works

```mermaid
flowchart LR
    Goal[Goal + requirement] --> Plan[Agent planner]
    Plan --> S1[Requirement analysis]
    S1 --> S2[Equivalence partitioning]
    S2 --> S3[Boundary value analysis]
    S3 --> S4[Decision table]
    S4 --> S5[Test data generation]
    S5 --> Gen[Test generation<br/>offline engine or LLM]
    Gen --> S6[Coverage review]
    S6 --> S7[Playwright generation]
    S7 --> Report[Trace + cases +<br/>recommendations]
```

1. **Plan** — `QAAgent.plan()` chooses skills from the goal text
   (for example, a goal mentioning “security” adds the security skill),
   or uses an explicit skill list supplied by the caller.
2. **Execute** — each skill runs in order and records a trace step with
   its summary and duration. Skills that need test cases
   (coverage review, Playwright generation) automatically trigger the
   test-generation step first.
3. **Report** — the result contains the plan, trace, per-skill findings
   and artefacts, generated test cases, coverage, risks and
   recommendations.

## Skill catalogue

| Skill | What it does |
|---|---|
| `requirement_analysis` | Scores requirement quality; flags ambiguity, missing error handling, permissions and limits |
| `equivalence_partitioning` | Splits each input field (email, password, amount, file, …) into valid/invalid partitions |
| `boundary_value_analysis` | Extracts numeric limits (“at least 8 characters”, “between 18 and 65”) and produces boundary values |
| `decision_table` | Turns conditional acceptance criteria into decision-table rules |
| `test_data_generation` | Produces valid/invalid data sets (emails, passwords, test cards, quantities) |
| `api_testing` | Plans API contract, error-body, auth and idempotency checks; extracts mentioned endpoints |
| `openapi_testing` | Generates API contract cases (happy path, validation, auth, not-found, idempotency, pagination) + a Playwright API suite from an OpenAPI 3.x JSON spec (`openapi_spec`; toggle `FEATURE_OPENAPI`) |
| `security_testing` | Plans feature-specific checks: lockout, OTP expiry, IDOR, XSS, upload restrictions, … |
| `coverage_review` | Maps acceptance criteria to generated cases and reports a coverage score with gaps |
| `coding_standards` | Publishes coding-practice standards (POM, data independence, tags, no hard-coding) |
| `playwright_planner` | **Planner agent** — Markdown test plan (`specs/<feature>.md`) for human approval |
| `playwright_generation` | **Generator agent** — Page-Object-Model Playwright suite: tagged spec, page object, externalised data, fixtures, env config |
| `failure_analysis` | Classifies a Playwright failure log (locator / timing / assertion-product / environment / auth-data / infrastructure) with root cause + next action |
| `playwright_healer` | **Healer agent** — bounded, human-approved repair proposals from a failure log; never skips or weakens assertions |
| `flaky_analysis` | Summarises ingested Playwright results (`FEATURE_ANALYTICS`): flakiness scores, quarantine candidates, failure clusters, trends |
| `duplicate_detection` | Duplicate/near-duplicate pairs within generated cases and vs `existing_cases`, with merge/keep recommendations |
| `accessibility_testing` | WCAG 2.1 AA plan + Playwright axe-core spec (`@a11y`); `FEATURE_ACCESSIBILITY` |
| `visual_regression` | Playwright `toHaveScreenshot` spec with masking/thresholds/per-project baselines (`@visual`); `FEATURE_VISUAL_REGRESSION` |
| `performance_testing_k6` | k6 load script: stages, checks, p95 thresholds, env `BASE_URL`; `FEATURE_K6` |
| `test_code_review` | Reviews generated/supplied test code against practices, scored /100 |
| `security_review` | Reviews code for secrets and unsafe patterns, scored /100 |
| `performance_review` | Reviews test code for performance/flakiness anti-patterns, scored /100 |

## Playwright standard agents (planner / generator / healer)

Playwright ships three Test Agents for AI coding tools. This repo has
them in **both** places:

- **VS Code + Copilot:** definitions in `.github/agents/`
  (`playwright-test-planner`, `-generator`, `-healer`), MCP server in
  `.vscode/mcp.json`, seed test in `e2e/seed.spec.ts`, plans in
  `specs/`. Regenerate after Playwright upgrades:
  `npx playwright init-agents --loop=vscode`.
- **In-app skills:** `playwright_planner` → `playwright_generation`
  (generator) → `failure_analysis` → `playwright_healer`, callable via
  `POST /api/agent/run` (pass `failure_log` for analysis/healing).

Human gates: approve the plan before generation; approve healer
patches before applying — a healer must never mask a product bug by
skipping a test or weakening an assertion.

## API

```bash
# List skills
curl http://127.0.0.1:8000/api/agent/skills

# Run the agent (it plans from the goal)
curl -X POST http://127.0.0.1:8000/api/agent/run \
  -H "Content-Type: application/json" \
  -d '{
        "feature": "User login",
        "requirement": "Registered users log in with email and password. The account locks after 5 failed attempts.",
        "acceptance_criteria": "Valid credentials log the user in\nInvalid password shows an error",
        "goal": "Generate cases with security checks and Playwright automation",
        "engine": "auto"
      }'

# Or run an explicit pipeline
#   "skills": ["boundary_value_analysis", "coverage_review"]
```

In the web UI, use the **Run QA agent** button to see the plan, trace,
recommendations and the generated Playwright spec, which can be downloaded.

## Adding a skill

1. Write a function in `app/agent/skills.py` that takes an
   `AgentContext` and returns a `SkillResult` (summary, findings,
   artefacts).
2. Register it in the `SKILLS` dictionary with a name, title and
   description.
3. The agent planner, `/api/agent/skills` catalogue and explicit
   pipelines pick it up automatically. Add a test in
   `tests/test_agent.py`.

Skills should be deterministic and safe: analyse and propose, never
modify external systems. Anything that writes to Jira, GitHub or a
test-management tool belongs behind an explicit, reviewed integration.
