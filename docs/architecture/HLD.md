# High-level design

```mermaid
flowchart LR
  S[(Spotify Web API)] -->|liked songs, own playlists| Y[sync]
  E[Streaming history export] --> I[import]
  O[(MusicBrainz, ListenBrainz,<br/>ReccoBeats, Wikipedia)] -->|by ISRC| N[enrich]
  N --> D
  Y --> D[(SQLite)]
  I --> D
  D --> L[library: one row per song]
  R[Recipe YAML] --> B[recipe: wanted playlists]
  U[Your request] --> M[local model, Ollama] -->|rule only| Q[requests.yaml]
  Q --> B
  L --> B
  B --> P[planner: compare]
  S -->|current playlists| P
  P -->|you confirm| X[executor + journal]
  X -->|writes| S
```

The flow is one-way: read, decide, compare, then write. Only the executor writes to Spotify, so safety rules live in one place.

## Decisions

- **Local Python app.** Your data stays on your computer, and no server is needed.
- **Login without a secret (PKCE).** A public project can't keep a client secret, so it doesn't use one.
- **Play counts come from the user's export.** The Spotify API has no play counts. Both export kinds are read, and each play is stored once.
- **Refresh does only new work.** Liked Songs are read up to the first known song, unchanged playlists are skipped by snapshot, known export files by hash, and looked-up songs by date. A refresh with nothing new takes seconds.
- **Songs, not track IDs.** One song often has several IDs. Plays are added up across releases, and a playlist holds each song once.
- **Recipes are data, not code.** Opening someone else's recipe can't run anything. The planned language model will write recipes, so its output gets the same checks.
- **Open data is keyed by ISRC.** Genre and mood rows aren't Spotify content, so they don't expire with it, and they survive a resync.
- **Web lookups without AI.** Wikipedia infoboxes list genres in a fixed field, so a parser reads them. That keeps Spotify data away from any model.
- **The model writes rules, not playlists.** For `ask`, a local model turns the user's sentence into a recipe rule. It sees the sentence and the field list, nothing from Spotify, so Spotify's ban on feeding its content to AI holds. The rule is checked like any recipe, then matched against the library here.
- **Browser app on 127.0.0.1.** `web.py` is a thin FastAPI layer over the same modules as the CLI. It checks the Host header (against DNS rebinding) and a per-start token on every API call (against other sites' pages), and applies only the exact preview the user saw.
- **Own playlists only.** The `managed` table lists the playlists the app created. It never writes to anything else.

## Limits set by Spotify (checked December 2026)

- Energy, mood and popularity aren't available, so genre and mood need open data: MusicBrainz, ListenBrainz and ReccoBeats.
- The [developer policy](https://developer.spotify.com/policy) bans feeding Spotify content to AI models. Planned AI features will use only the user's words and open data.
- The same policy restricts analysing Spotify content, and the terms ban indefinite storage. The app is for personal use, deletes data a sync hasn't refreshed for 30 days, and offers a full wipe. This reduces the risk but does not remove it.
- Request quotas are unpublished, so sync saves its place after each page.
