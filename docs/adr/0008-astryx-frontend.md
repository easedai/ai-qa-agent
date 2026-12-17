# ADR-0008: Astryx design system frontend (React), vanilla fallback kept

- Status: Accepted (supersedes ADR-0004 for the primary frontend)
- Date: 2026-12-18

## Context

ADR-0004 chose a vanilla JS frontend for zero-build simplicity. The
UI has since grown (agent trace, toggles panel, filters, exports) and
the project wants a professional, accessible component system.
[Astryx](https://astryx.atmeta.com) is Meta's open-source (MIT) React
design system: 170+ accessible components, themes with dark mode, and
a CLI whose documentation is designed for AI coding agents as well as
people. It requires React 19+ and is currently in beta (0.7.x), so
breaking changes between minor versions are possible.

## Decision

Build the primary frontend in `frontend/` with React 19 + Vite +
Astryx (`@astryxdesign/core`, neutral theme), reusing the exact API
and `data-testid` hooks of the vanilla UI. FastAPI serves
`frontend/dist` at `/` when it is built and `FEATURE_ASTRYX_FRONTEND`
is on; otherwise it serves the vanilla frontend in `app/static`,
which is kept as a zero-build fallback. Docker builds the frontend in
a Node stage and copies `dist` into the Python image.

## Consequences

- Professional components, theming and accessibility from Astryx;
  the Astryx CLI (`npx astryx component <Name>`, `doctor`) documents
  the exact installed version for humans and agents.
- A build step now exists for the primary UI (`cd frontend && npm ci
  && npm run build`); clone-and-run still works via the fallback.
- Bundle is heavier (~300 KB gzipped JS) and Astryx is beta: pin
  versions, upgrade deliberately with `npx astryx upgrade`.
- Playwright e2e hooks (`generate-btn`, `agent-btn`, `features-panel`,
  `feature-*`) are preserved across both frontends.
