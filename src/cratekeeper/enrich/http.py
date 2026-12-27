"""A polite HTTP client for free public APIs: one request at a time per site."""

import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlparse

import httpx

USER_AGENT = "cratekeeper/0.1 (+https://github.com/adityam789/cratekeeper)"
# Seconds between requests to one host. MusicBrainz asks for at most one a second.
INTERVAL = {
    "musicbrainz.org": 1.1,
    "api.listenbrainz.org": 0.5,
    "api.reccobeats.com": 0.5,
    "en.wikipedia.org": 0.2,
    "api.deezer.com": 0.15,
}
# Deezer serves previews from numbered CDN hosts, such as cdnt-preview.dzcdn.net.
SUFFIX_INTERVAL = {".dzcdn.net": 0.15}
RETRIES = 6


class SourceError(Exception):
    """A public source kept failing. Progress so far is saved."""


class Polite:
    def __init__(
        self,
        http: httpx.Client,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.http = http
        self.sleep = sleep
        self.clock = clock
        self.last: dict[str, float] = {}

    def get_json(self, url: str, params: dict[str, Any] | None = None) -> Any:
        reply = self._send("GET", url, params, None, "application/json", (404,))
        return None if reply is None else reply.json()

    def get_bytes(self, url: str) -> bytes | None:
        reply = self._send("GET", url, None, None, "*/*", (403, 404))  # 403: expired link
        return None if reply is None else reply.content

    def post_file(self, url: str, field: str, name: str, data: bytes) -> Any:
        """Uploads one file as multipart form data. None if the server rejects the file."""
        reply = self._send("POST", url, None, {field: (name, data)}, "application/json", (400, 415))
        return None if reply is None else reply.json()

    def _interval(self, host: str) -> float:
        if host in INTERVAL:
            return INTERVAL[host]
        return next((v for s, v in SUFFIX_INTERVAL.items() if host.endswith(s)), 1.0)

    def _send(
        self,
        method: str,
        url: str,
        params: dict[str, Any] | None,
        files: dict[str, tuple[str, bytes]] | None,
        accept: str,
        missing: tuple[int, ...],
    ) -> httpx.Response | None:
        host = urlparse(url).hostname or ""
        for attempt in range(RETRIES):
            wait = self.last.get(host, -1e9) + self._interval(host) - self.clock()
            if wait > 0:
                self.sleep(wait)
            self.last[host] = self.clock()
            try:
                reply = self.http.request(
                    method,
                    url,
                    params=params,
                    files=files,
                    headers={"User-Agent": USER_AGENT, "Accept": accept},
                )
            except httpx.TransportError:
                self.sleep(min(5 * 2**attempt, 60))
                continue
            if reply.status_code in missing:
                return None
            if reply.status_code in (429, 503) or reply.status_code >= 500:
                after = reply.headers.get("Retry-After", "")
                self.sleep(float(after) if after.isdigit() else min(5 * 2**attempt, 60))
                continue
            if not reply.is_success:
                raise SourceError(f"{host} answered {reply.status_code}")
            return reply
        raise SourceError(f"{host} is not answering. Run the command again later; it resumes.")
