"""The browser app: a small server on 127.0.0.1 that calls the same modules as the CLI.

Only this computer can reach it. Each page load carries a random token, and every API
call must send it back, so other web pages open in the browser cannot use the API.
"""

import secrets
import sqlite3
import time
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, ValidationError

from . import ask, executor, library, planner, recipe, sync
from .enrich import vocab
from .library import Song
from .spotify.client import Spotify

PAGE = Path(__file__).with_name("web.html")
PLAN_TTL = 600  # seconds a preview stays valid for apply


@dataclass
class Deps:
    open_db: Callable[[], sqlite3.Connection]
    make_api: Callable[[], Spotify]
    make_model: Callable[[], ask.Model]
    requests_path: Callable[[], Path]
    recipe_path: Path = recipe.DEFAULT
    token: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    plans: dict[str, tuple[float, list[planner.Change]]] = field(default_factory=dict)


class AskBody(BaseModel):
    text: str


class PreviewBody(BaseModel):
    force: bool = False


class ApplyBody(BaseModel):
    plan: str


def _song(song: Song) -> dict[str, Any]:
    return {
        "key": song.key,
        "name": song.name,
        "artist": song.artist,
        "year": song.release_year,
        "rank": song.top_rank,
        "plays": song.plays,
        "genres": [vocab.display(g) for g in song.genres],
        "families": song.families,
        "moods": song.moods,
        "guessed": song.genre_source in ("same artist", "sound") or song.mood_estimated,
    }


def create_app(deps: Deps, port: int) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    @app.middleware("http")
    async def guard(request: Request, call_next: Callable) -> Response:
        # The Host check stops DNS rebinding; the token stops other sites' pages.
        if request.headers.get("host") not in hosts:
            return JSONResponse({"error": "Unknown host"}, status_code=403)
        if request.url.path.startswith("/api/") and not secrets.compare_digest(
            request.headers.get("x-cratekeeper", ""), deps.token
        ):
            return JSONResponse({"error": "Reload the page"}, status_code=403)
        response: Response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    def load_recipe() -> recipe.Recipe:
        return recipe.with_requests(
            recipe.load(deps.recipe_path), recipe.load_requests(deps.requests_path())
        )

    def songs(db: sqlite3.Connection) -> list[Song]:
        found = library.load_songs(db)
        recipe.build(load_recipe(), found, library.has_history(db))  # tags moods
        return found

    @app.exception_handler(Exception)
    async def explain(_: Request, error: Exception) -> JSONResponse:
        return JSONResponse({"error": f"{type(error).__name__}: {error}"}, status_code=400)

    @app.get("/", response_class=HTMLResponse)
    def page() -> str:
        return PAGE.read_text(encoding="utf-8").replace("__TOKEN__", deps.token)

    @app.get("/api/status")
    def status() -> dict[str, Any]:
        db = deps.open_db()
        return {
            "songs": db.execute("SELECT count(DISTINCT song_key) FROM tracks").fetchone()[0],
            "plays": db.execute("SELECT count(*) FROM plays").fetchone()[0],
            "managed": db.execute("SELECT count(*) FROM managed").fetchone()[0],
            "synced": sync.is_complete(db),
            "history": library.has_history(db),
            "model": deps.make_model().name,
        }

    @app.get("/api/songs")
    def library_songs() -> dict[str, Any]:
        found = songs(deps.open_db())
        found.sort(key=lambda s: (s.top_rank is None, s.top_rank or 0, s.key))
        families = Counter(f for s in found for f in s.families)
        moods = Counter(m for s in found for m in s.moods)
        return {
            "songs": [_song(s) for s in found],
            "families": families.most_common(),
            "moods": moods.most_common(),
        }

    @app.post("/api/ask")
    def ask_model(body: AskBody) -> dict[str, Any]:
        draft = ask.ask(deps.make_model(), body.text)
        found = songs(deps.open_db())
        rule, loosened = ask.loosen(draft.rule, found)
        [result] = recipe.build(recipe.Recipe(version=1, name="ask", playlists=[rule]), found, True)
        return {
            "rule": rule.model_dump(mode="json"),
            "lines": ask.describe(rule),
            "notes": draft.notes + loosened,
            "count": len(result.songs),
            "sample": [_song(s) for s in result.songs[:12]],
        }

    @app.get("/api/requests")
    def requests() -> list[dict[str, Any]]:
        return [
            {"key": r.key, "name": r.name, "lines": ask.describe(r)}
            for r in recipe.load_requests(deps.requests_path())
        ]

    @app.post("/api/requests")
    def keep(rule: dict[str, Any]) -> dict[str, str]:
        try:
            item = recipe.Filter.model_validate(rule)
        except ValidationError as error:
            raise HTTPException(400, str(error)) from error
        if not item.key.startswith("ask-"):
            raise HTTPException(400, "Requests need a key starting with ask-")
        saved = [r for r in recipe.load_requests(deps.requests_path()) if r.key != item.key]
        recipe.save_requests(deps.requests_path(), [*saved, item])
        return {"key": item.key}

    @app.delete("/api/requests/{key}")
    def forget(key: str) -> dict[str, str]:
        saved = recipe.load_requests(deps.requests_path())
        if key not in {r.key for r in saved}:
            raise HTTPException(404, "No such request")
        recipe.save_requests(deps.requests_path(), [r for r in saved if r.key != key])
        return {"key": key}

    @app.post("/api/preview")
    def preview(body: PreviewBody) -> dict[str, Any]:
        db = deps.open_db()
        if not sync.is_complete(db):
            raise HTTPException(409, "The library copy is incomplete. Run: cratekeeper sync")
        found = library.load_songs(db)
        wanted = recipe.build(load_recipe(), found, library.has_history(db))
        changes = planner.plan(db, deps.make_api(), wanted, body.force)
        now = time.time()
        for old in [k for k, (at, _) in deps.plans.items() if now - at > PLAN_TTL]:
            del deps.plans[old]
        plan_id = uuid.uuid4().hex
        deps.plans[plan_id] = (now, changes)
        return {
            "plan": plan_id,
            "changes": [
                {
                    "name": c.wanted.name,
                    "action": str(c.action),
                    "label": c.label,
                    "songs": len(c.uris),
                    "added": c.added,
                    "removed": c.removed,
                }
                for c in changes
            ],
        }

    @app.post("/api/apply")
    def apply(body: ApplyBody) -> dict[str, int]:
        # Applies exactly the preview the user saw, and each preview only once.
        at, changes = deps.plans.pop(body.plan, (0.0, []))
        if time.time() - at > PLAN_TTL:
            raise HTTPException(409, "That preview is too old. Preview again.")
        return {"updated": executor.apply(deps.open_db(), deps.make_api(), changes)}

    @app.post("/api/undo")
    def undo() -> dict[str, int]:
        deps.plans.clear()
        return {"reversed": executor.undo(deps.open_db(), deps.make_api())}

    return app
