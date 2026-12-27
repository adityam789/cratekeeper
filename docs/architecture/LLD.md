# Low-level design

| Module | Job |
|---|---|
| `config.py` | Paths and the client ID |
| `db.py` | Schema, migrations, 30-day expiry |
| `spotify/auth.py` | PKCE login, token refresh, private token file |
| `spotify/client.py` | API calls, retries, quota errors |
| `sync.py` | Library to SQLite, resumable |
| `history.py` | Streaming history export to SQLite |
| `songs.py` | Decides when two tracks are the same song |
| `library.py` | One `Song` per song, with play statistics and rank |
| `recipe.py` | Validates recipes and picks songs |
| `planner.py` | Compares wanted playlists with Spotify |
| `executor.py` | Writes, journal, undo |
| `enrich/http.py` | One request at a time per site, with retries |
| `enrich/sources.py` | MusicBrainz, ListenBrainz, ReccoBeats and Wikipedia calls |
| `enrich/pipeline.py` | Looks each song up once per source, resumable |
| `enrich/vocab.py` | Genre list, broad families, display names |
| `tags.py` | Picks each song's genres from the stored tags |
| `ask.py` | Request to rule through Ollama, checks, loosening |
| `web.py`, `web.html` | Browser app: JSON API and one page |
| `review.py` | Hand-check sample and scoring |
| `cli.py` | Commands |

## Sync

Each source (Liked Songs or one playlist) has a `sync_state` row with the next offset. A page's songs and the new offset are saved in one transaction.

- Interrupted: the next run continues from the offset.
- Total or playlist version changed while interrupted: the source starts over, because pages have shifted.
- Last page: rows from earlier runs are deleted, which removes songs you unsaved.
- Playlist version unchanged since a complete read: skipped, unless the copy is over 23 days old.
- Liked Songs, complete and under 23 days old: pages are read newest first until a stored (track, added_at) pair. If stored + new equals Spotify's total, nothing was unliked, so only the new rows are saved. Otherwise it is read in full. `completed_at` moves only on a full read, so rows still refresh before they expire.
- Spotify's top songs are fetched at most weekly, and not at all once play history exists, because ranking then ignores them.

## History

- Extended rows (`Streaming_History_Audio_*`) keep the track ID. Account data rows (`StreamingHistory_music_*`) get `~<song key>` as track ID, match by name, and count plays under 30 s as skips.
- The `plays` primary key (ts, track_id, ms_played) makes every re-import idempotent. A file's SHA-256 goes into `meta`; a file seen before is not parsed.
- Importing extended rows deletes account data rows in the same time range. Account data inside an extended range is not added.
- API rows (`/me/player/recently-played`, 50 at most) get `@<track id>`, millisecond-free `played_at`, the track's full duration and no skip. Rows at or before the newest export play are not added. Importing an export deletes API rows inside its period, and any API row within 10 minutes of the same song in an export, because the two time one play slightly differently.
- Precedence: extended > account data > API.

## Refresh

`refresh` = sync, import every remembered export (`meta.history_path`, a list), save recent plays, enrich (only due lookups), then the normal plan and apply. `refresh.State` (song keys, play count) is read before and after to print the change; `meta.last_refresh` holds the previous run's time.

The planner trusts `managed.snapshot`: when Spotify lists the playlist with the snapshot stored after our last write, its contents are `last_uris` and it is not read. A snapshot is cleared before each write and stored after it succeeds. If Spotify reports a different snapshot but the contents still equal `last_uris`, the listed snapshot is stored, so the next run skips it. Spotify's list can show a later snapshot than a write's reply, so after an apply the executor stores the listed snapshot of each playlist it just wrote.

## Same song

`song_key` is the artist and title, lowercased, without punctuation, remaster labels or featured artists. "Live", "Remix" and "Acoustic" stay, because they are different recordings. History rows match by track ID first, then by `song_key`.

## Genres

Each tag adds `level weight × log2(1 + votes)` to its genre:

| Level | Weight |
|---|---|
| Song (MusicBrainz, Wikipedia song page) | 1.0 |
| Album (ListenBrainz, Deezer) | 0.7 |
| Artist (ListenBrainz, Wikipedia artist page) | 0.4 |

A song keeps up to three genres that score at least half its best one. Broad names ("pop", "rock") are dropped when a specific genre is kept. A Desi, Latin or Afro genre is kept on top if it scores a quarter of the best, because those say where music is from, not its style. Tags not in MusicBrainz's genre list are dropped.

Gaps are filled in this order. Each step records its source, so `review --filled` can sample it:

1. **Same artist:** an untagged song takes the genres the artist's other songs use most.
2. **Sound:** a song with audio features takes the genre whose average features are nearest.
3. **Estimated mood:** a song with genres but no features takes the average features of its first genre, or else of its broad family.
4. **Refine:** a song with only broad genres gets a specific genre of the same family, from the same artist or else from sound.

## Moods

The `moods` recipe kind lists conditions per mood. A song joins every mood it meets. If it meets none, it joins the mood it misses by least: the sum of shortfalls, with tempo counted per 60 BPM.

When a song has only artist tags, each candidate genre is multiplied by `exp(-2 × distance)`. The distance is from the song's mood features to the average of songs confidently tagged with that genre, using genres with at least five such songs.

Broad families come from ordered patterns in `vocab.py`, where the first match wins: "pop rap" is Hip-Hop and "bass house" is House. Style playlists skip genres as broad as a family, such as "pop".

Lookups are recorded in `lookups`. Misses are retried after 30 days and hits refreshed after 180. Wikipedia is asked only about songs no database tagged.

**Known limit:** a genre that falls below `min_songs` keeps its old playlist, which is no longer updated.

## Ranking

Songs are ordered by plays of 30 seconds or more, then total listening time. Unplayed songs get no rank. A skip is a start under 30 seconds that ended in a skip.

## Planning and writing

```mermaid
stateDiagram-v2
  [*] --> Create: not made yet
  [*] --> NoChange: same songs, same order
  [*] --> Update: matches what we last wrote
  [*] --> Edited: differs from what we last wrote
  [*] --> Deleted: no longer in your library
  Edited --> Update: --force
  Deleted --> Create: --force
```

For each write, the executor:

1. Adds a `pending` journal row holding the playlist's current songs.
2. Creates the playlist if needed, and records its ID.
3. Saves the new song list as "last written".
4. Replaces the songs in batches of 100, then marks the row `done`.

If step 4 stops half way, the playlist no longer matches "last written". The next preview shows it as edited, and `undo` restores the earlier songs. If the app stops during step 2, after Spotify creates the playlist but before its ID is saved, an empty playlist is left behind for you to delete.

`undo` reverses the latest run, newest change first. It skips playlists you edited after that run.

## Requests

1. `ask.ask` sends Ollama a fixed system prompt (fields, families, moods, three examples) and the user's sentence. Ollama's `format` holds a JSON schema, so the answer has fixed keys: `name`, `genres`, `exclude_genres`, `moods`, `numbers`, `sort`, `limit`. Temperature is 0.
2. `ask.to_rule` checks each part. A genre word becomes a family when it is broad ("rap" to Hip-Hop, "bollywood" to Desi), else a MusicBrainz genre, else it is left out with a note. Unknown moods and unreadable limits are left out. Limits every song meets, such as `days_since_added >= 0`, are dropped. The result is a `recipe.Filter` with key `ask-<slug>`, at most 500 songs.
3. `ask.loosen` runs on the library, not in the model. While fewer than 10 songs match, it drops sound limits in this order: valence, danceability, acousticness, speechiness, energy, instrumentalness, tempo.
4. Saved rules go to `requests.yaml`. `cli.load_recipe` appends them to the recipe; a key the recipe already uses is skipped.

`recipe.build` first gives each song its moods from the recipe's `moods` entry, or the default recipe's, so a `{field: mood}` condition works in any recipe.

## Browser app

`cratekeeper web` runs Uvicorn on 127.0.0.1 (port 8900). `web.create_app(Deps, port)` takes the same factories the CLI uses, so tests pass fakes.

| Route | Does |
|---|---|
| `GET /` | The page, with this run's token written in |
| `GET /api/status` | Counts, sync and history state, model name |
| `GET /api/songs` | Every song with genres and moods, plus family and mood counts |
| `POST /api/ask` | Request to checked, loosened rule; match count and 12 sample songs |
| `GET/POST/DELETE /api/requests` | List, keep (key must start `ask-`), forget |
| `POST /api/preview` | Plans against Spotify, stores the plan under a random ID for 10 minutes |
| `POST /api/apply` | Applies that stored plan once; an old or reused ID gets 409 |
| `POST /api/undo` | Reverses the latest apply |

A middleware refuses any Host other than `127.0.0.1:PORT` or `localhost:PORT`, and any `/api/` call without the `X-Cratekeeper` token. Song names reach the page only through `textContent`-safe escaping.

## Errors

| Response | Action |
|---|---|
| 401 | Refresh the token once |
| 429 | Wait as told, up to 4 retries |
| 429 `QUOTA_EXCEEDED`, or a wait over 60 s | Stop and report the wait |
| 5xx or lost connection | Retry reads only. A failed write may have been applied |
