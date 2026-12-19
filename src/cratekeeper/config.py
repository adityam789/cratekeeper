"""Where things live on disk, and the one setting a user must provide."""

import os
from pathlib import Path

REDIRECT_PORT = 8899
REDIRECT_URI = f"http://127.0.0.1:{REDIRECT_PORT}/callback"


class ConfigError(Exception):
    """The user needs to set something up; the message says what."""


def home() -> Path:
    path = Path(os.environ.get("CRATEKEEPER_HOME", "~/.cratekeeper")).expanduser()
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def db_path() -> Path:
    return home() / "library.db"


def token_path() -> Path:
    return home() / "token.json"


def _from_env_file(path: Path, key: str) -> str:
    if not path.is_file():
        return ""
    for line in path.read_text(encoding="utf-8").splitlines():
        name, sep, value = line.partition("=")
        if sep and name.strip() == key:
            return value.strip().strip("\"'")
    return ""


def client_id() -> str:
    key = "SPOTIFY_CLIENT_ID"
    value = (
        os.environ.get(key)
        or _from_env_file(Path.cwd() / ".env", key)
        or _from_env_file(home() / ".env", key)
    )
    if not value:
        raise ConfigError(f"Set {key} in .env (copy .env.example). See docs/user-guide.md.")
    return value
