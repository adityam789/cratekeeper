# ADR 0004: Recipes are validated data, not code

| Status | Date |
|---|---|
| Accepted | 2026-12-19 |

## Context

Users should be able to define and share playlist rules. Rules written as Python would run arbitrary code when shared, and the planned language model would need to write them.

## Decision

Rules are YAML recipes validated by Pydantic with unknown keys forbidden. Five kinds: `top`, `filter`, `genres`, `moods`, `decades`. Each playlist has a permanent `key`.

## Consequences

Opening someone else's recipe cannot run code. The LLM's output can be checked by the same models. New kinds of playlist need a code change.

## Alternatives considered

Python plugins (rejected: unsafe to share). A query language such as SQL (rejected: harder to validate and to generate safely).
