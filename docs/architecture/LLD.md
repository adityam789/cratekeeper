# Cratekeeper: low-level design

| | |
|---|---|
| Status | Matches `main` as of 2026-12-27 (schema version 6) |
| Related | [HLD](HLD.md), [decision records](../adr/README.md) |

Contents: [1 Modules](#1-modules) · [2 Configuration and files](#2-configuration-and-files) · [3 Schema](#3-schema) · [4 Spotify client](#4-spotify-client) · [5 Sync](#5-sync) · [6 History](#6-history) · [7 Refresh](#7-refresh) · [8 Song identity](#8-song-identity) · [9 Enrichment](#9-enrichment) · [10 Genre scoring](#10-genre-scoring) · [11 Moods](#11-moods) · [12 Ranking](#12-ranking) · [13 Recipes](#13-recipes) · [14 Planner and executor](#14-planner-and-executor) · [15 Requests](#15-requests) · [16 Browser app](#16-browser-app) · [17 Errors](#17-errors) · [18 Testing](#18-testing) · [19 Audio](#19-audio)

## 1. Modules

| Module | Responsibility | Main entry points |
|---|---|---|
| `config.py` | Paths, the client ID, the login redirect | `home()`, `db_path()`, `client_id()` |
| `db.py` | Schema, migrations, expiry | `connect(path)`, `expire(db, now)` |
| `spotify/auth.py` | PKCE login, token refresh, token file | `login(auth, show)`, `Auth`, `TokenStore` |
| `spotify/client.py` | HTTP calls, retries, paging, quota errors | `Spotify.page`, `pages`, `recently_played`, `replace_items` |
| `sync.py` | Library copy, resumable and incremental | `sync(db, api)`, `is_complete(db)` |
| `history.py` | Plays from both exports and the API | `import_history(db, path)`, `add_recent(db, items)` |
| `refresh.py` | Change summary, remembered exports | `State.read`, `compare`, `history_paths` |
| `songs.py` | Same-song key | `song_key(artist, title)` |
| `library.py` | One `Song` per song, with plays and rank | `load_songs(db)`, `has_history(db)` |
| `enrich/http.py` | Rate-limited client for open APIs | `Polite.get_json` |
| `enrich/sources.py` | One function per open source | `musicbrainz`, `listenbrainz`, `reccobeats`, `deezer_album`, `wikipedia` |
| `enrich/pipeline.py` | Which songs each source still needs | `run(db, web, use_wikipedia)` |
| `enrich/vocab.py` | Genre list, families, display names | `canonical`, `family`, `display` |
| `tags.py` | Genre choice and gap filling | `load(db) -> Tags` |
| `audio/fingerprint.py` | Preview decoding (ffmpeg) and CLAP embedding; needs the `dataset` extra | `decode`, `Embedder.embed` |
| `dataset/open.py` | Builds and exports the open dataset | `build`, `export` |
| `recipe.py` | Recipe models and playlist selection | `load`, `build`, `load_requests`, `with_requests` |
| `ask.py` | Sentence to rule through Ollama | `ask`, `to_rule`, `loosen`, `describe` |
| `planner.py` | Wanted vs Spotify, read-only | `plan(db, api, wanted, force)` |
| `executor.py` | Journaled writes and undo | `apply`, `undo` |
| `web.py`, `web.html` | Local browser app | `create_app(deps, port)` |
| `review.py` | Hand-check samples and scoring | `write`, `score` |
| `cli.py` | Typer commands | `app` |

Dependency direction: `cli` and `web` call `refresh`, `executor`, `planner`, `recipe` and `ask`, which use `library`, which uses `tags`, `songs` and `db`. Only `spotify/*` talks to Spotify. Only `enrich/*` and `ask` call other hosts.

## 2. Configuration and files

| Item | Default | Override |
|---|---|---|
| Data folder | `~/.cratekeeper` (mode 0700) | `CRATEKEEPER_HOME` |
| Database | `<home>/library.db` | |
| Token | `<home>/token.json` (mode 0600) | |
| Saved requests | `<home>/requests.yaml` | |
| Spotify client ID | `SPOTIFY_CLIENT_ID` in the environment, `./.env` or `<home>/.env` | |
| Login redirect | `http://127.0.0.1:8899/callback` | |
| Ollama | `http://127.0.0.1:11434`, model `qwen2.5:7b-instruct` | `OLLAMA_HOST`, `CRATEKEEPER_MODEL` |
| Web app | `http://127.0.0.1:8900` | `web --port` |

OAuth scopes: `user-library-read`, `user-library-modify` (undo removes a created playlist from the library), `user-top-read`, `user-read-recently-played`, `playlist-read-private`, `playlist-modify-private`, `playlist-modify-public`.

## 3. Schema

SQLite with `PRAGMA user_version` = 6. `db.connect` runs each pending migration in its own transaction, then calls `expire`.

| Table | Columns (key columns in bold) | Notes |
|---|---|---|
| `tracks` | **id**, song_key, name, artist, release_year, duration_ms, isrc, fetched_at | Spotify content; expires after 30 days |
| `library_items` | **source**, **track_id**, added_at, run_id | `source` is `liked` or `playlist:<id>`. `run_id` marks the sync run that saw the row |
| `sync_state` | **source**, run_id, next_offset, total, snapshot, completed_at | `completed_at` is NULL while a source is unfinished and moves only on a full read |
| `top_songs` | **song_key**, rank, fetched_at | Spotify's long-term top list; unused once plays exist |
| `plays` | **ts**, **track_id**, **ms_played**, song_key, skipped | `track_id` is a Spotify ID (extended export), `~<song_key>` (account data) or `@<id>` (API) |
| `managed` | **key**, playlist_id (unique), last_uris, snapshot | The write allow-list. `last_uris` is a JSON list of what was last written |
| `journal` | **id**, run_id, at, key, action, playlist_id, before_uris, status | `status` is pending, done or undone. Expires after 30 days |
| `lookups` | **isrc**, **source**, at, found | One row per song per source; drives retries |
| `recordings` | **isrc**, **mbid**, artist_mbid | MusicBrainz matches |
| `genre_tags` | **isrc**, **genre**, **level**, votes | `level` is recording, release_group, artist, deezer, wiki_song or wiki_artist |
| `features` | **isrc**, energy, valence, danceability, acousticness, instrumentalness, speechiness, tempo, loudness | ReccoBeats values |
| `audio` | **isrc**, model, embedding (float32 BLOB), bpm, at | CLAP fingerprints from an earlier run; no longer written |
| `preview_features` | **isrc**, the eight feature columns | Values ReccoBeats computed from the Deezer preview, for songs with no catalogue values |
| `meta` | **key**, value (JSON) | `history_path` (a list), `last_refresh`, `history_file:<sha256>` |

`expire(now)` deletes tracks whose `fetched_at` is older than 30 days, plus top-list and journal rows of the same age. If any tracks were stale it clears `sync_state`, so the next sync is a full one.

## 4. Spotify client

`Spotify.request(method, path, ...)`:

| Response | Action |
|---|---|
| 401 | Refresh the token once, then retry |
| 403 | Raise `NotAllowed`, usually a login that predates a scope |
| 429 with `"reason": "QUOTA_EXCEEDED"`, or a Retry-After over 60 s | Raise `QuotaExceeded` with the wait. Retrying cannot help |
| 429 otherwise | Sleep for Retry-After, up to 4 retries |
| 5xx or transport error | Retry GETs with backoff of 2, 4, 8 and 16 s. Writes are not retried, because a failed write may have been applied |

Writes: `create_playlist` (private), `replace_items` (PUT the first 100 URIs, POST the rest in batches of 100, return the final `snapshot_id`) and `remove_playlist` (`DELETE /me/library`).

## 5. Sync

Sources are Liked Songs and every playlist the user owns, minus managed playlists and any whose description contains "Cratekeeper", so generated playlists never feed back in. All sources are registered in `sync_state` before any is read, so an interrupted sync is visibly incomplete and `preview` refuses to run on it.

Each page is saved in one transaction together with the next offset.

| Situation | Behaviour |
|---|---|
| Interrupted | The next run continues from `next_offset` |
| Total or snapshot changed while interrupted | Restart the source from 0 with a new `run_id` |
| Last page reached | Delete the source's rows with an older `run_id` (songs unsaved since) |
| Playlist snapshot unchanged and the copy under 23 days old | Skip |
| Liked Songs complete and under 23 days old | Incremental catch-up, below |

Liked Songs catch-up (`_catch_up_liked`) reads pages newest first until it meets a stored `(track_id, added_at)` pair. If `stored + new == total`, nothing was unliked, so only the new rows are saved under the existing `run_id`. Otherwise it falls back to a full read. One unlike plus one new like gives `stored + 1 != total`, so that case is caught. `completed_at` does not move, so a full read still happens every 23 days and rows never reach the 30-day expiry.

The top list is fetched only when there is no play history, and at most every 7 days.

## 6. History

| Source | File or endpoint | `track_id` | Duration | Skip |
|---|---|---|---|---|
| Extended streaming history | `Streaming_History_Audio_*.json` | Spotify ID | `ms_played` | `skipped`, or `reason_end` is `fwdbtn` |
| Account data | `StreamingHistory_music_*.json` | `~<song_key>` | `msPlayed` | Under 30 s |
| API | `GET /me/player/recently-played` (at most 50) | `@<id>` | Track duration | Never |

Rules that keep counts exact:

1. The primary key `(ts, track_id, ms_played)` means re-imports and newer downloads add only unseen plays. Timestamps are normalised to `YYYY-MM-DDTHH:MM:SSZ`.
2. A file's SHA-256 is stored in `meta`. A file seen before is not parsed.
3. Importing extended rows deletes account-data rows inside the extended period. Account-data rows inside an existing extended period are not added.
4. API rows at or before the newest export play are not added. Importing an export deletes API rows inside its period, and any API row within 10 minutes of the same `song_key` in an export (`SAME_PLAY_DAYS`), because the API and the exports time one play slightly differently.
5. Podcast and video rows are ignored.

Precedence is therefore extended, then account data, then API. `import_history` returns the net change in play count, which can be negative when an extended import replaces less precise rows.

## 7. Refresh

`cratekeeper refresh [--history PATH] [--no-lookups] [--yes]`:

1. `State.read` (set of song keys, play count) before anything changes.
2. `sync`.
3. Import every remembered export. `--history` adds a path to `meta.history_path`.
4. `add_recent` with the API's last 50 plays. `NotAllowed` prints a re-login hint and the run continues.
5. `pipeline.run` without Wikipedia. Only due lookups run.
6. `compare` prints songs added and removed, new plays and the latest play date, and stores `meta.last_refresh`.
7. Plan, confirm, apply.

With nothing new, a refresh makes one Liked Songs request, one playlist-list request and one recent-plays request, and no lookups or playlist reads. Measured at 3 s.

## 8. Song identity

`song_key(artist, title)` returns `artist|title` after NFKC normalisation, casefolding and reducing to word characters. Before that, the title loses bracketed featured-artist credits ("(feat. X)", "[with Y]") and reissue labels ("- 2011 Remaster", "(Remastered 2009)", "- Mono Version"). "Live", "Remix" and "Acoustic" stay, because they are different recordings. Plays match by track ID first, then by `song_key`. The earliest saved release of a song represents it in playlists.

## 9. Enrichment

`pipeline.run` order and batching:

| Step | Source | Batch | Stores |
|---|---|---|---|
| 1 | MusicBrainz ISRC search (`isrc:A OR isrc:B ...`) | 20 ISRCs | `recordings`, recording-level tags |
| 2 | ListenBrainz metadata | Per recording MBID | Recording, release_group and artist tags |
| 3 | ReccoBeats audio features by Spotify ID | 40 | `features` |
| 4 | Deezer `track/isrc:X`, then `album/{id}` genres | 1 | `deezer` tags, mapped through `vocab.DEEZER` |
| 5 | Wikipedia infobox, song page then artist page | 1, untagged songs only, with `--wikipedia` | `wiki_song`, `wiki_artist` tags |

`_due(source)` selects songs with no `lookups` row for that source, a miss older than 30 days, or a hit older than 180 days. Each batch is committed with its `lookups` rows, so a stopped run resumes. Tag names pass through `vocab.canonical` against MusicBrainz's genre list (2,232 names in `enrich/genres.txt`); anything else is dropped.

`Polite` sends one request at a time per host at the intervals in HLD section 8, with `User-Agent: cratekeeper/0.1 (+https://github.com/adityam789/cratekeeper)`. It retries 429, 503 and transport errors up to 6 times with backoff, returns `None` for 404 and raises `SourceError` otherwise.

## 10. Genre scoring

Each tag adds `weight(level) × log2(1 + votes)` to its genre.

| Level | Weight |
|---|---|
| recording, wiki_song | 1.0 |
| release_group, deezer | 0.7 |
| artist, wiki_artist | 0.4 |

A song keeps up to 3 genres scoring at least 0.5 of its best. Broad names in `vocab.GENERIC` ("pop", "rock") are dropped when a specific genre is kept. A genre in a scene family (Desi, Latin, Afro & Caribbean) is kept if it scores 0.25 of the best, because it says where music comes from rather than its style.

When a song has only artist-level tags, each candidate is multiplied by `exp(-2 × d)`. Here `d` is the distance from the song's mood features to the mean features of songs confidently tagged with that genre. Only genres with at least 5 such songs have a mean.

Gaps are filled in this order, and each step records its source for `review --filled`:

1. Same artist: an untagged song takes the genres its artist's other songs use most.
2. Sound: a song with features takes the genre whose mean features are nearest.
3. Estimated features: a song with genres and no features from the catalogue or its preview takes the mean features of its first genre, else of its family.
4. Refine: a song with only broad genres gets a specific genre of the same family, from the same artist, else from sound.

Families come from ordered patterns in `vocab.FAMILIES`. The first match wins, so "pop rap" is Hip-Hop and "bass house" is House.

## 11. Moods

A `moods` recipe entry maps mood names to conditions. A song with features joins every mood whose conditions all hold. If none hold, it joins the mood with the smallest miss:

`miss(mood) = Σ over failed conditions of |actual − threshold| / scale`

`scale` is 60 for tempo and 1 for everything else, and a missing value adds 1. Ties go to the alphabetically first mood.

`recipe.build` sets `Song.moods` from the recipe's first `moods` entry, or the default recipe's, before building anything, so `{field: mood}` conditions work in every recipe.

## 12. Ranking

With plays: rank by plays of 30 s or more, then total listening time, then `song_key`. Unplayed songs get no rank. `skip_rate = skips / starts`, where a skip is a start under 30 s that is flagged as skipped. Without plays, rank is the position in Spotify's top list.

## 13. Recipes

A recipe is YAML validated by Pydantic with `extra="forbid"`. Playlist kinds:

| Kind | Fields | Produces |
|---|---|---|
| `top` | key, bands (increasing; each band at most 10,000 songs) | "Top · 0001–0100" and so on, padded to the last band in use |
| `filter` | key, name, where, sort, limit (at most 10,000) | One playlist |
| `genres` | key, level (family or genre), name with `{genre}`, min_songs, max_playlists | One playlist per genre with enough songs, largest first |
| `moods` | key, name with `{mood}`, limit, moods | One playlist per mood |
| `decades` | key, name with `{decade}`, min_songs | One playlist per release decade |

Conditions in `where`, all of which must hold:

- `{field, op, value}`. `field` is one of plays, starts, skip_rate, days_since_played, days_since_added, release_year, minutes, top_rank, energy, valence, danceability, acousticness, instrumentalness, speechiness or tempo. `op` is `<`, `<=`, `>`, `>=` or `=`. A missing value never matches.
- `{field: genre|family|mood, has: name or list, exclude: bool}`. A list matches any of its names. `genre` also matches family names.

Filters that use history fields are skipped until play history exists. Keys (`^[a-z0-9-]+$`) are permanent IDs: renaming `name` is safe, but changing `key` makes a new playlist. Saved requests from `ask` are `filter` entries in `requests.yaml`, appended by `with_requests`. If a key is already in the recipe, the recipe's entry wins.

## 14. Planner and executor

```mermaid
stateDiagram-v2
  [*] --> Create: no managed row
  [*] --> Deleted: managed, not in the user's playlists
  [*] --> Compare: managed and listed
  Compare --> NoChange: contents equal wanted
  Compare --> Update: contents equal last written
  Compare --> Edited: contents differ from last written
  Update --> Reorder: same songs, new order
  Edited --> Update: --force
  Deleted --> Create: --force
```

Contents are read from Spotify unless the listed `snapshot_id` equals `managed.snapshot`. In that case `last_uris` is used and nothing is read. When Spotify reports a new snapshot but the contents still equal `last_uris`, the new snapshot is stored.

`executor.apply`, for each create or update:

1. Insert a `pending` journal row with `before_uris`, the current contents.
2. When creating, call `create_playlist`, then store its ID in the journal and in `managed`.
3. Store the new list as `last_uris` and clear `snapshot`.
4. Call `replace_items`, store the returned snapshot and mark the row `done`.

After the run, the listed snapshot of each playlist written in this run is stored, because Spotify's list can show a later snapshot than the write's reply. Only playlists written in this run are touched, so a user's edit elsewhere is never trusted.

`executor.undo` takes the newest run with rows not yet undone and walks it newest first. A row whose playlist was edited since is skipped. Otherwise, created playlists are removed and updated ones get `before_uris` back.

## 15. Requests

1. `ask.ask` sends Ollama a fixed system prompt and the user's sentence. The prompt holds the fields with their meanings, the families, the moods with hints, three examples and today's date. `format` carries a JSON schema with the keys `name`, `genres`, `exclude_genres`, `moods` (enum), `numbers` (field and op enums), `sort` (enum) and `limit`. Temperature is 0 and the timeout 120 s.
2. `ask.to_rule` maps genre words. A family name or broad word becomes a family ("rap" to Hip-Hop, "bollywood" to Desi), else a MusicBrainz genre, else it is dropped with a note. Unknown moods and unreadable limits are dropped, and so are limits every song meets (`days_since_added >= 0`, `release_year <= this year`, `energy <= 1`). The title is cut to letters, digits and basic punctuation, at most 60 characters. The key is `ask-<slug>` and the limit is clamped to 1 to 500.
3. `ask.loosen` runs locally. While fewer than 10 songs match, it removes sound limits in the order valence, danceability, acousticness, speechiness, energy, instrumentalness, tempo, and reports each removal.
4. Kept rules go to `requests.yaml`.

## 16. Browser app

`cratekeeper web` runs Uvicorn on 127.0.0.1. Every `/api/` call needs the header `X-Cratekeeper: <token>`. The token is generated per run and written into the page.

| Method and path | Body | Returns |
|---|---|---|
| `GET /` | | The page |
| `GET /api/status` | | `songs`, `plays`, `managed`, `synced`, `history`, `model` |
| `GET /api/songs` | | `songs[]` (name, artist, year, rank, plays, genres, families, moods, guessed), plus `families[]` and `moods[]` as `[name, count]` |
| `POST /api/ask` | `{text}` | `rule`, `lines[]`, `notes[]`, `count`, `sample[]` (12 songs) |
| `GET /api/requests` | | `[{key, name, lines}]` |
| `POST /api/requests` | A `filter` rule whose key starts `ask-` | `{key}`, or 400 |
| `DELETE /api/requests/{key}` | | `{key}`, or 404 |
| `POST /api/preview` | `{force}` | `plan` (an ID) and `changes[]` (name, action, label, songs, added, removed); 409 if the library copy is incomplete |
| `POST /api/apply` | `{plan}` | `{updated}`; 409 if the ID is unknown, used, or older than 10 minutes |
| `POST /api/undo` | | `{reversed}`; clears stored plans |

Errors return `{"error": "<Type>: <message>"}` with status 400 unless the table says otherwise. Responses carry `Cache-Control: no-store` and `X-Frame-Options: DENY`. A request with another Host header gets 403.

## 17. Errors

| Exception | Raised by | Message tells the user |
|---|---|---|
| `ConfigError` | `config` | What to set, and where |
| `AuthError` | `spotify/auth` | Login failed or timed out |
| `SpotifyError`, `QuotaExceeded`, `NotAllowed` | `spotify/client` | The request and status; quota errors include the wait |
| `HistoryError` | `history` | Which file is not a history export |
| `RecipeError` | `recipe` | The file and the validation error |
| `SourceError` | `enrich/http` | The host that kept failing |
| `AskError` | `ask` | How to start Ollama, pull the model, or reword |
| `NotReady` | `cli` | The command to run first |

`cli.friendly_errors` prints these as one red line and exits with code 1.

## 18. Testing

| Area | File | Approach |
|---|---|---|
| Spotify client | `test_spotify.py` | `FakeSpotify` on `httpx.MockTransport`: 401 refresh, 429, quota, 5xx, writes not retried |
| Sync | `test_sync.py` | Resume, restart on change, removals, snapshot skip, Liked Songs catch-up, unlike detection |
| History | `test_history.py` | Both exports, zip and folder, hashes, overlap precedence, API plays |
| Library and recipes | `test_recipe.py`, `test_songs.py` | Bands, filters, genres, moods, decades, any-of and exclude |
| Planner and executor | `test_apply.py` | Create, update, edited, deleted, force, undo, interrupted writes, snapshot trust |
| Enrichment | `test_enrich.py` | `FakeWeb` per source; scoring and gap filling |
| Requests | `test_ask.py` | Fake Ollama; mapping, notes, loosening, request body contents |
| CLI and web | `test_cli.py`, `test_web.py` | Full journeys, refresh, token and Host checks, single-use plans |

`fake_spotify.user_edit` gives a playlist a new snapshot, as Spotify does when the user edits it in the app.

## 19. Audio

Two uses of Deezer previews, decided in [ADR 0011](../adr/0011-audio-fingerprints.md):

| Use | Where | Needs |
|---|---|---|
| Preview analysis: mood values for songs with none | `enrich/pipeline.run`, after the ReccoBeats step | Nothing extra |
| CLAP fingerprints for the open dataset | `dataset/open.py` | `uv sync --extra dataset`, ffmpeg |

Preview analysis, per ISRC with no `features` row and no `preview_features` row, due under source `preview_analysis`:

1. `sources.deezer_preview`: `GET api.deezer.com/track/isrc:<isrc>`, then the `preview` MP3 from `*.dzcdn.net` (0.15 s between requests; a 403 for an expired link counts as missing).
2. `sources.analyse_audio`: `POST api.reccobeats.com/v1/analysis/audio-features` as multipart form data, field `audioFile`. 400 and 415 count as missing.
3. Store the eight `FEATURES` columns in `preview_features` and the `lookups` row, in one transaction.

`tags.load` uses catalogue values first and preview values only where there are none, and records `analysed[isrc]`. `Song.mood_source` is `measured`, `preview` or `genre`.

The `audio` table (schema version 5) holds 512-number CLAP vectors from an earlier library run. The app no longer writes it.
