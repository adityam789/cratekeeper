"""Turns stored tags and features into each song's genres, filling gaps where it can."""

import math
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field

from .audio import model as audio_model
from .enrich import vocab

# How much one vote counts, by where the tag was attached.
LEVEL_WEIGHT = {
    "recording": 1.0,
    "wiki_song": 1.0,
    "release_group": 0.7,
    "deezer": 0.7,
    "artist": 0.4,
    "wiki_artist": 0.4,
}
SONG_LEVELS = {"recording", "wiki_song", "release_group", "deezer"}
KEEP_RATIO = 0.5  # a genre needs half the score of the song's strongest genre
SCENE_RATIO = 0.25  # a Desi, Latin or Afro genre needs a quarter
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


@dataclass
class Tags:
    """Everything known about songs' genres and sound, by ISRC."""

    genres: dict[str, list[str]] = field(default_factory=dict)
    # 'song', 'artist' (artist-wide tags), 'same artist' (borrowed from the artist's
    # other songs), 'audio' (the most similar-sounding tagged songs) or 'sound'
    # (closest genre by mood values)
    genre_source: dict[str, str] = field(default_factory=dict)
    features: dict[str, dict[str, float]] = field(default_factory=dict)
    # True where features were estimated from the song's genres
    estimated: dict[str, bool] = field(default_factory=dict)
    # True where features were predicted from the song's audio fingerprint
    predicted: dict[str, bool] = field(default_factory=dict)
    # How a broad-only song got a specific genre: 'same artist' or 'sound'
    refined: dict[str, str] = field(default_factory=dict)


def load(db: sqlite3.Connection) -> Tags:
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
    result = Tags(features=dict(features))
    for isrc, genre_scores in scores.items():
        if top := _top(genre_scores):
            result.genres[isrc] = top
            result.genre_source[isrc] = source[isrc]

    _borrow_from_same_artist(db, result)
    _from_audio(db, result, source)
    _guess_from_sound(result, centroids)
    _estimate_features(result)
    _refine_broad(db, result, centroids)
    return result


def _top(scores: dict[str, float]) -> list[str]:
    if not scores:
        return []
    best = max(scores.values())
    ranked = sorted(scores, key=lambda g: (-scores[g], g))
    kept = [g for g in ranked if scores[g] >= KEEP_RATIO * best]
    # "pop" next to "dance-pop" adds nothing, so broad names stay only when alone.
    specific = [g for g in kept if g not in vocab.GENERIC]
    chosen = (specific or kept)[:MAX_GENRES]
    chosen_scenes = {vocab.family(g) for g in chosen} & vocab.SCENES
    for genre in ranked:
        scene = vocab.family(genre)
        if (
            scene in vocab.SCENES
            and scene not in chosen_scenes
            and scores[genre] >= SCENE_RATIO * best
        ):
            chosen.append(genre)
            chosen_scenes.add(scene)
    return chosen


def _borrow_from_same_artist(db: sqlite3.Connection, tags: Tags) -> None:
    by_artist: dict[str, list[str]] = defaultdict(list)
    for row in db.execute("SELECT DISTINCT isrc, artist FROM tracks WHERE isrc IS NOT NULL"):
        by_artist[row["artist"].casefold()].append(row["isrc"])
    for isrcs in by_artist.values():
        votes: dict[str, float] = defaultdict(float)
        for isrc in isrcs:
            for rank, genre in enumerate(tags.genres.get(isrc, [])):
                votes[genre] += 1 / (1 + rank)
        if not votes:
            continue
        borrowed = _top(votes)
        for isrc in isrcs:
            if isrc not in tags.genres:
                tags.genres[isrc] = borrowed
                tags.genre_source[isrc] = "same artist"


def _from_audio(db: sqlite3.Connection, tags: Tags, source: dict[str, str]) -> None:
    """Fingerprints fill what open data left empty: mood values first, then genres."""
    emb = audio_model.load(db)
    if emb is None:
        return
    measured = dict(tags.features)
    report = audio_model.evaluate(emb, measured)
    for isrc, values in audio_model.predict_missing(emb, measured, report).items():
        tags.features[isrc] = values
        tags.predicted[isrc] = True
    confident = {i: g for i, g in tags.genres.items() if source.get(i) == "song"}
    untagged = [i for i in emb.isrcs if i not in tags.genres]
    for isrc, genres in audio_model.nearest_genres(emb, confident, untagged, _top).items():
        if genres:
            tags.genres[isrc] = genres
            tags.genre_source[isrc] = "audio"


def _guess_from_sound(tags: Tags, centroids: dict[str, Vector]) -> None:
    if not centroids:
        return
    for isrc, f in tags.features.items():
        if isrc not in tags.genres:
            song = _vector(f)
            nearest = min(centroids, key=lambda g: (_distance(song, centroids[g]), g))
            tags.genres[isrc] = [nearest]
            tags.genre_source[isrc] = "sound"


def _estimate_features(tags: Tags) -> None:
    """Songs with no audio data take the average of songs sharing their first genre."""
    pools: dict[str, list[dict[str, float]]] = defaultdict(list)
    for isrc, f in tags.features.items():
        for genre in tags.genres.get(isrc, [])[:1]:
            pools[genre].append(f)
    for isrc, genres in tags.genres.items():
        if isrc in tags.features:
            continue
        pool = next((pools[g] for g in genres if len(pools[g]) >= MIN_FOR_CENTROID), None)
        if pool is None:  # fall back to every song of the same broad family
            family = {vocab.family(g) for g in genres} - {None}
            pool = [
                f
                for other, f in tags.features.items()
                if not tags.estimated.get(other)
                and family & {vocab.family(g) for g in tags.genres.get(other, [])}
            ] or None
        if pool:
            tags.features[isrc] = {k: sum(f[k] for f in pool) / len(pool) for k in pool[0]}
            tags.estimated[isrc] = True


def _refine_broad(db: sqlite3.Connection, tags: Tags, centroids: dict[str, Vector]) -> None:
    """Gives a song tagged only "pop" (or similar) a specific genre of the same family:
    the one its artist's other songs use most, or else the one it sounds closest to."""
    artist_of = {
        row["isrc"]: row["artist"].casefold()
        for row in db.execute("SELECT isrc, artist FROM tracks WHERE isrc IS NOT NULL")
    }
    used: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for isrc, genres in tags.genres.items():
        for genre in genres:
            if genre not in vocab.GENERIC and isrc in artist_of:
                used[artist_of[isrc]][genre] += 1
    for isrc, genres in tags.genres.items():
        if not genres or any(g not in vocab.GENERIC for g in genres):
            continue
        wanted = {vocab.family(g) for g in genres}
        options = used.get(artist_of.get(isrc, ""), {})
        fits = [g for g in options if vocab.family(g) in wanted]
        if fits:
            best = max(fits, key=lambda g: (options[g], g))
            tags.genres[isrc] = [best, *genres]
            tags.refined[isrc] = "same artist"
        elif isrc in tags.features and not tags.estimated.get(isrc):
            song = _vector(tags.features[isrc])
            near = [g for g in centroids if g not in vocab.GENERIC and vocab.family(g) in wanted]
            if near:
                best = min(near, key=lambda g: (_distance(song, centroids[g]), g))
                tags.genres[isrc] = [best, *genres]
                tags.refined[isrc] = "sound"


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
