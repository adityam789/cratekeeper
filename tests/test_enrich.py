import httpx
import pytest

from cratekeeper import tags
from cratekeeper.enrich import pipeline, sources, vocab
from cratekeeper.enrich.http import Polite, SourceError


class FakeWeb:
    """Answers like the public sources do, for a small set of songs."""

    def __init__(self):
        self.mb = {}  # isrc -> list of (mbid, artist, [(tag, count)])
        self.lb = {}  # mbid -> {level: [(tag, count)]}
        self.rb = {}  # track id -> features
        self.wiki = {}  # page title -> wikitext
        self.calls = []
        self.fail = []

    def handle(self, request):
        host, q = request.url.host, request.url.params
        self.calls.append(host)
        if self.fail:
            return self.fail.pop(0)
        if host == "musicbrainz.org":
            wanted = [part.split(":")[1] for part in q["query"].split(" OR ")]
            recs = [
                {"id": mbid, "isrcs": [isrc], "artist-credit": [{"artist": {"id": artist}}],
                 "tags": [{"name": t, "count": c} for t, c in tags_]}
                for isrc in wanted for mbid, artist, tags_ in self.mb.get(isrc, [])
            ]  # fmt: skip
            return httpx.Response(200, json={"recordings": recs})
        if host == "api.listenbrainz.org":
            mbids = q["recording_mbids"].split(",")
            body = {
                m: {"tag": {lvl: [{"tag": t, "count": c} for t, c in ts] for lvl, ts in levels.items()}}
                for m in mbids if (levels := self.lb.get(m))
            }  # fmt: skip
            return httpx.Response(200, json=body)
        if host == "api.reccobeats.com":
            rows = [
                {"href": f"https://open.spotify.com/track/{i}", **self.rb[i]}
                for i in q["ids"].split(",") if i in self.rb
            ]  # fmt: skip
            return httpx.Response(200, json={"content": rows})
        if q.get("list") == "search":
            hits = [{"title": t} for t in self.wiki if t.casefold() in q["srsearch"].casefold()]
            return httpx.Response(200, json={"query": {"search": hits}})
        return httpx.Response(200, json={"parse": {"wikitext": {"*": self.wiki[q["page"]]}}})

    def client(self):
        self.slept = []
        return Polite(
            httpx.Client(transport=httpx.MockTransport(self.handle)), sleep=self.slept.append
        )


def feats(energy, valence, dance=0.5):
    return dict(energy=energy, valence=valence, danceability=dance, acousticness=0.1,
                instrumentalness=0.0, speechiness=0.05, tempo=120.0, loudness=-6.0)  # fmt: skip


def add_tracks(conn, *rows):
    for n, name, artist in rows:
        conn.execute(
            "INSERT INTO tracks VALUES (?, ?, ?, ?, 2020, 1000, ?, 9e12)",
            (f"t{n}", f"k{n}", name, artist, f"I{n}"),
        )


def test_vocabulary_and_families():
    assert vocab.canonical("Hip-Hop") == "hip hop"
    assert vocab.canonical("Synthpop") == "synth-pop"
    assert vocab.canonical("gradually watermelon") is None
    expected = {"pop rap": "Hip-Hop", "bass house": "House", "pop rock": "Rock",
                "synth-pop": "Pop", "alternative r&b": "R&B & Soul", "dubstep": "Bass & Drum and Bass",
                "progressive house": "House", "ballad": None}  # fmt: skip
    assert {g: vocab.family(g) for g in expected} == expected


def test_infobox_parsing_strips_references_and_links():
    text = """{{Infobox song
| name = X
| genre = {{hlist|[[Synth-pop]]<ref>{{cite web|url=a|title=b}}</ref>|[[New wave music|New wave]]}}
| length = 3:20
}}"""
    assert sources.infobox_genres(text) == ("song", ["Synth-pop", "New wave"])
    bullets = "{{Infobox musical artist\n| genre = \n* [[Pop music|Pop]]\n* [[Dance music|dance]]<ref name=x/>\n}}"
    assert sources.infobox_genres(bullets) == ("musical artist", ["Pop", "dance"])


def test_pipeline_tags_songs_and_resumes(conn):
    web = FakeWeb()
    add_tracks(conn, (1, "Song One", "A"), (2, "Song Two", "B"), (3, "Song Three", "C"))
    web.mb = {"I1": [("m1", "a1", [("synth-pop", 3), ("sillyname", 9)])], "I2": [("m2", "a2", [])]}
    web.lb = {"m2": {"artist": [("hip hop", 5)], "release_group": [("trap", 2)]}}
    web.rb = {"t1": feats(0.8, 0.7), "t3": feats(0.2, 0.2)}
    client = web.client()
    web.fail = [httpx.Response(503, headers={"Retry-After": "3"})]
    pipeline.run(conn, client)
    assert 3 in web.slept
    genres, features, source = tags.load(conn)
    assert genres == {"I1": ["synth-pop"], "I2": ["trap", "hip hop"]}
    assert source == {"I1": "song", "I2": "song"}
    assert set(features) == {"I1", "I3"}
    web.calls.clear()
    pipeline.run(conn, client)
    assert web.calls == []


def test_wikipedia_fills_only_untagged_songs(conn):
    web = FakeWeb()
    add_tracks(conn, (1, "Tagged", "A"), (2, "Lost Song", "Obscure Band"))
    web.mb = {"I1": [("m1", "a1", [("rock", 2)])]}
    web.wiki = {"Lost Song": "{{Infobox song\n| genre = [[Afrobeats]]\n}}"}
    pipeline.run(conn, web.client(), use_wikipedia=True)
    genres, _, source = tags.load(conn)
    assert genres["I2"] == ["afrobeats"] and source["I2"] == "song"
    assert web.calls.count("en.wikipedia.org") == 2


def test_a_source_that_never_answers_stops_with_a_clear_error(conn):
    web = FakeWeb()
    add_tracks(conn, (1, "x", "y"))
    web.fail = [httpx.Response(503)] * 10
    with pytest.raises(SourceError):
        pipeline.run(conn, web.client())
    assert conn.execute("SELECT count(*) FROM lookups").fetchone()[0] == 0


def test_artist_tags_are_ranked_by_how_the_song_sounds(conn):
    rows = [(n, f"S{n}", "x") for n in range(13)]
    add_tracks(conn, *rows)
    tag = "INSERT INTO genre_tags VALUES (?, ?, ?, ?)"
    feat = "INSERT INTO features VALUES (?, ?, ?, ?, 0, 0, 0, 120, -6)"
    for n in range(6):  # confidently tagged: loud house and quiet soul
        conn.execute(tag, (f"I{n}", "house", "recording", 3))
        conn.execute(feat, (f"I{n}", 0.9, 0.6, 0.8))
        conn.execute(tag, (f"I{n + 6}", "soul", "recording", 3))
        conn.execute(feat, (f"I{n + 6}", 0.2, 0.3, 0.3))
    # An artist tagged soul (more votes) and house, on a song that sounds like house.
    conn.execute(tag, ("I12", "soul", "artist", 9))
    conn.execute(tag, ("I12", "house", "artist", 6))
    conn.execute(feat, ("I12", 0.9, 0.6, 0.8))
    genres, _, source = tags.load(conn)
    assert source["I12"] == "artist" and genres["I12"][0] == "house"


def test_display_names():
    assert [vocab.display(g) for g in ("edm", "pop rap", "dance-pop", "r&b")] == [
        "EDM",
        "Pop Rap",
        "Dance-Pop",
        "R&B",
    ]
