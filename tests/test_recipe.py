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


def test_genre_playlists_need_enough_songs_and_allow_overlap():
    songs = [
        song(n, top_rank=n, genres=["trap", "hip hop"], families=["Hip-Hop"]) for n in range(30)
    ]
    songs += [song(100, genres=["polka"], families=[])]
    rule = {"kind": "genres", "key": "style", "level": "genre", "min_songs": 25,
            "name": "Style · {genre}"}  # fmt: skip
    built = recipe.build(make(rule), songs, False)
    assert [(w.key, w.name, len(w.songs)) for w in built] == [
        ("style:trap", "Style · Trap", 30),
    ]


def test_moods_and_genres_combine_in_one_filter():
    rule = {"kind": "filter", "key": "f", "name": "F", "sort": "top_rank",
            "where": [{"field": "family", "has": "house"}, {"field": "energy", "op": ">=", "value": 0.8}]}  # fmt: skip
    songs = [
        song(1, top_rank=2, families=["House"], energy=0.9),
        song(2, top_rank=1, families=["House"], energy=0.5),
        song(3, top_rank=3, families=["Pop"], energy=0.9),
        song(4, families=["House"], energy=0.95),
    ]
    [result] = recipe.build(make(rule), songs, False)
    assert [s.key for s in result.songs] == ["k1", "k4"]


def test_every_song_with_mood_data_gets_a_mood():
    rule = {"kind": "moods", "key": "mood", "moods": {
        "Calm": [{"field": "energy", "op": "<=", "value": 0.3}],
        "Loud": [{"field": "energy", "op": ">=", "value": 0.8}, {"field": "tempo", "op": ">=", "value": 120}],
    }}  # fmt: skip
    songs = [song(1, energy=0.2, tempo=90.0), song(2, energy=0.9, tempo=125.0),
             song(3, energy=0.45, tempo=100.0), song(4, energy=0.75, tempo=128.0), song(5)]  # fmt: skip
    built = {w.name: [s.key for s in w.songs] for w in recipe.build(make(rule), songs, False)}
    assert built == {"Mood · Calm": ["k1", "k3"], "Mood · Loud": ["k2", "k4"]}


def test_decades_group_by_release_year_and_skip_small_ones():
    songs = [song(n) for n in range(30)] + [song(100 + n) for n in range(5)]
    for s in songs[30:]:
        s.release_year = 1994
    songs.append(song(200))
    songs[-1].release_year = None
    wanted = recipe.build(make({"kind": "decades", "key": "era", "min_songs": 5}), songs, True)
    assert [(w.key, w.name, len(w.songs)) for w in wanted] == [
        ("era:1990s", "Era · 1990s", 5),
        ("era:2020s", "Era · 2020s", 30),
    ]
