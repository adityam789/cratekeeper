"""An in-memory Spotify that speaks enough HTTP for the tests."""

import json
import time
from urllib.parse import parse_qs

import httpx

from cratekeeper.spotify.auth import Auth, TokenStore
from cratekeeper.spotify.client import Spotify


def track(n, name=None, artist="Artist", **extra):
    return {
        "id": f"t{n}",
        "uri": f"spotify:track:t{n}",
        "type": "track",
        "name": name or f"Song {n}",
        "artists": [{"name": artist}],
        "album": {"release_date": "2020-01-02"},
        "duration_ms": 200_000,
        "external_ids": {"isrc": f"ISRC{n}"},
        **extra,
    }


class FakeSpotify:
    def __init__(self):
        self.liked = []
        self.top = []
        self.recent = []  # {track, played_at}, newest first
        self.playlists = {}  # id -> {name, owner, items (tracks), snapshot_id, listed}
        self.failures = []  # responses to return first, in order
        self.fail_when = None  # (method, path, how many to let through, response)
        self.log = []
        self.sleeps = []

    def add_playlist(self, pid, tracks, owner="me", name="Mix"):
        self.playlists[pid] = {
            "id": pid, "name": name, "owner": {"id": owner}, "items": list(tracks),
            "snapshot_id": f"{pid}-0", "listed": True,
        }  # fmt: skip

    def uris(self, pid):
        return [t["uri"] for t in self.playlists[pid]["items"]]

    def writes(self):
        return [entry for entry in self.log if entry[0] != "GET"]

    def client(self, tmp_path):
        http = httpx.Client(transport=httpx.MockTransport(self.handle))
        store = TokenStore(tmp_path / "token.json")
        store.save({"access_token": "a", "refresh_token": "r", "expires_in": 3600})
        return Spotify(Auth("cid", store, http), http, sleep=self.sleeps.append)

    def handle(self, request):
        path = request.url.path.removeprefix("/v1")
        if request.url.host == "accounts.spotify.com":
            self.log.append(("TOKEN", parse_qs(request.content.decode())))
            return httpx.Response(200, json={"access_token": "b", "expires_in": 3600})
        self.log.append((request.method, path))
        if self.failures:
            return self.failures.pop(0)
        if self.fail_when and self.fail_when[:2] == (request.method, path):
            method, where, allowed, response = self.fail_when
            if allowed == 0:
                return response
            self.fail_when = (method, where, allowed - 1, response)
        return self.route(request, path)

    def route(self, request, path):
        method, q = request.method, request.url.params
        body = json.loads(request.content) if request.content else {}
        if path == "/me":
            return httpx.Response(200, json={"id": "me"})
        if path == "/me/tracks":
            return self.paged(
                q, [{"added_at": "2024-01-01T00:00:00Z", "track": t} for t in self.liked]
            )
        if path == "/me/player/recently-played":
            return httpx.Response(200, json={"items": self.recent[:50]})
        if path == "/me/top/tracks":
            return self.paged(q, self.top)
        if path == "/me/playlists" and method == "GET":
            return self.paged(q, [p for p in self.playlists.values() if p["listed"]], strip=True)
        if path == "/me/playlists":
            pid = f"new{len(self.playlists)}"
            self.add_playlist(pid, [], name=body["name"])
            return httpx.Response(201, json={"id": pid})
        if path == "/me/library" and method == "DELETE":
            self.playlists[q["uris"].rsplit(":", 1)[1]]["listed"] = False
            return httpx.Response(200)
        playlist = self.playlists[path.split("/")[2]]
        if method == "GET":
            return self.paged(q, [{"added_at": None, "item": t} for t in playlist["items"]])
        new = [{"uri": u, "type": "track"} for u in body["uris"]]
        assert len(new) <= 100
        playlist["items"] = new if method == "PUT" else playlist["items"] + new
        playlist["snapshot_id"] = f"s{time.time_ns()}"
        return httpx.Response(200, json={"snapshot_id": playlist["snapshot_id"]})

    def user_edit(self, pid, *tracks):
        """The user adds songs in the app; Spotify gives the playlist a new snapshot."""
        self.playlists[pid]["items"] += list(tracks)
        self.playlists[pid]["snapshot_id"] = f"u{time.time_ns()}"

    @staticmethod
    def paged(q, rows, strip=False):
        offset, limit = int(q["offset"]), int(q["limit"])
        chunk = rows[offset : offset + limit]
        if strip:
            chunk = [{k: v for k, v in row.items() if k != "items"} for row in chunk]
        more = "more" if offset + limit < len(rows) else None
        return httpx.Response(200, json={"items": chunk, "total": len(rows), "next": more})


def rate_limited(seconds=2, reason=None):
    error = {"status": 429, **({"reason": reason} if reason else {})}
    return httpx.Response(429, headers={"Retry-After": str(seconds)}, json={"error": error})
