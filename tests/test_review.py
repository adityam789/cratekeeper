import csv

from cratekeeper import review
from cratekeeper.library import Song
from cratekeeper.recipe import Wanted


def test_review_round_trip(tmp_path):
    songs = [Song(f"k{n}", "u", f"S{n}", "A", 2020, 3.0, 1.0, genres=["pop"], families=["Pop"],
                  genre_source="song" if n % 2 else "artist") for n in range(150)]  # fmt: skip
    path = tmp_path / "r.csv"
    assert review.write(path, songs, [Wanted("mood-hype", "Mood · Hype", songs[:75])]) == 100
    rows = list(csv.DictReader(path.open()))
    assert rows[0]["genres"] == "pop" and {r["moods"] for r in rows} <= {"Hype", "none"}
    for i, row in enumerate(rows):
        row["genre right? (y/n)"] = "y" if i % 4 else "n"
        row["mood right? (y/n)"] = "Yes" if i < 10 else ""
    with path.open("w", newline="") as f:
        out = csv.DictWriter(f, review.COLUMNS)
        out.writeheader()
        out.writerows(rows)
    result = review.score(path)
    assert result["genre"] == (75, 100) and result["mood"] == (10, 10)
    assert sum(t for g, (_, t) in result.items() if g.startswith("genre from")) == 100
