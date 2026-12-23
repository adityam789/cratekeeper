import httpx
import pytest
from fake_spotify import track
from fastapi.testclient import TestClient

from cratekeeper import ask, db, sync, web


@pytest.fixture
def setup(tmp_path, api, spotify):
    path = tmp_path / "library.db"
    spotify.liked = [track(n) for n in range(1, 6)]
    sync.sync(db.connect(path), api)

    answer = {
        "name": "Long ones",
        "genres": [],
        "exclude_genres": [],
        "moods": [],
        "numbers": [{"field": "minutes", "op": ">=", "value": 1}],
        "sort": "most played",
        "limit": 50,
    }

    def handle(request):
        import json

        return httpx.Response(200, json={"message": {"content": json.dumps(answer)}})

    deps = web.Deps(
        open_db=lambda: db.connect(path),
        make_api=lambda: api,
        make_model=lambda: ask.Model(
            httpx.Client(transport=httpx.MockTransport(handle)), "m", "x:1"
        ),
        requests_path=lambda: tmp_path / "requests.yaml",
    )
    client = TestClient(web.create_app(deps, 8900), base_url="http://127.0.0.1:8900")
    client.headers["X-Cratekeeper"] = deps.token
    return client, deps


def test_api_needs_the_token_and_a_local_host(setup):
    client, deps = setup
    assert "__TOKEN__" not in client.get("/").text and deps.token in client.get("/").text
    assert client.get("/api/status", headers={"X-Cratekeeper": "wrong"}).status_code == 403
    assert client.get("/api/status", headers={"Host": "evil.example:8900"}).status_code == 403
    assert client.get("/api/status").json()["songs"] == 5


def test_ask_keep_preview_apply_undo(setup, spotify):
    client, _ = setup
    draft = client.post("/api/ask", json={"text": "long songs"}).json()
    assert draft["count"] == 5 and draft["lines"][0] == "minutes >= 1"
    rule = dict(draft["rule"], name="Mix · Renamed")
    assert client.post("/api/requests", json=rule).status_code == 200
    assert client.post("/api/requests", json=dict(rule, key="top")).status_code == 400
    assert [r["name"] for r in client.get("/api/requests").json()] == ["Mix · Renamed"]

    plan = client.post("/api/preview", json={}).json()
    made = [c["name"] for c in plan["changes"] if c["action"] == "create"]
    assert "Mix · Renamed" in made
    assert client.post("/api/apply", json={"plan": plan["plan"]}).json()["updated"] == len(made)
    # A preview is used once; applying it again is refused.
    assert client.post("/api/apply", json={"plan": plan["plan"]}).status_code == 409
    assert "Mix · Renamed" in [p["name"] for p in spotify.playlists.values()]

    assert client.post("/api/undo").json()["reversed"] == len(made)
    assert client.delete(f"/api/requests/{rule['key']}").status_code == 200
    assert client.get("/api/requests").json() == []


def test_library_lists_songs_with_facets(setup):
    client, _ = setup
    data = client.get("/api/songs").json()
    assert len(data["songs"]) == 5 and set(data["songs"][0]) >= {"name", "artist", "moods"}
