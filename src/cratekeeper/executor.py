"""The only module that changes playlists. Every change is journaled first."""

import json
import sqlite3
import time
import uuid
from collections.abc import Callable

from .planner import Action, Change
from .spotify.client import Spotify

DESCRIPTION = "Kept up to date by Cratekeeper. Your edits here are noticed and left alone."
Note = Callable[[str], None]


def apply(
    db: sqlite3.Connection, api: Spotify, changes: list[Change], note: Note = lambda _: None
) -> int:
    run_id, count, written = uuid.uuid4().hex, 0, []
    for change in changes:
        if change.action not in (Action.CREATE, Action.REPLACE):
            continue
        key, playlist_id = change.wanted.key, change.playlist_id
        entry = db.execute(
            "INSERT INTO journal (run_id, at, key, action, playlist_id, before_uris, status) "
            "VALUES (?, ?, ?, ?, ?, ?, 'pending')",
            (
                run_id,
                time.time(),
                key,
                "create" if change.action is Action.CREATE else "replace",
                playlist_id,
                json.dumps(change.current or []),
            ),
        ).lastrowid
        if playlist_id is None:
            playlist_id = api.create_playlist(change.wanted.name, DESCRIPTION)
            db.execute("BEGIN")
            db.execute("UPDATE journal SET playlist_id = ? WHERE id = ?", (playlist_id, entry))
            db.execute(
                "INSERT OR REPLACE INTO managed (key, playlist_id, last_uris) VALUES (?, ?, '[]')",
                (key, playlist_id),
            )
            db.execute("COMMIT")
        # Recorded before writing: if the write stops half way, the next preview
        # shows the playlist as edited rather than silently trusting it.
        _remember(db, key, change.uris)
        _remember_snapshot(db, key, api.replace_items(playlist_id, change.uris))
        db.execute("UPDATE journal SET status = 'done' WHERE id = ?", (entry,))
        count += 1
        written.append(key)
        note(f"{change.wanted.name}: {len(change.uris)} songs")
    if written:
        _store_listed_snapshots(db, api, written)
    return count


def _store_listed_snapshots(db: sqlite3.Connection, api: Spotify, keys: list[str]) -> None:
    """Spotify's playlist list can show a later snapshot than a write's reply. Storing the
    listed one now spares the next preview from reading every playlist just written."""
    listed = {p["id"]: p.get("snapshot_id") for p in api.my_playlists()}
    for key in keys:
        row = db.execute("SELECT key, playlist_id, snapshot FROM managed WHERE key = ?", (key,))
        row = row.fetchone()
        if row and row["snapshot"] and listed.get(row["playlist_id"]):
            _remember_snapshot(db, row["key"], listed[row["playlist_id"]])


def undo(db: sqlite3.Connection, api: Spotify, note: Note = lambda _: None) -> int:
    """Reverses the latest run that has not been undone, including a half-finished one."""
    latest = db.execute(
        "SELECT run_id FROM journal WHERE status != 'undone' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    if latest is None:
        return 0
    rows = db.execute(
        "SELECT * FROM journal WHERE run_id = ? AND status != 'undone' ORDER BY id DESC",
        (latest["run_id"],),
    ).fetchall()
    for row in rows:
        if row["status"] == "done" and _edited_since(db, api, row["playlist_id"]):
            note(f"{row['key']}: you edited it since, so it was left alone")
        elif row["action"] == "create":
            if row["playlist_id"]:
                api.remove_playlist(row["playlist_id"])
                db.execute("DELETE FROM managed WHERE playlist_id = ?", (row["playlist_id"],))
            note(f"{row['key']}: removed")
        else:
            before = json.loads(row["before_uris"])
            _remember(db, row["key"], before)
            _remember_snapshot(db, row["key"], api.replace_items(row["playlist_id"], before))
            note(f"{row['key']}: restored {len(before)} songs")
        db.execute("UPDATE journal SET status = 'undone' WHERE id = ?", (row["id"],))
    return len(rows)


def _edited_since(db: sqlite3.Connection, api: Spotify, playlist_id: str) -> bool:
    row = db.execute(
        "SELECT last_uris FROM managed WHERE playlist_id = ?", (playlist_id,)
    ).fetchone()
    return row is None or bool(api.playlist_uris(playlist_id) != json.loads(row["last_uris"]))


def _remember(db: sqlite3.Connection, key: str, uris: list[str]) -> None:
    # The old snapshot no longer vouches for the new contents until the write succeeds.
    db.execute(
        "UPDATE managed SET last_uris = ?, snapshot = NULL WHERE key = ?", (json.dumps(uris), key)
    )


def _remember_snapshot(db: sqlite3.Connection, key: str, snapshot: str | None) -> None:
    db.execute("UPDATE managed SET snapshot = ? WHERE key = ?", (snapshot, key))
