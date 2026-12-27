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
        self.deezer = {}  # isrc -> album genre names
        self.previews = {}  # isrc -> values ReccoBeats computes from the preview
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
        if host == "api.reccobeats.com" and request.method == "POST":
            isrc = request.content.split(b"preview-of-")[1][:2].decode()
            return httpx.Response(200, json=self.previews[isrc] | {"liveness": 0.1})
        if host.endswith("dzcdn.net"):
            return httpx.Response(200, content=b"preview-of-" + request.url.path[1:].encode())
        if host == "api.reccobeats.com":
            rows = [
                {"href": f"https://open.spotify.com/track/{i}", **self.rb[i]}
                for i in q["ids"].split(",") if i in self.rb
            ]  # fmt: skip
            return httpx.Response(200, json={"content": rows})
        if host == "api.deezer.com":
            parts = request.url.path.split("/")
            if parts[1] == "track":
                isrc = parts[2].removeprefix("isrc:")
                body = {"album": {"id": isrc}} if self.deezer.get(isrc) else {}
                if isrc in self.previews:
                    body["preview"] = f"https://cdnt-preview.dzcdn.net/{isrc}"
                return httpx.Response(200, json=body or {"error": {}})
            return httpx.Response(
                200, json={"genres": {"data": [{"name": n} for n in self.deezer[parts[2]]]}}
            )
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
    found = tags.load(conn)
    assert found.genres == {"I1": ["synth-pop"], "I2": ["trap"]}
    assert found.genre_source == {"I1": "song", "I2": "song"}
    assert set(found.features) == {"I1", "I3"}
    web.calls.clear()
    pipeline.run(conn, client)
    assert web.calls == []


def test_wikipedia_fills_only_untagged_songs(conn):
    web = FakeWeb()
    add_tracks(conn, (1, "Tagged", "A"), (2, "Lost Song", "Obscure Band"))
    web.mb = {"I1": [("m1", "a1", [("rock", 2)])]}
    web.wiki = {"Lost Song": "{{Infobox song\n| genre = [[Afrobeats]]\n}}"}
    pipeline.run(conn, web.client(), use_wikipedia=True)
    found = tags.load(conn)
    assert found.genres["I2"] == ["afrobeats"] and found.genre_source["I2"] == "song"
    assert web.calls.count("en.wikipedia.org") == 2
    assert "api.deezer.com" in web.calls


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
    found = tags.load(conn)
    assert found.genre_source["I12"] == "artist" and found.genres["I12"][0] == "house"


def test_display_names():
    assert [vocab.display(g) for g in ("edm", "pop rap", "dance-pop", "r&b")] == [
        "EDM",
        "Pop Rap",
        "Dance-Pop",
        "R&B",
    ]


def test_every_deezer_name_maps_to_a_known_genre():
    for name, genre in vocab.DEEZER.items():
        assert genre is None or vocab.canonical(genre) == genre, name


def test_deezer_fills_genres_and_catches_bollywood(conn):
    web = FakeWeb()
    add_tracks(conn, (1, "Film Song", "Singer"), (2, "Club Song", "DJ"))
    web.mb = {"I1": [("m1", "a1", [("dance-pop", 4), ("electronic", 3)])]}
    web.deezer = {"I1": ["Bollywood", "Dance"], "I2": ["Films/Games", "Rap/Hip Hop"]}
    pipeline.run(conn, web.client())
    found = tags.load(conn)
    assert "filmi" in found.genres["I1"] and found.genres["I1"][0] == "dance-pop"
    assert found.genres["I2"] == ["hip hop"]


def test_broad_genres_give_way_to_specific_ones():
    assert tags._top({"pop": 5.0, "dance-pop": 4.0, "electropop": 3.0}) == [
        "dance-pop",
        "electropop",
    ]
    assert tags._top({"pop": 5.0, "ballad": 1.0}) == ["pop"]


def test_gaps_are_filled_from_the_same_artist_then_from_sound(conn):
    add_tracks(conn, *[(n, f"S{n}", "Known" if n < 7 else f"Other{n}") for n in range(9)])
    tag = "INSERT INTO genre_tags VALUES (?, ?, 'recording', 3)"
    feat = "INSERT INTO features VALUES (?, ?, ?, 0.5, 0.1, 0, 0.05, 120, -6)"
    for n in range(6):
        conn.execute(tag, (f"I{n}", "trap"))
        conn.execute(feat, (f"I{n}", 0.8, 0.3))
    conn.execute(feat, ("I7", 0.82, 0.31))  # sounds like trap, nothing else known
    found = tags.load(conn)
    assert (found.genres["I6"], found.genre_source["I6"]) == (["trap"], "same artist")
    assert (found.genres["I7"], found.genre_source["I7"]) == (["trap"], "sound")
    assert found.estimated == {"I6": True} and found.features["I6"]["energy"] == pytest.approx(
        0.8, abs=0.01
    )
    assert "I8" not in found.genres


def test_broad_only_songs_get_a_specific_genre_of_the_same_family(conn):
    add_tracks(conn, *[(n, f"S{n}", "Star" if n in (0, 1, 7) else f"A{n}") for n in range(9)])
    tag = "INSERT INTO genre_tags VALUES (?, ?, 'recording', 3)"
    feat = "INSERT INTO features VALUES (?, ?, ?, 0.5, 0.1, 0, 0.05, 120, -6)"
    for n in range(7):
        conn.execute(tag, (f"I{n}", "synth-pop"))
        conn.execute(feat, (f"I{n}", 0.7, 0.8))
    conn.execute(tag, ("I7", "pop"))  # Star's other songs are synth-pop
    conn.execute(tag, ("I8", "pop"))  # unknown artist, but sounds like synth-pop
    conn.execute(feat, ("I8", 0.7, 0.75))
    found = tags.load(conn)
    assert found.genres["I7"] == ["synth-pop", "pop"] and found.refined["I7"] == "same artist"
    assert found.genres["I8"] == ["synth-pop", "pop"] and found.refined["I8"] == "sound"


def test_songs_without_values_get_them_from_their_preview(conn):
    web = FakeWeb()
    add_tracks(conn, (1, "Measured", "A"), (2, "Unknown", "B"), (3, "No preview", "C"))
    web.rb = {"t1": feats(0.8, 0.7)}
    web.previews = {"I1": feats(0, 0), "I2": feats(0.3, 0.9)}
    client = web.client()
    pipeline.run(conn, client)
    found = tags.load(conn)
    assert found.features["I1"]["energy"] == 0.8  # measured values are never replaced
    assert found.features["I2"]["valence"] == 0.9 and found.analysed == {"I2": True}
    assert "I3" not in found.features
    web.calls.clear()
    pipeline.run(conn, client)
    assert web.calls == []  # each preview is analysed once; misses retried after 30 days
