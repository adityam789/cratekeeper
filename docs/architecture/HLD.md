# Cratekeeper: high-level design

| | |
|---|---|
| Status | Phase 1 in use on one account. Phase 2 (hosted website) in design |
| Owner | adityam789 |
| Last reviewed | 2026-12-27 |
| Related | [LLD](LLD.md), [decision records](../adr/README.md), [AI docs](../ai/README.md), [runbook](../operations/runbook.md) |

## 1. Problem

Spotify lets a listener save songs but gives little help organising them. A library of 1,400 liked songs ends up as one long list. Spotify's own sorting is limited to date added, title, artist and album, and its yearly summary is a one-off story, not playlists you can keep using.

Cratekeeper turns a library into a set of playlists that stay current: most played songs in ranked bands, broad and detailed genres, moods, decades, recently saved songs, forgotten favourites and songs usually skipped. It also builds playlists from a sentence such as "sad bollywood from the 90s". A song can sit in many playlists at once.

## 2. Goals and non-goals

Goals:

1. Build and maintain playlists from rules, for one person's library, with no manual sorting.
2. Never damage the user's own data. Only playlists the app created are written, every write can be previewed first, and a run can be undone.
3. Respect Spotify's developer terms, in particular the ban on feeding Spotify content to AI models.
4. Keep every re-run incremental: no play counted twice, no lookup or read repeated when nothing changed.
5. Run on a laptop with no server and no paid service.

Non-goals for phase 1:

- Hosting for other people. That is phase 2 (section 13).
- Recommending songs that are not already in the library.
- Real-time updates. Playlists change when the user runs `refresh`.
- Playlist folders. The Spotify Web API cannot create them.

## 3. Requirements

### Functional

| ID | Requirement |
|---|---|
| F1 | Read Liked Songs and the playlists the user owns, resumably |
| F2 | Read play history from both Spotify export kinds and from the API's recent plays |
| F3 | Rank songs by the user's own play counts, falling back to Spotify's top list |
| F4 | Give each song genres and mood values from open data sources |
| F5 | Describe playlists as declarative rules (recipes) that can be shared |
| F6 | Turn a plain-English request into a rule, with the user approving it |
| F7 | Preview every change, write only after confirmation, and undo a run |
| F8 | Offer the same functions in a terminal and in a local browser app |

### Non-functional

| ID | Requirement | How it is met | Evidence |
|---|---|---|---|
| N1 | Listening data stays on the machine | SQLite in `~/.cratekeeper` (mode 0700), no telemetry, local LLM | Design |
| N2 | No Spotify content reaches an AI model | The LLM sees only the user's sentence and a fixed field list | Test asserts the request body |
| N3 | No write outside managed playlists | The `managed` table is the write allow-list; user edits are detected | Tests for edit, delete, force |
| N4 | Idempotent re-runs | Primary keys on plays, file hashes, lookup dates, playlist snapshots | One test per source |
| N5 | Low cost when nothing changed | Incremental sync, snapshot checks | 3 s on 1,402 songs and 45 playlists (was 42 s) |
| N6 | Survive quota limits | Each page and lookup is committed; re-runs resume | Tests with injected 429s |
| N7 | Bounded retention | Spotify rows expire after 30 days; `disconnect` wipes everything | Tests |

## 4. System context

```mermaid
flowchart LR
  user([Listener])
  subgraph laptop[User's computer]
    ck[Cratekeeper<br/>CLI and local web app]
    ollama[Ollama<br/>local LLM]
    db[(SQLite<br/>~/.cratekeeper)]
  end
  spotify[(Spotify Web API)]
  exports[/Spotify data exports<br/>zip or folder/]
  open[(Open data:<br/>MusicBrainz, ListenBrainz,<br/>ReccoBeats, Deezer, Wikipedia)]

  user -->|commands, requests, approvals| ck
  exports -->|play history| ck
  ck <-->|library, recent plays, playlist writes| spotify
  ck -->|ISRC lookups| open
  ck -->|the user's sentence only| ollama
  ck <--> db
```

Spotify and the open-data services are outside the machine. Ollama runs on the machine and receives no Spotify data. The browser app listens on 127.0.0.1 only.

## 5. Architecture

The code is a pipeline with one direction of flow: read, enrich, decide, compare, write.

```mermaid
flowchart TB
  subgraph ingest[Ingest]
    sync[sync.py<br/>library copy]
    history[history.py<br/>plays from 3 sources]
    enrich[enrich/*<br/>genres, mood values]
  end
  subgraph model[Library model]
    library[library.py<br/>one Song per song]
    tags[tags.py<br/>genre scoring, gap filling]
  end
  subgraph decide[Decide]
    recipe[recipe.py<br/>rules to wanted playlists]
    ask[ask.py<br/>sentence to rule]
  end
  subgraph write[Write]
    planner[planner.py<br/>compare, read-only]
    executor[executor.py<br/>journal, write, undo]
  end
  sync & history & enrich --> db[(SQLite)]
  db --> library
  tags --> library
  library --> recipe
  ask -->|requests.yaml| recipe
  recipe --> planner --> executor
```

`cli.py` and `web.py` sit on top and call the same functions.

| Layer | Modules | Notes |
|---|---|---|
| Interfaces | `cli.py`, `web.py`, `web.html` | Thin. The web app receives its factories through a `Deps` object, so tests pass fakes |
| Spotify access | `spotify/auth.py`, `spotify/client.py` | PKCE login, retries, quota detection. The only code that talks to Spotify |
| Ingest | `sync.py`, `history.py`, `refresh.py` | Resumable and idempotent. See [ADR 0007](../adr/0007-incremental-refresh.md) |
| Open data | `enrich/http.py`, `enrich/sources.py`, `enrich/pipeline.py`, `enrich/vocab.py` | Per-host rate limits, one lookup per song per source |
| Library model | `library.py`, `songs.py`, `tags.py` | Joins tracks, plays and tags into `Song` objects in memory |
| Rules | `recipe.py`, `recipes/default.yaml`, `ask.py` | Pydantic-validated YAML. LLM output goes through the same validation |
| Writes | `planner.py`, `executor.py` | The planner never writes. The executor is the only writer and journals first |

## 6. Key flows

### Refresh

```mermaid
sequenceDiagram
  actor U as User
  participant C as cli refresh
  participant S as Spotify
  participant D as SQLite
  participant O as Open data
  U->>C: cratekeeper refresh
  C->>S: playlists, Liked Songs up to the first known song
  C->>D: new library rows
  C->>D: plays from remembered exports (unchanged files skipped by hash)
  C->>S: last 50 plays
  C->>D: plays not already covered by an export
  C->>O: lookups for songs not yet looked up
  C->>C: build wanted playlists from recipe and requests
  C->>S: list playlists with snapshots
  Note over C,S: playlists with an unchanged snapshot are not read back
  C-->>U: what changed, and the preview
  U->>C: confirm
  C->>D: journal row (pending)
  C->>S: replace songs
  C->>D: journal done, snapshot stored
```

### Apply and undo

1. The planner classifies each wanted playlist: create, update, reorder, no change, edited by you, or deleted by you.
2. The executor writes a `pending` journal row with the playlist's current songs before changing anything.
3. It records the new song list as "last written", writes to Spotify in batches of 100, marks the row `done` and stores the snapshot Spotify reports.
4. `undo` walks the latest run backwards. It restores earlier song lists and removes playlists the run created, but skips any playlist the user edited since.

### Plain-English request

```mermaid
sequenceDiagram
  actor U as User
  participant A as ask.py
  participant L as Ollama (local)
  participant D as Library in memory
  U->>A: "calm songs with no vocals to study"
  A->>L: fixed system prompt, the sentence, JSON schema
  L-->>A: genres, moods, numbers, sort, limit, name
  A->>A: map words to known genres and moods, drop no-op limits
  A->>D: count matches, loosen sound limits if under 10
  A-->>U: the rule in plain words, match count, sample songs
  U->>A: keep it (saved to requests.yaml)
```

The model never sees which songs matched. See [ADR 0005](../adr/0005-llm-writes-rules-not-playlists.md) and the [model card](../ai/ask-model-card.md).

## 7. Data model

```mermaid
erDiagram
  tracks ||--o{ library_items : "saved in"
  tracks }o--o| recordings : "isrc"
  recordings ||--o{ genre_tags : "isrc"
  recordings ||--o| features : "isrc"
  managed ||--o{ journal : "key"
  tracks {
    text id PK
    text song_key
    text isrc
    real fetched_at
  }
  library_items {
    text source PK
    text track_id PK
    text added_at
  }
  plays {
    text ts PK
    text track_id PK
    int ms_played PK
    text song_key
    int skipped
  }
  genre_tags {
    text isrc PK
    text genre PK
    text level PK
    int votes
  }
  features {
    text isrc PK
    real energy
    real valence
    real tempo
  }
  managed {
    text key PK
    text playlist_id
    text last_uris
    text snapshot
  }
  journal {
    int id PK
    text run_id
    text action
    text before_uris
    text status
  }
```

Plays join to tracks through `song_key`, the normalised artist and title that groups several releases of one song. Data falls into three retention classes:

| Class | Tables | Retention |
|---|---|---|
| Spotify content | `tracks`, `library_items`, `top_songs`, `sync_state` | Deleted 30 days after the last sync that saw it |
| The user's own data | `plays`, `managed`, `journal` (30 days), `meta` | Until `disconnect` |
| Open data, keyed by ISRC | `lookups`, `recordings`, `genre_tags`, `features`, `preview_features`, `audio` | Kept; refreshed after 180 days |

Column definitions are in the [LLD](LLD.md#3-schema).

## 8. External dependencies

| Service | Used for | Auth | Limit handling | If it fails |
|---|---|---|---|---|
| Spotify Web API | Library, recent plays, top songs, playlist writes | OAuth PKCE | Retry-After on 429; stop on `QUOTA_EXCEEDED` or a wait over 60 s | Command stops, progress saved |
| MusicBrainz | ISRC to recording, genre tags | None | 1.1 s between requests | Song stays untagged until the next run |
| ListenBrainz | Recording, album and artist tags | None | 0.5 s | Same |
| ReccoBeats | Energy, valence, tempo and other mood values | None | 0.5 s, 40 IDs per request | Mood estimated from genre |
| Deezer | Album genres; 30-second previews | None | 0.15 s | Fewer genre tags; mood estimated from genre |
| Wikipedia | Infobox genres, only for untagged songs | None | 0.2 s | Song stays untagged |
| Ollama | `ask` | Local | 120 s timeout | `ask` says how to start Ollama |

Spotify facts that shaped the design, checked December 2026: audio features, popularity and artist genres are not available to new apps; Personal-tier apps allow a small number of users; there is no play-count endpoint; `recently-played` returns at most 50 plays; playlist folders cannot be created through the API.

## 9. Security and privacy

| Threat | Mitigation |
|---|---|
| Client secret leaked from a public repo | No secret is used (PKCE). `.env` is git-ignored; a test fails if `.env.example` holds a value |
| Token theft from disk | `token.json` is written with mode 0600 in a 0700 folder |
| Another web page calling the local API | A random per-run token is required on every `/api/` call; no CORS headers are sent |
| DNS rebinding against the local server | The Host header must be `127.0.0.1:PORT` or `localhost:PORT` |
| Clickjacking | `X-Frame-Options: DENY` |
| A stale or replayed apply | Apply takes a preview ID that is valid once, for 10 minutes |
| Script injection through song titles | Titles are escaped before they enter the page |
| A shared recipe running code | Recipes are YAML data validated by Pydantic; nothing in them is executed |
| Prompt injection through a request | The model can only produce a rule, validated against a schema and the known vocabulary. It has no route to Spotify |
| A personal export committed to git | `.gitignore` covers both export folder names and file patterns |
| Spotify content sent to an AI model | `ask` never receives Spotify data; dataset work uses open sources only ([ADR 0010](../adr/0010-dataset-sources.md)) |

Vulnerability reports: see [SECURITY.md](../../SECURITY.md).

## 10. Reliability and failure modes

| Failure | Behaviour |
|---|---|
| Quota exhausted mid-sync | Each page is committed with its offset; the next run continues from there |
| Library changed while a sync was paused | A total or snapshot mismatch restarts that source from offset 0 |
| Crash between the journal row and the write | The next preview sees the playlist as edited; `undo` restores it |
| Crash after Spotify created a playlist but before its ID was saved | An empty playlist is left behind. Known limit |
| A write half done | Contents differ from "last written", so the planner marks it edited instead of trusting it |
| Open-data source down | `SourceError` after 6 retries; finished lookups are kept |
| User edits a managed playlist | Detected through snapshot and contents; left alone unless `--force` |
| The same play from two sources | Extended history wins, then account data, then the API. API copies within 10 minutes of the same song in an export are dropped |

## 11. Quality

- 88 tests run on Ubuntu and macOS for every pull request. They use an in-memory fake of the Spotify API (`tests/fake_spotify.py`) and fakes for every open-data source and Ollama. No test reaches the network.
- `ruff` and `mypy --disallow-untyped-defs` must pass before a merge.
- Tag quality is measured by hand checks on samples of 100 songs ([evaluation](../ai/evaluation.md)). In round 1, song-level genres were 94% right and labelled moods 90%.

## 12. Measured on the reference library

| Metric | Value |
|---|---|
| Songs | 1,402 (1,441 tracks across Liked Songs and 14 playlists) |
| Plays | 163,851 from February 2019, plus recent API plays |
| Managed playlists | 45 |
| Songs with a genre | 98.9% |
| Songs with mood values | 98.8% (82% measured, the rest estimated from genre) |
| First full enrichment | About 25 minutes, bound by MusicBrainz's one request a second |
| Refresh with no changes | 3 s |
| `ask` latency, qwen2.5 7B on Apple silicon | 5 to 30 s |

## 13. Phase 2: hosted website

Phase 2 lets other people sort their own libraries from a website. Known constraints:

- Spotify's Personal tier allows only a few users per app. Either each visitor registers their own Spotify app ID, or the project applies for the Business tier, which requires business verification.
- Per-user data needs isolation: one database per user, or a user column on every table.
- Long jobs (first sync, enrichment) need a background worker instead of a request handler.
- Open-data rows are keyed by ISRC and can be shared across users, so every user after the first pays less for enrichment.

The phase 2 design is in [phase2.md](phase2.md).

## 14. Risks

| Risk | Impact | Current answer |
|---|---|---|
| Spotify changes its terms or endpoints again | Features break | Thin client layer; fakes make changes cheap to test |
| ReccoBeats shuts down | No new mood values | Mood estimated from genre. A fingerprint model was measured and was too weak to replace it ([ADR 0011](../adr/0011-audio-fingerprints.md)) |
| Spotify's terms restrict analysing Spotify content | Compliance | Personal use only, 30-day expiry, full wipe. This reduces the risk but does not remove it |
| `recently-played` keeps only 50 plays | Gaps between exports on heavy days | Each refresh saves them; later exports replace them |
| A genre shrinks below `min_songs` | Its old playlist stops updating | Known limit, in the roadmap |
