"""The few Spotify Web API calls this app makes."""

import time
from collections.abc import Callable, Iterator
from typing import Any

import httpx

from .auth import Auth

API = "https://api.spotify.com/v1"
MAX_RETRIES = 4
LONGEST_WAIT = 60  # seconds; anything longer is reported instead of slept through
WRITE_BATCH = 100


class SpotifyError(Exception):
    """A request failed for good."""


class QuotaExceeded(SpotifyError):
    """The account's request quota is used up. Retrying now cannot help."""


class NotAllowed(SpotifyError):
    """403: usually the login predates a permission this feature needs."""


class Spotify:
    def __init__(
        self, auth: Auth, http: httpx.Client, sleep: Callable[[float], None] = time.sleep
    ) -> None:
        self.auth = auth
        self.http = http
        self.sleep = sleep

    def request(self, method: str, path: str, **kwargs: Any) -> Any:
        refreshed = False
        attempt = 0
        while True:
            token = self.auth.access_token()
            headers = {"Authorization": f"Bearer {token}"}
            try:
                reply = self.http.request(method, API + path, headers=headers, **kwargs)
            except httpx.TransportError as error:
                # A lost reply to a write may still have been applied, so only reads repeat.
                if method != "GET" or attempt >= MAX_RETRIES:
                    raise SpotifyError(f"Could not reach Spotify: {error}") from error
                attempt += 1
                self.sleep(2**attempt)
                continue
            if reply.is_success:
                return reply.json() if reply.content else None
            if reply.status_code == 401 and not refreshed:
                refreshed = True
                self.auth.access_token(force_refresh=True)
                continue
            wait: float | None = None
            if reply.status_code == 429:
                wait = self._retry_after(reply)
                if self._reason(reply) == "QUOTA_EXCEEDED" or wait > LONGEST_WAIT:
                    raise QuotaExceeded(
                        f"Spotify's request quota is used up. Try again in {wait / 3600:.1f} h; "
                        "progress so far is saved."
                    )
            elif reply.status_code >= 500 and method == "GET":
                wait = 2 ** (attempt + 1)
            if reply.status_code == 403:
                raise NotAllowed(f"{method} {path} is not allowed: {reply.text[:200]}")
            if wait is None or attempt >= MAX_RETRIES:
                raise SpotifyError(
                    f"{method} {path} failed: {reply.status_code} {reply.text[:200]}"
                )
            attempt += 1
            self.sleep(wait)

    @staticmethod
    def _retry_after(reply: httpx.Response) -> float:
        value = reply.headers.get("Retry-After", "")
        return float(value) if value.isdigit() else 1.0

    @staticmethod
    def _reason(reply: httpx.Response) -> str | None:
        try:
            error = reply.json().get("error")
        except (ValueError, AttributeError):
            return None
        return error.get("reason") if isinstance(error, dict) else None

    # Reads

    def me_id(self) -> str:
        user_id: str = self.request("GET", "/me")["id"]
        return user_id

    def page(self, path: str, offset: int, limit: int, **params: Any) -> dict:
        data: dict = self.request("GET", path, params={"offset": offset, "limit": limit, **params})
        return data

    def pages(self, path: str, limit: int, offset: int = 0, **params: Any) -> Iterator[dict]:
        while True:
            page = self.page(path, offset, limit, **params)
            yield page
            offset += len(page["items"])
            if not page["items"] or not page.get("next"):
                return

    def my_playlists(self) -> list[dict]:
        return [p for page in self.pages("/me/playlists", 50) for p in page["items"] if p]

    def recently_played(self) -> list[dict]:
        """The last 50 plays, newest first. Spotify keeps no more than that here."""
        items: list[dict] = self.request("GET", "/me/player/recently-played", params={"limit": 50})[
            "items"
        ]
        return items

    def playlist_uris(self, playlist_id: str) -> list[str]:
        rows = [r for p in self.pages(f"/playlists/{playlist_id}/items", 100) for r in p["items"]]
        return [item["uri"] for row in rows if (item := row.get("item") or row.get("track"))]

    # Writes

    def create_playlist(self, name: str, description: str) -> str:
        body = {"name": name, "description": description, "public": False}
        playlist_id: str = self.request("POST", "/me/playlists", json=body)["id"]
        return playlist_id

    def replace_items(self, playlist_id: str, uris: list[str]) -> str | None:
        """Returns the playlist's snapshot ID after the last write."""
        path = f"/playlists/{playlist_id}/items"
        answer = self.request("PUT", path, json={"uris": uris[:WRITE_BATCH]})
        for start in range(WRITE_BATCH, len(uris), WRITE_BATCH):
            answer = self.request("POST", path, json={"uris": uris[start : start + WRITE_BATCH]})
        snapshot = (answer or {}).get("snapshot_id")
        return snapshot if isinstance(snapshot, str) else None

    def remove_playlist(self, playlist_id: str) -> None:
        """Takes the playlist out of the user's library, as deleting it in the app does."""
        self.request("DELETE", "/me/library", params={"uris": f"spotify:playlist:{playlist_id}"})
