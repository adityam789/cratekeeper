"""SQLite storage. One file, opened by one process at a time."""

import sqlite3
import time
from pathlib import Path

# Spotify's terms do not allow keeping its content indefinitely, so rows that a
# sync has not refreshed within this window are deleted when the database opens.
MAX_AGE_DAYS = 30
DAY = 86_400

MIGRATIONS = [
    """
    CREATE TABLE tracks (
        id TEXT PRIMARY KEY,
        song_key TEXT NOT NULL,      -- same song across releases, see songs.py
        name TEXT NOT NULL,
        artist TEXT NOT NULL,
        release_year INTEGER,
        duration_ms INTEGER NOT NULL,
        isrc TEXT,
        fetched_at REAL NOT NULL
    );
    CREATE TABLE library_items (
        source TEXT NOT NULL,        -- 'liked' or 'playlist:<id>'
        track_id TEXT NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
        added_at TEXT,
        run_id TEXT NOT NULL,
        PRIMARY KEY (source, track_id)
    );
    CREATE TABLE sync_state (
        source TEXT PRIMARY KEY,
        run_id TEXT NOT NULL,
        next_offset INTEGER NOT NULL,
        total INTEGER,
        snapshot TEXT,
        completed_at REAL            -- NULL while a sync is unfinished
    );
    CREATE TABLE top_songs (song_key TEXT PRIMARY KEY, rank INTEGER NOT NULL, fetched_at REAL);

    -- From the user's own data export, not from the API.
    CREATE TABLE plays (
        ts TEXT NOT NULL,
        track_id TEXT NOT NULL,
        song_key TEXT NOT NULL,
        ms_played INTEGER NOT NULL,
        skipped INTEGER NOT NULL,
        PRIMARY KEY (ts, track_id, ms_played)
    );
    CREATE INDEX plays_song ON plays(song_key);

    -- Playlists this app created. Nothing outside this table is ever written to.
    CREATE TABLE managed (
        key TEXT PRIMARY KEY,
        playlist_id TEXT NOT NULL UNIQUE,
        last_uris TEXT NOT NULL      -- JSON list: what we last wrote
    );
    CREATE TABLE journal (
        id INTEGER PRIMARY KEY,
        run_id TEXT NOT NULL,
        at REAL NOT NULL,
        key TEXT NOT NULL,
        action TEXT NOT NULL,        -- 'create' or 'replace'
        playlist_id TEXT,
        before_uris TEXT NOT NULL,   -- JSON list, what undo restores
        status TEXT NOT NULL         -- 'pending', 'done' or 'undone'
    );
    """,
    """
    -- Open data, keyed by ISRC. Not Spotify content, so it does not expire with it.
    CREATE TABLE lookups (
        isrc TEXT NOT NULL,
        source TEXT NOT NULL,        -- 'musicbrainz', 'listenbrainz', 'reccobeats', 'wikipedia'
        at REAL NOT NULL,
        found INTEGER NOT NULL,
        PRIMARY KEY (isrc, source)
    );
    CREATE TABLE recordings (
        isrc TEXT NOT NULL,
        mbid TEXT NOT NULL,
        artist_mbid TEXT,
        PRIMARY KEY (isrc, mbid)
    );
    CREATE TABLE genre_tags (
        isrc TEXT NOT NULL,
        genre TEXT NOT NULL,         -- MusicBrainz genre name
        level TEXT NOT NULL,         -- recording, release_group, artist, wiki_song, wiki_artist
        votes INTEGER NOT NULL,
        PRIMARY KEY (isrc, genre, level)
    );
    CREATE TABLE features (
        isrc TEXT PRIMARY KEY,
        energy REAL, valence REAL, danceability REAL, acousticness REAL,
        instrumentalness REAL, speechiness REAL, tempo REAL, loudness REAL
    );
    """,
    """
    -- Small settings: the history folder to re-read, and the last refresh's counts.
    CREATE TABLE meta (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL          -- JSON
    );
    """,
    """
    -- Spotify's version tag for each playlist after our last write. While it is
    -- unchanged, the playlist still holds last_uris and need not be read again.
    ALTER TABLE managed ADD COLUMN snapshot TEXT;
    """,
    """
    -- Audio fingerprints from Deezer's 30-second previews, keyed by ISRC like other
    -- open data. The audio itself is never stored.
    CREATE TABLE audio (
        isrc TEXT PRIMARY KEY,
        model TEXT NOT NULL,         -- the embedding model, e.g. laion/larger_clap_music
        embedding BLOB NOT NULL,     -- float32 vector
        bpm REAL,                    -- Deezer's tempo, when it has one
        at REAL NOT NULL
    );
    """,
    """
    -- Mood values that ReccoBeats computed from the Deezer preview itself, for songs
    -- it had no values for. Same columns as features.
    CREATE TABLE preview_features (
        isrc TEXT PRIMARY KEY,
        energy REAL, valence REAL, danceability REAL, acousticness REAL,
        instrumentalness REAL, speechiness REAL, tempo REAL, loudness REAL
    );
    """,
]


def connect(path: Path | str, now: float | None = None) -> sqlite3.Connection:
    db = sqlite3.connect(path, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    version = db.execute("PRAGMA user_version").fetchone()[0]
    for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
        db.executescript(f"BEGIN; {script} PRAGMA user_version = {number}; COMMIT;")
    expire(db, now if now is not None else time.time())
    return db


def expire(db: sqlite3.Connection, now: float) -> None:
    cutoff = now - MAX_AGE_DAYS * DAY
    db.execute("BEGIN")
    stale = db.execute("DELETE FROM tracks WHERE fetched_at < ?", (cutoff,)).rowcount
    db.execute("DELETE FROM top_songs WHERE fetched_at < ?", (cutoff,))
    db.execute("DELETE FROM journal WHERE at < ?", (cutoff,))
    if stale:
        # The library is now incomplete, so every source must be read again.
        db.execute("DELETE FROM sync_state")
    db.execute("COMMIT")
