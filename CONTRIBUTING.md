# Contributing to AI QA Agent

Thanks for your interest in improving AI QA Agent. Bug reports, feature
ideas, documentation fixes and pull requests are all welcome.

## Quick start for contributors

```bash
git clone https://github.com/mdmoeenajazkhan/ai-qa-agent.git
cd ai-qa-agent
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt -r requirements-dev.txt
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000, click **Load sample**, then
**Generate test cases**. No API key is needed — the built-in offline
engine runs by default.

For the React + Astryx frontend:

```bash
cd frontend && npm ci && npm run build && cd ..
uvicorn app.main:app --reload
```

## Before you open a pull request

Run the checks CI runs:

```bash
pytest -q
ruff check .
bandit -r app -c pyproject.toml
npm run lint
```

If you changed the UI or e2e suite, also run the Playwright smoke tests
(see `docs/TESTING_STANDARDS.md`).

## Project rules

- **Every integration has a feature toggle** (`FEATURE_*`), and external
  integrations default to off.
- **Credentials come from environment variables only** — never hard-code
  secrets, and never return saved secrets from the API.
- **Offline-first**: the app must work with no API key, and an LLM failure
  must fall back to the offline engine with a warning, not an error.
- **Playwright standards**: Page Object Model, data independence, no
  hard-coded values, environment-driven config, tags, web-first
  assertions, no fixed waits.
- **Documentation is part of the change**: update the README and the
  relevant `docs/` page, and add an ADR in `docs/adr/` for consequential
  decisions.
- **Human-in-the-loop**: generated cases are drafts for QA review.
  Automation must never silently skip a test or weaken an assertion.

See `AGENTS.md` and `.github/muse-instructions.md` for the full
guidance given to AI coding agents working in this repo — the same rules
apply to humans.

## Reporting bugs and requesting features

Use the issue templates. For bugs, include the steps to reproduce, what
you expected, what happened, and your setup (OS, Python version, which
frontend, which LLM provider if any). Please do not include API keys or
other secrets in issues.

## License

By contributing, you agree that your contributions will be licensed under
the [MIT License](LICENSE).
