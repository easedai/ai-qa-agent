# ADR-0004: Vanilla JS frontend with no build step

- Status: Superseded by ADR-0008 for the primary frontend; the vanilla UI remains as a zero-build fallback
- Date: 2026-12-18

## Context

The UI is a form, a results list, an agent trace and a toggles panel.
A React/Vite toolchain would add install time, build configuration and
dependency churn disproportionate to the interface, and would make the
repo harder for QA engineers (the audience) to run and read.

## Decision

Serve static HTML/CSS/vanilla JavaScript from FastAPI. No build step,
no frontend dependencies. Use native controls, `data-testid` hooks for
Playwright, and OS-driven dark mode.

## Consequences

- Clone-and-run in one command; the whole UI is three readable files.
- No component model or state library; if the UI grows (projects,
  review queues), revisit with a framework and a new ADR.
- All rendering escapes user/LLM content manually — covered by care in
  `escapeHtml` and kept in one place.
