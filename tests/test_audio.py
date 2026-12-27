import time

import httpx
import numpy as np
import pytest

from cratekeeper import tags
from cratekeeper.audio import model, pipeline
from cratekeeper.audio.fingerprint import AudioSetupError
from cratekeeper.enrich.http import Polite

DIM = 16


def add_track(conn, isrc, artist="A"):
    conn.execute(
        "INSERT INTO tracks VALUES (?, ?, ?, ?, 2020, 200000, ?, ?)",
        (f"id-{isrc}", f"{artist}|{isrc}", isrc, artist, isrc, time.time()),
    )


class FakeDeezer:
    def __init__(self, previews):
        self.previews = previews  # isrc -> bpm, for songs that have a preview
        self.calls = []

    def handle(self, request):
        self.calls.append(request.url.host)
        if request.url.host == "api.deezer.com":
            isrc = request.url.path.split(":")[1]
            if isrc not in self.previews:
                return httpx.Response(200, json={"error": {"code": 800}})
            url = f"https://cdnt-preview.dzcdn.net/p/{isrc}.mp3"
            return httpx.Response(200, json={"preview": url, "bpm": self.previews[isrc]})
        return httpx.Response(200, content=request.url.path.encode())


class FakeEmbedder:
    name = "fake"

    def embed(self, samples):
        rng = np.random.default_rng(abs(hash(samples.tobytes())) % 2**32)
        return rng.normal(size=DIM).astype(np.float32)


def web_for(fake):
    return Polite(httpx.Client(transport=httpx.MockTransport(fake.handle)), sleep=lambda _: None)


@pytest.fixture
def no_ffmpeg(monkeypatch):
    monkeypatch.setattr(pipeline, "decode", lambda data: np.frombuffer(data.ljust(8), np.uint8))


def test_fingerprints_once_and_records_songs_without_a_preview(conn, no_ffmpeg):
    for isrc in ("A1", "A2", "A3"):
        add_track(conn, isrc)
    fake = FakeDeezer({"A1": 120.0, "A2": 0})
    assert pipeline.run(conn, web_for(fake), FakeEmbedder()) == 2
    rows = {r["isrc"]: r["bpm"] for r in conn.execute("SELECT isrc, bpm FROM audio")}
    assert rows == {"A1": 120.0, "A2": None}
    misses = conn.execute("SELECT isrc FROM lookups WHERE source = 'audio' AND NOT found")
    assert [r[0] for r in misses] == ["A3"]
    fake.calls.clear()
    assert pipeline.run(conn, web_for(fake), FakeEmbedder()) == 0
    assert fake.calls == []  # nothing is fetched twice


def test_missing_tools_stop_the_run_without_marking_songs(conn, monkeypatch):
    add_track(conn, "A1")

    def broken(data):
        raise AudioSetupError("ffmpeg is needed")

    monkeypatch.setattr(pipeline, "decode", broken)
    with pytest.raises(AudioSetupError):
        pipeline.run(conn, web_for(FakeDeezer({"A1": 0})), FakeEmbedder())
    assert conn.execute("SELECT count(*) FROM lookups").fetchone()[0] == 0


def store(conn, isrc, vector, bpm=None):
    conn.execute(
        "INSERT INTO audio VALUES (?, 'fake', ?, ?, 0)",
        (isrc, np.asarray(vector, np.float32).tobytes(), bpm),
    )


def linear_library(conn, n=160, seed=0):
    """Songs whose mood values are a linear function of their fingerprint."""
    rng = np.random.default_rng(seed)
    mix = rng.normal(size=(DIM, len(model.TARGETS)))
    measured = {}
    for i in range(n):
        v = rng.normal(size=DIM)
        v /= np.linalg.norm(v)
        y = 1 / (1 + np.exp(-(v @ mix)))  # squashed into 0..1
        values = dict(zip(model.TARGETS, y, strict=True))
        values["tempo"] = 90 + 60 * values["tempo"]
        isrc = f"S{i:03}"
        store(conn, isrc, v)
        measured[isrc] = values
    return measured


def test_mood_predictions_are_checked_on_held_out_songs_before_use(conn):
    measured = linear_library(conn)
    store(conn, "NEW", np.ones(DIM) / 4, bpm=128.0)
    emb = model.load(conn)
    report = model.evaluate(emb, measured)
    assert report.songs == 160 and report.usable
    assert min(report.r2[t] for t in model.GATED) > 0.8
    assert set(report.held_out) == set(measured)  # every score is out of fold
    predicted = model.predict_missing(emb, measured, report)
    assert list(predicted) == ["NEW"]
    assert predicted["NEW"]["tempo"] == 128.0  # Deezer's BPM beats a prediction
    assert all(0 <= predicted["NEW"][t] <= 1 for t in model.GATED)


def test_poor_predictions_are_not_used(conn):
    rng = np.random.default_rng(1)
    measured = {}
    for i in range(150):
        store(conn, f"S{i}", rng.normal(size=DIM))
        measured[f"S{i}"] = {t: float(rng.random()) for t in model.TARGETS}
    store(conn, "NEW", rng.normal(size=DIM))
    emb = model.load(conn)
    report = model.evaluate(emb, measured)
    assert not report.usable
    assert model.predict_missing(emb, measured, report) == {}


def test_untagged_songs_take_genres_from_similar_sounding_songs(conn):
    base = {"house": np.eye(DIM)[0], "filmi": np.eye(DIM)[1]}
    tagged = {}
    for genre, v in base.items():
        for i in range(12):
            isrc = f"{genre}{i}"
            store(conn, isrc, v + 0.05 * np.random.default_rng(i).normal(size=DIM))
            tagged[isrc] = [genre]
    store(conn, "Q", base["filmi"] + 0.01)
    found = model.nearest_genres(model.load(conn), tagged, ["Q"], tags._top)
    assert found == {"Q": ["filmi"]}


def test_tags_fill_mood_values_and_genres_from_audio(conn):
    measured = linear_library(conn)
    for isrc, values in measured.items():
        add_track(conn, isrc)
        conn.execute(
            "INSERT INTO features (isrc, energy, valence, danceability, acousticness, "
            "instrumentalness, speechiness, tempo) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (isrc, *[values[t] for t in model.TARGETS]),
        )
        conn.execute("INSERT INTO genre_tags VALUES (?, 'house', 'recording', 3)", (isrc,))
    add_track(conn, "NEW", artist="Unknown")
    store(conn, "NEW", np.ones(DIM) / 4)
    found = tags.load(conn)
    assert found.predicted == {"NEW": True}
    assert found.genre_source["NEW"] == "audio" and found.genres["NEW"] == ["house"]
    assert not found.estimated.get("NEW")
