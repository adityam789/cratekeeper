# Datasets

**Shelved (2026-12-27).** The builder works, but no release is planned: CLAP fingerprints did not predict mood on the reference library ([ADR 0011](../docs/adr/0011-audio-fingerprints.md)). See [ADR 0010](../docs/adr/0010-dataset-sources.md).

Two datasets are built from this repo, and they are kept apart on purpose ([ADR 0010](../docs/adr/0010-dataset-sources.md)).

| Dataset | Songs | Published | Built by |
|---|---|---|---|
| [Open](open/README.md) | ListenBrainz's most listened recordings | Yes, under CC BY-NC-SA 4.0 | `cratekeeper dataset` |
| Library | One person's own library | Never. It stays in `~/.cratekeeper` | `cratekeeper audio` (fingerprints only) |

No Spotify data goes into the open dataset: songs come from ListenBrainz, metadata and genres from MusicBrainz and ListenBrainz, audio from Deezer previews, and mood labels from ReccoBeats' analysis of those previews. Spotify's Developer Policy forbids training models on Spotify content, so the library fingerprints are used only inside the app, to fill gaps for that one person.

The data files are not stored in git. They go to GitHub releases and Kaggle; `datasets/*/data/` and the lookup caches are gitignored.

Baselines are in [`training/`](../training/README.md).
