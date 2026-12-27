# ADR 0010: Public dataset from open sources only

| Status | Date |
|---|---|
| Shelved | 2026-12-27 |

## Context

The owner wants a trainable dataset for GitHub and Kaggle. Spotify's terms ban using Spotify content to train models, which includes the list of songs in a Spotify library and any field read from the Spotify API. Play history is personal data.

## Decision

Two separate datasets. The public one is built from open sources only: recordings chosen from MusicBrainz and ListenBrainz, audio fingerprints from Deezer previews, genres from MusicBrainz and ListenBrainz tags, and mood values from ReccoBeats' analysis of each Deezer preview (`POST /v1/analysis/audio-features`). ReccoBeats' catalogue values are not used, because its terms say its track metadata is aggregated from Spotify and lookups go by Spotify ID. It is published under CC BY-NC-SA 4.0 for non-commercial, educational use, with attribution, and ReccoBeats rows are removed on request. The private one is the owner's library, stays on the owner's machine, and is never published.

## Consequences

The public dataset can be larger than one library and carries no personal data. Commercial use is not permitted.

## Alternatives considered

Publish the owner's library (rejected: Spotify terms, personal data). CC0 without genres (rejected by the owner: less useful). ReccoBeats catalogue values (rejected: derived from Spotify). Genre labels only (kept as the fallback if preview analysis stopped working).

On 20 songs, preview-analysis values correlated with the catalogue values at 0.87 (energy), 0.87 (valence) and 0.95 (danceability), so the labels carry over well.

## Status note (2026-12-27)

Shelved. The fingerprint model failed on the library ([ADR 0011](0011-audio-fingerprints.md)), and CLAP fingerprints are the wrong input for predicting mood. The builder code stays in the repo, but no full build or release is planned until a better input is chosen.
