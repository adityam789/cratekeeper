# Architecture decision records

Each record states one decision, why it was made, and what it costs. A new decision gets the next number; a reversed one is marked Superseded and links to its replacement.

| ADR | Decision | Status | Date |
|---|---|---|---|
| [0001](0001-local-first-python.md) | Local-first Python app | Accepted | 2026-12-18 |
| [0002](0002-pkce-login.md) | Log in with PKCE, no client secret | Accepted | 2026-12-18 |
| [0003](0003-songs-not-track-ids.md) | Group tracks into songs | Accepted | 2026-12-18 |
| [0004](0004-recipes-as-data.md) | Recipes are validated data, not code | Accepted | 2026-12-19 |
| [0005](0005-llm-writes-rules-not-playlists.md) | The language model writes rules, not playlists | Accepted | 2026-12-23 |
| [0006](0006-open-data-by-isrc.md) | Genres and mood values from open data, keyed by ISRC | Accepted | 2026-12-20 |
| [0007](0007-incremental-refresh.md) | Every re-run is incremental and idempotent | Accepted | 2026-12-27 |
| [0008](0008-journal-before-write.md) | Journal before every write; only managed playlists | Accepted | 2026-12-19 |
| [0009](0009-local-web-app.md) | Browser app on 127.0.0.1 with a per-run token | Accepted | 2026-12-23 |
| [0010](0010-dataset-sources.md) | Public dataset from open sources only | Accepted | 2026-12-27 |
| [0011](0011-audio-fingerprints.md) | Fill mood gaps by analysing previews, not with a fingerprint model | Accepted | 2026-12-27 |

Template: copy any record and keep the four sections (Context, Decision, Consequences, Alternatives considered).
