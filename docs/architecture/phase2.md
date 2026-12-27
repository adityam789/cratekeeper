# Phase 2 design: hosted website

| | |
|---|---|
| Status | Draft. Design only; nothing is deployed |
| Date | 2026-12-27 |
| Depends on | [HLD](HLD.md), [LLD](LLD.md) |
| Open decision | How visitors get Spotify access ([section 3](#3-spotify-access)) |

## 1. Goal

Let someone who is not a developer sort their own Spotify library from a website: sign in with Spotify, see the proposed playlists, change them in plain English, and apply. Each person gets the same engine the CLI uses, and sees only their own data.

Out of scope for phase 2: social features, sharing playlists between users, a mobile app, payments.

## 2. What changes and what does not

The engine stays as it is. Every module already takes a database connection and an API client as arguments, and `config.home()` already reads `CRATEKEEPER_HOME`. So a hosted user is a folder:

| Concern | Phase 1 (local) | Phase 2 (hosted) |
|---|---|---|
| User data | `~/.cratekeeper/library.db` | `/data/users/<user id>/library.db`, one SQLite file per user |
| Open data (ISRC-keyed) | In each library | One shared `open.db`, read by every user, written only by the worker |
| Login | PKCE, token file | PKCE, token encrypted at rest with a server key |
| Long jobs | Run in the terminal | Queue plus a worker process |
| Web app | 127.0.0.1, token header | Public HTTPS, session cookie, CSRF token |
| Requests in plain English | Local Ollama | Same model on the server, or rules-only fallback |

One file per user keeps isolation simple. A bug cannot leak one user's rows into another's query, and "delete my data" is deleting a folder. SQLite handles one writer per file, and only that user's jobs write to it.

## 3. Spotify access

Spotify's Personal tier allows a small allow-list of users per app. The options:

| Option | Users | Cost to the visitor | Notes |
|---|---|---|---|
| Invite list on the project's app ID | A handful, added by hand in Spotify's dashboard | None | Good for friends; does not scale |
| Visitor brings their own app ID | Unlimited | Make a Spotify developer app and paste its ID | Clunky for non-developers |
| Business tier | Large | None | Needs business verification by Spotify |

This is the owner's decision and is not made yet. The design supports all three: the client ID is stored per user (`users.client_id`, null meaning the project's own), so switching later needs no migration.

## 4. Components

```mermaid
flowchart LR
    B[Browser] -->|HTTPS| W[Web: FastAPI]
    W --> Q[(Job queue: SQLite)]
    K[Worker] --> Q
    W --> U[(users/&lt;id&gt;/library.db)]
    K --> U
    K --> O[(open.db: shared ISRC data)]
    K --> S[Spotify API]
    K --> P[MusicBrainz, ListenBrainz, Deezer, ReccoBeats]
```

- **Web** serves pages and the JSON API from `web.py`, with per-user `Deps`. It never calls Spotify during a request except to complete login. It enqueues jobs and reads results.
- **Worker** runs sync, enrichment, audio and apply. Enrichment goes through one shared polite client, so the rate limits in the LLD hold across all users, not per user.
- **Queue** is a SQLite table (`jobs: id, user, kind, state, progress, error, created, finished`). One worker is enough for tens of users. Moving to Postgres plus a real queue is a later change, if needed.

## 5. Shared open data

Open-data tables (`recordings`, `genre_tags`, `features`, `preview_features`, `audio`, `lookups`) are keyed by ISRC and hold nothing about any user. In phase 2 they move to `open.db` and each user database attaches it read-only. The second user with a popular song gets its genres and fingerprint with no new requests. This is the main cost saving.

The rule from phase 1 stays: open data never records which user asked for an ISRC.

## 6. Security and privacy

| Threat | Control |
|---|---|
| One user reads another's data | Separate files; the user ID comes from the signed session, never from the request |
| Stolen refresh tokens | Encrypted at rest (key in the host's secret store); deleted on sign-out and on account deletion |
| CSRF on apply | SameSite=Lax cookies plus a CSRF token on every POST; plan IDs stay single-use with a 10-minute expiry |
| Abuse of the plain-English model | Per-user rate limit; the model only writes rules, which are checked against the schema |
| Spotify's 30-day rule | The existing `expire` runs for every user database each day |
| Retention | Account deletion removes the folder and the token at once; inactive accounts are deleted after 90 days |

No Spotify data goes to an AI model, same as phase 1. The plain-English request is the only text the model sees.

## 7. Jobs and limits

| Job | First run | Later runs |
|---|---|---|
| Sync | 1 to 3 minutes for a large library | Seconds (incremental, [ADR 0007](../adr/0007-incremental-refresh.md)) |
| Enrich | 10 to 40 minutes, less as `open.db` grows | Only new songs |
| Audio | 1 to 2 hours on a GPU-less host for 1,500 songs | Only new songs |
| Apply | Under a minute | Seconds |

Audio is the expensive step. On a small host it should be optional, or run at low priority after the user's playlists are already made from tags.

## 8. Hosting needs

One small container host with a persistent disk (about 50 MB per user, plus about 2 KB per fingerprinted song in `open.db`), HTTPS, and a secret store. A GPU is not needed. The choice of provider is open.

## 9. Work items

1. Split `db.connect` into user and open databases; attach `open.db` read-only.
2. Store the client ID and an encrypted token per user.
3. Job table and worker loop; move sync, enrich, audio and apply behind it.
4. Session login in `web.py` (replace the local token header) and CSRF.
5. Account page: export my data, delete my account.
6. Load test with 20 fake users on the fake Spotify server.
