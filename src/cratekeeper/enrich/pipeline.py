"""Looks up every library song in each source once, saving as it goes."""

import sqlite3
import time
from collections.abc import Callable, Iterator

from . import sources, vocab
from .http import Polite

RETRY_MISSES_AFTER = 30 * 86_400  # sources gain data, so misses are tried again
REFRESH_AFTER = 180 * 86_400
Progress = Callable[[str, int, int], None]


def _due(db: sqlite3.Connection, source: str, now: float, query: str) -> list[sqlite3.Row]:
    return db.execute(
        f"SELECT * FROM ({query}) q WHERE NOT EXISTS (SELECT 1 FROM lookups l "
        "WHERE l.isrc = q.isrc AND l.source = ? AND l.at > ? - "
        "CASE WHEN l.found THEN ? ELSE ? END)",
        (source, now, REFRESH_AFTER, RETRY_MISSES_AFTER),
    ).fetchall()


def _chunks(rows: list[sqlite3.Row], size: int) -> Iterator[list[sqlite3.Row]]:
    for start in range(0, len(rows), size):
        yield rows[start : start + size]


def _mark(
    db: sqlite3.Connection, source: str, isrcs: list[str], found: set[str], now: float
) -> None:
    db.executemany(
        "INSERT OR REPLACE INTO lookups VALUES (?, ?, ?, ?)",
        [(isrc, source, now, isrc in found) for isrc in isrcs],
    )


def _tag(
    db: sqlite3.Connection,
    isrc: str,
    level: str,
    tags: list[tuple[str, int]],
    normalise: Callable[[str], str | None] = vocab.canonical,
) -> None:
    db.execute("DELETE FROM genre_tags WHERE isrc = ? AND level = ?", (isrc, level))
    votes: dict[str, int] = {}
    for name, count in tags:
        if (genre := normalise(name)) and count > 0:
            votes[genre] = max(votes.get(genre, 0), count)
    db.executemany(
        "INSERT INTO genre_tags VALUES (?, ?, ?, ?)",
        [(isrc, genre, level, n) for genre, n in votes.items()],
    )


def run(
    db: sqlite3.Connection,
    web: Polite,
    use_wikipedia: bool = False,
    progress: Progress = lambda *_: None,
    now: Callable[[], float] = time.time,
) -> None:
    songs = (
        "SELECT DISTINCT isrc, id, name, artist FROM tracks WHERE isrc IS NOT NULL GROUP BY isrc"
    )

    rows = _due(db, "musicbrainz", now(), songs)
    for i, batch in enumerate(_chunks(rows, sources.MB_BATCH)):
        isrcs = [r["isrc"] for r in batch]
        found = sources.musicbrainz(web, isrcs)
        db.execute("BEGIN")
        for isrc in isrcs:
            db.execute("DELETE FROM recordings WHERE isrc = ?", (isrc,))
        for isrc, recordings in found.items():
            db.executemany(
                "INSERT OR IGNORE INTO recordings VALUES (?, ?, ?)",
                [(isrc, r.mbid, r.artist_mbid) for r in recordings],
            )
            _tag(db, isrc, "recording", [t for r in recordings for t in r.tags])
        _mark(db, "musicbrainz", isrcs, set(found), now())
        db.execute("COMMIT")
        progress("MusicBrainz", min((i + 1) * sources.MB_BATCH, len(rows)), len(rows))

    rows = _due(
        db,
        "listenbrainz",
        now(),
        "SELECT r.isrc, group_concat(r.mbid) AS mbids FROM recordings r GROUP BY r.isrc",
    )
    for i, batch in enumerate(_chunks(rows, sources.LB_BATCH)):
        mbids = sorted({m for r in batch for m in r["mbids"].split(",")})
        tags_by_mbid: dict[str, dict[str, list[tuple[str, int]]]] = {}
        for start in range(0, len(mbids), sources.LB_BATCH):
            tags_by_mbid.update(sources.listenbrainz(web, mbids[start : start + sources.LB_BATCH]))
        db.execute("BEGIN")
        hit = set()
        for row in batch:
            merged: dict[str, list[tuple[str, int]]] = {}
            for mbid in row["mbids"].split(","):
                for level, tags in tags_by_mbid.get(mbid, {}).items():
                    merged.setdefault(level, []).extend(tags)
            for level in ("release_group", "artist"):
                _tag(db, row["isrc"], level, merged.get(level, []))
            if merged.get("recording"):
                db.execute(
                    "DELETE FROM genre_tags WHERE isrc = ? AND level = 'recording'", (row["isrc"],)
                )
                _tag(db, row["isrc"], "recording", merged["recording"])
            if merged:
                hit.add(row["isrc"])
        _mark(db, "listenbrainz", [r["isrc"] for r in batch], hit, now())
        db.execute("COMMIT")
        progress("ListenBrainz", min((i + 1) * sources.LB_BATCH, len(rows)), len(rows))

    rows = _due(db, "reccobeats", now(), songs)
    for i, batch in enumerate(_chunks(rows, sources.RB_BATCH)):
        features = sources.reccobeats(web, [r["id"] for r in batch])
        db.execute("BEGIN")
        for row in batch:
            if f := features.get(row["id"]):
                db.execute(
                    f"INSERT OR REPLACE INTO features VALUES (?, {', '.join('?' * len(f))})",
                    (row["isrc"], *[f[k] for k in sources.FEATURES]),
                )
        _mark(
            db,
            "reccobeats",
            [r["isrc"] for r in batch],
            {r["isrc"] for r in batch if r["id"] in features},
            now(),
        )
        db.execute("COMMIT")
        progress("ReccoBeats", min((i + 1) * sources.RB_BATCH, len(rows)), len(rows))

    # Songs ReccoBeats has no values for: it analyses the Deezer preview instead.
    rows = _due(
        db,
        "preview_analysis",
        now(),
        songs.replace(
            "WHERE isrc IS NOT NULL",
            "WHERE isrc IS NOT NULL AND isrc NOT IN (SELECT isrc FROM features) "
            "AND isrc NOT IN (SELECT isrc FROM preview_features)",
        ),
    )
    for i, row in enumerate(rows):
        mp3, _ = sources.deezer_preview(web, row["isrc"])
        values = sources.analyse_audio(web, mp3) if mp3 else None
        db.execute("BEGIN")
        if values is not None:
            db.execute(
                "INSERT OR REPLACE INTO preview_features VALUES "
                f"(?{', ?' * len(sources.FEATURES)})",
                (row["isrc"], *[values.get(k) for k in sources.FEATURES]),
            )
        _mark(db, "preview_analysis", [row["isrc"]], {row["isrc"]} if values else set(), now())
        db.execute("COMMIT")
        progress("Preview analysis", i + 1, len(rows))

    rows = _due(db, "deezer", now(), songs)
    album_genres: dict[int, list[str]] = {}
    for i, row in enumerate(rows):
        album = sources.deezer_album(web, row["isrc"])
        if album is not None and album not in album_genres:
            album_genres[album] = sources.deezer_genres(web, album)
        names = album_genres.get(album, []) if album is not None else []
        db.execute("BEGIN")
        _tag(db, row["isrc"], "deezer", [(n, 2) for n in names], vocab.from_deezer)
        tagged = db.execute(
            "SELECT 1 FROM genre_tags WHERE isrc = ? AND level = 'deezer'", (row["isrc"],)
        ).fetchone()
        _mark(db, "deezer", [row["isrc"]], {row["isrc"]} if tagged else set(), now())
        db.execute("COMMIT")
        if i % 20 == 0 or i + 1 == len(rows):
            progress("Deezer", i + 1, len(rows))

    if not use_wikipedia:
        return
    # Only songs no database tagged. Wikipedia sees the song and artist name in a search.
    untagged = songs.replace(
        "WHERE isrc IS NOT NULL",
        "WHERE isrc IS NOT NULL AND isrc NOT IN (SELECT isrc FROM genre_tags)",
    )
    rows = _due(db, "wikipedia", now(), untagged)
    for i, row in enumerate(rows):
        level, names = sources.wikipedia(web, row["name"], row["artist"])
        db.execute("BEGIN")
        if level:
            _tag(db, row["isrc"], f"wiki_{level}", [(n, 1) for n in names])
        tagged = db.execute(
            "SELECT 1 FROM genre_tags WHERE isrc = ? AND level LIKE 'wiki%'", (row["isrc"],)
        ).fetchone()
        _mark(db, "wikipedia", [row["isrc"]], {row["isrc"]} if tagged else set(), now())
        db.execute("COMMIT")
        progress("Wikipedia", i + 1, len(rows))
