import pytest
from fake_spotify import rate_limited, track

from cratekeeper.spotify.client import QuotaExceeded
from cratekeeper.sync import is_complete, sync


def items(conn, source="liked"):
    rows = conn.execute("SELECT track_id FROM library_items WHERE source = ?", (source,))
    return {row[0] for row in rows}


def test_reads_liked_songs_and_own_playlists_only(conn, api, spotify):
    spotify.liked = [track(n) for n in range(120)]
    spotify.add_playlist("mine", [track(500)])
    spotify.add_playlist("followed", [track(600)], owner="someone")
    spotify.add_playlist("generated", [track(700)])
    conn.execute(
        "INSERT INTO managed (key, playlist_id, last_uris) VALUES ('k', 'generated', '[]')"
    )
    sync(conn, api)
    assert len(items(conn)) == 120
    assert conn.execute("SELECT count(*) FROM tracks").fetchone()[0] == 121
    assert is_complete(conn)


def test_resumes_after_the_quota_runs_out(conn, api, spotify):
    spotify.liked = [track(n) for n in range(120)]
    spotify.fail_when = ("GET", "/me/tracks", 2, rate_limited(9999, "QUOTA_EXCEEDED"))
    with pytest.raises(QuotaExceeded):
        sync(conn, api)
    assert len(items(conn)) == 100 and not is_complete(conn)
    spotify.fail_when = None
    spotify.log.clear()
    sync(conn, api)
    assert spotify.log.count(("GET", "/me/tracks")) == 1
    assert len(items(conn)) == 120 and is_complete(conn)


def test_starts_over_if_the_library_changed_while_interrupted(conn, api, spotify):
    spotify.liked = [track(n) for n in range(120)]
    spotify.fail_when = ("GET", "/me/tracks", 1, rate_limited(9999, "QUOTA_EXCEEDED"))
    with pytest.raises(QuotaExceeded):
        sync(conn, api)
    spotify.fail_when = None
    spotify.liked.pop(0)
    sync(conn, api)
    assert items(conn) == {f"t{n}" for n in range(1, 120)}


def test_removed_songs_and_playlists_disappear(conn, api, spotify):
    spotify.liked = [track(1), track(2)]
    spotify.add_playlist("p", [track(3)])
    sync(conn, api)
    spotify.liked.pop()
    spotify.playlists["p"]["listed"] = False
    sync(conn, api)
    assert items(conn) == {"t1"} and items(conn, "playlist:p") == set()


def test_unchanged_playlists_are_not_read_again(conn, api, spotify):
    spotify.add_playlist("p", [track(3)])
    sync(conn, api)
    spotify.log.clear()
    sync(conn, api)
    assert ("GET", "/playlists/p/items") not in spotify.log


def test_podcasts_and_local_files_are_ignored(conn, api, spotify):
    spotify.add_playlist("p", [track(1, type="episode"), track(2, is_local=True), track(3)])
    sync(conn, api)
    assert items(conn, "playlist:p") == {"t3"}


def test_newly_liked_songs_are_read_without_rereading_the_rest(conn, api, spotify):
    spotify.liked = [track(n) for n in range(1, 121)]  # three pages of 50
    sync(conn, api)
    spotify.log.clear()
    spotify.liked.insert(0, track(500))  # Spotify lists the newest first
    sync(conn, api)
    assert spotify.log.count(("GET", "/me/tracks")) == 1
    assert items(conn) == {f"t{n}" for n in [*range(1, 121), 500]}


def test_an_unliked_song_still_triggers_a_full_read(conn, api, spotify):
    spotify.liked = [track(n) for n in range(1, 121)]
    sync(conn, api)
    del spotify.liked[100]  # t101 is unliked, deep in the list
    spotify.liked.insert(0, track(500))  # and one is liked, so the total is unchanged
    spotify.log.clear()
    sync(conn, api)
    assert spotify.log.count(("GET", "/me/tracks")) == 1 + 3  # the check, then a full read
    assert "t101" not in items(conn) and "t500" in items(conn)


def test_top_songs_are_not_refetched_once_history_exists(conn, api, spotify):
    sync(conn, api)
    conn.execute("INSERT INTO plays VALUES ('2025-01-01T00:00:00Z', 't1', 'k', 60000, 0)")
    spotify.log.clear()
    sync(conn, api)
    assert ("GET", "/me/top/tracks") not in spotify.log
