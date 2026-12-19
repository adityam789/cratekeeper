# Contributing

```bash
make setup
make lint test
```

- Work on a branch and open a pull request. CI runs on Linux and macOS.
- Tests use the in-memory Spotify in `tests/fake_spotify.py`. They need no account or network.
- Only `executor.py` may change a user's playlists, and it must journal first.
- Never send Spotify data to an AI model.
- Never commit an export, database, token or `.env`.
