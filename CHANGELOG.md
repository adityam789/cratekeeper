# Changelog

Each entry is one merged pull request. Dates are merge dates.

## 2026-12-27

- #16 Open dataset and mood model marked as shelved.
- #15 Mood values for songs without catalogue values, from ReccoBeats' analysis of the Deezer preview; the CLAP fingerprint model was measured and not used ([ADR 0011](docs/adr/0011-audio-fingerprints.md)). Open dataset builder (`dataset`), datasheet and training baselines. Phase 2 design.
- #14 Engineering docs: HLD, LLD, ten decision records, AI model card and evaluation, runbook, security policy, changelog.
- #13 Extended history from several exports; recent plays from the API (`collect`, and inside `refresh`); snapshot stored after apply so the next preview reads nothing back.
- #12 Decade and recently saved playlists; account data export support; `refresh` with incremental Liked Songs sync, export hashing and playlist snapshot checks; "reorder" label.

## 2026-12-23

- #11 Browser app (`web`): Library, Ask and Playlists tabs on 127.0.0.1.
- #10 Plain-English requests (`ask`, `requests`) through a local model; mood, any-of and exclude conditions in recipes.

## 2026-12-21

- #9 Genre, style and mood playlists created on a real account.
- #8 Every song gets a genre and a mood: Deezer genres, same-artist and sound gap filling, nearest-mood assignment.
- #7 Genre and mood tagging from MusicBrainz, ListenBrainz, ReccoBeats and Wikipedia.

## 2026-12-20

- #6 First real write recorded.
- #5 Shorter Top band names; `.env.example` guard test; Last.fm replaced.

## 2026-12-19

- #4 README, user guide, HLD, LLD, roadmap and progress page.
- #3 Top playlists from play history, recipes, preview, apply and undo.
- #2 PKCE login and resumable library sync.
- #1 Project foundation, storage and CI.
