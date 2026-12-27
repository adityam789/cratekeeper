# ADR 0001: Local-first Python app

| Status | Date |
|---|---|
| Accepted | 2026-12-18 |

## Context

Cratekeeper reads a person's whole library and listening history. A hosted service would need accounts, storage of that data, and a server to run. The owner prefers Python.

## Decision

Build a Python 3.12 package that runs on the user's computer: a Typer CLI and a local FastAPI app, with data in SQLite under `~/.cratekeeper`. Tooling: uv, ruff, mypy, pytest, CI on Ubuntu and macOS.

## Consequences

Listening data never leaves the machine except as ISRC lookups to open-data services. No hosting cost. Phase 2 (a website for other people) needs a different deployment, covered by its own design.

## Alternatives considered

A hosted web app from the start (rejected: hosting, data custody, Spotify user limits). A TypeScript app (rejected: owner preference).
