# Cratekeeper

[![ci](https://github.com/adityam789/cratekeeper/actions/workflows/ci.yml/badge.svg)](https://github.com/adityam789/cratekeeper/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Sorts your Spotify library into playlists and keeps them up to date. It runs on your computer.

**Works today**

- Top playlists in bands (1–100, 101–500, 501–1,000 and so on), ranked by your real play counts.
- Genre playlists, broad (Hip-Hop, House) and detailed (Pop Rap, Progressive House).
- Mood playlists: Hype, Feel good, Chill, Melancholy, Dark and intense, Late night, Focus, Workout.
- Decades (Era · 2010s), and songs saved in the last 60 days.
- Forgotten favourites, and songs you usually skip.
- Playlists from a plain-English request, such as `ask "sad bollywood from the 90s"`. A model on your computer writes the rule and sees only your words.
- Your own rules, in a small [recipe](src/cratekeeper/recipes/default.yaml) file you can share.
- A preview before every change, and undo after it.

- A browser app: `cratekeeper web` to browse your songs by genre and mood, ask, preview, apply and undo. See the [roadmap](docs/ROADMAP.md).

Login, sync and preview have run on a real account. The first real apply created four Top playlists. Undo has only been tested against a simulated Spotify.

## Quick start

You need [uv](https://docs.astral.sh/uv/), Spotify Premium and a free Spotify app ID. The [user guide](docs/user-guide.md) covers each step.

```bash
git clone https://github.com/adityam789/cratekeeper.git && cd cratekeeper
make setup
cp .env.example .env              # then paste your client ID into .env
uv run cratekeeper login
uv run cratekeeper sync
uv run cratekeeper enrich --wikipedia   # genres and moods, a few minutes
uv run cratekeeper preview        # changes nothing
uv run cratekeeper apply
uv run cratekeeper refresh --history "Spotify Account Data"   # later: just refresh
uv run cratekeeper web           # or do it all in the browser
```

## What it will and won't touch

- It only writes to playlists it created. Liked Songs and your other playlists are read-only to it.
- If you edit or delete one of its playlists, it leaves that playlist alone unless you pass `--force`.
- Your library copy, play history and login stay in `~/.cratekeeper`. `cratekeeper disconnect` deletes them.

## Documentation

- [User guide](docs/user-guide.md)
- [High-level design](docs/architecture/HLD.md)
- [Low-level design](docs/architecture/LLD.md)
- [Roadmap](docs/ROADMAP.md)
- [Contributing](CONTRIBUTING.md)

Not affiliated with Spotify. For personal, non-commercial use.
