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
TOP_SONGS_EVERY_DAYS = 7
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
    if _top_songs_due(db):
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
        if source == LIKED and fresh and _catch_up_liked(db, api, path, limit, state, progress):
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


def _catch_up_liked(
    db: sqlite3.Connection,
    api: Spotify,
    path: str,
    limit: int,
    state: sqlite3.Row,
    progress: Progress,
) -> bool:
    """Reads only the newly liked songs, if nothing was unliked. False means read it all.

    Liked Songs come newest first. Reading stops at the first song already stored. If
    the stored count plus the new songs equals Spotify's total, nothing was removed,
    so the rest of the copy is still right. The full read still happens every
    REFRESH_AFTER_DAYS (completed_at only moves on a full read), so rows never expire.
    """
    known = {
        (r["track_id"], r["added_at"])
        for r in db.execute(
            "SELECT track_id, added_at FROM library_items WHERE source = ?", (LIKED,)
        )
    }
    fresh_rows: list[dict] = []
    offset, total = 0, None
    while True:
        page = api.page(path, offset, limit)
        total = page["total"]
        for row in page["items"]:
            track = row.get("item") or row.get("track") or {}
            if (track.get("id"), row.get("added_at")) in known:
                break
            fresh_rows.append(row)
        else:
            offset += len(page["items"])
            if page["items"] and page.get("next"):
                continue
        break
    if len(known) + len(fresh_rows) != total:
        return False
    now = time.time()
    db.execute("BEGIN")
    for row in fresh_rows:
        _save(db, LIKED, state["run_id"], row, now)
    db.execute("UPDATE sync_state SET total = ? WHERE source = ?", (total, LIKED))
    db.execute("COMMIT")
    progress("Liked Songs", total, total)
    return True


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


def _top_songs_due(db: sqlite3.Connection) -> bool:
    """Spotify's ranking is only used until play history arrives, and changes slowly."""
    if db.execute("SELECT EXISTS (SELECT 1 FROM plays)").fetchone()[0]:
        return False
    newest = db.execute("SELECT max(fetched_at) FROM top_songs").fetchone()[0]
    return newest is None or newest < time.time() - TOP_SONGS_EVERY_DAYS * DAY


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
