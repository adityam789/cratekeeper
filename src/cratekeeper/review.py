"""A sample of songs for the user to check by hand, and the score from their answers."""

import csv
import random
from collections import Counter
from pathlib import Path

from .library import Song
from .recipe import Wanted

COLUMNS = ["song", "artist", "genres", "broad", "genre source", "moods", "mood source",
           "genre right? (y/n)", "mood right? (y/n)", "notes"]  # fmt: skip
SAMPLE = 100


def write(
    path: Path,
    songs: list[Song],
    wanted: list[Wanted],
    seed: int = 1,
    only: set[str] | None = None,
) -> int:
    """Writes a sample; with only, just those song keys (still at most SAMPLE)."""
    moods: dict[str, list[str]] = {}
    for playlist in wanted:
        if playlist.key.startswith("mood-"):
            for song in playlist.songs:
                moods.setdefault(song.key, []).append(playlist.name.split("·")[-1].strip())
    pool = [s for s in songs if only is None or s.key in only]
    sample = random.Random(seed).sample(pool, min(SAMPLE, len(pool)))
    with path.open("w", newline="", encoding="utf-8") as f:
        out = csv.writer(f)
        out.writerow(COLUMNS)
        for s in sorted(sample, key=lambda s: (s.artist.casefold(), s.name.casefold())):
            out.writerow([
                s.name, s.artist, ", ".join(s.genres), ", ".join(s.families),
                f"{s.genre_source or 'none'}{' + ' + s.genre_refined if s.genre_refined else ''}",
                ", ".join(moods.get(s.key, [])) or "none",
                "estimated" if s.mood_estimated else "measured" if s.energy is not None else "none",
                "", "", "",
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
                source = row.get("genre source" if label == "genre" else "mood source") or "none"
                for group in (label, f"{label} from {source}"):
                    totals.setdefault(group, Counter())["right" if answer == "y" else "wrong"] += 1
    return {g: (c["right"], c["right"] + c["wrong"]) for g, c in totals.items()}
