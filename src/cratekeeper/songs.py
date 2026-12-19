"""Decides when two Spotify tracks are the same song.

A song often has several track IDs (single, album, remaster). Plays have to be
added up across them, and a playlist should not contain the song twice.
"""

import re
import unicodedata

# Dropped: wording that marks a re-release. Kept: "Live", "Remix", "Acoustic"
# and so on, because those are different recordings.
_FEAT = re.compile(r"[\(\[]\s*(feat|ft|featuring|with)\b\.?[^\)\]]*[\)\]]", re.I)
_REISSUE = re.compile(
    r"\s+-\s+(\d{4}\s+)?(digital(ly)?\s+)?(remaster(ed)?|mono|stereo)(\s+version)?(\s+\d{4})?\s*$"
    r"|[\(\[]\s*(\d{4}\s+)?(digital(ly)?\s+)?remaster(ed)?(\s+version)?(\s+\d{4})?\s*[\)\]]",
    re.I,
)


def _normalise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(re.findall(r"\w+", text)) or text.strip()


def song_key(artist: str, title: str) -> str:
    bare = _REISSUE.sub("", _FEAT.sub("", title))
    return f"{_normalise(artist)}|{_normalise(bare)}"
