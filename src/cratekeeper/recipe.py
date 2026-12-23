"""Recipes: shareable YAML files that say which playlists to build."""

import operator
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .enrich import vocab
from .library import Song

DEFAULT = Path(__file__).parent / "recipes" / "default.yaml"
SPOTIFY_LIMIT = 10_000  # most songs a playlist can hold

NumberField = Literal[
    "plays",
    "starts",
    "skip_rate",
    "days_since_played",
    "days_since_added",
    "release_year",
    "minutes",
    "top_rank",
    "energy",
    "valence",
    "danceability",
    "acousticness",
    "instrumentalness",
    "speechiness",
    "tempo",
]
FROM_HISTORY = {"plays", "starts", "skip_rate", "days_since_played"}
OPS = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge, "=": operator.eq}
Key = Annotated[str, Field(pattern=r"^[a-z0-9-]+$")]


class RecipeError(Exception):
    """The recipe file is missing or invalid."""


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Condition(Strict):
    field: NumberField
    op: Literal["<", "<=", ">", ">=", "="]
    value: float

    def matches(self, song: Song) -> bool:
        actual = getattr(song, self.field)
        return actual is not None and bool(OPS[self.op](actual, self.value))


class HasTag(Strict):
    """Matches songs with a genre, family (broad genre) or mood, e.g. "house".

    "genre" also accepts family names, so one list can mix "trap" and "Desi". A list
    matches any of its names; with exclude, it matches songs that have none of them.
    """

    field: Literal["genre", "family", "mood"]
    has: str | list[str] = Field(min_length=1)
    exclude: bool = False

    @property
    def names(self) -> list[str]:
        return [self.has] if isinstance(self.has, str) else self.has

    def matches(self, song: Song) -> bool:
        values = {
            "genre": [*song.genres, *song.families],
            "family": song.families,
            "mood": song.moods,
        }[self.field]
        have = {v.casefold() for v in values}
        return any(n.casefold() in have for n in self.names) != self.exclude


class Top(Strict):
    """Splits the most played songs into consecutive bands."""

    kind: Literal["top"]
    key: Key
    bands: list[Annotated[int, Field(gt=0)]] = Field(min_length=1)

    @model_validator(mode="after")
    def check(self) -> Self:
        if self.bands != sorted(set(self.bands)):
            raise ValueError("bands must increase")
        edges = [0, *self.bands]
        if any(high - low > SPOTIFY_LIMIT for low, high in zip(edges, self.bands, strict=False)):
            raise ValueError(f"a band can hold at most {SPOTIFY_LIMIT} songs")
        return self


class Filter(Strict):
    """Every song that meets all conditions."""

    kind: Literal["filter"]
    key: Key
    name: str = Field(min_length=1, max_length=100)
    where: list[Condition | HasTag] = Field(min_length=1)
    sort: str = "-plays"
    limit: int = Field(default=500, gt=0, le=SPOTIFY_LIMIT)

    @model_validator(mode="after")
    def check(self) -> Self:
        if self.sort.removeprefix("-") not in NumberField.__args__:  # type: ignore[attr-defined]
            raise ValueError(f"cannot sort by {self.sort}")
        return self

    @property
    def needs_history(self) -> bool:
        return any(c.field in FROM_HISTORY for c in self.where)


class Genres(Strict):
    """One playlist per genre that has enough songs. A song joins each of its genres."""

    kind: Literal["genres"]
    key: Key
    level: Literal["family", "genre"]
    name: str = Field(default="Genre · {genre}", pattern=r"\{genre\}")
    min_songs: int = Field(default=25, gt=0)
    max_playlists: int = Field(default=20, gt=0, le=100)


class Decades(Strict):
    """One playlist per decade of release that has enough songs."""

    kind: Literal["decades"]
    key: Key
    name: str = Field(default="Era · {decade}", pattern=r"\{decade\}")
    min_songs: int = Field(default=25, gt=0)


SCALE = {"tempo": 60.0}  # how far counts as "1" when measuring a near miss


class Moods(Strict):
    """Every song with mood data joins each mood it matches, or else the nearest one."""

    kind: Literal["moods"]
    key: Key
    name: str = Field(default="Mood · {mood}", pattern=r"\{mood\}")
    limit: int = Field(default=500, gt=0, le=SPOTIFY_LIMIT)
    moods: dict[str, list[Condition]] = Field(min_length=1)

    def assign(self, song: Song) -> list[str]:
        if song.energy is None:
            return []
        matched = [m for m, conds in self.moods.items() if all(c.matches(song) for c in conds)]
        return matched or [min(self.moods, key=lambda m: (self._miss(song, m), m))]

    def _miss(self, song: Song, mood: str) -> float:
        total = 0.0
        for c in self.moods[mood]:
            actual = getattr(song, c.field)
            if actual is None:
                total += 1.0
            elif not c.matches(song):
                total += abs(actual - c.value) / SCALE.get(c.field, 1.0)
        return total


class Recipe(Strict):
    version: Literal[1]
    name: str
    playlists: list[Annotated[Top | Filter | Genres | Moods | Decades, Field(discriminator="kind")]]

    @model_validator(mode="after")
    def check(self) -> Self:
        keys = [p.key for p in self.playlists]
        if len(keys) != len(set(keys)):
            raise ValueError("every playlist needs its own key")
        return self


@dataclass
class Wanted:
    """A playlist as it should look on Spotify."""

    key: str
    name: str
    songs: list[Song]


def load(path: Path = DEFAULT) -> Recipe:
    try:
        return Recipe.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    except (OSError, yaml.YAMLError, ValidationError) as error:
        raise RecipeError(f"{path}: {error}") from error


class Requests(Strict):
    """Playlists the user asked for in their own words, kept next to the recipe."""

    playlists: list[Filter] = []


def load_requests(path: Path) -> list[Filter]:
    if not path.is_file():
        return []
    try:
        return Requests.model_validate(yaml.safe_load(path.read_text(encoding="utf-8"))).playlists
    except (OSError, yaml.YAMLError, ValidationError) as error:
        raise RecipeError(f"{path}: {error}") from error


def save_requests(path: Path, items: list[Filter]) -> None:
    data = Requests(playlists=items).model_dump(mode="json", exclude_defaults=False)
    text = "# Playlists you asked for. Edit freely; cratekeeper ask adds to this file.\n"
    path.write_text(text + yaml.safe_dump(data, sort_keys=False, allow_unicode=True), "utf-8")


def with_requests(base: Recipe, items: list[Filter]) -> Recipe:
    taken = {p.key for p in base.playlists}
    extra = [i for i in items if i.key not in taken]
    return Recipe(version=1, name=base.name, playlists=[*base.playlists, *extra])


def mood_rules(recipe: Recipe) -> Moods:
    """The recipe's moods, or the default recipe's when it has none."""
    found = [p for p in recipe.playlists if isinstance(p, Moods)]
    return found[0] if found else next(p for p in load().playlists if isinstance(p, Moods))


def build(recipe: Recipe, songs: list[Song], has_history: bool) -> list[Wanted]:
    moods = mood_rules(recipe)
    for song in songs:
        song.moods = moods.assign(song)
    wanted: list[Wanted] = []
    for item in recipe.playlists:
        if isinstance(item, Top):
            wanted += _bands(item, songs)
        elif isinstance(item, Genres):
            wanted += _genres(item, songs)
        elif isinstance(item, Moods):
            wanted += _moods(item, songs)
        elif isinstance(item, Decades):
            wanted += _decades(item, songs)
        elif has_history or not item.needs_history:
            wanted.append(Wanted(item.key, item.name, _select(item, songs)))
    return wanted


def _bands(item: Top, songs: list[Song]) -> list[Wanted]:
    ranked = sorted((s for s in songs if s.top_rank), key=lambda s: s.top_rank or 0)
    # Zero padding keeps Spotify's A-Z order correct, sized to the last band in use.
    last = next((b for b in item.bands if b >= len(ranked)), item.bands[-1])
    width = len(str(last))
    edges = [0, *item.bands]
    return [
        Wanted(
            f"{item.key}:{low + 1}-{high}",
            f"Top · {low + 1:0{width}}–{high:0{width}}",
            ranked[low:high],
        )
        for low, high in zip(edges, item.bands, strict=False)
    ]


def _genres(item: Genres, songs: list[Song]) -> list[Wanted]:
    groups: dict[str, list[Song]] = {}
    for song in songs:
        tags = song.families if item.level == "family" else song.genres
        for tag in tags:
            if item.level == "genre" and tag in vocab.GENERIC:
                continue
            groups.setdefault(tag, []).append(song)
    big = [g for g in groups if len(groups[g]) >= item.min_songs]
    big = sorted(big, key=lambda g: (-len(groups[g]), g))[: item.max_playlists]
    wanted = []
    for tag in sorted(big):
        ordered = sorted(groups[tag], key=lambda s: (s.top_rank is None, s.top_rank or 0, s.key))
        name = item.name.replace("{genre}", vocab.display(tag) if item.level == "genre" else tag)
        slug = re.sub(r"[^a-z0-9]+", "-", tag.casefold()).strip("-")
        wanted.append(Wanted(f"{item.key}:{slug}", name, ordered[:SPOTIFY_LIMIT]))
    return wanted


def _moods(item: Moods, songs: list[Song]) -> list[Wanted]:
    groups: dict[str, list[Song]] = {mood: [] for mood in item.moods}
    for song in songs:
        for mood in item.assign(song):
            groups[mood].append(song)
    wanted = []
    for mood, members in groups.items():
        ordered = sorted(members, key=lambda s: (s.top_rank is None, s.top_rank or 0, s.key))
        slug = re.sub(r"[^a-z0-9]+", "-", mood.casefold()).strip("-")
        name = item.name.replace("{mood}", mood)
        wanted.append(Wanted(f"{item.key}-{slug}", name, ordered[: item.limit]))
    return wanted


def _by_rank(songs: list[Song]) -> list[Song]:
    return sorted(songs, key=lambda s: (s.top_rank is None, s.top_rank or 0, s.key))


def _decades(item: Decades, songs: list[Song]) -> list[Wanted]:
    groups: dict[int, list[Song]] = {}
    for song in songs:
        if song.release_year:
            groups.setdefault(song.release_year // 10 * 10, []).append(song)
    return [
        Wanted(
            f"{item.key}:{decade}s",
            item.name.replace("{decade}", f"{decade}s"),
            _by_rank(groups[decade])[:SPOTIFY_LIMIT],
        )
        for decade in sorted(groups)
        if len(groups[decade]) >= item.min_songs
    ]


def _select(item: Filter, songs: list[Song]) -> list[Song]:
    field = item.sort.removeprefix("-")
    sign = -1 if item.sort.startswith("-") else 1

    def order(song: Song) -> tuple[bool, float, str]:
        value = getattr(song, field)
        return value is None, sign * (value or 0), song.key

    chosen = [s for s in songs if all(c.matches(s) for c in item.where)]
    return sorted(chosen, key=order)[: item.limit]
