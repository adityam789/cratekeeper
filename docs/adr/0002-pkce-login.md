# ADR 0002: Log in with PKCE, no client secret

| Status | Date |
|---|---|
| Accepted | 2026-12-18 |

## Context

The code is public. A client secret in a public repo, or on every user's machine, is not a secret.

## Decision

Use the OAuth authorization-code flow with PKCE on a loopback redirect (`http://127.0.0.1:8899/callback`). Store tokens in `token.json` with mode 0600. Keep the old refresh token when Spotify does not return a new one.

## Consequences

Each user supplies only a client ID. A test fails if `.env.example` ever holds a value.

## Alternatives considered

Client-credentials flow (rejected: cannot read user data). Authorization code with a secret (rejected: cannot keep the secret).
