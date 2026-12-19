import json
import zipfile
from datetime import UTC, datetime

import pytest
from fake_spotify import track

from cratekeeper.history import HistoryError, import_history
from cratekeeper.library import load_songs
from cratekeeper.sync import sync

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def play(n, ms=200_000, ts="2025-01-01T00:00:00Z", title=None, **extra):
    return {
        "ts": ts,
        "ms_played": ms,
        "spotify_track_uri": f"spotify:track:t{n}",
        "master_metadata_track_name": title or f"Song {n}",
        "master_metadata_album_artist_name": "Artist",
        "skipped": False,
        **extra,
    }


def export(tmp_path, plays):
    path = tmp_path / "Streaming_History_Audio_2025_0.json"
    path.write_text(json.dumps(plays))
    return path


def at(day):
    return f"2025-01-{day:02}T00:00:00Z"


def test_importing_twice_counts_once(conn, tmp_path):
    path = export(tmp_path, [play(1), play(2)])
    assert import_history(conn, path) == 2
    assert import_history(conn, path) == 0


def test_reads_a_zip_and_ignores_other_files(conn, tmp_path):
    with zipfile.ZipFile(tmp_path / "data.zip", "w") as z:
        podcast = play(2, spotify_track_uri=None)
        z.writestr("x/Streaming_History_Audio_1.json", json.dumps([play(1), podcast]))
        z.writestr("x/Streaming_History_Video_1.json", "[]")
    assert import_history(conn, tmp_path / "data.zip") == 1


def test_rejects_the_wrong_export(conn, tmp_path):
    with pytest.raises(HistoryError):
        import_history(conn, export(tmp_path, [{"endTime": "x", "msPlayed": 1}]))
    with pytest.raises(HistoryError):
        import_history(conn, tmp_path / "missing")
    assert conn.execute("SELECT count(*) FROM plays").fetchone()[0] == 0


def test_ranks_by_plays_across_releases(conn, api, spotify, tmp_path):
    # Song 1 is saved twice; 99 is a remaster that is played but not saved.
    spotify.liked = [track(1), track(2), track(3), track(4, name="Song 1 - 2011 Remaster")]
    sync(conn, api)
    plays = [play(1, ts=at(1)), play(99, ts=at(2), title="Song 1 (Remastered 2009)")]
    plays += [play(4, ts=at(3)), play(2, ts=at(4)), play(2, ts=at(5))]
    plays += [play(3, ms=5_000, ts=at(d), reason_end="fwdbtn") for d in range(6, 10)]
    import_history(conn, export(tmp_path, plays))
    songs = {s.name: s for s in load_songs(conn, NOW)}
    assert len(songs) == 3
    assert (songs["Song 1"].plays, songs["Song 1"].top_rank) == (3, 1)
    assert (songs["Song 2"].plays, songs["Song 2"].top_rank) == (2, 2)
    assert (songs["Song 3"].plays, songs["Song 3"].skip_rate) == (0, 1.0)
    assert songs["Song 3"].top_rank is None
    assert songs["Song 1"].days_since_played == 363


def test_uses_spotifys_ranking_until_history_arrives(conn, api, spotify):
    spotify.liked = [track(1), track(2)]
    spotify.top = [track(50), track(2), track(1)]
    sync(conn, api)
    ranks = {s.name: s.top_rank for s in load_songs(conn, NOW)}
    assert ranks == {"Song 2": 1, "Song 1": 2}
