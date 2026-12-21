"""A sample of songs for the user to check by hand, and the score from their answers."""

import csv
import random
from collections import Counter
from pathlib import Path

from .library import Song
from .recipe import Wanted

COLUMNS = ["song", "artist", "genres", "broad", "genre source", "moods",
           "genre right? (y/n)", "mood right? (y/n)", "notes"]  # fmt: skip
SAMPLE = 100


def write(path: Path, songs: list[Song], wanted: list[Wanted], seed: int = 1) -> int:
    moods: dict[str, list[str]] = {}
    for playlist in wanted:
        if playlist.key.startswith("mood-"):
            for song in playlist.songs:
                moods.setdefault(song.key, []).append(playlist.name.split("·")[-1].strip())
    sample = random.Random(seed).sample(songs, min(SAMPLE, len(songs)))
    with path.open("w", newline="", encoding="utf-8") as f:
        out = csv.writer(f)
        out.writerow(COLUMNS)
        for s in sorted(sample, key=lambda s: (s.artist.casefold(), s.name.casefold())):
            out.writerow([
                s.name, s.artist, ", ".join(s.genres), ", ".join(s.families),
                s.genre_source or "none", ", ".join(moods.get(s.key, [])) or "none", "", "", "",
            ])  # fmt: skip
    return len(sample)


def score(path: Path) -> dict[str, tuple[int, int]]:
    """Right answers and answers given, for genre and mood, overall and by genre source."""
    totals: dict[str, Counter[str]] = {}
    with path.open(newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            for column, label in (("genre right? (y/n)", "genre"), ("mood right? (y/n)", "mood")):
                answer = (row.get(column) or "").strip().lower()[:1]
                if answer not in ("y", "n"):
                    continue
                for group in (label, f"{label} from {row.get('genre source', 'none')}"):
                    if label == "mood" and group != label:
                        continue
                    totals.setdefault(group, Counter())["right" if answer == "y" else "wrong"] += 1
    return {g: (c["right"], c["right"] + c["wrong"]) for g, c in totals.items()}
