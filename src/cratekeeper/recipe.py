"""Recipes: shareable YAML files that say which playlists to build."""

import operator
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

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
    where: list[Condition] = Field(min_length=1)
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


class Recipe(Strict):
    version: Literal[1]
    name: str
    playlists: list[Annotated[Top | Filter, Field(discriminator="kind")]]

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


def build(recipe: Recipe, songs: list[Song], has_history: bool) -> list[Wanted]:
    wanted: list[Wanted] = []
    for item in recipe.playlists:
        if isinstance(item, Top):
            wanted += _bands(item, songs)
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


def _select(item: Filter, songs: list[Song]) -> list[Song]:
    field = item.sort.removeprefix("-")
    sign = -1 if item.sort.startswith("-") else 1

    def order(song: Song) -> tuple[bool, float, str]:
        value = getattr(song, field)
        return value is None, sign * (value or 0), song.key

    chosen = [s for s in songs if all(c.matches(s) for c in item.where)]
    return sorted(chosen, key=order)[: item.limit]
