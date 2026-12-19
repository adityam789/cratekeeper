import pytest

from cratekeeper.songs import song_key


@pytest.mark.parametrize(
    "title",
    ["Heroes - 2017 Remaster", "Heroes (Remastered 2017)", "HEROES", "Heroes (feat. Someone)"],
)
def test_releases_of_one_song_share_a_key(title):
    assert song_key("David Bowie", title) == song_key("David Bowie", "Heroes")


@pytest.mark.parametrize("title", ["Heroes - Live", "Heroes (Remix)", "Heroes - Acoustic", "Hero"])
def test_other_recordings_stay_separate(title):
    assert song_key("David Bowie", title) != song_key("David Bowie", "Heroes")


def test_non_latin_and_symbol_titles_stay_distinct():
    assert song_key("A", "तुम ही हो") != song_key("A", "夜に駆ける")
    assert song_key("A", "!!!") != song_key("A", "???")
