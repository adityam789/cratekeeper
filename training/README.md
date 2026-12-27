# Training

**Shelved (2026-12-27)** along with the [open dataset](../datasets/README.md).

Baselines for the [open dataset](../datasets/open/README.md). They are kept separate from the app: the app fits a small model per library at runtime ([ADR 0011](../docs/adr/0011-audio-fingerprints.md)), and nothing here runs inside it.

```sh
uv sync --extra dataset
uv run python training/baseline.py datasets/open/data
```

| Task | Model | Compared with |
|---|---|---|
| Mood values (9 targets) | Ridge regression on L2-normalised CLAP vectors; α picked on `validation` | Predicting the training mean |
| First genre family | 15 nearest neighbours by cosine similarity | Always guessing the most common family |

The splits share no artists, so the test score is for unheard artists. Results are reported once, on `test`, after settings are fixed on `validation`. Results are added here per dataset release.
