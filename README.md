# AI Test-Case Generator

A full-stack QA tool that turns a user story / requirement plus acceptance
criteria into structured, reviewable, exportable test cases.

It works **immediately with no API key** using a built-in offline engine that
analyses the requirement and domain keywords (login, payment, search, upload,
cart, OTP, …). Add an API key to switch to real LLM generation through any
OpenAI-compatible endpoint — if the LLM call fails, the app falls back to the
offline engine instead of erroring.

## Features

- Generate test cases from a feature name, requirement and acceptance criteria
- Eight test types: functional, negative, boundary, UI, API, security,
  performance, accessibility
- Domain-aware cases (e.g. declined card, duplicate charge, account lockout,
  OTP expiry, upload restrictions, search injection)
- Each case has ID, title, type, priority, preconditions, steps, test data,
  expected result and tags
- Coverage summary (by type and priority)
- **Risks & gaps analysis** — flags vague wording, missing acceptance
  criteria, undescribed error handling, permissions and limits, like a QA
  engineer reviewing a story before writing tests
- Search, filter by type/priority, remove cases
- Export to CSV (for TestRail/Zephyr/Excel import), Markdown or JSON
- Last generated set is restored from local storage
- **QA agent with skills** — plans and runs requirement analysis, equivalence
  partitioning, boundary value analysis, decision tables, test-data
  generation, API/security checks, coverage review and Playwright spec
  generation, with a full execution trace (see [docs/AGENT.md](docs/AGENT.md))
- REST API with interactive docs at `/docs`

## Tech stack

- **Backend:** Python 3.12, FastAPI, Pydantic, httpx
- **Frontend:** HTML, CSS, vanilla JavaScript (no build step)
- **Tests:** pytest + FastAPI TestClient
- **Deployment:** Docker / docker-compose

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open <http://127.0.0.1:8000>, click **Load sample**, then
**Generate test cases**.

## Enable LLM generation (optional)

```bash
cp .env.example .env   # then fill in AI_API_KEY
export $(grep -v '^#' .env | xargs)
uvicorn app.main:app --reload
```

| Variable      | Meaning                                             | Default                     |
|---------------|-----------------------------------------------------|-----------------------------|
| `AI_API_KEY`  | API key for an OpenAI-compatible provider           | *(unset → offline engine)*  |
| `AI_BASE_URL` | Provider base URL                                   | `https://api.openai.com/v1` |
| `AI_MODEL`    | Model name                                          | `gpt-4o-mini`               |

The key is read from the environment only; it is never stored by the app or
sent to the browser.

## API

```bash
curl -X POST http://127.0.0.1:8000/api/generate \
  -H "Content-Type: application/json" \
  -d '{
        "feature": "User login",
        "requirement": "Registered users log in with email and password; invalid password shows an error.",
        "acceptance_criteria": "Valid credentials log the user in\nAccount locks after 5 failed attempts",
        "test_types": ["functional", "negative", "security"],
        "max_cases": 20,
        "engine": "auto"
      }'
```

- `GET  /api/health` — status and which engine is active
- `POST /api/generate` — generate test cases (`engine`: `auto` | `demo` | `llm`)
- `GET  /api/agent/skills` — catalogue of QA skills
- `POST /api/agent/run` — run the QA agent (plans skills from the goal, or
  takes an explicit `skills` pipeline) and return trace + artefacts
- `POST /api/export` — export cases as `csv`, `markdown` or `json`

## Run the tests

```bash
pip install -r requirements-dev.txt
pytest -q
```

## Docker

```bash
cp .env.example .env
docker compose up --build
```

## Project structure

```text
app/
  main.py          FastAPI app: API routes + static frontend
  generator.py     Offline rule-based engine + LLM provider + gap analysis
  agent/
    orchestrator.py  QA agent: plans skills, executes them, records a trace
    skills.py        Reusable QA skills (boundary, coverage, Playwright, ...)
  static/          index.html, styles.css, app.js
tests/
  test_generator.py
  test_api.py
  test_agent.py
docs/
  AGENT.md         Agent architecture and skill catalogue
examples/
  sample_requirement.md
  sample_output.json
```

## Roadmap ideas

- Import requirements from Jira / Azure DevOps
- Push generated cases directly to TestRail or Zephyr
- Duplicate detection against an existing test suite
- Requirement-change impact analysis (which cases need updating)

## Note on quality

Generated cases are a **draft for QA review**, not a replacement for it.
Check expected results against the real product behaviour before adding cases
to a regression suite.
