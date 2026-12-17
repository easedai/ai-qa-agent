---
mode: agent
description: Generate Playwright tests following this repo's testing standards
---

Generate Playwright (TypeScript) tests for the feature/test cases I
provide, following `docs/TESTING_STANDARDS.md` exactly:

- **Page Object Model:** locators and actions in `pages/<Feature>Page.ts`;
  specs describe behaviour only. Prefer `getByRole`/`getByTestId`.
- **Data independence:** unique data per run (worker index + timestamp),
  no inter-test dependencies, fully parallel-safe.
- **No hard-coding:** base URL from `TEST_ENV`/`BASE_URL`, credentials
  from `TEST_USER_EMAIL`/`TEST_USER_PASSWORD`, non-secret data in
  `data/<feature>.json`.
- **Tags:** `@smoke` (high priority), `@regression`, `@<type>` on every test.
- **Web-first assertions** only; never `waitForTimeout`, never
  `networkidle`, never `test.only`.
- Shared setup in `fixtures.ts`; typed page-object methods, no `any`.

Create the files (spec, page object, data, fixtures if missing), then
run `npx playwright test --grep @smoke` and `npm run lint`, and fix
anything that fails. If locators are unknown, use clearly marked
`TODO` `data-testid` placeholders and list them for me.
