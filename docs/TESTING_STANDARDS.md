# Testing Standards

The standards our own Playwright suite follows and that generated
Playwright code is built to follow. The agent enforces them with the
`coding_standards`, `test_code_review`, `security_review` and
`performance_review` skills on every run.

## Coding practices

1. **Page Object Model.** Locators and page actions live in page
   objects (`e2e/pages/`, generated `pages/<Feature>Page.ts`); specs
   describe behaviour, never selectors.
2. **Data independence.** Tests create or unique their own data
   (e.g. `uniqueEmail(workerIndex)`), depend on no other test, and run
   in any order, fully parallel.
3. **No hard-coding.** URLs come from `baseURL` config, credentials
   from environment variables, test data from externalised files
   (`e2e/data/`, generated `data/<feature>.json`, non-secret only).
4. **Tags on every test** — `@smoke`, `@regression`, `@<type>`
   (`@ui`, `@agent`, `@functional`, …) — sliced with `--grep`.
5. **Web-first assertions.** `expect(locator).toBeVisible()` and
   auto-waiting; never `waitForTimeout`/fixed sleeps, never
   `networkidle` as a crutch.
6. **Resilient locators.** `getByRole` / `getByTestId` first; no
   XPath, no brittle CSS chains.
7. **One behaviour per test**, descriptive names, arrange/act/assert.
8. **Clean commits.** No `test.only`, no secrets, no `console.log`.
9. **Type safety.** Typed page-object methods and fixtures; no `any`.
10. **Fixtures over repetition.** Shared setup (page objects, auth,
    API clients) in `fixtures.ts`.

## Environments

The same suite runs anywhere by changing environment variables:

```bash
# Local (starts the app automatically)
npx playwright test --grep @smoke

# Staging / production
TEST_ENV=staging STAGING_BASE_URL=https://staging.example.com npx playwright test
TEST_ENV=production PRODUCTION_BASE_URL=https://example.com npx playwright test --grep @smoke

# Any explicit target
BASE_URL=https://preview-123.example.com npx playwright test
```

Credentials for tests: `TEST_USER_EMAIL`, `TEST_USER_PASSWORD`,
`TEST_EMAIL_DOMAIN` — from the environment/secret store only.

## Review, security and performance skills

| Skill | Reviews | Examples |
|---|---|---|
| `coding_standards` | Publishes the standards above into the run | POM, tags, data independence |
| `test_code_review` | Test code vs practices, scored /100 | fixed sleeps, `test.only`, XPath, hard-coded URLs, missing POM/tags/assertions |
| `security_review` | Code security, scored /100 | hard-coded secrets, AWS keys, `eval`, `innerHTML`, disabled TLS, plain HTTP |
| `performance_review` | Suite performance/flakiness, scored /100 | `waitForTimeout`, `networkidle`, serial mode, sequential loops |

By default they review the generated Playwright suite; pass
`code_under_review` to `POST /api/agent/run` to review your own code.
Note the distinction: `security_testing` plans security tests for the
*product*; `security_review` reviews the *code*.

## Accessibility, visual regression and load testing

- **Accessibility (`@a11y`)**: axe-core scans (`@axe-core/playwright`,
  WCAG 2.1 AA tags) in the Playwright suite, plus manual keyboard and
  screen-reader checks — automation catches only part of WCAG.
  `npx playwright test --grep @a11y`
- **Visual regression (`@visual`)**: `toHaveScreenshot` with dynamic
  content masked, `maxDiffPixelRatio` threshold, animations disabled,
  per-project baselines committed after human review
  (`--update-snapshots` on first run). Excluded from `@smoke`:
  rendering is environment-sensitive.
- **Load (k6)**: staged ramp/spike scripts with checks and thresholds
  (p95 latency, error rate) that fail the run; `BASE_URL`/`API_TOKEN`
  from environment; staging by default, production only with approval.

Skills: `accessibility_testing`, `visual_regression`,
`performance_testing_k6` (toggles `FEATURE_ACCESSIBILITY`,
`FEATURE_VISUAL_REGRESSION`, `FEATURE_K6`). See
[ADR-0015](adr/0015-accessibility-visual-k6-skills.md).

## Linting and SAST (enforced in CI)

| Tool | Scope | Run locally | CI toggle |
|---|---|---|---|
| ESLint (`eslint.config.js`) | React/Astryx frontend, Playwright TS, vanilla JS; React Hooks + security plugin; bans `waitForTimeout`/`test.only` in e2e | `npm run lint` | `FEATURE_LINT` |
| Ruff (`pyproject.toml`) | Python lint, imports, bugbear, security rules | `ruff check .` | `FEATURE_LINT` |
| Bandit | Python SAST over `app/` | `bandit -r app -c pyproject.toml` | `FEATURE_LINT` |
| CodeQL (`.github/workflows/codeql.yml`) | Python + JavaScript/TypeScript, `security-extended` queries | GitHub Security tab | `FEATURE_CODEQL` |

See [ADR-0010](adr/0010-linting-and-sast.md).

## Generated suite layout

```
tests/<feature>.spec.ts     tagged specs, behaviour only
pages/<Feature>Page.ts      page object (TODO locators to replace)
data/<feature>.json         externalised, non-secret test data
fixtures.ts                 shared fixtures
playwright.config.ts        TEST_ENV/BASE_URL config, parallel, retries
```

Locators remain TODO placeholders because the agent has not seen the
real DOM ([ADR-0005](adr/0005-playwright-todo-locators.md)); everything
else is production-shaped and review-scored before you see it.
