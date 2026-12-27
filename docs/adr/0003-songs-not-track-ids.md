# ADR 0003: Group tracks into songs

| Status | Date |
|---|---|
| Accepted | 2026-12-18 |

## Context

One song often has several Spotify track IDs: the single, the album version, a remaster, a regional release. Counting plays per track ID splits a favourite across several entries.

## Decision

Define `song_key` as normalised artist and title, without featured-artist credits and reissue labels. Plays add up per song. A playlist holds each song once, as its earliest saved release. "Live", "Remix" and "Acoustic" stay distinct.

## Consequences

Rankings match what a listener means by "a song". Two different songs with the same artist and title would merge; this has not been seen in the reference library.

## Alternatives considered

ISRC as the key (rejected: remasters get new ISRCs). Track ID (rejected: splits plays).
