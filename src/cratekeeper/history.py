"""Imports play history from the exports Spotify sends users on request.

Two kinds are read:
- "Extended streaming history" (Streaming_History_Audio_*.json): every play, with
  track IDs and skips.
- "Account data" (StreamingHistory_music_*.json): the past year, with only artist,
  title, end time and duration. Plays shorter than 30 seconds count as skips. These
  rows get a track ID of "~" plus the song key, so they match songs by name.

A third source is Spotify's API, which lists the last 50 plays. `refresh` saves them
so play counts keep growing between exports. They are stored with "@" plus the track
ID, counted as full plays (the API gives no duration or skip), and give way to
either export wherever an export covers the same period.

Where sources overlap, the extended history wins, then account data, then the API.
Each play is stored once (time, track, duration), so a re-import or a newer download
that repeats old plays adds only what is new. Files already imported, byte for byte,
are not re-read.
"""

import hashlib
import json
import sqlite3
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from .songs import song_key

EXTENDED = "Streaming_History_Audio"
BASIC = "StreamingHistory_music"
SKIP_MS = 30_000


class HistoryError(Exception):
    """The given file or folder is not a usable export."""


def _wanted(name: str) -> bool:
    base = name.rsplit("/", 1)[-1]
    return base.startswith((EXTENDED, BASIC)) and base.endswith(".json")


def _files(path: Path) -> Iterator[tuple[str, bytes]]:
    if path.is_file() and zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            for name in sorted(filter(_wanted, archive.namelist())):
                yield name, archive.read(name)
    elif path.is_dir():
        for file in sorted(p for p in path.rglob("*.json") if _wanted(p.name)):
            yield file.name, file.read_bytes()
    elif path.is_file():
        yield path.name, path.read_bytes()
    else:
        raise HistoryError(f"Nothing found at {path}")


def _seen(db: sqlite3.Connection, data: bytes) -> tuple[str, bool]:
    key = "history_file:" + hashlib.sha256(data).hexdigest()
    return key, db.execute("SELECT 1 FROM meta WHERE key = ?", (key,)).fetchone() is not None


def import_history(db: sqlite3.Connection, path: Path) -> int:
    """Adds every play in the export and returns how many were new."""
    before = db.execute("SELECT count(*) FROM plays").fetchone()[0]
    found = False
    db.execute("BEGIN")
    try:
        for name, data in _files(path):
            key, seen = _seen(db, data)
            found = True
            if seen:
                continue
            rows: Any = json.loads(data)
            if not isinstance(rows, list):
                raise HistoryError(f"{name} is not a streaming history file")
            if rows and "ms_played" in rows[0]:
                _add_extended(db, rows)
            elif rows and "msPlayed" in rows[0]:
                _add_basic(db, rows)
            elif rows:
                raise HistoryError(f"{name} is not a streaming history file")
            db.execute("INSERT INTO meta VALUES (?, '1')", (key,))
    except (ValueError, KeyError, TypeError) as error:
        db.execute("ROLLBACK")
        raise HistoryError(f"Could not read the export: {error}") from error
    except HistoryError:
        db.execute("ROLLBACK")
        raise
    db.execute("COMMIT")
    if not found:
        raise HistoryError(f"No {EXTENDED} or {BASIC} files in {path}")
    return db.execute("SELECT count(*) FROM plays").fetchone()[0] - before


def _add_extended(db: sqlite3.Connection, rows: list[dict]) -> None:
    plays = [p for p in map(_extended, rows) if p]
    db.executemany("INSERT OR IGNORE INTO plays VALUES (?, ?, ?, ?, ?)", plays)
    if plays:
        stamps = [p[0] for p in plays]
        # The same plays from the account data export are now known in more detail.
        db.execute(
            "DELETE FROM plays WHERE track_id LIKE '~%' AND ts BETWEEN ? AND ?",
            (min(stamps), max(stamps)),
        )
        _drop_api_copies(db, min(stamps), max(stamps))


def _add_basic(db: sqlite3.Connection, rows: list[dict]) -> None:
    covered = db.execute(
        "SELECT min(ts), max(ts) FROM plays WHERE track_id NOT LIKE '~%' AND track_id NOT LIKE '@%'"
    ).fetchone()
    plays = [p for p in map(_basic, rows) if p]
    if covered[0]:
        plays = [p for p in plays if not covered[0] <= p[0] <= covered[1]]
    db.executemany("INSERT OR IGNORE INTO plays VALUES (?, ?, ?, ?, ?)", plays)
    if plays:
        stamps = [p[0] for p in plays]
        _drop_api_copies(db, min(stamps), max(stamps))


SAME_PLAY_DAYS = 10 / 1440  # the API and the exports may time one play minutes apart


def _drop_api_copies(db: sqlite3.Connection, first: str, last: str) -> None:
    """Removes API plays that an export now covers: inside its period, or the same song
    within ten minutes of one of its plays (that catches plays at the period's edges)."""
    db.execute(
        "DELETE FROM plays AS a WHERE a.track_id LIKE '@%' AND (a.ts BETWEEN ? AND ? OR "
        "EXISTS (SELECT 1 FROM plays b WHERE b.song_key = a.song_key "
        "AND b.track_id NOT LIKE '@%' "
        "AND abs(julianday(b.ts) - julianday(a.ts)) < ?))",
        (first, last, SAME_PLAY_DAYS),
    )


def add_recent(db: sqlite3.Connection, items: list[dict]) -> int:
    """Saves plays from the API's recently played list. Returns how many were new."""
    covered = db.execute("SELECT max(ts) FROM plays WHERE track_id NOT LIKE '@%'").fetchone()[0]
    plays = []
    for item in items:
        track = item.get("track") or {}
        if (
            not track.get("id")
            or not item.get("played_at")
            or track.get("type", "track") != "track"
        ):
            continue
        ts = item["played_at"][:19] + "Z"  # drop milliseconds, as the exports do
        if covered and ts <= covered:
            continue  # an export already has this period, in more detail
        artist = track["artists"][0]["name"] if track.get("artists") else ""
        key = song_key(artist, track.get("name") or "")
        plays.append((ts, f"@{track['id']}", key, int(track.get("duration_ms") or 0), False))
    before = db.execute("SELECT count(*) FROM plays").fetchone()[0]
    db.executemany("INSERT OR IGNORE INTO plays VALUES (?, ?, ?, ?, ?)", plays)
    return db.execute("SELECT count(*) FROM plays").fetchone()[0] - before


def _extended(play: dict) -> tuple | None:
    uri = play.get("spotify_track_uri")
    title = play.get("master_metadata_track_name")
    if not uri or not title:  # podcasts and videos
        return None
    artist = play.get("master_metadata_album_artist_name") or ""
    skipped = bool(play.get("skipped")) or play.get("reason_end") == "fwdbtn"
    return play["ts"], uri.rsplit(":", 1)[1], song_key(artist, title), play["ms_played"], skipped


def _basic(play: dict) -> tuple | None:
    title, artist = play.get("trackName"), play.get("artistName")
    if not title or not artist:
        return None
    # "2025-12-22 08:24" in UTC, written like the extended export's timestamps.
    ts = play["endTime"].replace(" ", "T") + ":00Z"
    key = song_key(artist, title)
    ms = int(play["msPlayed"])
    return ts, f"~{key}", key, ms, ms < SKIP_MS
