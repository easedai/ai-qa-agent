# ADR-0015: Accessibility, visual regression and k6 performance skills

- Status: Accepted
- Date: 2026-12-18

## Context

The skill catalogue covered functional/API/security test design and
code review, but not three standard test types teams expect:
accessibility (WCAG), visual regression, and load/performance testing.
Each has a de-facto standard tool: axe-core via
`@axe-core/playwright`, Playwright's built-in `toHaveScreenshot`, and
Grafana k6.

## Decision

Add three skills (22 total), each feature-toggled on by default
(`FEATURE_ACCESSIBILITY`, `FEATURE_VISUAL_REGRESSION`, `FEATURE_K6`;
toggling off removes the skill from agent pipelines):

- `accessibility_testing` — WCAG 2.1 AA check plan plus a generated
  Playwright axe-core spec (`@a11y`, env-driven baseURL). The repo's
  own app gets `e2e/accessibility.spec.ts`; `@axe-core/playwright` is
  a root devDependency.
- `visual_regression` — generated `toHaveScreenshot` spec (`@visual`)
  with dynamic-content masking, `maxDiffPixelRatio` threshold and
  per-project baselines; own-app spec in `e2e/visual.spec.ts`,
  deliberately excluded from `@smoke`.
- `performance_testing_k6` — generated k6 script with staged
  ramp/spike, checks, and p95/error-rate thresholds; `BASE_URL` and
  `API_TOKEN` from environment only.

Generated artefacts follow the same standards as the Playwright
generator: tags, env config, no hard-coded secrets/URLs, TODO markers
where the real app must be filled in.

## Consequences

- Accessibility and visual checks run in the existing Playwright
  suite (`--grep @a11y` / `@visual`); visual baselines need a first
  `--update-snapshots` run and human review before committing, and
  are environment-sensitive (fonts/OS), so they stay out of smoke/CI
  gating until baselines stabilise.
- Automated axe scans catch only part of WCAG; manual keyboard and
  screen-reader checks remain in the plan.
- k6 is an external binary; the skill generates the script, running
  it is the team's step (staging only, with approval for production).
