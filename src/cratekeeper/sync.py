"""Copies the library into SQLite, one page at a time, so an interrupted run resumes."""

import sqlite3
import time
import uuid
from collections.abc import Callable

from .db import DAY, MAX_AGE_DAYS
from .songs import song_key
from .spotify.client import Spotify

LIKED = "liked"
# Re-read unchanged playlists before their rows reach the expiry window.
REFRESH_AFTER_DAYS = MAX_AGE_DAYS - 7
Progress = Callable[[str, int, int], None]


def sync(db: sqlite3.Connection, api: Spotify, progress: Progress = lambda *_: None) -> None:
    me = api.me_id()
    managed = {row["playlist_id"] for row in db.execute("SELECT playlist_id FROM managed")}
    # Skipping our own output stops generated playlists feeding back into the library.
    # The description check covers playlists made before a "disconnect" erased our records.
    mine = [
        p
        for p in api.my_playlists()
        if p["owner"]["id"] == me
        and p["id"] not in managed
        and "Cratekeeper" not in (p.get("description") or "")
    ]

    # Registered before any is read, so an interrupted sync is visibly incomplete.
    sources = {LIKED: None, **{f"playlist:{p['id']}": p.get("snapshot_id") for p in mine}}
    _forget_missing(db, set(sources))
    for source in sources:
        db.execute(
            "INSERT OR IGNORE INTO sync_state VALUES (?, ?, 0, NULL, NULL, NULL)",
            (source, uuid.uuid4().hex),
        )

    _sync_source(db, api, LIKED, "Liked Songs", "/me/tracks", 50, None, progress)
    for p in mine:
        _sync_source(
            db,
            api,
            f"playlist:{p['id']}",
            p["name"],
            f"/playlists/{p['id']}/items",
            100,
            p.get("snapshot_id"),
            progress,
        )
    _sync_top_songs(db, api)
    db.execute("DELETE FROM tracks WHERE id NOT IN (SELECT track_id FROM library_items)")


def is_complete(db: sqlite3.Connection) -> bool:
    total, done = db.execute("SELECT count(*), count(completed_at) FROM sync_state").fetchone()
    return total > 0 and total == done


def _forget_missing(db: sqlite3.Connection, current: set[str]) -> None:
    known = {row["source"] for row in db.execute("SELECT source FROM sync_state")}
    for source in known - current:
        db.execute("DELETE FROM library_items WHERE source = ?", (source,))
        db.execute("DELETE FROM sync_state WHERE source = ?", (source,))


def _sync_source(
    db: sqlite3.Connection,
    api: Spotify,
    source: str,
    label: str,
    path: str,
    limit: int,
    snapshot: str | None,
    progress: Progress,
) -> None:
    state = db.execute("SELECT * FROM sync_state WHERE source = ?", (source,)).fetchone()
    run_id, offset, expected = state["run_id"], state["next_offset"], state["total"]
    if state["completed_at"]:
        fresh = state["completed_at"] > time.time() - REFRESH_AFTER_DAYS * DAY
        if snapshot and snapshot == state["snapshot"] and fresh:
            return
        run_id, offset, expected = uuid.uuid4().hex, 0, None
    elif offset and snapshot != state["snapshot"]:
        run_id, offset, expected = uuid.uuid4().hex, 0, None

    while True:
        page = api.page(path, offset, limit)
        if expected is not None and page["total"] != expected:
            # Songs moved between pages while we were away, so start this source again.
            run_id, offset, expected = uuid.uuid4().hex, 0, None
            continue
        expected = page["total"]
        offset += len(page["items"])
        done = not page["items"] or not page.get("next")
        now = time.time()
        db.execute("BEGIN")
        for row in page["items"]:
            _save(db, source, run_id, row, now)
        if done:
            db.execute(
                "DELETE FROM library_items WHERE source = ? AND run_id != ?", (source, run_id)
            )
        db.execute(
            "UPDATE sync_state SET run_id = ?, next_offset = ?, total = ?, snapshot = ?, "
            "completed_at = ? WHERE source = ?",
            (run_id, offset, expected, snapshot, now if done else None, source),
        )
        db.execute("COMMIT")
        progress(label, offset, expected)
        if done:
            return


def _save(db: sqlite3.Connection, source: str, run_id: str, row: dict, now: float) -> None:
    track = row.get("item") or row.get("track")
    # Podcasts, local files and songs Spotify has withdrawn cannot be sorted.
    if not track or track.get("type") != "track" or track.get("is_local") or not track.get("id"):
        return
    artist = track["artists"][0]["name"] if track["artists"] else ""
    year = (track["album"].get("release_date") or "")[:4]
    db.execute(
        "INSERT INTO tracks VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
        "song_key = excluded.song_key, name = excluded.name, artist = excluded.artist, "
        "release_year = excluded.release_year, duration_ms = excluded.duration_ms, "
        "isrc = excluded.isrc, fetched_at = excluded.fetched_at",
        (
            track["id"],
            song_key(artist, track["name"]),
            track["name"],
            artist,
            int(year) if year.isdigit() and int(year) else None,
            track["duration_ms"],
            (track.get("external_ids") or {}).get("isrc"),
            now,
        ),
    )
    db.execute(
        "INSERT INTO library_items VALUES (?, ?, ?, ?) ON CONFLICT(source, track_id) "
        "DO UPDATE SET added_at = excluded.added_at, run_id = excluded.run_id",
        (source, track["id"], row.get("added_at"), run_id),
    )


def _sync_top_songs(db: sqlite3.Connection, api: Spotify) -> None:
    """Spotify's own ranking over about a year, used until play history is imported."""
    keys: dict[str, None] = {}
    for page in api.pages("/me/top/tracks", 50, time_range="long_term"):
        for track in page["items"]:
            if track["artists"]:
                keys[song_key(track["artists"][0]["name"], track["name"])] = None
    now = time.time()
    db.execute("BEGIN")
    db.execute("DELETE FROM top_songs")
    db.executemany(
        "INSERT INTO top_songs VALUES (?, ?, ?)",
        [(key, rank, now) for rank, key in enumerate(keys, start=1)],
    )
    db.execute("COMMIT")
