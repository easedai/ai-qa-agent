# ADR-0005: Generated Playwright specs use TODO locators

- Status: Accepted
- Date: 2026-12-18

## Context

The agent generates Playwright specs from test cases, but it has not
seen the product's DOM. Inventing selectors would produce confident,
wrong automation that fails immediately and teaches bad habits
(brittle CSS/XPath locators).

## Decision

Generated specs are honest skeletons: real structure
(`test.describe`, `beforeEach`, one `test` per case), steps and
expected results as comments, and explicit
`// TODO: await page.getByTestId('...')` placeholders. The UI and docs
tell the user to replace TODOs with `data-testid` selectors and review
before committing. The repo's own e2e suite demonstrates the target
style against this app.

## Consequences

- Generated automation is a starting point, not a false promise.
- Users must do the locator work; a future exploratory/browser skill
  could propose real locators from a live page, behind review.
- Spec generation stays deterministic and testable offline.
