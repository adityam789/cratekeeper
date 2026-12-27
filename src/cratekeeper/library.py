"""Combines the library and the play history into one row per song."""

import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime

from . import tags

PLAY_MS = 30_000  # Spotify counts a stream after 30 seconds


@dataclass
class Song:
    key: str
    uri: str
    name: str
    artist: str
    release_year: int | None
    minutes: float
    days_since_added: float | None
    plays: int = 0
    starts: int = 0
    skip_rate: float | None = None
    days_since_played: float | None = None
    top_rank: int | None = None  # 1 is the most played
    isrc: str | None = None
    genres: list[str] = field(default_factory=list)  # detailed, strongest first
    families: list[str] = field(default_factory=list)  # broad
    genre_source: str | None = None  # see tags.Tags.genre_source
    mood_estimated: bool = False  # features not measured: predicted from audio or genre
    mood_source: str | None = None  # 'measured', 'audio' or 'genre'
    genre_refined: str | None = None  # how a broad-only song got a specific genre
    moods: list[str] = field(default_factory=list)  # set by recipe.build
    energy: float | None = None
    valence: float | None = None
    danceability: float | None = None
    acousticness: float | None = None
    instrumentalness: float | None = None
    speechiness: float | None = None
    tempo: float | None = None


def _days_since(stamp: str | None, now: datetime) -> float | None:
    if not stamp:
        return None
    return (now - datetime.fromisoformat(stamp)).total_seconds() / 86_400


def has_history(db: sqlite3.Connection) -> bool:
    return db.execute("SELECT EXISTS (SELECT 1 FROM plays)").fetchone()[0] == 1


def load_songs(db: sqlite3.Connection, now: datetime | None = None) -> list[Song]:
    now = now or datetime.now(UTC)
    songs: dict[str, Song] = {}
    key_of_track: dict[str, str] = {}
    # The earliest saved release of a song represents it in playlists.
    for row in db.execute(
        "SELECT t.*, min(i.added_at) AS added FROM tracks t JOIN library_items i "
        "ON i.track_id = t.id GROUP BY t.id ORDER BY added IS NULL, added, t.id"
    ):
        key_of_track[row["id"]] = row["song_key"]
        songs.setdefault(
            row["song_key"],
            Song(
                key=row["song_key"],
                uri=f"spotify:track:{row['id']}",
                name=row["name"],
                artist=row["artist"],
                release_year=row["release_year"],
                minutes=row["duration_ms"] / 60_000,
                days_since_added=_days_since(row["added"], now),
                isrc=row["isrc"],
            ),
        )

    _add_tags(db, songs)
    if has_history(db):
        _add_history(db, songs, key_of_track, now)
    else:
        ranks = db.execute("SELECT song_key FROM top_songs ORDER BY rank")
        _rank([songs[row[0]] for row in ranks if row[0] in songs])
    return list(songs.values())


def _add_history(
    db: sqlite3.Connection, songs: dict[str, Song], key_of_track: dict[str, str], now: datetime
) -> None:
    heard_ms: dict[str, int] = defaultdict(int)
    skips: dict[str, int] = defaultdict(int)
    last: dict[str, str] = {}
    for row in db.execute(
        "SELECT track_id, song_key, count(*) AS starts, sum(ms_played) AS ms, "
        "sum(ms_played >= :play) AS plays, sum(skipped AND ms_played < :play) AS skips, "
        "max(CASE WHEN ms_played >= :play THEN ts END) AS last "
        "FROM plays GROUP BY track_id, song_key",
        {"play": PLAY_MS},
    ):
        # The track ID is exact; the name only helps when another release was played.
        key = key_of_track.get(row["track_id"].removeprefix("@"), row["song_key"])
        song = songs.get(key)
        if song is None:
            continue
        song.plays += row["plays"]
        song.starts += row["starts"]
        skips[key] += row["skips"]
        heard_ms[key] += row["ms"]
        if row["last"]:
            last[key] = max(last.get(key, ""), row["last"])
    for key, song in songs.items():
        song.days_since_played = _days_since(last.get(key), now)
        if song.starts:
            song.skip_rate = skips[key] / song.starts
    played = [s for s in songs.values() if s.plays]
    _rank(sorted(played, key=lambda s: (-s.plays, -heard_ms[s.key], s.key)))


def _add_tags(db: sqlite3.Connection, songs: dict[str, Song]) -> None:
    found = tags.load(db)
    for song in songs.values():
        if song.isrc is None:
            continue
        song.genres = found.genres.get(song.isrc, [])
        song.families = tags.families(song.genres)
        song.genre_source = found.genre_source.get(song.isrc)
        song.mood_estimated = bool(found.estimated.get(song.isrc) or found.predicted.get(song.isrc))
        if song.isrc in found.features:
            song.mood_source = (
                "audio"
                if found.predicted.get(song.isrc)
                else "genre"
                if found.estimated.get(song.isrc)
                else "measured"
            )
        song.genre_refined = found.refined.get(song.isrc)
        for name, value in found.features.get(song.isrc, {}).items():
            if hasattr(song, name):
                setattr(song, name, value)


def _rank(ordered: list[Song]) -> None:
    for rank, song in enumerate(ordered, start=1):
        song.top_rank = rank
