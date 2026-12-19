"""Command line entry point."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager

import httpx
import typer
from rich.console import Console

from . import config, db, sync
from .spotify import auth
from .spotify.client import Spotify, SpotifyError

app = typer.Typer(no_args_is_help=True, help="Keeps your Spotify playlists organised.")
console = Console()


@contextmanager
def friendly_errors() -> Iterator[None]:
    try:
        yield
    except (config.ConfigError, auth.AuthError, SpotifyError) as error:
        console.print(f"[red]{type(error).__name__}:[/] {error}", highlight=False)
        raise typer.Exit(1) from error


def open_db() -> sqlite3.Connection:
    return db.connect(config.db_path())


def make_auth() -> auth.Auth:
    http = httpx.Client(timeout=30)
    return auth.Auth(config.client_id(), auth.TokenStore(config.token_path()), http)


def make_api() -> Spotify:
    login = make_auth()
    return Spotify(login, login.http)


@app.command()
def login() -> None:
    """Connect your Spotify account."""
    with friendly_errors():
        client = make_auth()
        auth.login(
            client, lambda url: console.print(f"Opening your browser. If not, visit:\n{url}")
        )
        console.print(f"Connected as {Spotify(client, client.http).me_id()}.")


@app.command(name="sync")
def sync_command() -> None:
    """Read Liked Songs and the playlists you made. Safe to re-run; it resumes."""
    with friendly_errors(), console.status("Reading your library") as status:
        conn = open_db()
        sync.sync(
            conn,
            make_api(),
            lambda label, n, total: status.update(f"{label}: {n} of {total}"),
        )
        total = conn.execute("SELECT count(*) FROM tracks").fetchone()[0]
    console.print(f"Library is up to date: {total} tracks.")


@app.command()
def disconnect(yes: bool = typer.Option(False, "--yes", help="Do not ask first.")) -> None:
    """Delete the login and everything stored on this computer. Playlists stay on Spotify."""
    if not yes:
        typer.confirm("Delete your login, library copy, play history and undo log?", abort=True)
    auth.TokenStore(config.token_path()).delete()
    for suffix in ("", "-journal", "-wal", "-shm"):
        path = config.db_path()
        path.with_name(path.name + suffix).unlink(missing_ok=True)
    console.print("Deleted. To revoke access too, visit https://www.spotify.com/account/apps/")
