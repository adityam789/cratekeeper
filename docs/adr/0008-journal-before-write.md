# ADR 0008: Journal before every write; only managed playlists

| Status | Date |
|---|---|
| Accepted | 2026-12-19 |

## Context

Writing to someone's Spotify account is the riskiest thing the app does. A crash mid-write, or a user's own edit, must not lead to lost songs.

## Decision

The `managed` table is the only list of playlists the app may write. The planner is read-only. The executor writes a pending journal row with the current contents before each change, records "last written", and marks the row done after. Undo walks the latest run backwards and skips playlists edited since.

## Consequences

Every change can be previewed and undone for 30 days. A user's edit is detected and left alone unless `--force`. A crash after Spotify creates a playlist but before its ID is saved leaves an empty playlist behind.

## Alternatives considered

Write directly and hope (rejected). Copy every playlist before writing (rejected: the journal holds the same information).
