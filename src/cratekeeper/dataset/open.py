"""The public dataset, built without Spotify.

Songs: the most listened recordings on ListenBrainz (site-wide, all time).
Metadata and genres: MusicBrainz (CC0 core data; tags CC BY-NC-SA) and ListenBrainz tags.
Audio: Deezer's 30-second preview, found by ISRC, turned into a CLAP fingerprint.
Labels: mood values that ReccoBeats computes from that preview audio.

Every step is cached in its own SQLite file and resumes where it stopped, so the build
can run for hours, be interrupted, and continue. Nothing about any user is involved.
"""

import hashlib
import json
import math
import sqlite3
import time
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from .. import tags
from ..audio.fingerprint import AudioError, AudioSetupError, Embeds, decode
from ..enrich import sources, vocab
from ..enrich.http import Polite
from ..enrich.sources import LB, MB

STATS = "https://api.listenbrainz.org/1/stats/sitewide/recordings"
STATS_PAGE = 1000
MB_BATCH = 20
LB_BATCH = 50
Progress = Callable[[str, int, int], None]

SCHEMA = """
CREATE TABLE IF NOT EXISTS seed (mbid TEXT PRIMARY KEY, rank INTEGER, listens INTEGER);
CREATE TABLE IF NOT EXISTS recording (
    mbid TEXT PRIMARY KEY, isrc TEXT, title TEXT, artist TEXT, artist_mbid TEXT,
    year INTEGER, length_ms INTEGER, found INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS tag (mbid TEXT, genre TEXT, level TEXT, votes INTEGER,
    PRIMARY KEY (mbid, genre, level));
CREATE TABLE IF NOT EXISTS tagged (mbid TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS audio (isrc TEXT PRIMARY KEY, embedding BLOB, bpm REAL,
    labels TEXT, found INTEGER NOT NULL);
"""


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


def seed(db: sqlite3.Connection, web: Polite, size: int, progress: Progress) -> None:
    """The `size` most listened recordings, in pages of 1,000."""
    have = db.execute("SELECT count(*) FROM seed").fetchone()[0]
    while have < size:
        page = {"range": "all_time", "count": min(STATS_PAGE, size - have), "offset": have}
        data = web.get_json(STATS, page) or {}
        rows = (data.get("payload") or {}).get("recordings") or []
        if not rows:
            break
        db.execute("BEGIN")
        for i, row in enumerate(rows):
            if row.get("recording_mbid"):
                db.execute(
                    "INSERT OR IGNORE INTO seed VALUES (?, ?, ?)",
                    (row["recording_mbid"], have + i + 1, row.get("listen_count")),
                )
        db.execute("COMMIT")
        have += len(rows)
        progress("ListenBrainz top recordings", min(have, size), size)


def recordings(db: sqlite3.Connection, web: Polite, size: int, progress: Progress) -> None:
    """ISRC, title, artist, year and recording tags from MusicBrainz, 20 at a time."""
    todo = [
        r[0]
        for r in db.execute(
            "SELECT mbid FROM seed WHERE rank <= ? "
            "AND mbid NOT IN (SELECT mbid FROM recording) ORDER BY rank",
            (size,),
        )
    ]
    for start in range(0, len(todo), MB_BATCH):
        batch = todo[start : start + MB_BATCH]
        query = " OR ".join(f"rid:{m}" for m in batch)
        data = web.get_json(MB, {"query": query, "limit": 100, "fmt": "json"}) or {}
        found = {rec["id"]: rec for rec in data.get("recordings", []) if rec.get("id") in batch}
        db.execute("BEGIN")
        for mbid in batch:
            rec = found.get(mbid)
            if rec is None or not rec.get("isrcs"):
                db.execute("INSERT OR REPLACE INTO recording (mbid, found) VALUES (?, 0)", (mbid,))
                continue
            credit = (rec.get("artist-credit") or [{}])[0]
            year = (rec.get("first-release-date") or "")[:4]
            db.execute(
                "INSERT OR REPLACE INTO recording VALUES (?, ?, ?, ?, ?, ?, ?, 1)",
                (
                    mbid,
                    sorted(rec["isrcs"])[0],
                    rec.get("title"),
                    credit.get("name") or (credit.get("artist") or {}).get("name"),
                    (credit.get("artist") or {}).get("id"),
                    int(year) if year.isdigit() else None,
                    rec.get("length"),
                ),
            )
            for t in rec.get("tags", []):
                _tag(db, mbid, t.get("name", ""), "recording", t.get("count", 1))
        db.execute("COMMIT")
        progress("MusicBrainz recordings", min(start + MB_BATCH, len(todo)), len(todo))


def listenbrainz_tags(db: sqlite3.Connection, web: Polite, size: int, progress: Progress) -> None:
    """Recording, album and artist tags from ListenBrainz, 50 recordings at a time."""
    todo = [
        r[0]
        for r in db.execute(
            "SELECT mbid FROM recording JOIN seed USING (mbid) WHERE found AND rank <= ? "
            "AND mbid NOT IN (SELECT mbid FROM tagged)",
            (size,),
        )
    ]
    for start in range(0, len(todo), LB_BATCH):
        batch = todo[start : start + LB_BATCH]
        data = web.get_json(LB, {"recording_mbids": ",".join(batch), "inc": "tag"}) or {}
        db.execute("BEGIN")
        for mbid in batch:
            levels = ((data.get(mbid) or {}).get("tag")) or {}
            for level, items in levels.items():
                for t in items if isinstance(items, list) else []:
                    _tag(db, mbid, t.get("tag", ""), level, t.get("count", 1))
            db.execute("INSERT OR IGNORE INTO tagged VALUES (?)", (mbid,))
        db.execute("COMMIT")
        progress("ListenBrainz tags", min(start + LB_BATCH, len(todo)), len(todo))


def _tag(db: sqlite3.Connection, mbid: str, name: str, level: str, votes: int) -> None:
    genre = vocab.canonical(name)
    if genre and votes > 0:  # MusicBrainz tags can be voted below zero
        db.execute("INSERT OR REPLACE INTO tag VALUES (?, ?, ?, ?)", (mbid, genre, level, votes))


def audio(
    db: sqlite3.Connection, web: Polite, embedder: Embeds, size: int, progress: Progress
) -> None:
    """Fingerprint and ReccoBeats labels from each Deezer preview, downloaded once."""
    todo = [
        r[0]
        for r in db.execute(
            "SELECT DISTINCT isrc FROM recording JOIN seed USING (mbid) "
            "WHERE found AND rank <= ? AND isrc NOT IN (SELECT isrc FROM audio)",
            (size,),
        )
    ]
    for n, isrc in enumerate(todo, start=1):
        data, bpm = sources.deezer_preview(web, isrc)
        vector, labels = None, None
        if data:
            try:
                vector = embedder.embed(decode(data))
            except AudioSetupError:
                raise
            except AudioError:
                vector = None
            if vector is not None:
                answer = sources.analyse_audio(web, data)
                labels = json.dumps(answer) if answer else None
        db.execute(
            "INSERT OR REPLACE INTO audio VALUES (?, ?, ?, ?, ?)",
            (
                isrc,
                None if vector is None else vector.astype(np.float32).tobytes(),
                bpm,
                labels,
                int(vector is not None),
            ),
        )
        progress("Deezer previews", n, len(todo))


def genres_for(db: sqlite3.Connection) -> dict[str, list[str]]:
    """Each recording's genres, scored the same way as in the app (LLD section 10)."""
    scores: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for row in db.execute("SELECT * FROM tag WHERE votes > 0"):
        scores[row["mbid"]][row["genre"]] += tags.LEVEL_WEIGHT.get(row["level"], 0.0) * math.log2(
            1 + row["votes"]
        )
    return {mbid: tags._top(s) for mbid, s in scores.items()}


def rows(db: sqlite3.Connection, size: int) -> list[dict[str, Any]]:
    """One row per recording with audio, ready to write."""
    genres = genres_for(db)
    out = []
    for r in db.execute(
        "SELECT s.rank, s.listens, r.*, a.embedding, a.bpm, a.labels FROM seed s "
        "JOIN recording r USING (mbid) JOIN audio a USING (isrc) "
        "WHERE a.found AND s.rank <= ? ORDER BY s.rank",
        (size,),
    ):
        labels = json.loads(r["labels"]) if r["labels"] else {}
        g = genres.get(r["mbid"], [])
        out.append(
            {
                "mbid": r["mbid"],
                "isrc": r["isrc"],
                "title": r["title"],
                "artist": r["artist"],
                "artist_mbid": r["artist_mbid"],
                "year": r["year"],
                "length_ms": r["length_ms"],
                "listen_rank": r["rank"],
                "genres": g,
                "families": tags.families(g),
                "deezer_bpm": r["bpm"],
                **{f"rb_{k}": labels.get(k) for k in LABELS},
                "clap": np.frombuffer(r["embedding"], dtype=np.float32),
            }
        )
    return out


LABELS = (
    "energy",
    "valence",
    "danceability",
    "acousticness",
    "instrumentalness",
    "speechiness",
    "liveness",
    "tempo",
    "loudness",
)


def split(artist_mbid: str | None, key: str) -> str:
    """Artist-disjoint split, so a model is tested on artists it has not heard."""
    bucket = int(hashlib.sha256((artist_mbid or key).encode()).hexdigest(), 16) % 10
    return "test" if bucket == 9 else "validation" if bucket == 8 else "train"


def build(
    cache: Path, web: Polite, embedder: Embeds, size: int, progress: Progress
) -> sqlite3.Connection:
    db = connect(cache)
    started = time.time()
    seed(db, web, size, progress)
    recordings(db, web, size, progress)
    listenbrainz_tags(db, web, size, progress)
    audio(db, web, embedder, size, progress)
    progress(f"Done in {time.time() - started:.0f} s", 1, 1)
    return db


def export(db: sqlite3.Connection, out: Path, size: int) -> dict[str, int]:
    """Writes train, validation and test Parquet files plus stats.json. Needs pyarrow."""
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError as error:
        raise AudioSetupError("Writing the dataset needs: uv sync --extra dataset") from error
    out.mkdir(parents=True, exist_ok=True)
    parts: dict[str, list[dict[str, Any]]] = {"train": [], "validation": [], "test": []}
    seen: set[str] = set()
    for row in rows(db, size):
        if row["isrc"] in seen:  # two recordings can share one ISRC; keep the better-ranked
            continue
        seen.add(row["isrc"])
        parts[split(row["artist_mbid"], row["mbid"])].append(row)
    counts = {}
    for name, items in parts.items():
        table = (
            pa.Table.from_pylist([r | {"clap": r["clap"].tolist()} for r in items])
            if items
            else pa.table({})
        )
        pq.write_table(table, out / f"{name}.parquet", compression="zstd")
        counts[name] = len(items)
    labelled = sum(1 for items in parts.values() for r in items if r["rb_energy"] is not None)
    stats = {
        "songs": sum(counts.values()),
        "splits": counts,
        "with_mood_labels": labelled,
        "with_genres": sum(1 for v in parts.values() for r in v if r["genres"]),
        "seed_recordings": db.execute("SELECT count(*) FROM seed").fetchone()[0],
        "built_at": time.strftime("%Y-%m-%d", time.gmtime()),
    }
    (out / "stats.json").write_text(json.dumps(stats, indent=2) + "\n")
    return counts
