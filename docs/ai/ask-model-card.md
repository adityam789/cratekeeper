# Model card: `cratekeeper ask`

| | |
|---|---|
| Task | Turn a playlist request in English into a structured rule |
| Model | `qwen2.5:7b-instruct` through Ollama, run locally. Any Ollama model can be set with `CRATEKEEPER_MODEL` |
| Weights | Not trained or fine-tuned by this project. Prompting only |
| Code | [`src/cratekeeper/ask.py`](../../src/cratekeeper/ask.py) |
| Decision record | [ADR 0005](../adr/0005-llm-writes-rules-not-playlists.md) |

## Intended use

One person describing a playlist for their own library, for example "sad bollywood songs from the 90s" or "calm songs with no vocals to study". The output is a rule the person reviews before it is kept.

Out of scope: requests about specific songs or artists by name, recommendations of songs outside the library, any automated use without a person reviewing the rule.

## Inputs and outputs

Input to the model: a fixed system prompt plus the user's sentence (3 to 500 characters). The prompt lists the numeric fields and what they mean, the 14 genre families, the mood names with short hints, three worked examples and today's date. Nothing from Spotify and nothing about the library is included. A unit test asserts that the request body holds exactly two messages and that the user message is the sentence unchanged.

Output from the model: JSON constrained by Ollama's `format` schema.

| Key | Type | Constraint |
|---|---|---|
| `name` | string | Cleaned to letters, digits and basic punctuation, at most 60 characters |
| `genres`, `exclude_genres` | list of strings | Each mapped to a family or a MusicBrainz genre, else dropped with a note |
| `moods` | list | Enum of the recipe's mood names |
| `numbers` | list of `{field, op, value}` | Field and op enums; limits every song meets are dropped |
| `sort` | string | Enum of 10 orders |
| `limit` | integer | Clamped to 1 to 500 |

Decoding: temperature 0, timeout 120 s.

## Guardrails

| Risk | Control |
|---|---|
| Invented genres | Words outside the 2,232-name MusicBrainz list and the 14 families are dropped and reported |
| Over-constrained rules that match almost nothing | `loosen` drops sound limits locally until 10 songs match, and reports each one |
| Prompt injection in the request | The output can only be a rule in a fixed schema. It is validated by the same Pydantic models as any recipe and has no route to Spotify |
| Unsafe titles | Quotes, emoji and control characters are stripped |
| A wrong rule | The user sees the rule in plain words, the match count and sample songs, and can rename or discard it |

## Evaluation

Informal so far. Eight requests were run against `qwen2.5:7b-instruct` on Apple silicon on 2026-12-23, before and after a prompt revision.

| Request | First prompt | Revised prompt |
|---|---|---|
| upbeat 2010s pop for a road trip | Added valence ≥ 0.7 and tempo ≥ 120, not asked for | Pop, Feel good, 2010 to 2019 |
| sad bollywood songs | Desi, Melancholy | Same |
| calm songs with no vocals to study | Excluded five unrelated genres, acousticness = 1 | Chill, instrumentalness > 0.9 |
| hip hop or r&b from the 2000s, nothing slow | Correct genres and years, tempo ≥ 100 | Added Hype, tempo ≥ 120 |
| short songs under 3 minutes I saved this year | Correct, plus a no-op `days_since_added >= 0` | Correct |
| high energy edm but no dubstep | Mood "Dark and intense" | Hype, energy ≥ 0.8, excludes dubstep |
| rainy sunday acoustic | Invented release years 2000 to 2026 | Chill or Melancholy, acousticness ≥ 0.8, one invented year limit |
| songs i've been skipping lately | skip_rate ≥ 0.5 | Same |

The revision moved feelings into moods and told the model to add numeric limits only for things stated outright. It also removed `=` from the allowed operators, because equality on a 0 to 1 value matches almost nothing. Remaining errors are extra limits, which the user sees and which `loosen` relaxes when they empty the result.

Latency: 5 to 30 s per request on Apple silicon with the 7B model.

Planned: a fixed set of 50 requests with expected rules, scored on genre, mood and limit agreement, run in CI against a recorded model response and manually against new models.

## Limits

- English only, tested.
- The model knows nothing about the library, so "songs like my favourites" cannot work.
- Moods are the eight in the default recipe unless the user's recipe defines others.
- Results depend on the model. Smaller models such as `qwen2.5:3b-instruct` are faster and have not been evaluated.
