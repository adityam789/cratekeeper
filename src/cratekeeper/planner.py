"""Compares the playlists a recipe wants with what is on Spotify. Writes nothing."""

import json
import sqlite3
from dataclasses import dataclass
from enum import StrEnum

from .recipe import Wanted
from .spotify.client import Spotify


class Action(StrEnum):
    CREATE = "create"
    REPLACE = "update"
    KEEP = "no change"
    EDITED = "you edited it"
    DELETED = "you deleted it"


@dataclass
class Change:
    wanted: Wanted
    action: Action
    playlist_id: str | None = None
    current: list[str] | None = None

    @property
    def uris(self) -> list[str]:
        return [song.uri for song in self.wanted.songs]

    @property
    def label(self) -> str:
        """The action, with "reorder" for an update that only changes the order."""
        if self.action == Action.REPLACE and not self.added and not self.removed:
            return "reorder"
        return str(self.action)

    @property
    def added(self) -> int:
        return len(set(self.uris) - set(self.current or []))

    @property
    def removed(self) -> int:
        return len(set(self.current or []) - set(self.uris))


def plan(
    db: sqlite3.Connection, api: Spotify, wanted: list[Wanted], force: bool = False
) -> list[Change]:
    """With force, playlists the user edited or deleted are rebuilt instead of left alone."""
    managed = {row["key"]: row for row in db.execute("SELECT * FROM managed")}
    listed = {p["id"]: p.get("snapshot_id") for p in api.my_playlists()} if managed else {}
    changes = []
    for want in wanted:
        row = managed.get(want.key)
        if row is None:
            if want.songs:
                changes.append(Change(want, Action.CREATE))
            continue
        playlist_id = row["playlist_id"]
        if playlist_id not in listed:
            changes.append(Change(want, Action.CREATE if force else Action.DELETED))
            continue
        last = json.loads(row["last_uris"])
        if row["snapshot"] and row["snapshot"] == listed[playlist_id]:
            current = last  # unchanged since our last write, so no need to read it
        else:
            current = api.playlist_uris(playlist_id)
            if current == last and listed[playlist_id]:
                db.execute(
                    "UPDATE managed SET snapshot = ? WHERE key = ?", (listed[playlist_id], want.key)
                )
        change = Change(want, Action.REPLACE, playlist_id, current)
        if current == change.uris:
            change.action = Action.KEEP
        elif current != last and not force:
            change.action = Action.EDITED
        changes.append(change)
    return changes
