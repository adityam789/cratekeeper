import json

import httpx
import pytest
from typer.testing import CliRunner

from cratekeeper import ask, cli, recipe
from cratekeeper.library import Song


def song(n, **stats):
    return Song(f"k{n}", f"spotify:track:t{n}", f"S{n}", "A", 2005, 3.0, 10.0, **stats)


def model(answer, status=200, seen=None):
    def handle(request):
        if seen is not None:
            seen.append(json.loads(request.content))
        return httpx.Response(status, json={"message": {"content": json.dumps(answer)}})

    return ask.Model(httpx.Client(transport=httpx.MockTransport(handle)), "m", "localhost:1")


ANSWER = {
    "name": '90s "Bollywood" Heartbreak 💔',
    "genres": ["bollywood", "rap", "not-a-genre"],
    "exclude_genres": ["dubstep"],
    "moods": ["melancholy", "Nope"],
    "numbers": [
        {"field": "release_year", "op": ">=", "value": 1990},
        {"field": "days_since_added", "op": ">=", "value": 0},
        {"field": "energy", "op": "<=", "value": 1},
        {"field": "loudness", "op": ">", "value": 3},
    ],
    "sort": "newest release",
    "limit": 9000,
}


def test_answer_becomes_a_checked_rule():
    seen = []
    draft = ask.ask(model(ANSWER, seen=seen), "sad bollywood from the 90s")
    rule = draft.rule
    assert rule.key == "ask-90s-bollywood-heartbreak"
    assert rule.name == "Mix · 90s Bollywood Heartbreak"
    assert ask.describe(rule) == [
        "Genre is Desi or Hip-Hop",
        "Genre is not Dubstep",
        "Mood is Melancholy",
        "release year >= 1990",
        "Up to 500 songs, newest release first",
    ]
    assert len(draft.notes) == 2  # unknown genre, unreadable limit
    # Only the request and the fixed instructions reach the model.
    [body] = seen
    assert [m["role"] for m in body["messages"]] == ["system", "user"]
    assert body["messages"][1]["content"] == "sad bollywood from the 90s"


def test_empty_rule_is_refused():
    empty = dict(ANSWER, genres=[], exclude_genres=[], moods=[], numbers=[])
    with pytest.raises(ask.AskError, match="did not name"):
        ask.ask(model(empty), "something nice")


@pytest.mark.parametrize("status,message", [(404, "ollama pull m"), (500, "500")])
def test_model_errors_explain_themselves(status, message):
    with pytest.raises(ask.AskError, match=message):
        ask.ask(model({}, status), "chill songs")


def test_missing_ollama_is_explained():
    def down(request):
        raise httpx.ConnectError("refused")

    m = ask.Model(httpx.Client(transport=httpx.MockTransport(down)), "m", "localhost:1")
    with pytest.raises(ask.AskError, match="ollama serve"):
        ask.ask(m, "chill songs")


def test_loosen_drops_sound_limits_until_enough_songs():
    songs = [song(n, energy=n / 20, valence=0.1) for n in range(20)]
    rule = recipe.Filter(
        kind="filter",
        key="ask-x",
        name="x",
        where=[
            recipe.Condition(field="release_year", op="=", value=2005),
            recipe.Condition(field="valence", op=">=", value=0.9),
            recipe.Condition(field="energy", op=">=", value=0.5),
        ],
    )
    loose, notes = ask.loosen(rule, songs, least=10)
    assert [c.field for c in loose.where] == ["release_year", "energy"]
    assert notes == ["Dropped the valence limit, which left too few songs."]


def test_genre_matches_families_and_exclude_inverts():
    s = song(1)
    s.genres, s.families = ["filmi"], ["Desi"]
    assert recipe.HasTag(field="genre", has=["Desi", "trap"]).matches(s)
    assert recipe.HasTag(field="genre", has="filmi").matches(s)
    assert not recipe.HasTag(field="genre", has="Desi", exclude=True).matches(s)


def test_ask_saves_a_request_that_apply_then_builds(monkeypatch, tmp_path, api, spotify):
    from fake_spotify import track

    monkeypatch.setenv("CRATEKEEPER_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(cli, "make_api", lambda: api)
    answer = dict(
        ANSWER,
        genres=[],
        exclude_genres=[],
        moods=[],
        sort="oldest release",
        numbers=[{"field": "minutes", "op": ">=", "value": 1}],
    )
    monkeypatch.setattr(cli, "make_model", lambda: model(answer))
    run = lambda *a, **kw: CliRunner().invoke(cli.app, a, **kw)  # noqa: E731
    spotify.liked = [track(n) for n in range(1, 4)]
    run("sync")

    result = run("ask", "long songs", input="y\n")
    assert "3 of your songs match" in result.output, result.output
    assert "ask-90s-bollywood-heartbreak" in run("requests").output
    run("apply", "--yes")
    names = [p["name"] for p in spotify.playlists.values()]
    assert "Mix · 90s Bollywood Heartbreak" in names

    run("requests", "--forget", "ask-90s-bollywood-heartbreak")
    assert "None yet" in run("requests").output
