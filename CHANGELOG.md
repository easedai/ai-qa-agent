# Changelog

All notable changes to AI QA Agent are documented here. The format is
based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and
this project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- README badges (CI, CodeQL, Python, FastAPI, Playwright, MIT license)
  and a restructured README hero with screenshot and Docker quickstart.
- MIT `LICENSE`, `CONTRIBUTING.md`, `SECURITY.md`, issue templates and a
  pull request template.
- GitHub Pages landing page at
  https://mdmoeenajazkhan.github.io/ai-qa-agent/ (`docs/index.html`)
  with SEO metadata, screenshot gallery, skills catalogue and FAQ.

## [1.8.0] - 2026-12-18

### Added

- **Multi-source inputs**: select any combination of Jira, Azure DevOps
  and Figma source cards on the Generate view, preview each, and combine
  them with manual text in one generation/agent run, with per-case
  traceability (`JIRA:PROJ-123`, `FIGMA:…`).
- **Execution tracking**: Actual Result, Status, Bug ID, Executed By/At
  per case in the UI and in CSV/Markdown/JSON exports, with pass-rate
  summary and status filter.
- **User profile**: name, role, designation, timezone and email, used to
  default reviewer/executed-by and render timestamps in your timezone.
- **Feature toggles wired to the UI**: disabled integrations, views and
  buttons are not shown; toggle changes are saved and survive restart.
- **Drafts, editing and enhance**: unsaved-changes guard
  (Save as draft / Discard / Stay), inline editing of every test case,
  add-more-info Enhance, deduped Generate more, add case manually.
- **Editable integration settings**: connection fields for Jira, Azure
  DevOps, Slack, Figma, TestRail, Zephyr, Xray and the LLM providers in
  Settings, with masked write-only secrets and a test-connection ping.
- **QA agent with 22 skills**, including the Playwright
  planner → generator → healer workflow, failure analysis, coding
  standards, code review, security and performance review.
- **OpenAPI input**, **flaky-test analytics**, and
  **accessibility / visual regression / k6** skills.
- **Test-management export** to TestRail, Zephyr Scale and Xray
  (approved cases only by default) with duplicate detection.
- **Production hardening**: API-key auth, rate limiting, production
  toggle lock, audit log, metrics and security headers — each
  feature-toggled.
- Multi-provider LLM support (OpenAI, Anthropic Claude, Microsoft
  Foundry / Azure OpenAI, Amazon Bedrock, GitHub Models), each
  feature-toggled, with an offline engine that needs no API key.

[Unreleased]: https://github.com/mdmoeenajazkhan/ai-qa-agent/compare/v1.8.0...HEAD
[1.8.0]: https://github.com/mdmoeenajazkhan/ai-qa-agent/releases/tag/v1.8.0
