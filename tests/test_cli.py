import json
from pathlib import Path

import pytest
from fake_spotify import track
from typer.testing import CliRunner

from cratekeeper import cli


@pytest.fixture
def run(monkeypatch, tmp_path, api):
    monkeypatch.setenv("CRATEKEEPER_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(cli, "make_api", lambda: api)
    return lambda *args, **kw: CliRunner().invoke(cli.app, args, **kw)


def test_whole_journey(run, spotify, tmp_path):
    assert "cratekeeper sync" in run("preview").output  # refuses before a sync
    spotify.liked = [track(n) for n in range(1, 131)]
    assert "130 tracks" in run("sync").output
    plays = [
        {
            "ts": f"2025-01-01T{n // 60:02}:{n % 60:02}:00Z",
            "ms_played": 60_000 + n,
            "spotify_track_uri": f"spotify:track:t{n}",
            "master_metadata_track_name": f"Song {n}",
            "master_metadata_album_artist_name": "Artist",
        }
        for n in range(1, 131)
    ]
    export = tmp_path / "Streaming_History_Audio_0.json"
    export.write_text(json.dumps(plays))
    assert "130 new plays" in run("import-history", str(export)).output

    assert run("apply", input="n\n").exit_code != 0
    assert spotify.playlists == {}
    result = run("apply", "--yes")
    assert "Updated 3 playlists" in result.output, result.output
    sizes = {p["name"]: len(p["items"]) for p in spotify.playlists.values()}
    assert sizes == {"Top · 001–100": 100, "Top · 101–500": 30, "Era · 2020s": 130}
    assert spotify.uris("new0")[0] == "spotify:track:t130"

    assert "Reversed 3" in run("undo").output
    assert not any(p["listed"] for p in spotify.playlists.values())


def test_disconnect_deletes_everything(run, tmp_path):
    run("status")
    assert (tmp_path / "home" / "library.db").exists()
    run("disconnect", "--yes")
    assert list((tmp_path / "home").iterdir()) == []


def test_env_example_holds_no_values():
    text = (Path(__file__).parents[1] / ".env.example").read_text()
    settings = [line for line in text.splitlines() if line and not line.startswith("#")]
    assert settings == ["SPOTIFY_CLIENT_ID="]
