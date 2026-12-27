# Roadmap

Status as of 2026-12-27. Each item is one or more merged pull requests; see the [changelog](../CHANGELOG.md).

## Phase 1: works for one listener

| Step | Scope | Status |
|---|---|---|
| 1. Foundation | Package, storage, tests, CI on Ubuntu and macOS | Done (#1) |
| 2. Login and sync | PKCE login, resumable library sync | Done (#2) |
| 3. Top playlists | History import, recipes, preview, apply, undo | Done (#3), first real write (#6) |
| 4. Genre and mood | Open-data tagging, gap filling, hand check round 1 (94% genres, 90% labelled moods) | Done (#7, #8), 34 playlists live (#9) |
| 5. Requests and web app | `ask` with a local model (#10), browser app (#11), decades and Fresh (#12) | Done |
| History and refresh | Account data, extended history, API recent plays; incremental `refresh` (3 s when nothing changed) | Done (#12, #13) |
| 6. Audio model and dataset | Audio fingerprints from Deezer previews; mood prediction for songs without measured values, evaluated on held-out songs; a public dataset from open sources, and training code kept separate for GitHub and Kaggle ([ADR 0010](adr/0010-dataset-sources.md)) | In progress |

Open items in phase 1:

- Hand check round 2: 100 guessed songs in `review.csv`, not yet scored.
- A fixed evaluation set for `ask` (planned in the [model card](ai/ask-model-card.md#evaluation)).
- Renaming a recipe's `name` does not rename an existing playlist.
- A genre that falls below `min_songs` leaves its old playlist un-updated.

## Phase 2: other listeners

| Step | Scope | Status |
|---|---|---|
| 7. Website | Visitors sort their own libraries. Needs per-user storage, background jobs, and either a visitor-supplied Spotify app ID or Spotify's Business tier | Design |
