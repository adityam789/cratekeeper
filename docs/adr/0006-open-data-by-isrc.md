# ADR 0006: Genres and mood values from open data, keyed by ISRC

| Status | Date |
|---|---|
| Accepted | 2026-12-20 |

## Context

Spotify no longer offers audio features, popularity or artist genres to new apps. Tested in December 2026: none of 40 artists had genres.

## Decision

Look up each ISRC in MusicBrainz, ListenBrainz, ReccoBeats, Deezer and, for untagged songs, Wikipedia infoboxes. Store results keyed by ISRC, with one `lookups` row per song and source. Score tags by level and votes. Fill gaps from the same artist, then from sound.

## Consequences

98.9% of songs have a genre and 98.8% have mood values on the reference library. The first run takes about 25 minutes. Open-data rows are not Spotify content, so they survive the 30-day expiry and a resync. MusicBrainz tags are CC BY-NC-SA 3.0.

## Alternatives considered

Last.fm (rejected: new API keys appeared to need a paid plan). Scraping search engines (rejected: fragile, unneeded). Asking an LLM for genres (rejected: Spotify policy and hallucination).
