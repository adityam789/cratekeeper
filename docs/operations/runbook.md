# Runbook

For the person running Cratekeeper on their own machine. Commands are run as `uv run cratekeeper <command>`.

## Where things are

| Path | Contents | Safe to delete? |
|---|---|---|
| `~/.cratekeeper/library.db` | Library copy, plays, tags, journal | Yes, with `disconnect`. Loses play history until re-imported, and undo |
| `~/.cratekeeper/token.json` | Spotify tokens (mode 0600) | Yes. Run `login` again |
| `~/.cratekeeper/requests.yaml` | Playlists asked for with `ask` | Yes. Those playlists stop updating |
| `~/.cratekeeper/review.csv` | Hand-check sample | Yes |
| `.env` in the repo | `SPOTIFY_CLIENT_ID` | No, the app needs it. Never commit it |

Back up before risky work: `cp ~/.cratekeeper/library.db ~/library-backup.db`.

## Routine

| When | Run |
|---|---|
| After saving songs or listening for a while | `refresh` |
| A new Spotify export arrives | `refresh --history <zip or folder>` (remembered afterwards) |
| To see what would change without writing | `preview` |
| To check state | `status` |

## Symptoms and fixes

| Symptom | Cause | Fix |
|---|---|---|
| "The account's request quota is used up" | Spotify's per-app quota | Wait the time shown, then run the same command. Progress is kept |
| "The library copy is missing or incomplete" | A sync was interrupted, or data passed the 30-day expiry | `sync` |
| "Recent plays need one more permission" | The login predates the `user-read-recently-played` scope | `login` |
| A playlist shows "you edited it" | Its contents differ from what Cratekeeper last wrote | Leave it, or `apply --force` to rebuild it and lose the edits |
| A playlist shows "you deleted it" | It was removed from your library | Leave it, or `apply --force` to create it again |
| "Ollama is not running" | `ask` needs the local model server | `ollama serve`, and `ollama pull qwen2.5:7b-instruct` once |
| "<host> is not answering" | An open-data source is down | Run `enrich` or `refresh` later. Finished lookups are kept |
| An empty playlist named like a Cratekeeper one | The app stopped between creating it and recording its ID | Delete it in Spotify |
| "Audio needs the extra packages" (`dataset`) | torch, transformers and pyarrow are optional | `uv sync --extra dataset` |
| "ffmpeg is needed for audio" (`dataset`) | Previews are decoded with ffmpeg | `brew install ffmpeg` |
| `review` shows mood source `genre` for a song | No catalogue values and no Deezer preview | Nothing to do; the next lookup after 30 days tries again |
| The browser app says "Reload the page" | The server was restarted, so the page's token is stale | Reload |
| Play counts look doubled | Should not happen: every source is de-duplicated | Report it with `status` output; see below |

## Checking play counts

```bash
uv run python -c "
import sqlite3, os
c = sqlite3.connect(os.path.expanduser('~/.cratekeeper/library.db'))
print(c.execute(\"select case when track_id like '~%' then 'account data' when track_id like '@%' then 'api' else 'extended' end, count(*), min(ts), max(ts) from plays group by 1\").fetchall())"
```

Each source should cover its own period, with no API rows inside an export's period.

## Reversing changes

- `undo` reverses the latest apply, newest change first, and can be run again to go further back, up to 30 days.
- Playlists you edited after that apply are skipped.
- `disconnect` deletes everything on this computer. Playlists stay on Spotify. Revoke the app's access at https://www.spotify.com/account/apps/.

## Upgrading

`git pull && make setup`. The database migrates itself on the next command; the schema version is in `PRAGMA user_version`.
