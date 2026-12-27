# ADR 0011: Fill mood gaps by analysing previews, not with a fingerprint model

| Status | Date |
|---|---|
| Accepted | 2026-12-27 |

## Context

About 17% of the reference library had no mood values from ReccoBeats' catalogue, so their moods were estimated from genre averages. Deezer has a 30-second preview for most songs, found by ISRC, and the owner checked that Deezer's terms allow this use. Two ways to use the preview were built and measured on the library.

**A. Fingerprint model.** Each preview was embedded with CLAP (`laion/larger_clap_music`, 512 numbers) and a ridge regression was fitted from fingerprint to each mood value, on the 1,099 songs with catalogue values. Results with 5-fold cross validation:

| Value | Held-out R² (best α) |
|---|---|
| energy | 0.31 |
| valence | 0.06 |
| danceability | 0.14 |

Nearest neighbours (k = 10 to 50) did worse. For genres, the 10 most similar fingerprints named a correct genre for 10% of 1,277 held-out songs and the right family for 45%. The existing guess from mood values got 26% and 41% on the same songs.

**B. Preview analysis.** ReccoBeats has an endpoint that computes mood values from an uploaded audio file. On 20 library songs, its values for the Deezer preview matched its catalogue values with correlations of 0.87 (energy), 0.87 (valence) and 0.95 (danceability).

## Decision

Use B in the app. During lookups, a song with no catalogue values has its Deezer preview sent to ReccoBeats' analysis endpoint, once. The values are stored in `preview_features` and marked as `preview` wherever the app shows where a song's mood came from. The audio is held in memory and never written to disk.

Do not use A in the app. Its mood predictions are too weak to beat a genre average, and its genre guesses are worse than the current fallback. Not fitting a model inside the app also avoids training on catalogue values that ReccoBeats looks up by Spotify ID.

CLAP fingerprints are kept for the open dataset ([ADR 0010](0010-dataset-sources.md)), where labels come from preview analysis and the training code is separate (`training/`). The 1,325 library fingerprints already computed stay in the `audio` table for a possible "sounds like this" feature. Nothing writes to that table now.

## Consequences

The app needs no machine-learning packages; torch and transformers are only in the `dataset` extra. A new song costs three requests (Deezer track, preview file, analysis). Songs with no Deezer preview still fall back to the genre average. The analysis values are a model's output and may drift from catalogue values for some songs, most for acousticness (correlation 0.61) and tempo (0.69).

## Alternatives considered

Fine-tuning an audio network on one library (too little data). librosa descriptors (weaker than CLAP, which already lost). Spotify previews (Spotify content, and no longer offered).
