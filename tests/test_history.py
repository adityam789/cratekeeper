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
        import_history(conn, export(tmp_path, [{"played": "x"}]))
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


def basic(n, end="2025-01-05 10:00", ms=200_000):
    return {"endTime": end, "artistName": "Artist", "trackName": f"Song {n}", "msPlayed": ms}


def test_account_data_matches_by_name_and_counts_short_plays_as_skips(conn, api, spotify, tmp_path):
    spotify.liked = [track(1), track(2)]
    sync(conn, api)
    folder = tmp_path / "Spotify Account Data"
    folder.mkdir()
    rows = [basic(1, "2025-01-05 10:00"), basic(1, "2025-01-06 10:00"), basic(2, ms=5_000)]
    (folder / "StreamingHistory_music_0.json").write_text(json.dumps(rows))
    (folder / "Payments.json").write_text("{}")  # never read
    assert import_history(conn, folder) == 3
    assert import_history(conn, folder) == 0
    songs = {s.name: s for s in load_songs(conn, NOW)}
    assert (songs["Song 1"].plays, songs["Song 1"].top_rank) == (2, 1)
    assert (songs["Song 2"].plays, songs["Song 2"].skip_rate) == (0, 1.0)


def test_extended_history_replaces_account_data_where_they_overlap(conn, tmp_path):
    (tmp_path / "StreamingHistory_music_0.json").write_text(
        json.dumps([basic(1, "2025-01-01 00:00"), basic(1, "2025-03-01 00:00")])
    )
    import_history(conn, tmp_path / "StreamingHistory_music_0.json")
    import_history(conn, export(tmp_path, [play(1, ts=at(1)), play(1, ts=at(20))]))
    kinds = conn.execute("SELECT track_id LIKE '~%', count(*) FROM plays GROUP BY 1").fetchall()
    assert [tuple(r) for r in kinds] == [(0, 2), (1, 1)]  # March is kept, January replaced
    # Account data inside the extended range is not added again.
    import_history(conn, tmp_path / "StreamingHistory_music_0.json")
    assert conn.execute("SELECT count(*) FROM plays").fetchone()[0] == 3


def test_unchanged_files_are_not_read_again_and_new_downloads_add_only_new_plays(conn, tmp_path):
    path = tmp_path / "StreamingHistory_music_0.json"
    path.write_text(json.dumps([basic(1, "2025-01-01 00:00")]))
    assert import_history(conn, path) == 1
    assert import_history(conn, path) == 0
    assert (
        conn.execute("SELECT count(*) FROM meta WHERE key LIKE 'history_file:%'").fetchone()[0] == 1
    )
    # A later download repeats last year's plays and adds the newest.
    path.write_text(json.dumps([basic(1, "2025-01-01 00:00"), basic(1, "2025-02-01 00:00")]))
    assert import_history(conn, path) == 1
    assert conn.execute("SELECT count(*) FROM plays").fetchone()[0] == 2


def recent(n, at):
    return {"track": track(n), "played_at": at}


def test_recent_plays_from_the_api_fill_the_gap_after_the_exports(conn, tmp_path):
    from cratekeeper.history import add_recent

    import_history(conn, export(tmp_path, [play(1, ts=at(1)), play(1, ts=at(10))]))
    items = [recent(1, "2025-01-20T10:00:00.512Z"), recent(2, "2025-01-05T10:00:00.000Z")]
    assert add_recent(conn, items) == 1  # Jan 5 is inside the export, so skipped
    assert add_recent(conn, items) == 0  # the same list again adds nothing
    # A later export covering Jan 20 replaces the API's copy of that play.
    import_history(conn, export(tmp_path, [play(1, ts="2025-01-20T10:00:03Z")]))
    rows = conn.execute("SELECT ts, track_id FROM plays ORDER BY ts").fetchall()
    assert [r["track_id"] for r in rows] == ["t1", "t1", "t1"]
