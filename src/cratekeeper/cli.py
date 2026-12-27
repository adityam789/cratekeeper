"""Command line entry point."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx
import typer
from rich.console import Console
from rich.table import Table

from . import ask, config, db, executor, history, library, planner, recipe, refresh, review, sync
from .enrich import pipeline
from .enrich.http import Polite, SourceError
from .spotify import auth
from .spotify.client import NotAllowed, Spotify, SpotifyError

app = typer.Typer(no_args_is_help=True, help="Keeps your Spotify playlists organised.")
console = Console()
RecipeOption = typer.Option(recipe.DEFAULT, "--recipe", help="Recipe file to use.")
HistoryOption = typer.Option(
    None, "--history", help="History export folder or zip. Each one given is remembered."
)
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
        ask.AskError,
    ) as error:
        console.print(f"[red]{type(error).__name__}:[/] {error}", highlight=False)
        raise typer.Exit(1) from error


def open_db() -> sqlite3.Connection:
    return db.connect(config.db_path())


def requests_path() -> Path:
    return config.home() / "requests.yaml"


def load_recipe(path: Path) -> recipe.Recipe:
    """The recipe plus the playlists asked for with `cratekeeper ask`."""
    return recipe.with_requests(recipe.load(path), recipe.load_requests(requests_path()))


def make_model() -> ask.Model:
    return ask.Model(httpx.Client())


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
    """Import a Spotify export: account data or extended streaming history (zip, folder or file)."""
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
        wanted = recipe.build(load_recipe(path), songs, library.has_history(conn))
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


@app.command(name="ask")
def ask_command(
    request: str = typer.Argument(..., help='For example: "upbeat 2010s pop for a road trip"'),
    yes: bool = typer.Option(False, "--yes", help="Keep it without asking."),
) -> None:
    """Describe a playlist in your own words. A model on this computer writes the rule."""
    with friendly_errors():
        with console.status(f"Asking {make_model().name}"):
            draft = ask.ask(make_model(), request)
        conn = open_db()
        songs = library.load_songs(conn)
        recipe.build(load_recipe(recipe.DEFAULT), songs, True)  # tags each song's moods
        rule, loosened = ask.loosen(draft.rule, songs)
        console.print(f"[bold]{rule.name}[/]")
        for line in ask.describe(rule):
            console.print(f"  {line}", highlight=False)
        for note in draft.notes + loosened:
            console.print(f"  [yellow]{note}[/]", highlight=False)
        [result] = recipe.build(recipe.Recipe(version=1, name="ask", playlists=[rule]), songs, True)
        console.print(f"{len(result.songs)} of your songs match today.")
        if rule.needs_history and not library.has_history(conn):
            console.print("[yellow]This uses play counts, which need your play history.[/]")
        for song in result.songs[:8]:
            console.print(f"  {song.name} · {song.artist}", highlight=False)
        if not result.songs:
            return
        if not yes and not typer.confirm("Keep this playlist?", default=True):
            return
        saved = recipe.load_requests(requests_path())
        saved = [r for r in saved if r.key != rule.key] + [rule]
        recipe.save_requests(requests_path(), saved)
    console.print("Saved. Run cratekeeper preview, then apply, to create it on Spotify.")


@app.command(name="requests")
def requests_command(
    forget: str = typer.Option("", "--forget", help="Stop keeping this one (by key) up to date."),
) -> None:
    """List the playlists you asked for, or forget one."""
    with friendly_errors():
        saved = recipe.load_requests(requests_path())
        if forget:
            if forget not in {r.key for r in saved}:
                raise NotReady(f"No request with key {forget}. Run: cratekeeper requests")
            recipe.save_requests(requests_path(), [r for r in saved if r.key != forget])
            console.print("Forgotten. The playlist stays on Spotify but no longer updates.")
            return
        if not saved:
            console.print('None yet. Try: cratekeeper ask "chill acoustic songs for Sunday"')
        for rule in saved:
            console.print(f"[bold]{rule.name}[/]  [dim]{rule.key}[/]")
            for line in ask.describe(rule):
                console.print(f"  {line}", highlight=False)


@app.command()
def web(
    port: int = typer.Option(8900, help="Port on 127.0.0.1."),
    open_browser: bool = typer.Option(True, "--open/--no-open", help="Open the browser."),
) -> None:
    """Browse, ask, preview and apply in your browser. Only this computer can reach it."""
    import threading
    import webbrowser

    import uvicorn

    from . import web as web_app

    deps = web_app.Deps(open_db, make_api, make_model, requests_path)
    url = f"http://127.0.0.1:{port}/"
    console.print(f"Cratekeeper is at {url}  (Ctrl+C to stop)")
    if open_browser:
        threading.Timer(1.0, webbrowser.open, [url]).start()
    uvicorn.run(web_app.create_app(deps, port), host="127.0.0.1", port=port, log_level="warning")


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
    wanted = recipe.build(load_recipe(path), songs, library.has_history(conn))
    changes = planner.plan(conn, api, wanted, force)
    table = Table("Playlist", "Action", "Songs", "Added", "Removed")
    for c in changes:
        table.add_row(c.wanted.name, c.label, str(len(c.uris)), f"+{c.added}", f"-{c.removed}")
    console.print(table)
    if not library.has_history(conn):
        console.print(
            "No play history yet, so ranks come from Spotify's own top songs (about a year)."
        )
    return changes


@app.command(name="refresh")
def refresh_command(
    history_path: Path | None = HistoryOption,
    lookups: bool = typer.Option(True, "--lookups/--no-lookups", help="Look up new songs."),
    path: Path = RecipeOption,
    force: bool = ForceOption,
    yes: bool = typer.Option(False, "--yes", help="Do not ask before writing."),
) -> None:
    """Catch up after you add or play music: sync, history, lookups, then apply."""
    with friendly_errors():
        conn, api = open_db(), make_api()
        before = refresh.State.read(conn)
        with console.status("Reading your library") as status:
            sync.sync(conn, api, lambda label, n, total: status.update(f"{label}: {n} of {total}"))
        for export in refresh.history_paths(conn, history_path):
            if export.exists():
                history.import_history(conn, export)
            else:
                console.print(f"[yellow]History export not found at {export}; skipped.[/]")
        try:
            history.add_recent(conn, api.recently_played())
        except NotAllowed:
            console.print(
                "[yellow]Recent plays need one more permission. Run: cratekeeper login[/]"
            )
        if lookups:
            with console.status("Looking up new songs") as status:
                web = Polite(httpx.Client(timeout=60, follow_redirects=True))
                pipeline.run(
                    conn, web, False, lambda src, n, total: status.update(f"{src}: {n} of {total}")
                )
        for line in refresh.compare(conn, before).lines():
            console.print(line)
        changes = _plan(conn, api, path, force)
        if not any(c.action in (planner.Action.CREATE, planner.Action.REPLACE) for c in changes):
            console.print("Playlists are already up to date.")
            return
        if not yes:
            typer.confirm("Make these changes on Spotify?", abort=True)
        count = executor.apply(conn, api, changes, console.print)
    console.print(f"Updated {count} playlists. To reverse this: cratekeeper undo")


@app.command(name="audio")
def audio_command(
    fetch: bool = typer.Option(True, "--fetch/--no-fetch", help="Fingerprint new songs first."),
) -> None:
    """Fingerprint songs from Deezer previews, then report how well they predict mood.

    Needs: uv sync --extra audio, and ffmpeg. The previews are not kept.
    """
    from .audio import model as audio_model
    from .audio import pipeline as audio_pipeline
    from .audio.fingerprint import AudioError, Embedder

    with friendly_errors():
        conn = open_db()
        if fetch:
            try:
                with console.status("Fingerprinting") as status:
                    made = audio_pipeline.run(
                        conn,
                        Polite(httpx.Client(timeout=60, follow_redirects=True)),
                        Embedder(),
                        lambda label, n, total: status.update(f"{label}: {n} of {total}"),
                    )
            except AudioError as error:
                raise NotReady(str(error)) from error
            console.print(f"New fingerprints: {made}")
        emb = audio_model.load(conn)
        if emb is None:
            raise NotReady("No fingerprints yet. Run: cratekeeper audio")
        from . import tags

        measured = {row["isrc"]: dict(row) for row in conn.execute("SELECT * FROM features")}
        report = audio_model.evaluate(emb, measured)
        found = tags.load(conn)
    table = Table("Value", "Held-out R²", "Mean error")
    for name in audio_model.TARGETS:
        table.add_row(name, f"{report.r2[name]:.2f}", f"{report.mae[name]:.3f}")
    console.print(
        f"Fingerprints: {len(emb.isrcs)}. Trained and checked on {report.songs} songs "
        f"with measured values ({audio_model.FOLDS}-fold cross validation)."
    )
    console.print(table)
    if report.usable:
        console.print(
            f"Used: mood values predicted for {sum(found.predicted.values())} songs, "
            f"genres for {sum(1 for s in found.genre_source.values() if s == 'audio')}."
        )
    else:
        console.print("[yellow]Not used: predictions are not good enough yet.[/]")


@app.command()
def collect() -> None:
    """Save your latest plays from Spotify (one request, no playlist changes).

    Spotify only keeps the last 50, so running this every hour or two, for example
    from a scheduler, keeps play counts complete between history exports.
    """
    with friendly_errors():
        conn = open_db()
        try:
            added = history.add_recent(conn, make_api().recently_played())
        except NotAllowed as error:
            raise NotReady(
                "Recent plays need one more permission. Run: cratekeeper login"
            ) from error
    console.print(f"Saved {added} new plays.")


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
