import pytest
from fake_spotify import FakeSpotify

from cratekeeper import db


@pytest.fixture
def conn():
    return db.connect(":memory:")


@pytest.fixture
def spotify():
    return FakeSpotify()


@pytest.fixture
def api(spotify, tmp_path):
    return spotify.client(tmp_path)
