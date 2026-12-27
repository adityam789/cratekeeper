# AI and data quality

| Document | Covers |
|---|---|
| [ask model card](ask-model-card.md) | The local language model behind `cratekeeper ask`: inputs, outputs, guardrails, evaluation, limits |
| [Evaluation](evaluation.md) | How genre and mood tags are checked by hand, and the results so far |

Two rules apply to every AI feature in this project:

1. No Spotify content reaches a model, for training or for inference. This follows the [Spotify Developer Policy](https://developer.spotify.com/policy).
2. A model's output is data that the app validates, never an action. A model cannot write to Spotify.

Audio: the fingerprint model that was tried for step 6, and why the app uses preview analysis instead, is in [ADR 0011](../adr/0011-audio-fingerprints.md). The open dataset has a [datasheet](../../datasets/open/README.md) and [baselines](../../training/README.md).
