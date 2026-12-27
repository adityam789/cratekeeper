# ADR 0010: Public dataset from open sources only

| Status | Date |
|---|---|
| Accepted | 2026-12-27 |

## Context

The owner wants a trainable dataset for GitHub and Kaggle. Spotify's terms ban using Spotify content to train models, which includes the list of songs in a Spotify library and any field read from the Spotify API. Play history is personal data.

## Decision

Two separate datasets. The public one is built from open sources only: recordings chosen from MusicBrainz and ListenBrainz, audio fingerprints from Deezer previews, genres from MusicBrainz, mood values from ReccoBeats. It is published under CC BY-NC-SA 4.0 for non-commercial, educational use, with attribution, and ReccoBeats rows are removed on request because ReccoBeats publishes no licence. The private one is the owner's library, stays on the owner's machine, and is never published.

## Consequences

The public dataset can be larger than one library and carries no personal data. Commercial use is not permitted.

## Alternatives considered

Publish the owner's library (rejected: Spotify terms, personal data). CC0 without genres (rejected by the owner: less useful).
