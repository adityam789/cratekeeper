# ADR 0009: Browser app on 127.0.0.1 with a per-run token

| Status | Date |
|---|---|
| Accepted | 2026-12-23 |

## Context

A browser view is easier for browsing 1,400 songs and approving changes than a terminal. A local HTTP server can be reached by any web page the user visits.

## Decision

Serve FastAPI on 127.0.0.1 only. Reject Host headers other than `127.0.0.1:PORT` and `localhost:PORT` (DNS rebinding). Require a random token, written into the page, on every API call. Apply only a stored preview ID, once, within 10 minutes. The app calls the same modules as the CLI.

## Consequences

No accounts are needed. Other sites cannot drive the API. The app is single-user by design.

## Alternatives considered

Electron or a native app (rejected: heavier). No token (rejected: cross-site requests).
