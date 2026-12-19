import stat

import httpx
import pytest
from fake_spotify import rate_limited

from cratekeeper.spotify import auth
from cratekeeper.spotify.client import QuotaExceeded, SpotifyError


def test_rate_limit_waits_as_told_then_succeeds(api, spotify):
    spotify.failures = [rate_limited(7)]
    assert api.me_id() == "me"
    assert spotify.sleeps == [7]


def test_quota_error_is_never_retried(api, spotify):
    spotify.failures = [rate_limited(5, reason="QUOTA_EXCEEDED")]
    with pytest.raises(QuotaExceeded):
        api.me_id()
    assert len(spotify.log) == 1


def test_expired_login_refreshes_once_and_keeps_refresh_token(api, spotify):
    spotify.failures = [httpx.Response(401)]
    assert api.me_id() == "me"
    assert api.auth.store.load()["access_token"] == "b"
    assert api.auth.store.load()["refresh_token"] == "r"


def test_failed_write_is_not_repeated(api, spotify):
    spotify.add_playlist("p", [])
    spotify.failures = [httpx.Response(502)]
    with pytest.raises(SpotifyError):
        api.replace_items("p", ["spotify:track:t1"])
    assert len(spotify.writes()) == 1


def test_long_playlists_are_written_in_order(api, spotify):
    spotify.add_playlist("p", [])
    uris = [f"spotify:track:t{n}" for n in range(250)]
    api.replace_items("p", uris)
    assert spotify.uris("p") == uris == api.playlist_uris("p")


def test_token_file_is_private(api):
    assert stat.S_IMODE(api.auth.store.path.stat().st_mode) == 0o600


def test_callback_rejects_a_forged_state():
    assert auth.code_from_callback("/callback?code=x&state=evil", "good") is None
    assert auth.code_from_callback("/favicon.ico", "good") is None
    assert auth.code_from_callback("/callback?code=x&state=good", "good") == "x"
    with pytest.raises(auth.AuthError):
        auth.code_from_callback("/callback?error=access_denied&state=good", "good")
