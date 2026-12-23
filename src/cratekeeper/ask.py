"""Turns a request in plain English into a playlist rule, using a model on this computer.

The model sees only the user's words and the list of fields, moods and families.
No song, artist or listening data is sent to it: Spotify's terms forbid that, and
the rule it writes is checked and applied here, without the model.
"""

import json
import os
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import httpx

from . import recipe
from .enrich import vocab
from .library import Song

DEFAULT_MODEL = "qwen2.5:7b-instruct"
DEFAULT_HOST = "http://127.0.0.1:11434"
PREFIX = "Mix · "

NUMBERS: dict[str, str] = {
    "release_year": "year the song came out",
    "minutes": "song length in minutes",
    "days_since_added": "days since the user saved it",
    "plays": "times played (needs play history)",
    "days_since_played": "days since last played (needs play history)",
    "skip_rate": "share of starts skipped, 0-1 (needs play history)",
    "top_rank": "1 is the most played song",
    "energy": "0 calm to 1 intense",
    "valence": "0 sad or dark to 1 happy",
    "danceability": "0 to 1",
    "acousticness": "0 electronic to 1 acoustic",
    "instrumentalness": "0 sung to 1 no vocals",
    "speechiness": "0 to 1; rap is about 0.2 and up",
    "tempo": "beats per minute",
}
MOOD_HINTS = {
    "Hype": "party, pumped up, loud and danceable",
    "Feel good": "happy, upbeat, sunny, road trip",
    "Chill": "calm, relaxed, easy, lazy Sunday",
    "Melancholy": "sad, heartbreak, rainy, reflective",
    "Dark and intense": "angry, aggressive, heavy, moody",
    "Late night": "night drive, sultry, after hours",
    "Focus": "study, work, mostly instrumental",
    "Workout": "gym, running, high tempo",
}
# Fields that describe the sound. Loosened first when a rule matches too few songs.
SOUND = [
    "valence",
    "danceability",
    "acousticness",
    "speechiness",
    "energy",
    "instrumentalness",
    "tempo",
]
SORTS = {
    "most played": "top_rank",
    "recently saved": "days_since_added",
    "newest release": "-release_year",
    "oldest release": "release_year",
    "most energetic": "-energy",
    "calmest": "energy",
    "happiest": "-valence",
    "saddest": "valence",
    "fastest": "-tempo",
    "slowest": "tempo",
}


class AskError(Exception):
    """The request could not be turned into a rule; the message says why."""


@dataclass
class Draft:
    rule: recipe.Filter
    notes: list[str] = field(default_factory=list)  # what was ignored, and why


def mood_names() -> list[str]:
    return list(recipe.mood_rules(recipe.load()).moods)


def _schema() -> dict[str, Any]:
    words = {"type": "array", "items": {"type": "string"}}
    number = {
        "type": "object",
        "properties": {
            "field": {"enum": list(NUMBERS)},
            "op": {"enum": ["<", "<=", ">", ">="]},
            "value": {"type": "number"},
        },
        "required": ["field", "op", "value"],
    }
    return {
        "type": "object",
        "properties": {
            "name": {"type": "string"},
            "genres": words,
            "exclude_genres": words,
            "moods": {"type": "array", "items": {"enum": mood_names()}},
            "numbers": {"type": "array", "items": number},
            "sort": {"enum": list(SORTS)},
            "limit": {"type": "integer"},
        },
        "required": ["name", "genres", "exclude_genres", "moods", "numbers", "sort", "limit"],
    }


def _prompt() -> str:
    fields = "\n".join(f"- {name}: {meaning}" for name, meaning in NUMBERS.items())
    families = ", ".join(name for name, _ in vocab.FAMILIES)
    moods = "\n".join(f"- {m}: {MOOD_HINTS.get(m, m.lower())}" for m in mood_names())
    return f"""You turn a request for a music playlist into JSON. Today is {date.today()}.

genres: genre words from the request, any of which may match, in lower case. Broad
families are {families}. Detailed genres like "trap", "filmi", "synth-pop" also work.
exclude_genres: only genres the request rules out with words like "no" or "without".
moods: the one or two moods that best fit the feeling or activity asked for:
{moods}
numbers: limits that must all hold. Fields:
{fields}

Keep it loose. Feelings and activities go in moods, never in numbers. Add a number
only for something the request states outright: a decade or year, a song length,
beats per minute, "fast" or "slow", "no vocals", "saved recently", plays or skips.
Decades become two release_year limits: the 2000s are >= 2000 and <= 2009.
sort: how to order songs. limit: how many songs, 100 unless the request says.
name: a short playlist title, 2 to 5 words, no quotes or emoji.

Example: "sad bollywood songs from the 90s" ->
{{"name": "90s Bollywood Heartbreak", "genres": ["bollywood"], "exclude_genres": [],
"moods": ["Melancholy"], "numbers": [{{"field": "release_year", "op": ">=", "value": 1990}},
{{"field": "release_year", "op": "<=", "value": 1999}}], "sort": "most played", "limit": 100}}

Example: "upbeat indie for a road trip" ->
{{"name": "Indie Road Trip", "genres": ["indie"], "exclude_genres": [],
"moods": ["Feel good"], "numbers": [], "sort": "most played", "limit": 100}}

Example: "fast songs for running, no rap" ->
{{"name": "Running Fuel", "genres": [], "exclude_genres": ["hip hop"], "moods": ["Workout"],
"numbers": [{{"field": "tempo", "op": ">=", "value": 140}}], "sort": "fastest", "limit": 100}}"""


class Model:
    """A local Ollama model."""

    def __init__(self, http: httpx.Client, name: str = "", host: str = "") -> None:
        self.http = http
        self.name = name or os.environ.get("CRATEKEEPER_MODEL", DEFAULT_MODEL)
        self.host = (host or os.environ.get("OLLAMA_HOST", DEFAULT_HOST)).rstrip("/")
        if not self.host.startswith("http"):
            self.host = f"http://{self.host}"

    def complete(self, system: str, request: str, schema: dict[str, Any]) -> dict[str, Any]:
        body = {
            "model": self.name,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": request},
            ],
            "format": schema,
            "stream": False,
            "options": {"temperature": 0},
        }
        try:
            response = self.http.post(f"{self.host}/api/chat", json=body, timeout=120)
        except httpx.TransportError as error:
            raise AskError(
                f"Ollama is not running at {self.host}. Start it: ollama serve"
            ) from error
        if response.status_code == 404:
            raise AskError(f"The model {self.name} is missing. Run: ollama pull {self.name}")
        if response.status_code != 200:
            raise AskError(f"Ollama answered {response.status_code}: {response.text[:200]}")
        try:
            answer = json.loads(response.json()["message"]["content"])
        except (KeyError, ValueError) as error:
            raise AskError("The model did not answer with a rule. Try rewording.") from error
        if not isinstance(answer, dict):
            raise AskError("The model did not answer with a rule. Try rewording.")
        return answer


def ask(model: Model, request: str) -> Draft:
    request = request.strip()
    if not 3 <= len(request) <= 500:
        raise AskError("Describe the playlist in 3 to 500 characters.")
    return to_rule(model.complete(_prompt(), request, _schema()))


def _genre(word: str) -> str | None:
    """A family name for broad words like "rap", else the detailed genre, else None."""
    word = word.strip().casefold()
    by_name = {re.sub(r"\W", "", n.casefold()): n for n, _ in vocab.FAMILIES}
    squashed = re.sub(r"\W", "", word)
    if squashed in by_name:
        return by_name[squashed]
    exact = vocab.canonical(word)
    if exact and exact not in vocab.GENERIC:
        return exact
    return vocab.family(word)


def to_rule(answer: dict[str, Any]) -> Draft:
    notes: list[str] = []
    where: list[recipe.Condition | recipe.HasTag] = []

    def genres(key: str) -> list[str]:
        found = []
        for word in answer.get(key) or []:
            name = _genre(str(word))
            if name is None:
                notes.append(f'"{word}" is not a genre I know, so it was left out.')
            elif name not in found:
                found.append(name)
        return found

    if wanted := genres("genres"):
        where.append(recipe.HasTag(field="genre", has=wanted))
    if unwanted := genres("exclude_genres"):
        where.append(recipe.HasTag(field="genre", has=unwanted, exclude=True))
    known = {m.casefold(): m for m in mood_names()}
    moods = [
        known[str(m).casefold()] for m in answer.get("moods") or [] if str(m).casefold() in known
    ]
    if moods:
        where.append(recipe.HasTag(field="mood", has=list(dict.fromkeys(moods))))
    for item in answer.get("numbers") or []:
        try:
            condition = recipe.Condition.model_validate(item)
        except ValueError:
            notes.append(f"Left out a limit I could not read: {item}")
            continue
        if not _says_nothing(condition) and condition not in where:
            where.append(condition)
    if not where:
        raise AskError(
            "That did not name a genre, mood, era or other limit. "
            'Try something like "upbeat 2010s pop" or "calm songs with no vocals".'
        )

    title = re.sub(r"[\"'`]|[^\w\s&,.!?+/-]", "", str(answer.get("name") or "")).strip()
    title = " ".join(title.split())[:60] or "My mix"
    slug = re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-")[:40] or "mix"
    limit = answer.get("limit")
    rule = recipe.Filter(
        kind="filter",
        key=f"ask-{slug}",
        name=PREFIX + title,
        where=where,
        sort=SORTS.get(str(answer.get("sort")), "top_rank"),
        limit=min(max(int(limit), 1), 500) if isinstance(limit, int | float) else 100,
    )
    return Draft(rule, notes)


def _says_nothing(c: recipe.Condition) -> bool:
    """Limits every song meets, like "saved at least 0 days ago"."""
    if c.op in (">", ">=") and c.value <= 0:
        return True
    if c.field == "release_year" and c.op in ("<", "<=") and c.value >= date.today().year:
        return True
    return c.op in ("<", "<=") and c.value >= 1 and c.field in SOUND and c.field != "tempo"


def loosen(
    rule: recipe.Filter, songs: list[Song], least: int = 10
) -> tuple[recipe.Filter, list[str]]:
    """Drops sound limits, least telling first, until at least `least` songs match.

    Runs here, on the library; the model never sees which songs matched.
    """
    notes: list[str] = []
    where = list(rule.where)

    def count(conds: list[recipe.Condition | recipe.HasTag]) -> int:
        return sum(1 for s in songs if all(c.matches(s) for c in conds))

    for name in SOUND:
        if count(where) >= least:
            break
        dropped: list[recipe.Condition | recipe.HasTag] = [
            c for c in where if isinstance(c, recipe.Condition) and c.field == name
        ]
        if dropped and [c for c in where if c not in dropped]:
            where = [c for c in where if c not in dropped]
            notes.append(f"Dropped the {name} limit, which left too few songs.")
    return rule.model_copy(update={"where": where}), notes


def describe(rule: recipe.Filter) -> list[str]:
    """The rule as short lines a person can check."""
    lines = []
    for c in rule.where:
        if isinstance(c, recipe.HasTag):
            show = (lambda n: n) if c.field == "mood" else vocab.display
            names = " or ".join(show(n) for n in c.names)
            label = "Mood" if c.field == "mood" else "Genre"
            lines.append(f"{label} is {'not ' if c.exclude else ''}{names}")
        else:
            lines.append(f"{c.field.replace('_', ' ')} {c.op} {c.value:g}")
    order = next((k for k, v in SORTS.items() if v == rule.sort), rule.sort)
    lines.append(f"Up to {rule.limit} songs, {order} first")
    return lines
