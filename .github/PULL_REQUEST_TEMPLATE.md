## What does this change?

<!-- One or two sentences. Link the issue it closes, e.g. Closes #12 -->

## Why?

<!-- The QA workflow problem this solves -->

## Checklist

- [ ] `pytest -q` passes
- [ ] `ruff check .` and `bandit -r app -c pyproject.toml` are clean
- [ ] `npm run lint` passes (if JS/TS changed)
- [ ] Playwright `@smoke` run (if UI/e2e changed)
- [ ] New integrations/providers are behind a `FEATURE_*` toggle, external ones default off
- [ ] No hard-coded secrets; credentials come from environment variables
- [ ] Offline mode still works with no API key
- [ ] README / `docs/` updated, ADR added for consequential decisions
