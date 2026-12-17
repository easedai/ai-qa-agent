# ADR-0006: Credentials from environment only; local-first, no auth yet

- Status: Accepted
- Date: 2026-12-18

## Context

Integrations need API tokens. Accepting credentials through API
requests or storing them in the app would create a secret-handling
problem far bigger than the product. The app currently has no user
accounts and is intended to run locally or in a trusted environment.

## Decision

- Credentials are read **only** from environment variables.
- Status endpoints report whether an integration is configured, never
  credential values; errors name missing variables, not values.
- No authentication in v1; the app is local-first. Runtime feature
  toggles are in-memory for local/demo use.

## Consequences

- No secret storage, rotation or leakage surface in the app itself.
- Deploying publicly requires adding authentication, env-controlled
  toggles and rate limiting first — recorded here so it is not
  forgotten.
- Multi-user/team features wait for that auth work.
