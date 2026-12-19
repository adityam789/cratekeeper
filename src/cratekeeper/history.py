"""Imports "Extended streaming history", the export Spotify sends users on request."""

import json
import sqlite3
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from .songs import song_key


class HistoryError(Exception):
    """The given file or folder is not a usable export."""


def _files(path: Path) -> Iterator[tuple[str, Any]]:
    def wanted(name: str) -> bool:
        base = name.rsplit("/", 1)[-1]
        return base.startswith("Streaming_History_Audio") and base.endswith(".json")

    if path.is_file() and zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            for name in sorted(filter(wanted, archive.namelist())):
                yield name, json.loads(archive.read(name))
    elif path.is_dir():
        for file in sorted(p for p in path.rglob("*.json") if wanted(p.name)):
            yield file.name, json.loads(file.read_text(encoding="utf-8"))
    elif path.is_file():
        yield path.name, json.loads(path.read_text(encoding="utf-8"))
    else:
        raise HistoryError(f"Nothing found at {path}")


def import_history(db: sqlite3.Connection, path: Path) -> int:
    """Adds every play in the export and returns how many were new."""
    before = db.total_changes
    found = False
    db.execute("BEGIN")
    try:
        for name, rows in _files(path):
            if not isinstance(rows, list) or (rows and "ms_played" not in rows[0]):
                raise HistoryError(f"{name} is not an Extended streaming history file")
            found = True
            db.executemany(
                "INSERT OR IGNORE INTO plays VALUES (?, ?, ?, ?, ?)", filter(None, map(_row, rows))
            )
    except (ValueError, KeyError) as error:
        db.execute("ROLLBACK")
        raise HistoryError(f"Could not read the export: {error}") from error
    except HistoryError:
        db.execute("ROLLBACK")
        raise
    db.execute("COMMIT")
    if not found:
        raise HistoryError(f"No Streaming_History_Audio files in {path}")
    return db.total_changes - before


def _row(play: dict) -> tuple | None:
    uri = play.get("spotify_track_uri")
    title = play.get("master_metadata_track_name")
    if not uri or not title:  # podcasts and videos
        return None
    artist = play.get("master_metadata_album_artist_name") or ""
    skipped = bool(play.get("skipped")) or play.get("reason_end") == "fwdbtn"
    return play["ts"], uri.rsplit(":", 1)[1], song_key(artist, title), play["ms_played"], skipped
