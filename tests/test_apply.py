import httpx
import pytest
from fake_spotify import track

from cratekeeper import executor
from cratekeeper.library import Song
from cratekeeper.planner import Action, plan
from cratekeeper.recipe import Wanted
from cratekeeper.spotify.client import SpotifyError
from cratekeeper.sync import sync


def want(*numbers):
    songs = [Song(f"k{n}", f"spotify:track:t{n}", "", "", 2020, 3.0, 1.0) for n in numbers]
    return [Wanted("top:1-100", "Top", songs)]


def uris(*numbers):
    return [f"spotify:track:t{n}" for n in numbers]


def run(conn, api, wanted, force=False):
    changes = plan(conn, api, wanted, force)
    executor.apply(conn, api, changes)
    return changes[0].action


def test_preview_writes_nothing(conn, api, spotify):
    assert plan(conn, api, want(1))[0].action is Action.CREATE
    assert spotify.writes() == []


def test_create_update_then_settle(conn, api, spotify):
    assert run(conn, api, want(1, 2)) is Action.CREATE
    assert run(conn, api, want(2, 3)) is Action.REPLACE
    assert spotify.uris("new0") == uris(2, 3)
    before = len(spotify.writes())
    assert run(conn, api, want(2, 3)) is Action.KEEP
    assert len(spotify.writes()) == before


def test_user_edits_are_left_alone_unless_forced(conn, api, spotify):
    run(conn, api, want(1, 2))
    spotify.user_edit("new0", track(9))
    assert run(conn, api, want(3)) is Action.EDITED
    assert spotify.uris("new0") == uris(1, 2, 9)
    assert run(conn, api, want(3), force=True) is Action.REPLACE
    assert spotify.uris("new0") == uris(3)


def test_deleted_playlists_stay_deleted(conn, api, spotify):
    run(conn, api, want(1))
    spotify.playlists["new0"]["listed"] = False
    assert run(conn, api, want(1)) is Action.DELETED
    assert len(spotify.playlists) == 1


def test_undo_walks_back_one_run_at_a_time(conn, api, spotify):
    run(conn, api, want(*range(150)))
    run(conn, api, want(7))
    executor.undo(conn, api)
    assert spotify.uris("new0") == uris(*range(150))
    executor.undo(conn, api)
    assert spotify.playlists["new0"]["listed"] is False
    assert executor.undo(conn, api) == 0
    assert run(conn, api, want(1)) is Action.CREATE


def test_interrupted_write_can_be_undone(conn, api, spotify):
    run(conn, api, want(1))
    spotify.fail_when = ("POST", "/playlists/new0/items", 0, httpx.Response(500))
    with pytest.raises(SpotifyError):
        run(conn, api, want(*range(10, 160)))
    spotify.fail_when = None
    assert len(spotify.uris("new0")) == 100
    assert plan(conn, api, want(5))[0].action is Action.EDITED
    executor.undo(conn, api)
    assert spotify.uris("new0") == uris(1)


def test_other_playlists_are_never_written(conn, api, spotify):
    spotify.add_playlist("mine", [track(1)], name="Top")
    sync(conn, api)
    run(conn, api, want(1, 2))
    executor.undo(conn, api)
    assert spotify.uris("mine") == uris(1) and spotify.playlists["mine"]["listed"]


def test_undo_leaves_later_edits_alone(conn, api, spotify):
    run(conn, api, want(1, 2))
    run(conn, api, want(3))
    spotify.user_edit("new0", track(9))
    executor.undo(conn, api)
    assert spotify.uris("new0") == uris(3, 9)


def test_unchanged_playlists_are_not_read_back(conn, api, spotify):
    run(conn, api, want(1, 2))
    spotify.log.clear()
    assert plan(conn, api, want(1, 2))[0].action is Action.KEEP
    assert ("GET", "/playlists/new0/items") not in spotify.log
    spotify.user_edit("new0", track(9))  # a new snapshot means it is read again
    assert plan(conn, api, want(1, 2))[0].action is Action.EDITED


def test_after_apply_the_next_preview_reads_nothing_back(conn, api, spotify):
    run(conn, api, want(1, 2))
    other = [Wanted("other", "Other", want(5)[0].songs)]
    executor.apply(conn, api, plan(conn, api, other))
    spotify.user_edit("new0", track(9))
    run(conn, api, [*other])  # writes nothing new; "Top" was edited by the user meanwhile
    spotify.log.clear()
    changes = plan(conn, api, [*want(1, 2), *other])
    assert [c.action for c in changes] == [Action.EDITED, Action.KEEP]
    assert ("GET", "/playlists/new1/items") not in spotify.log
