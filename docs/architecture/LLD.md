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
| `review.py` | Hand-check sample and scoring |
| `cli.py` | Commands |

## Sync

Each source (Liked Songs or one playlist) has a `sync_state` row with the next offset. A page's songs and the new offset are saved in one transaction.

- Interrupted: the next run continues from the offset.
- Total or playlist version changed while interrupted: the source starts over, because pages have shifted.
- Last page: rows from earlier runs are deleted, which removes songs you unsaved.
- Playlist version unchanged since a complete read: skipped, unless the copy is over 23 days old.

## Same song

`song_key` is the artist and title, lowercased, without punctuation, remaster labels or featured artists. "Live", "Remix" and "Acoustic" stay, because they are different recordings. History rows match by track ID first, then by `song_key`.

## Genres

Each tag adds `level weight × log2(1 + votes)` to its genre:

| Level | Weight |
|---|---|
| Song (MusicBrainz, Wikipedia song page) | 1.0 |
| Album | 0.7 |
| Artist (ListenBrainz, Wikipedia artist page) | 0.4 |

A song keeps up to three genres that score at least half its best one. Tags not in MusicBrainz's genre list are dropped.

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

## Errors

| Response | Action |
|---|---|
| 401 | Refresh the token once |
| 429 | Wait as told, up to 4 retries |
| 429 `QUOTA_EXCEEDED`, or a wait over 60 s | Stop and report the wait |
| 5xx or lost connection | Retry reads only. A failed write may have been applied |
