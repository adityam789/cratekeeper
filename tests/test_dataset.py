import json

import httpx
import numpy as np
import pytest

from cratekeeper.dataset import open as open_data
from cratekeeper.enrich.http import Polite

pytest.importorskip("pyarrow")


class FakeOpenWeb:
    """ListenBrainz, MusicBrainz, Deezer and ReccoBeats for a few recordings."""

    def __init__(self, n):
        self.n = n
        self.hosts = []

    def handle(self, request):
        host, q = request.url.host, request.url.params
        self.hosts.append(host)
        if host == "api.listenbrainz.org" and "stats" in request.url.path:
            start, count = int(q["offset"]), int(q["count"])
            recs = [
                {"recording_mbid": f"m{i}", "listen_count": 100 - i}
                for i in range(start, min(start + count, self.n))
            ]
            return httpx.Response(200, json={"payload": {"recordings": recs}})
        if host == "musicbrainz.org":
            ids = [part.split(":")[1] for part in q["query"].split(" OR ")]
            recs = [
                {
                    "id": m,
                    "isrcs": [] if m == "m3" else [f"I{m}"],
                    "title": "t",
                    "first-release-date": "2001-05-01",
                    "artist-credit": [{"name": "a", "artist": {"id": f"artist-{m}"}}],
                    "tags": [{"name": "house", "count": 2}, {"name": "rock", "count": -1}],
                }
                for m in ids
            ]
            return httpx.Response(200, json={"recordings": recs})
        if host == "api.listenbrainz.org":
            ids = q["recording_mbids"].split(",")
            return httpx.Response(
                200, json={m: {"tag": {"artist": [{"tag": "electronic", "count": 5}]}} for m in ids}
            )
        if host == "api.deezer.com":
            if request.url.path.endswith("Im4"):
                return httpx.Response(200, json={"error": {"code": 800}})
            return httpx.Response(
                200, json={"preview": "https://cdnt-preview.dzcdn.net/x.mp3", "bpm": 124}
            )
        if host.endswith("dzcdn.net"):
            return httpx.Response(200, content=b"mp3")
        if host == "api.reccobeats.com":
            return httpx.Response(200, json={k: 0.5 for k in open_data.LABELS})
        raise AssertionError(host)


class Embedder:
    def embed(self, samples):
        return np.ones(8, np.float32)


def test_builds_resumes_and_writes_artist_disjoint_splits(tmp_path, monkeypatch):
    import pyarrow.parquet as pq

    monkeypatch.setattr(open_data, "decode", lambda data: np.zeros(4, np.float32))
    fake = FakeOpenWeb(30)
    web = Polite(httpx.Client(transport=httpx.MockTransport(fake.handle)), sleep=lambda _: None)
    db = open_data.build(tmp_path / "cache.db", web, Embedder(), 12, lambda *_: None)
    assert db.execute("SELECT count(*) FROM seed").fetchone()[0] == 12  # stops at the size
    fake.hosts.clear()
    open_data.build(tmp_path / "cache.db", web, Embedder(), 12, lambda *_: None)
    assert fake.hosts == []  # nothing is fetched twice
    counts = open_data.export(db, tmp_path / "data", 12)
    assert sum(counts.values()) == 10  # m3 has no ISRC, m4 has no preview
    stats = json.loads((tmp_path / "data" / "stats.json").read_text())
    assert stats["with_mood_labels"] == 10
    rows = [
        r for s in counts for r in pq.read_table(tmp_path / "data" / f"{s}.parquet").to_pylist()
    ]
    first = next(r for r in rows if r["mbid"] == "m0")
    assert first["genres"][0] == "house" and "rock" not in first["genres"]  # downvoted
    assert first["deezer_bpm"] == 124 and first["rb_energy"] == 0.5 and len(first["clap"]) == 8
    assert first["year"] == 2001
    for split in counts:
        artists = {
            r["artist_mbid"]
            for r in pq.read_table(tmp_path / "data" / f"{split}.parquet").to_pylist()
        }
        others = {r["artist_mbid"] for r in rows} - artists
        assert all(open_data.split(a, "") == split for a in artists) and not artists & others
