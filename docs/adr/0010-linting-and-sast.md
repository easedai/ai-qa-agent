# ADR-0010: Linting and SAST (ESLint, Ruff, Bandit, CodeQL)

- Status: Accepted
- Date: 2026-12-18

## Context

The review skills (ADR-0009) are fast static checks inside the agent,
but they are not a substitute for real linters and SAST in the
development workflow. The repo spans Python, React/JSX, Playwright
TypeScript and vanilla JS, so one tool cannot cover it.

## Decision

Layer the tools by language, all feature-toggled in CI:

- **ESLint** (flat config, `eslint.config.js`): recommended rules,
  React Hooks for the Astryx frontend, TypeScript rules for the
  Playwright suite, `eslint-plugin-security`, plus custom rules
  banning `waitForTimeout` and `test.only` in e2e code.
- **Ruff** (`pyproject.toml`): pycodestyle, pyflakes, import sorting,
  bugbear, simplifications and security rules (flake8-bandit `S`).
- **Bandit**: Python SAST over `app/`.
- **CodeQL** (`.github/workflows/codeql.yml`): GitHub SAST with
  `security-extended` queries for Python and JavaScript/TypeScript,
  on push/PR and weekly; alerts in the Security tab.

CI toggles: `FEATURE_LINT=false` disables the lint job,
`FEATURE_CODEQL=false` disables CodeQL. Both default on.

## Consequences

- Coding/security/performance practices are enforced mechanically,
  not just reviewed by skills.
- Four tools to keep updated; versions are pinned in
  `package.json` / `requirements-dev.txt`.
- Known false positives are documented in config with reasons
  (e.g. `security/detect-object-injection`, Bandit B105) rather than
  silently disabled everywhere.
