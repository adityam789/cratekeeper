# Cratekeeper

[![ci](https://github.com/adityam789/cratekeeper/actions/workflows/ci.yml/badge.svg)](https://github.com/adityam789/cratekeeper/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)

Cratekeeper sorts a Spotify library into playlists and keeps them up to date. It runs on your computer, writes only to playlists it created, and shows every change before making it.

| Playlists | Built from |
|---|---|
| Top · 0001–0100, 0101–0500, 0501–1000 … | Your own play counts from Spotify's data exports |
| Genre · Hip-Hop, Desi, House … and Style · Pop Rap, Filmi, Trap … | Open genre data (MusicBrainz, ListenBrainz, Deezer, Wikipedia) |
| Mood · Hype, Chill, Melancholy, Late night, Focus, Workout … | Energy, valence, tempo and similar values from ReccoBeats |
| Era · 1990s … 2020s, Fresh · Saved in the last 60 days | Release year and date saved |
| Rediscover · Forgotten favourites, Clean up · Usually skipped | Play and skip history |
| Mix · anything you ask for | A sentence such as "sad bollywood from the 90s", turned into a rule by a model on your computer |

A song can be in many playlists. Rules live in a [recipe](src/cratekeeper/recipes/default.yaml) file you can edit and share.

## How it works

```mermaid
flowchart LR
  spotify[(Spotify)] -->|library, recent plays| ingest[sync and history]
  exports[/Your data exports/] --> ingest
  open[(Open data)] -->|by ISRC| enrich[genres and moods]
  ingest --> db[(SQLite on your machine)]
  enrich --> db
  db --> rules[recipe rules]
  ask[local LLM: sentence to rule] --> rules
  rules --> plan[preview] -->|you confirm| write[journaled write] --> spotify
```

- No Spotify data is sent to an AI model. The model behind `ask` sees only your sentence.
- Every re-run is incremental. A refresh with nothing new takes about 3 seconds, and no play is counted twice.
- Every write is journaled first and can be undone.

Phase 1 is in daily use on a 1,402-song library with 163,851 plays and 45 managed playlists. Phase 2, a website for other listeners, is in design. See the [roadmap](docs/ROADMAP.md).

## Quick start

You need [uv](https://docs.astral.sh/uv/), Spotify Premium and a free Spotify app ID ([user guide, step 1](docs/user-guide.md#1-create-a-spotify-app-id)).

```bash
git clone https://github.com/adityam789/cratekeeper.git && cd cratekeeper
make setup
cp .env.example .env                  # paste your client ID into .env
uv run cratekeeper login
uv run cratekeeper sync
uv run cratekeeper enrich --wikipedia # genres and moods, about 25 minutes the first time
uv run cratekeeper refresh --history ~/Downloads/my_spotify_data.zip   # your export, if you have one
uv run cratekeeper web                # browse, ask, preview and apply in the browser
```

After that, `uv run cratekeeper refresh` catches up whenever you have saved or played more.

## Documentation

| | |
|---|---|
| [User guide](docs/user-guide.md) | Setup, commands, recipes, exports |
| [Runbook](docs/operations/runbook.md) | Problems and fixes |
| [High-level design](docs/architecture/HLD.md) | Goals, architecture, flows, data model, security, risks |
| [Low-level design](docs/architecture/LLD.md) | Modules, schema, algorithms, API contracts |
| [Decision records](docs/adr/README.md) | Why it is built this way |
| [AI and data quality](docs/ai/README.md) | Model card, evaluation |
| [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Changelog](CHANGELOG.md) | Working on the code |

## Data and terms

Your library copy, play history and login stay in `~/.cratekeeper`, and `cratekeeper disconnect` deletes them. Spotify data is deleted 30 days after the last sync that saw it, because Spotify's terms do not allow keeping it indefinitely. Genre tags from MusicBrainz are CC BY-NC-SA 3.0. The code is MIT.
