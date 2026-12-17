# AGENTS.md — AI QA Agent

Guidance for AI coding agents (GitHub Copilot, Muse, Codex, …).
The full instructions live in `.github/muse-instructions.md`; the
short version:

- Read `docs/DESIGN.md`, `docs/ARCHITECTURE.md`,
  `docs/TESTING_STANDARDS.md` and relevant `docs/adr/` records first.
- Every integration has a feature toggle; external ones default off.
- Credentials from environment variables only; never hard-code secrets.
- Offline-first: no API key required; LLM failure falls back with a warning.
- Playwright: Page Object Model, data independence, no hard-coding,
  env-driven config, tags, web-first assertions, no fixed waits.
- Frontend work in `frontend/`: follow `frontend/AGENTS.md` (Astryx).
- Verify: `pytest -q`, `ruff check .`, `bandit -r app -c pyproject.toml`,
  `npm run lint`, and Playwright `@smoke` when UI/e2e changed.
