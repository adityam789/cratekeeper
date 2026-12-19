import pytest
from pydantic import ValidationError

from cratekeeper import recipe
from cratekeeper.library import Song


def song(n, **stats):
    return Song(f"k{n}", f"spotify:track:t{n}", f"S{n}", "A", 2020, 3.0, 10.0, **stats)


def make(*playlists):
    return recipe.Recipe.model_validate({"version": 1, "name": "x", "playlists": playlists})


def test_bands_split_without_gaps_or_overlap():
    songs = [song(n, plays=1, top_rank=n) for n in range(250, 0, -1)]
    bands = recipe.build(make({"kind": "top", "key": "top", "bands": [100, 1000]}), songs, True)
    assert [b.name for b in bands] == ["Top · 0001–0100", "Top · 0101–1000"]
    assert [s.top_rank for b in bands for s in b.songs] == list(range(1, 251))


def test_filter_needs_every_condition_and_ignores_unknown_values():
    rule = {
        "kind": "filter",
        "key": "f",
        "name": "F",
        "where": [
            {"field": "plays", "op": ">=", "value": 5},
            {"field": "days_since_played", "op": ">", "value": 100},
        ],
    }
    songs = [
        song(1, plays=5, days_since_played=200.0),
        song(2, plays=9, days_since_played=200.0),
        song(3, plays=9, days_since_played=1.0),
        song(4, plays=9),
    ]
    [result] = recipe.build(make(rule), songs, True)
    assert [s.key for s in result.songs] == ["k2", "k1"]
    assert recipe.build(make(rule), songs, has_history=False) == []


def test_default_recipe_is_valid():
    assert recipe.load().name == "Default"


@pytest.mark.parametrize(
    "bad",
    [
        {"kind": "top", "key": "t", "bands": [500, 100]},
        {"kind": "top", "key": "t", "bands": [20_000]},
        {"kind": "filter", "key": "f", "name": "F", "where": []},
        {"kind": "filter", "key": "f", "name": "F", "sort": "__class__",
         "where": [{"field": "plays", "op": ">", "value": 1}]},
    ],
)  # fmt: skip
def test_bad_recipes_are_refused(bad):
    with pytest.raises(ValidationError):
        make(bad)
