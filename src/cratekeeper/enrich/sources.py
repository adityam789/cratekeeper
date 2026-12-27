"""One function per public source. Each returns plain data and stores nothing."""

import re
from dataclasses import dataclass, field
from typing import Any

from .http import Polite

MB = "https://musicbrainz.org/ws/2/recording"
LB = "https://api.listenbrainz.org/1/metadata/recording/"
RB = "https://api.reccobeats.com/v1/audio-features"
WIKI = "https://en.wikipedia.org/w/api.php"
DEEZER = "https://api.deezer.com"
MB_BATCH, LB_BATCH, RB_BATCH = 20, 25, 40
FEATURES = (
    "energy",
    "valence",
    "danceability",
    "acousticness",
    "instrumentalness",
    "speechiness",
    "tempo",
    "loudness",
)


@dataclass
class Recording:
    mbid: str
    artist_mbid: str | None
    tags: list[tuple[str, int]] = field(default_factory=list)


def musicbrainz(web: Polite, isrcs: list[str]) -> dict[str, list[Recording]]:
    """Recordings for each ISRC. An ISRC MusicBrainz doesn't know is absent from the result."""
    query = " OR ".join(f"isrc:{isrc}" for isrc in isrcs)
    data = web.get_json(MB, {"query": query, "limit": 100, "fmt": "json"}) or {}
    wanted = set(isrcs)
    found: dict[str, list[Recording]] = {}
    for rec in data.get("recordings", []):
        credit = rec.get("artist-credit") or [{}]
        recording = Recording(
            rec["id"],
            (credit[0].get("artist") or {}).get("id"),
            [(t["name"], t.get("count", 1)) for t in rec.get("tags", [])],
        )
        for isrc in wanted.intersection(rec.get("isrcs", [])):
            found.setdefault(isrc, []).append(recording)
    return found


def listenbrainz(web: Polite, mbids: list[str]) -> dict[str, dict[str, list[tuple[str, int]]]]:
    """Tags by level ('recording', 'release_group', 'artist') for each recording."""
    data = web.get_json(LB, {"recording_mbids": ",".join(mbids), "inc": "tag"}) or {}
    result = {}
    for mbid, meta in data.items():
        levels = (meta or {}).get("tag") or {}
        result[mbid] = {
            level: [(t["tag"], t.get("count", 1)) for t in tags if "tag" in t]
            for level, tags in levels.items()
            if isinstance(tags, list)
        }
    return result


def reccobeats(web: Polite, track_ids: list[str]) -> dict[str, dict[str, float]]:
    """Audio features for each Spotify track ID that ReccoBeats knows."""
    data = web.get_json(RB, {"ids": ",".join(track_ids)}) or {}
    result = {}
    for row in data.get("content", []):
        track_id = (row.get("href") or "").rsplit("/", 1)[-1]
        if track_id and all(isinstance(row.get(k), int | float) for k in FEATURES):
            result[track_id] = {k: float(row[k]) for k in FEATURES}
    return result


def deezer_album(web: Polite, isrc: str) -> int | None:
    """Deezer's album ID for the track with this ISRC."""
    data = web.get_json(f"{DEEZER}/track/isrc:{isrc}") or {}
    album = data.get("album") if "error" not in data else None
    return album.get("id") if isinstance(album, dict) else None


def deezer_preview(web: Polite, isrc: str) -> tuple[bytes | None, float | None]:
    """The 30-second preview MP3 and Deezer's BPM for the track with this ISRC."""
    data = web.get_json(f"{DEEZER}/track/isrc:{isrc}") or {}
    if "error" in data or not data.get("preview"):
        return None, None
    return web.get_bytes(data["preview"]), float(data.get("bpm") or 0) or None


ANALYSE = "https://api.reccobeats.com/v1/analysis/audio-features"


def analyse_audio(web: Polite, mp3: bytes) -> dict[str, float] | None:
    """Mood values that ReccoBeats computes from the audio itself (at most 30 s used)."""
    answer = web.post_file(ANALYSE, "audioFile", "preview.mp3", mp3)
    if not isinstance(answer, dict) or not isinstance(answer.get("energy"), int | float):
        return None
    return {k: float(answer[k]) for k in answer if isinstance(answer[k], int | float)}


def deezer_genres(web: Polite, album_id: int) -> list[str]:
    data = web.get_json(f"{DEEZER}/album/{album_id}") or {}
    return [g["name"] for g in (data.get("genres") or {}).get("data", []) if "name" in g]


_REF = re.compile(r"<ref[^>]*/>|<ref[^>]*>.*?</ref>|<!--.*?-->", re.S)
_LINK = re.compile(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]")


def infobox_genres(wikitext: str) -> tuple[str, list[str]]:
    """The infobox kind ('song', 'artist', ...) and the genre names it lists."""
    kind = re.search(r"\{\{\s*Infobox\s+([^|\n}]+)", wikitext, re.I)
    match = re.search(r"\|\s*genre\s*=(.*?)(?:\n\s*\||\n\}\})", _REF.sub("", wikitext), re.S)
    if not kind or not match:
        return "", []
    text = _LINK.sub(lambda m: m.group(2) or m.group(1), match.group(1))
    text = re.sub(
        r"\{\{\s*(?:hlist|flatlist|ubl|unbulleted list|plainlist)\s*\|?", "", text, flags=re.I
    )
    names = [part.strip(" *[]{}'\"\t") for part in re.split(r"[|\n,*•]|\{\{|\}\}", text)]
    return kind.group(1).strip().lower(), [n for n in names if n]


def _search(web: Polite, query: str) -> list[str]:
    params = {
        "action": "query",
        "list": "search",
        "srsearch": query,
        "srlimit": 3,
        "format": "json",
    }
    data = web.get_json(WIKI, params) or {}
    return [hit["title"] for hit in data.get("query", {}).get("search", [])]


def _wikitext(web: Polite, title: str) -> str:
    params: dict[str, Any] = {
        "action": "parse", "page": title, "prop": "wikitext", "section": 0,
        "redirects": 1, "format": "json",
    }  # fmt: skip
    data = web.get_json(WIKI, params) or {}
    text: str = data.get("parse", {}).get("wikitext", {}).get("*", "")
    return text


def _same(a: str, b: str) -> bool:
    def squash(s: str) -> str:
        return re.sub(r"\W+|\(.*?\)", "", s.casefold())

    return squash(a) == squash(b) or squash(b).startswith(squash(a))


def wikipedia(web: Polite, title: str, artist: str) -> tuple[str, list[str]]:
    """Genres from the song's Wikipedia page ('song'), else the artist's ('artist')."""
    for hit in _search(web, f'"{title}" {artist} song')[:2]:
        if _same(title, hit):
            kind, genres = infobox_genres(_wikitext(web, hit))
            if genres and kind in ("song", "single"):
                return "song", genres
    for hit in _search(web, f"{artist} musician OR band OR singer")[:2]:
        if _same(artist, hit):
            kind, genres = infobox_genres(_wikitext(web, hit))
            if genres and ("artist" in kind or "musical" in kind):
                return "artist", genres
    return "", []
