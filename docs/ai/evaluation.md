# Evaluation of genre and mood tags

Genres and moods come from open data and from gap-filling rules ([LLD section 10](../architecture/LLD.md#10-genre-scoring)). They are checked by a person, because there is no ground truth to compare against.

## Method

1. `cratekeeper review` writes a simple random sample of 100 songs (seed 1) to `~/.cratekeeper/review.csv`, with each song's genres, moods and where each came from. `--filled` samples only songs whose genre or mood was guessed.
2. The owner marks the genre column and the mood column y or n.
3. `cratekeeper review --score` reports accuracy overall and per source: for genres the tag source (song-level, artist-level, same artist, sound), for moods measured or estimated.

The sample is the owner's library and the judge is the owner, so the numbers measure fit to one listener's taste, not general accuracy.

## Round 1 (2026-12-21)

| Group | Right | Checked | Accuracy |
|---|---|---|---|
| Genre from song-level tags | 45 | 48 | 94% |
| Genre from artist-level tags | 7 | 8 | 88% |
| Songs with no genre | 0 | 10 | 0% |
| Mood, where a mood was assigned | 18 | 20 | 90% |
| Mood "none" (no data) | 0 | 16 | 0% |

Reviewer notes: "pop is either redundant or not specific" and "missing the bollywood part".

Changes made in response:

- Broad genres such as pop are dropped when a specific genre exists, and style playlists skip them.
- Scene families (Desi, Latin, Afro & Caribbean) are kept beside style genres.
- Deezer album genres were added, which supply Bollywood (mapped to filmi, family Desi).
- Every song now gets a genre (same artist, then sound) and a mood (nearest mood when none matches; features estimated from genre when none were measured).

Coverage after the changes: 98.9% of songs have a genre and 98.8% have mood values.

## Round 2

100 songs whose tags were guessed are in `review.csv`. Not yet scored. Step 6 will add a held-out evaluation for audio-predicted mood values, measured against ReccoBeats values for songs that have both.
