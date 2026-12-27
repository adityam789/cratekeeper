"""Predicts mood values and genres from audio fingerprints. numpy only.

Mood values: a ridge regression per value, fitted on this library's songs that have
measured values (from ReccoBeats) and a fingerprint. It is checked by 5-fold cross
validation first, and used only when it predicts held-out songs well enough.

Genres: a song with no genre takes the genres of the tagged songs that sound most
like it (cosine similarity of fingerprints, 10 nearest).
"""

import sqlite3
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

TARGETS = (
    "energy",
    "valence",
    "danceability",
    "acousticness",
    "instrumentalness",
    "speechiness",
    "tempo",
)
ALPHAS = (1.0, 10.0, 100.0, 1000.0)
FOLDS = 5
MIN_TRAIN = 100
# Mean held-out R² over energy, valence and danceability needed before predictions are used.
MIN_R2 = 0.25
GATED = ("energy", "valence", "danceability")
NEIGHBOURS = 10


@dataclass
class Embeddings:
    isrcs: list[str]
    vectors: np.ndarray  # one unit-length row per ISRC
    bpm: dict[str, float]

    def index(self) -> dict[str, int]:
        return {isrc: i for i, isrc in enumerate(self.isrcs)}


def load(db: sqlite3.Connection) -> Embeddings | None:
    rows = db.execute("SELECT isrc, embedding, bpm FROM audio ORDER BY isrc").fetchall()
    if not rows:
        return None
    vectors = np.stack([np.frombuffer(r["embedding"], dtype=np.float32) for r in rows])
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    return Embeddings(
        [r["isrc"] for r in rows],
        vectors / np.where(norms == 0, 1, norms),
        {r["isrc"]: r["bpm"] for r in rows if r["bpm"]},
    )


@dataclass
class Ridge:
    mean: np.ndarray
    scale: np.ndarray
    weights: np.ndarray
    bias: np.ndarray

    @classmethod
    def fit(cls, x: np.ndarray, y: np.ndarray, alpha: float) -> "Ridge":
        mean, scale = x.mean(axis=0), x.std(axis=0) + 1e-8
        z = (x - mean) / scale
        bias = y.mean(axis=0)
        gram = z.T @ z + alpha * np.eye(z.shape[1])
        weights = np.linalg.solve(gram, z.T @ (y - bias))
        return cls(mean, scale, weights, bias)

    def predict(self, x: np.ndarray) -> np.ndarray:
        out: np.ndarray = ((x - self.mean) / self.scale) @ self.weights + self.bias
        return out


@dataclass
class Report:
    """Held-out quality, from cross validation on songs with measured values."""

    songs: int
    alpha: float
    r2: dict[str, float] = field(default_factory=dict)
    mae: dict[str, float] = field(default_factory=dict)
    held_out: dict[str, dict[str, float]] = field(default_factory=dict)  # isrc -> predictions

    @property
    def usable(self) -> bool:
        return self.songs >= MIN_TRAIN and float(np.mean([self.r2[t] for t in GATED])) >= MIN_R2


def _folds(n: int, seed: int = 0) -> list[np.ndarray]:
    order = np.random.default_rng(seed).permutation(n)
    return [order[i::FOLDS] for i in range(FOLDS)]


def _r2(y: np.ndarray, p: np.ndarray) -> float:
    total = float(((y - y.mean()) ** 2).sum())
    return 1 - float(((y - p) ** 2).sum()) / total if total else 0.0


def _training(
    emb: Embeddings, measured: dict[str, dict[str, float]]
) -> tuple[list[str], np.ndarray, np.ndarray]:
    at = emb.index()
    isrcs = [
        i
        for i in emb.isrcs
        if i in measured and all(measured[i].get(t) is not None for t in TARGETS)
    ]
    x = np.stack([emb.vectors[at[i]] for i in isrcs]) if isrcs else np.empty((0, 0))
    y = np.array([[measured[i][t] for t in TARGETS] for i in isrcs], dtype=np.float64)
    return isrcs, x, y


def evaluate(emb: Embeddings, measured: dict[str, dict[str, float]]) -> Report:
    isrcs, x, y = _training(emb, measured)
    if len(isrcs) < MIN_TRAIN:
        return Report(len(isrcs), 0.0, {t: 0.0 for t in TARGETS}, {t: 0.0 for t in TARGETS})
    folds = _folds(len(isrcs))
    best: tuple[float, float, np.ndarray] | None = None
    for alpha in ALPHAS:
        pred = np.zeros_like(y)
        for test in folds:
            train = np.setdiff1d(np.arange(len(isrcs)), test)
            pred[test] = Ridge.fit(x[train], y[train], alpha).predict(x[test])
        score = float(np.mean([_r2(y[:, j], pred[:, j]) for j in range(len(TARGETS))]))
        if best is None or score > best[0]:
            best = (score, alpha, pred)
    assert best is not None
    _, alpha, pred = best
    pred = _clip(pred)
    return Report(
        songs=len(isrcs),
        alpha=alpha,
        r2={t: _r2(y[:, j], pred[:, j]) for j, t in enumerate(TARGETS)},
        mae={t: float(np.abs(y[:, j] - pred[:, j]).mean()) for j, t in enumerate(TARGETS)},
        held_out={
            i: dict(zip(TARGETS, map(float, row), strict=True))
            for i, row in zip(isrcs, pred, strict=True)
        },
    )


def _clip(pred: np.ndarray) -> np.ndarray:
    out = pred.copy()
    tempo = TARGETS.index("tempo")
    for j in range(len(TARGETS)):
        out[:, j] = np.clip(out[:, j], 40, 220) if j == tempo else np.clip(out[:, j], 0, 1)
    return out


def predict_missing(
    emb: Embeddings, measured: dict[str, dict[str, float]], report: Report
) -> dict[str, dict[str, float]]:
    """Mood values for songs that have a fingerprint but no measured values."""
    if not report.usable:
        return {}
    isrcs, x, y = _training(emb, measured)
    model = Ridge.fit(x, y, report.alpha)
    at = emb.index()
    wanted = [i for i in emb.isrcs if i not in measured]
    if not wanted:
        return {}
    pred = _clip(model.predict(np.stack([emb.vectors[at[i]] for i in wanted])))
    out = {}
    for isrc, row in zip(wanted, pred, strict=True):
        values = dict(zip(TARGETS, map(float, row), strict=True))
        if isrc in emb.bpm:  # Deezer's measured tempo beats a predicted one
            values["tempo"] = emb.bpm[isrc]
        out[isrc] = values
    return out


def nearest_genres(
    emb: Embeddings,
    tagged: dict[str, list[str]],
    wanted: list[str],
    rank: Callable[[dict[str, float]], list[str]],
) -> dict[str, list[str]]:
    """For each wanted ISRC, genres voted by its most similar tagged songs, chosen by
    `rank` (the same rule that picks genres from tag scores)."""
    at = emb.index()
    pool = [i for i in tagged if i in at and tagged[i]]
    targets = [i for i in wanted if i in at]
    if len(pool) < NEIGHBOURS or not targets:
        return {}
    pool_vectors = emb.vectors[[at[i] for i in pool]]
    sims = emb.vectors[[at[i] for i in targets]] @ pool_vectors.T
    out = {}
    for row, isrc in enumerate(targets):
        votes: dict[str, float] = defaultdict(float)
        for j in np.argsort(-sims[row])[:NEIGHBOURS]:
            for position, genre in enumerate(tagged[pool[j]]):
                votes[genre] += float(sims[row, j]) / (1 + position)
        out[isrc] = rank(votes)
    return out
