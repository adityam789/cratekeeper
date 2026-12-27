"""What changed in the library and history since the last refresh."""

import json
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

LAST = "last_refresh"
HISTORY = "history_path"


def get(db: sqlite3.Connection, key: str) -> Any:
    row = db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return json.loads(row[0]) if row else None


def put(db: sqlite3.Connection, key: str, value: Any) -> None:
    db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, json.dumps(value)))


@dataclass
class State:
    songs: set[str]
    plays: int
    last_play: str | None

    @classmethod
    def read(cls, db: sqlite3.Connection) -> "State":
        songs = {r[0] for r in db.execute("SELECT DISTINCT song_key FROM tracks")}
        plays, last = db.execute("SELECT count(*), max(ts) FROM plays").fetchone()
        return cls(songs, plays, last)


@dataclass
class Summary:
    added: int
    removed: int
    new_plays: int
    last_play: str | None
    days_since: float | None  # since the previous refresh; None on the first

    def lines(self) -> list[str]:
        when = (
            "first refresh"
            if self.days_since is None
            else f"since the last refresh {self.days_since:.0f} days ago"
        )
        out = [
            f"Songs: +{self.added} new, -{self.removed} gone ({when})",
            f"Plays: +{self.new_plays}",
        ]
        if self.last_play:
            out.append(f"Latest play in your history: {self.last_play[:10]}")
        return out


def compare(db: sqlite3.Connection, before: State, now: float | None = None) -> Summary:
    """Compares with `before` (taken at the start of this refresh) and records this run."""
    now = now or time.time()
    after = State.read(db)
    previous = get(db, LAST)
    put(db, LAST, {"at": now, "songs": len(after.songs), "plays": after.plays})
    return Summary(
        added=len(after.songs - before.songs),
        removed=len(before.songs - after.songs),
        new_plays=after.plays - before.plays,
        last_play=after.last_play,
        days_since=(now - previous["at"]) / 86_400 if previous else None,
    )


def history_paths(db: sqlite3.Connection, given: Path | None) -> list[Path]:
    """Every export given so far, oldest first. A new one is added to the list."""
    saved = get(db, HISTORY) or []
    if isinstance(saved, str):  # stored as one path before several were allowed
        saved = [saved]
    if given is not None:
        path = str(given.expanduser().resolve())
        saved = [p for p in saved if p != path] + [path]
        put(db, HISTORY, saved)
    return [Path(p) for p in saved]
