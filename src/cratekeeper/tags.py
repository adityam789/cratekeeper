"""Turns stored tags and features into each song's genres."""

import math
import sqlite3
from collections import defaultdict

from .enrich import vocab

# How much one vote counts, by where the tag was attached.
LEVEL_WEIGHT = {
    "recording": 1.0,
    "wiki_song": 1.0,
    "release_group": 0.7,
    "artist": 0.4,
    "wiki_artist": 0.4,
}
SONG_LEVELS = {"recording", "wiki_song", "release_group"}
KEEP_RATIO = 0.5  # a genre needs half the score of the song's strongest genre
MAX_GENRES = 3
MIN_FOR_CENTROID = 5
FEATURE_KEYS = (
    "energy",
    "valence",
    "danceability",
    "acousticness",
    "instrumentalness",
    "speechiness",
)

Vector = tuple[float, ...]


def load(
    db: sqlite3.Connection,
) -> tuple[dict[str, list[str]], dict[str, dict[str, float]], dict[str, str]]:
    """Genres, features and the source of the genres ('song' or 'artist'), each by ISRC."""
    scores: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    levels: dict[str, set[str]] = defaultdict(set)
    for row in db.execute("SELECT * FROM genre_tags"):
        weight = LEVEL_WEIGHT.get(row["level"], 0.0) * math.log2(1 + row["votes"])
        scores[row["isrc"]][row["genre"]] += weight
        levels[row["isrc"]].add(row["level"])
    features = {
        row["isrc"]: {k: row[k] for k in row.keys() if k != "isrc"}
        for row in db.execute("SELECT * FROM features")
    }
    source = {isrc: "song" if found & SONG_LEVELS else "artist" for isrc, found in levels.items()}

    # Artist tags say what an artist plays, not what this song is. Where a song has
    # only those, prefer the genres whose confidently tagged songs sound most like it.
    centroids = _centroids(scores, source, features)
    for isrc, genre_scores in scores.items():
        if source[isrc] == "artist" and isrc in features:
            song = _vector(features[isrc])
            for genre in genre_scores:
                if genre in centroids:
                    genre_scores[genre] *= math.exp(-2 * _distance(song, centroids[genre]))
    genres = {isrc: _top(s) for isrc, s in scores.items()}
    return {k: v for k, v in genres.items() if v}, features, source


def _top(scores: dict[str, float]) -> list[str]:
    if not scores:
        return []
    best = max(scores.values())
    ranked = sorted(scores, key=lambda g: (-scores[g], g))
    return [g for g in ranked if scores[g] >= KEEP_RATIO * best][:MAX_GENRES]


def _vector(f: dict[str, float]) -> Vector:
    return tuple(f[k] for k in FEATURE_KEYS)


def _distance(a: Vector, b: Vector) -> float:
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b, strict=True)))


def _centroids(
    scores: dict[str, dict[str, float]],
    source: dict[str, str],
    features: dict[str, dict[str, float]],
) -> dict[str, Vector]:
    members: dict[str, list[Vector]] = defaultdict(list)
    for isrc, genre_scores in scores.items():
        if source[isrc] == "song" and isrc in features:
            for genre in _top(genre_scores):
                members[genre].append(_vector(features[isrc]))
    return {
        genre: tuple(sum(col) / len(vectors) for col in zip(*vectors, strict=True))
        for genre, vectors in members.items()
        if len(vectors) >= MIN_FOR_CENTROID
    }


def families(genres: list[str]) -> list[str]:
    found = [vocab.family(g) for g in genres]
    return list(dict.fromkeys(f for f in found if f))
