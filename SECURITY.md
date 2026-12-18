# Security Policy

## Supported versions

Only the latest release on the `main` branch is supported with security
fixes.

## Reporting a vulnerability

Please do not open a public issue for security vulnerabilities. Instead,
use GitHub's private vulnerability reporting for this repository
(**Security → Report a vulnerability**) so the report stays private until
a fix is available.

Include what you found, how to reproduce it, and the potential impact.
You should receive an acknowledgement within a few days.

## Security notes for self-hosting

- The app is offline-first and needs no API key for the built-in engine.
- Provider and integration credentials are read from environment
  variables, or saved through Settings → Integrations. Saved secrets are
  stored in the local SQLite database and are never returned by the API;
  for production deployments, prefer environment variables and set
  `QA_AGENT_ENV=production`, which locks runtime feature-toggle changes.
- Enable API-key auth (`FEATURE_AUTH` with `QA_AGENT_API_KEY`) and serve
  over TLS before exposing the app beyond your own machine.
