# Contributing

## Set up

```bash
make setup                # uv sync with dev dependencies
make lint test            # ruff, ruff format --check, mypy, pytest
```

Python 3.12 and [uv](https://docs.astral.sh/uv/) are required. Tests need no Spotify account, network or Ollama.

## Workflow

1. Branch from `main` (`feat/...`, `fix/...`, `docs/...`).
2. Keep a pull request to one change. Update the docs it affects in the same pull request: the [LLD](docs/architecture/LLD.md) for behaviour, the [HLD](docs/architecture/HLD.md) for structure, an [ADR](docs/adr/README.md) for a decision, the [user guide](docs/user-guide.md) for anything a user types, and the [changelog](CHANGELOG.md).
3. CI runs lint and tests on Ubuntu and macOS. A pull request merges when both pass.

## Rules the code depends on

- Only `executor.py` changes a user's playlists, only playlists in `managed`, and it writes a journal row first.
- `planner.py` never writes.
- No Spotify data is sent to an AI model, for inference or training. See [ADR 0005](docs/adr/0005-llm-writes-rules-not-playlists.md) and [ADR 0010](docs/adr/0010-dataset-sources.md).
- Every re-run is idempotent and incremental. A new data source needs a test that importing it twice changes nothing. See [ADR 0007](docs/adr/0007-incremental-refresh.md).
- Never commit an export, database, token or `.env`. `.gitignore` covers the usual names; check `git status` anyway.

## Tests

- Spotify: `tests/fake_spotify.py` is an in-memory Spotify on `httpx.MockTransport`. Add routes there rather than mocking functions. Use `user_edit` to simulate a user changing a playlist.
- Open data: `FakeWeb` in `tests/test_enrich.py`.
- Ollama: an `httpx.MockTransport` returning a fixed answer, as in `tests/test_ask.py`.

## Style

`ruff` with line length 100 and rules E, F, I, UP, B. `mypy` with untyped definitions disallowed. Docstrings say why, not what.
