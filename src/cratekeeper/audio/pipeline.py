"""Fetches each song's Deezer preview once and stores its fingerprint.

Previews are decoded in memory and dropped; only the vector and Deezer's BPM are kept.
Like the other open-data lookups, each ISRC is tried once per source: a song with no
preview is retried after 30 days, and stored fingerprints are kept.
"""

import sqlite3
import time
from collections.abc import Callable
from typing import Protocol

import numpy as np

from ..enrich import pipeline
from ..enrich.http import Polite
from ..enrich.sources import DEEZER
from .fingerprint import AudioError, AudioSetupError, decode

SOURCE = "audio"
Progress = Callable[[str, int, int], None]


class Embeds(Protocol):
    name: str

    def embed(self, samples: np.ndarray) -> np.ndarray: ...


def due(db: sqlite3.Connection, now: float) -> list[str]:
    songs = (
        "SELECT DISTINCT isrc FROM tracks WHERE isrc IS NOT NULL "
        "AND isrc NOT IN (SELECT isrc FROM audio)"
    )
    return [row["isrc"] for row in pipeline._due(db, SOURCE, now, songs)]


def run(
    db: sqlite3.Connection,
    web: Polite,
    embedder: Embeds,
    progress: Progress = lambda *_: None,
    now: Callable[[], float] = time.time,
) -> int:
    """Returns how many songs got a fingerprint."""
    todo = due(db, now())
    made = 0
    for n, isrc in enumerate(todo, start=1):
        track = web.get_json(f"{DEEZER}/track/isrc:{isrc}") or {}
        url = track.get("preview") if "error" not in track else None
        vector = None
        if url:
            data = web.get_bytes(url)
            if data:
                try:
                    vector = embedder.embed(decode(data))
                except AudioSetupError:
                    raise
                except AudioError:
                    vector = None
        db.execute("BEGIN")
        if vector is not None:
            bpm = float(track.get("bpm") or 0) or None
            db.execute(
                "INSERT OR REPLACE INTO audio VALUES (?, ?, ?, ?, ?)",
                (isrc, embedder.name, vector.astype(np.float32).tobytes(), bpm, now()),
            )
            made += 1
        pipeline._mark(db, SOURCE, [isrc], {isrc} if vector is not None else set(), now())
        db.execute("COMMIT")
        progress("Deezer previews", n, len(todo))
    return made
