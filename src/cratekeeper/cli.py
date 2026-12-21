"""Command line entry point."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx
import typer
from rich.console import Console
from rich.table import Table

from . import config, db, executor, history, library, planner, recipe, review, sync
from .enrich import pipeline
from .enrich.http import Polite, SourceError
from .spotify import auth
from .spotify.client import Spotify, SpotifyError

app = typer.Typer(no_args_is_help=True, help="Keeps your Spotify playlists organised.")
console = Console()
RecipeOption = typer.Option(recipe.DEFAULT, "--recipe", help="Recipe file to use.")
ForceOption = typer.Option(False, "--force", help="Also rebuild playlists you edited or deleted.")


class NotReady(Exception):
    """A command was run before the ones it depends on."""


@contextmanager
def friendly_errors() -> Iterator[None]:
    try:
        yield
    except (
        config.ConfigError,
        auth.AuthError,
        SpotifyError,
        history.HistoryError,
        recipe.RecipeError,
        NotReady,
        SourceError,
    ) as error:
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


@app.command(name="import-history")
def import_history(path: Path) -> None:
    """Import Spotify's "Extended streaming history" export (zip, folder or file)."""
    with friendly_errors():
        added = history.import_history(open_db(), path)
    console.print(f"Imported {added} new plays.")


@app.command()
def enrich(
    wikipedia: bool = typer.Option(
        False, "--wikipedia", help="Also look up songs no database tagged on Wikipedia (slower)."
    ),
) -> None:
    """Fetch genres and moods from free public sources. Safe to re-run; it resumes."""
    with friendly_errors(), console.status("Looking up songs") as status:
        conn = open_db()
        if not conn.execute("SELECT 1 FROM tracks LIMIT 1").fetchone():
            raise NotReady("No songs yet. Run: cratekeeper sync")
        web = Polite(httpx.Client(timeout=60, follow_redirects=True))
        pipeline.run(
            conn,
            web,
            wikipedia,
            lambda source, n, total: status.update(f"{source}: {n} of {total}"),
        )
    songs = library.load_songs(conn)
    with_genre = sum(1 for s in songs if s.genres)
    with_mood = sum(1 for s in songs if s.energy is not None)
    console.print(f"Genres for {with_genre} of {len(songs)} songs, mood data for {with_mood}.")


@app.command(name="review")
def review_command(
    score: bool = typer.Option(False, "--score", help="Score your filled-in answers."),
    filled: bool = typer.Option(
        False, "--filled", help="Only songs whose genre or mood was filled in by a guess."
    ),
    path: Path = RecipeOption,
) -> None:
    """Write 100 songs to check by hand, or score your answers with --score."""
    with friendly_errors():
        file = config.home() / "review.csv"
        if score:
            if not file.is_file():
                raise NotReady("No review file yet. Run: cratekeeper review")
            for group, (right, total) in sorted(review.score(file).items()):
                console.print(f"{group}: {right} of {total} right ({right / total:.0%})")
            return
        conn = open_db()
        songs = library.load_songs(conn)
        wanted = recipe.build(recipe.load(path), songs, library.has_history(conn))
        guessed = {
            s.key
            for s in songs
            if s.genre_source in ("same artist", "sound") or s.mood_estimated or s.genre_refined
        }
        count = review.write(file, songs, wanted, only=guessed if filled else None)
    console.print(
        f"Wrote {count} songs to {file}\nFill in the two y/n columns, save as CSV, "
        "then run: cratekeeper review --score"
    )


@app.command()
def status() -> None:
    """Show what is stored and what to do next."""
    conn = open_db()
    songs = library.load_songs(conn)
    plays = conn.execute("SELECT count(*) FROM plays").fetchone()[0]
    managed = conn.execute("SELECT count(*) FROM managed").fetchone()[0]
    console.print(f"Songs in library: {len(songs)}\nPlays imported: {plays}")
    console.print(f"Songs with a rank: {sum(1 for s in songs if s.top_rank)}")
    console.print(f"Playlists kept up to date: {managed}")
    if not sync.is_complete(conn):
        console.print("Next: cratekeeper sync")
    elif not plays:
        console.print("Next: cratekeeper import-history <export>, for rankings from real plays")


def _plan(conn: sqlite3.Connection, api: Spotify, path: Path, force: bool) -> list[planner.Change]:
    # A partial library would shrink playlists, so refuse rather than guess.
    if not sync.is_complete(conn):
        raise NotReady("The library copy is missing or incomplete. Run: cratekeeper sync")
    songs = library.load_songs(conn)
    wanted = recipe.build(recipe.load(path), songs, library.has_history(conn))
    changes = planner.plan(conn, api, wanted, force)
    table = Table("Playlist", "Action", "Songs", "Added", "Removed")
    for c in changes:
        table.add_row(c.wanted.name, c.action, str(len(c.uris)), f"+{c.added}", f"-{c.removed}")
    console.print(table)
    if not library.has_history(conn):
        console.print(
            "No play history yet, so ranks come from Spotify's own top songs (about a year)."
        )
    return changes


@app.command()
def preview(path: Path = RecipeOption, force: bool = ForceOption) -> None:
    """Show what would change on Spotify, without changing it."""
    with friendly_errors():
        _plan(open_db(), make_api(), path, force)


@app.command()
def apply(
    path: Path = RecipeOption,
    force: bool = ForceOption,
    yes: bool = typer.Option(False, "--yes", help="Do not ask first."),
) -> None:
    """Preview, ask, then update the playlists on Spotify."""
    with friendly_errors():
        conn, api = open_db(), make_api()
        changes = _plan(conn, api, path, force)
        if not any(c.action in (planner.Action.CREATE, planner.Action.REPLACE) for c in changes):
            console.print("Nothing to do.")
            return
        if not yes:
            typer.confirm("Make these changes on Spotify?", abort=True)
        count = executor.apply(conn, api, changes, console.print)
    console.print(f"Updated {count} playlists. To reverse this: cratekeeper undo")


@app.command()
def undo() -> None:
    """Reverse the latest apply."""
    with friendly_errors():
        count = executor.undo(open_db(), make_api(), console.print)
    console.print(f"Reversed {count} changes." if count else "Nothing to undo.")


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
