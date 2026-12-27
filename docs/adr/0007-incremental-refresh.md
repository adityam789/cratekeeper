# ADR 0007: Every re-run is incremental and idempotent

| Status | Date |
|---|---|
| Accepted | 2026-12-27 |

## Context

The owner adds songs and listens daily, downloads exports now and then, and requires that nothing is counted twice and no finished work is redone.

## Decision

Plays have a natural primary key; export files are skipped by SHA-256; extended history replaces account data, which replaces API plays, in overlapping periods. Liked Songs are read only up to the first known song unless something was unliked. Managed playlists are not read back while their Spotify snapshot is unchanged. Lookups run only when due. `refresh` runs all of it and prints what changed.

## Consequences

A refresh with nothing new went from 42 s to 3 s. Each rule has a test. The snapshot shortcut trusts Spotify's snapshot IDs to change on every edit.

## Alternatives considered

Full re-read every time (rejected: slow, wastes quota). Change timestamps (rejected: Spotify exposes none for playlists).
