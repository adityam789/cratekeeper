# User guide

## 1. Create a Spotify app ID

1. Open the [Spotify developer dashboard](https://developer.spotify.com/dashboard) and create an app. The account needs Premium.
2. Set the redirect URI to exactly `http://127.0.0.1:8899/callback` and select **Web API**.
3. Copy the **Client ID** into `.env`. You don't need the client secret, so don't copy it anywhere.

## 2. Request your play history

On Spotify's [privacy page](https://www.spotify.com/account/privacy/) you can request two exports. Either works, and both together is best:

- **Account data** arrives in a few days. It holds the past year of plays, by artist and title, with no skip flag, so plays under 30 seconds count as skips.
- **Extended streaming history** can take weeks. It holds every play since the account began, with track IDs and skips.

Until one arrives, rankings use Spotify's own list of your top songs, which covers about a year. Then point Cratekeeper at the zip or the unzipped folder:

```bash
uv run cratekeeper refresh --history ~/Downloads/my_spotify_data.zip
```

Only the streaming history files are read; the rest of the export (payments, address, search queries) is ignored. Keep the export outside the repository, or in it under its original name: `.gitignore` covers both.

Nothing is counted twice. Each play is stored once by time, track and duration, so importing the same file again, or a newer download that repeats last year's plays, adds only the new ones. Files already imported byte for byte are skipped without being read. Where the extended history covers the same days as account data, it replaces those plays.

A third source needs no export: Spotify's API lists your last 50 plays. `refresh` and `collect` save them, so play counts keep growing between exports. Spotify keeps only 50, so on heavy listening days some plays are missed until the next export fills them in. `collect` saves them without touching playlists. These plays count as full plays, since the API gives no duration or skip. When a later export covers the same days, its copy of each play replaces the API's.

## 3. Keep it up to date

After you save new songs, listen for a while, or download a newer export:

```bash
uv run cratekeeper refresh
```

It reads only what changed since last time, saves your latest plays from the API, and re-reads every export you have given it (unchanged files are skipped by hash), then shows the preview and asks before writing:

1. New liked songs only, unless something was unliked; changed playlists only.
2. New plays from the export.
3. Lookups for new songs only.
4. Playlists still as Cratekeeper left them are not read back from Spotify.

The output starts with what changed, such as `Songs: +4 new, -0 gone` and `Plays: +1,203`. With nothing new it takes a few seconds. `--yes` skips the question, so it can run from a scheduler.

## 4. Commands

| Command | What it does |
|---|---|
| `login` | Connects your account in the browser |
| `sync` | Reads Liked Songs and playlists you made |
| `import-history PATH` | Adds plays from Spotify's export |
| `enrich [--wikipedia]` | Fetches genres and moods from free public sources. Resumes if stopped |
| `review` | Writes 100 songs to check by hand; `--filled` picks songs whose genre or mood was guessed; `--score` scores your answers |
| `ask "REQUEST"` | Turns a request in your own words into a playlist rule, shows it and the matching songs, and asks before keeping it. Needs [Ollama](#ask-in-your-own-words) |
| `requests` | Lists the playlists you asked for; `--forget KEY` stops updating one |
| `web [--port 8900]` | Opens the browser app: Library, Ask and Playlists tabs. Only this computer can reach it |
| `refresh [--history PATH] [--yes]` | Catches up after new songs, plays or exports: sync, import, lookups, preview, apply |
| `dataset [--size N]` | Builds the open dataset (no Spotify data). Needs `uv sync --extra dataset` and ffmpeg. See `datasets/` |
| `collect` | Saves your last 50 plays from Spotify. One request, no playlist changes; safe to schedule |
| `status` | Shows what is stored and the next step |
| `preview` | Shows what would change, and changes nothing |
| `apply` | Shows the same preview, asks, then writes |
| `undo` | Reverses the latest apply. Run it again to go back further, up to 30 days |
| `disconnect` | Deletes everything stored on this computer |

Run each one as `uv run cratekeeper <command>`.

## 5. Write your own recipe

Copy [`default.yaml`](../src/cratekeeper/recipes/default.yaml), edit it, then run `preview --recipe my.yaml`.

```yaml
version: 1
name: Mine
playlists:
  - kind: filter
    key: old-gold          # permanent ID: renaming "name" later is safe, changing "key" is not
    name: "Old gold"
    where:                 # a song must meet every line
      - {field: release_year, op: "<", value: 1990}
      - {field: plays, op: ">=", value: 10}
    sort: -plays           # the minus sign means highest first
    limit: 100
```

Genre and mood conditions:

```yaml
    where:
      - {field: family, has: "House"}      # broad genre; use `genre` for detailed ones
      - {field: energy, op: ">=", value: 0.8}
```

Mood fields run from 0 to 1: `energy`, `valence` (how happy it sounds), `danceability`, `acousticness`, `instrumentalness`, `speechiness`. `tempo` is in beats per minute. These need `enrich`.

A `decades` entry makes one playlist per decade of release with at least `min_songs` songs.

A `genres` entry makes one playlist per genre with at least `min_songs` songs. A song goes into every genre it has.

Other fields: `plays`, `starts`, `skip_rate` (0 to 1), `days_since_played`, `days_since_added`, `release_year`, `minutes`, `top_rank`. The first four need your play history. A play counts after 30 seconds.

Changing `name` does not yet rename a playlist that already exists on Spotify.

### Ask in your own words

`ask` needs [Ollama](https://ollama.com) running on your computer and one model:

```bash
ollama pull qwen2.5:7b-instruct
uv run cratekeeper ask "calm songs with no vocals to study"
```

The model gets your sentence and the list of fields and moods. It never sees your songs, artists or plays. It answers with a rule, which Cratekeeper checks and shows you before saving. If the rule matches fewer than 10 songs, the least telling sound limits are dropped and the output says which. Saved requests live in `~/.cratekeeper/requests.yaml`; `preview` and `apply` include them, named "Mix · ...".

To use another model, set `CRATEKEEPER_MODEL`. A request takes 5 to 30 seconds on a laptop.

In a recipe, `genre` also accepts broad family names, a list means any of them, and `exclude: true` turns it around:

```yaml
      - {field: genre, has: ["trap", "Desi"]}
      - {field: genre, has: "dubstep", exclude: true}
      - {field: mood, has: ["Chill", "Focus"]}   # the moods defined in the recipe
```

## 6. Where genres and moods come from

| Source | Gives | Sent |
|---|---|---|
| [MusicBrainz](https://musicbrainz.org) | The recording and its genre tags | ISRC codes |
| [ListenBrainz](https://listenbrainz.org) | Album and artist genre tags | MusicBrainz IDs |
| [ReccoBeats](https://reccobeats.com) | Energy, mood, tempo | Spotify track IDs |
| [Deezer](https://developers.deezer.com/api) | Album genres, including Bollywood | ISRC codes |
| [Wikipedia](https://en.wikipedia.org), with `--wikipedia` | Genres from song or artist pages, for songs nothing else tagged | Song and artist names |

Only names in MusicBrainz's genre list count, so junk tags are dropped. No AI model is used here.

When nothing tags a song, it borrows genres from your other songs by the same artist, then takes the genre it sounds closest to. A song tagged only "pop" or "rock" gets a specific genre of the same family the same way. A song with no audio data gets the average mood of songs in its genre. `review --filled` samples only these guesses.

## 7. Playlist folders

The app has no way to create Spotify folders. Playlist names share a prefix such as `Top ·`, so you can select them together in the desktop app and drag them into a folder once.

## 8. Problems

- **"The account's request quota is used up":** Spotify limits requests and does not publish the limit. Progress is saved, so run `sync` again after the time shown.
- **"The library copy is missing or incomplete":** run `sync`. Spotify data older than 30 days is deleted, as its terms don't allow keeping it indefinitely.
- **A playlist shows "you edited it":** its songs differ from what the app last wrote. Use `--force` to rebuild it and lose those edits.
