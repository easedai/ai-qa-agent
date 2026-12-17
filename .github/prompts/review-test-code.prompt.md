---
mode: agent
description: Review test code for coding practices, security and performance
---

Review the selected/referenced test code against
`docs/TESTING_STANDARDS.md` and report findings by severity with
file/line references:

- Coding practices: Page Object Model, data independence, hard-coding,
  tags, locator resilience, assertions, `test.only`, `any`.
- Security: hard-coded secrets, unsafe patterns, plain HTTP, disabled
  TLS verification.
- Performance/flakiness: fixed waits, `networkidle`, serial execution,
  sequential loops.

Then run the project's own checks and include their results:
`npm run lint`, `ruff check .`, `bandit -r app -c pyproject.toml`.
Offer fixes; apply them only if I confirm.
