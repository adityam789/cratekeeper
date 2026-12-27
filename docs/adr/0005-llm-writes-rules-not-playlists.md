# ADR 0005: The language model writes rules, not playlists

| Status | Date |
|---|---|
| Accepted | 2026-12-23 |

## Context

Users want to ask for a playlist in plain English. Spotify's developer policy forbids feeding Spotify content to AI models, so the model cannot see the library.

## Decision

A local model (Ollama, qwen2.5 7B by default) receives only the user's sentence and a fixed description of fields, families and moods. It answers in a JSON schema. The answer is turned into a recipe `filter`, mapped to the known vocabulary, and matched against the library locally. The user sees the rule and the matches before keeping it.

## Consequences

No Spotify data reaches the model, and a test checks the request body. A bad answer can only produce a bad rule, which the user sees. The model cannot use knowledge of specific songs, so requests about one artist's songs work only through genre and mood.

## Alternatives considered

Send song names to a hosted model (rejected: Spotify policy, privacy). Let the model pick songs directly (rejected: same).
