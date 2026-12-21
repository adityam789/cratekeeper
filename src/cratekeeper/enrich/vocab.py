"""The genre vocabulary, and how detailed genres roll up into broad ones."""

import re
from functools import cache
from pathlib import Path

# First match wins, so the order settles overlaps: "pop rap" is Hip-Hop,
# "bass house" is House, "pop rock" is Rock and "synth-pop" is Pop.
FAMILIES: list[tuple[str, str]] = [
    ("Hip-Hop", r"hip hop|\brap\b|trap|drill|grime|boom bap|crunk|phonk"),
    ("R&B & Soul", r"r&b|soul|funk|new jack swing|motown|quiet storm"),
    ("Desi", r"bollywood|filmi|bhangra|punjabi|desi|indian|carnatic|hindustani|qawwali|ghazal"),
    ("Latin", r"reggaeton|latin|salsa|bachata|cumbia|dembow|corrido|banda|bossa nova|samba"),
    ("Afro & Caribbean", r"afro|amapiano|dancehall|reggae|soca|kizomba|highlife"),
    ("House", r"house"),
    ("Techno & Trance", r"techno|trance"),
    ("Bass & Drum and Bass", r"dubstep|bass|drum and bass|jungle|breakbeat|breaks|riddim"),
    ("Rock", r"rock|punk|metal|grunge|emo|shoegaze|post-hardcore|britpop"),
    ("Pop", r"pop"),
    (
        "Electronic & Dance",
        r"edm|electro|electronic|dance|disco|synth|idm|ambient|downtempo|chillwave|garage"
        r"|hardstyle|lo-fi|vaporwave|club",
    ),
    ("Country & Folk", r"country|folk|bluegrass|americana|singer-songwriter"),
    ("Jazz & Blues", r"jazz|blues|swing|bebop"),
    ("Classical & Score", r"classical|orchestral|soundtrack|score|opera|choral|chamber"),
]
# Genres as broad as a family. Style playlists skip them to avoid repeating Genre ones.
GENERIC = {
    "pop", "rock", "hip hop", "rap", "house", "electronic", "electronica", "dance", "edm",
    "r&b", "soul", "funk", "techno", "trance", "country", "folk", "jazz", "blues", "latin",
    "metal", "punk", "classical", "reggae", "indian", "club", "electro",
}  # fmt: skip
_UPPER = {"edm", "idm", "uk", "us", "dnb", "ebm", "r&b"}
_COMPILED = [(name, re.compile(pattern)) for name, pattern in FAMILIES]


# Families about where music comes from rather than its style. A song keeps one of
# these even when style genres outscore it ("dance-pop" and "filmi" both hold).
SCENES = {"Desi", "Latin", "Afro & Caribbean"}
EXTRA = ["soundtrack"]  # useful names missing from MusicBrainz's list
# Deezer's broad genre names. None means too vague to use.
DEEZER = {
    "electro": "electronic", "films/games": None, "film scores": "soundtrack",
    "rap/hip hop": "hip hop", "bollywood": "filmi", "indian music": "indian pop",
    "techno/house": "house", "international pop": "pop", "asian music": None,
    "singer & songwriter": "singer-songwriter", "indie rock/rock pop": "indie rock",
    "electro pop/electro rock": "electropop", "alternative": None, "latin music": "latin",
    "soul & funk": "soul", "african music": "afrobeats", "dancehall/ragga": "dancehall",
    "kids": None, "brazilian music": "mpb", "electro hip hop": "hip hop",
    "chill out/trip-hop/lounge": "downtempo",
}  # fmt: skip


def _squash(name: str) -> str:
    return re.sub(r"[\s\-_]+", "", name.casefold())


@cache
def _vocabulary() -> dict[str, str]:
    path = Path(__file__).with_name("genres.txt")
    names = [line for line in path.read_text(encoding="utf-8").splitlines() if line[:1] != "#"]
    return {_squash(name): name for name in [*names, *EXTRA] if name}


def canonical(name: str) -> str | None:
    """The MusicBrainz name for a genre, or None if it is not a genre at all."""
    return _vocabulary().get(_squash(name))


def from_deezer(name: str) -> str | None:
    key = name.strip().casefold()
    if key in DEEZER:
        return DEEZER[key]
    return canonical(key)


def display(genre: str) -> str:
    """'edm' -> 'EDM', 'pop rap' -> 'Pop Rap', 'dance-pop' -> 'Dance-Pop'."""
    words = re.split(r"([ -])", genre)
    return "".join(w.upper() if w in _UPPER else w[:1].upper() + w[1:] for w in words)


def family(genre: str) -> str | None:
    return next((name for name, pattern in _COMPILED if pattern.search(genre)), None)
