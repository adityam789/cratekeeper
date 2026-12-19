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
    conn.execute("INSERT INTO managed VALUES ('k', 'generated', '[]')")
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
