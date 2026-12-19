"""Command line entry point."""

import typer

app = typer.Typer(no_args_is_help=True, help="Keeps your Spotify playlists organised.")


@app.callback()
def main() -> None:
    """Keeps your Spotify playlists organised."""
