# ADR-0009: Testing standards enforced by review skills

- Status: Accepted
- Date: 2026-12-18

## Context

Generated Playwright code was a single spec skeleton with TODO
locators: no Page Object Model, no tags, data inline, and no check
that it followed coding, security or performance practices. The
repo's own e2e suite had the same gaps (raw locators in specs, no
tags, one environment). For a QA tool, the generated code is the
product's credibility.

## Decision

Define explicit testing standards (docs/TESTING_STANDARDS.md): Page
Object Model, data independence, no hard-coding (env config +
externalised data), tags, web-first assertions, resilient locators,
fixtures. Generate a multi-file Playwright suite that follows them
(spec + page object + data JSON + fixtures + env-driven config), and
add four skills — `coding_standards`, `test_code_review`,
`security_review`, `performance_review` — that score generated or
supplied code on every agent run. Refactor the repo's own e2e suite
to the same standards.

## Consequences

- Generated automation is reviewable, sliceable by tag and portable
  across environments from the first commit.
- Review scores make quality visible; bad patterns in supplied code
  are flagged with line numbers.
- Static review is regex-based, not a full linter/SAST tool; it
  complements, not replaces, ESLint/CodeQL in CI.
- TODO locators remain (ADR-0005): structure is production-shaped,
  selectors still need the real DOM.
