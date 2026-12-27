"""Baselines for the open dataset: CLAP fingerprint -> mood values and genre family.

    uv run python training/baseline.py datasets/open/data

Trains on `train`, picks settings on `validation`, and reports once on `test`. The
splits share no artists, so the scores say how well a model does on artists it has not
heard. Only numpy and pyarrow are needed.
"""

import json
import sys
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

TARGETS = ["energy", "valence", "danceability", "acousticness", "instrumentalness",
           "speechiness", "liveness", "tempo", "loudness"]  # fmt: skip
ALPHAS = [0.1, 1, 10, 100, 1000]


def load(folder: Path, split: str) -> tuple[np.ndarray, dict[str, np.ndarray], list[list[str]]]:
    rows = pq.read_table(folder / f"{split}.parquet").to_pylist()
    rows = [r for r in rows if r["rb_energy"] is not None]
    x = np.array([r["clap"] for r in rows], dtype=np.float64)
    x /= np.linalg.norm(x, axis=1, keepdims=True)
    y = {t: np.array([r[f"rb_{t}"] for r in rows], dtype=np.float64) for t in TARGETS}
    return x, y, [r["families"] for r in rows]


def ridge(x: np.ndarray, y: np.ndarray, alpha: float) -> tuple[np.ndarray, float]:
    mean = x.mean(0)
    xc = x - mean
    w = np.linalg.solve(xc.T @ xc + alpha * np.eye(x.shape[1]), xc.T @ (y - y.mean()))
    return w, float(y.mean() - mean @ w)


def r2(y: np.ndarray, p: np.ndarray) -> float:
    return float(1 - ((y - p) ** 2).sum() / max(((y - y.mean()) ** 2).sum(), 1e-12))


def moods(train, val, test) -> dict[str, dict[str, float]]:
    out = {}
    for t in TARGETS:

        def val_r2(alpha: float, t: str = t) -> float:
            w, b = ridge(train[0], train[1][t], alpha)
            return r2(val[1][t], val[0] @ w + b)

        best = max(ALPHAS, key=val_r2)
        w, b = ridge(np.vstack([train[0], val[0]]), np.concatenate([train[1][t], val[1][t]]), best)
        p = test[0] @ w + b
        out[t] = {
            "alpha": best,
            "r2": round(r2(test[1][t], p), 3),
            "mae": round(float(np.abs(test[1][t] - p).mean()), 3),
            "mean_baseline_mae": round(float(np.abs(test[1][t] - train[1][t].mean()).mean()), 3),
        }
    return out


def families(train, val, test, k: int = 15) -> dict[str, float]:
    """Nearest-neighbour vote for the first genre family; accuracy against the majority class."""
    pool_x = np.vstack([train[0], val[0]])
    pool_y = [f[0] if f else None for f in train[2] + val[2]]
    truth = [f[0] if f else None for f in test[2]]
    sims = test[0] @ pool_x.T
    hits = total = 0
    for i, want in enumerate(truth):
        if want is None:
            continue
        votes: dict[str, float] = {}
        for j in np.argsort(-sims[i])[:k]:
            if pool_y[j]:
                votes[pool_y[j]] = votes.get(pool_y[j], 0) + float(sims[i, j])
        hits += max(votes, key=votes.get, default=None) == want
        total += 1
    counts: dict[str, int] = {}
    for f in pool_y:
        if f:
            counts[f] = counts.get(f, 0) + 1
    majority = max(counts, key=counts.get)
    return {
        "accuracy": round(hits / max(total, 1), 3),
        "majority_class": majority,
        "majority_accuracy": round(sum(t == majority for t in truth if t) / max(total, 1), 3),
        "test_songs": total,
    }


def main(folder: Path) -> None:
    train, val, test = (load(folder, s) for s in ("train", "validation", "test"))
    report = {
        "songs": {"train": len(train[0]), "validation": len(val[0]), "test": len(test[0])},
        "moods": moods(train, val, test),
        "family": families(train, val, test),
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "datasets/open/data"))
