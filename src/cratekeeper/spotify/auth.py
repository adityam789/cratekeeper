"""Spotify login using Authorization Code with PKCE, so no client secret exists."""

import base64
import hashlib
import json
import os
import secrets
import time
import webbrowser
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from ..config import REDIRECT_PORT, REDIRECT_URI

AUTHORIZE_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
SCOPES = " ".join(
    [
        "user-library-read",
        "user-library-modify",  # undo removes a playlist the app created
        "user-top-read",
        "user-read-recently-played",  # plays between history exports
        "playlist-read-private",
        "playlist-modify-private",
        "playlist-modify-public",
    ]
)
LOGIN_TIMEOUT = 300


class AuthError(Exception):
    """Login is missing, refused or expired."""


class TokenStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> dict | None:
        if not self.path.is_file():
            return None
        data: dict = json.loads(self.path.read_text(encoding="utf-8"))
        return data

    def save(self, response: dict, previous_refresh: str | None = None) -> dict:
        token = {
            "access_token": response["access_token"],
            # Spotify may or may not rotate the refresh token.
            "refresh_token": response.get("refresh_token") or previous_refresh,
            "expires_at": time.time() + response["expires_in"],
        }
        temp = self.path.with_suffix(".tmp")
        temp.unlink(missing_ok=True)
        # Created private, so the token is never readable by other users.
        with os.fdopen(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            json.dump(token, f)
        temp.replace(self.path)
        return token

    def delete(self) -> None:
        self.path.unlink(missing_ok=True)


class Auth:
    """Hands out a valid access token, refreshing it when needed."""

    def __init__(self, client_id: str, store: TokenStore, http: httpx.Client) -> None:
        self.client_id = client_id
        self.store = store
        self.http = http

    def access_token(self, force_refresh: bool = False) -> str:
        token = self.store.load()
        if token is None:
            raise AuthError("Not logged in. Run: cratekeeper login")
        if force_refresh or token["expires_at"] < time.time() + 60:
            token = self._request(
                {"grant_type": "refresh_token", "refresh_token": token["refresh_token"]},
                token["refresh_token"],
            )
        access: str = token["access_token"]
        return access

    def exchange(self, code: str, verifier: str) -> None:
        self._request(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": REDIRECT_URI,
                "code_verifier": verifier,
            }
        )

    def _request(self, form: dict, previous_refresh: str | None = None) -> dict:
        reply = self.http.post(TOKEN_URL, data={**form, "client_id": self.client_id})
        if reply.status_code in (400, 401):
            raise AuthError("Spotify refused the login. Run: cratekeeper login")
        reply.raise_for_status()
        return self.store.save(reply.json(), previous_refresh)


def authorize_url(client_id: str, state: str, verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    query = {
        "client_id": client_id,
        "response_type": "code",
        "redirect_uri": REDIRECT_URI,
        "scope": SCOPES,
        "state": state,
        "code_challenge_method": "S256",
        "code_challenge": base64.urlsafe_b64encode(digest).rstrip(b"=").decode(),
    }
    return f"{AUTHORIZE_URL}?{urlencode(query)}"


def code_from_callback(path: str, state: str) -> str | None:
    """The code from a callback request, or None if the request is something else."""
    url = urlparse(path)
    if url.path != "/callback":
        return None
    query = {k: v[0] for k, v in parse_qs(url.query).items()}
    if not secrets.compare_digest(query.get("state", "").encode(), state.encode()):
        return None
    if "code" not in query:
        raise AuthError(f"Spotify login was not completed ({query.get('error', 'no code')}).")
    return query["code"]


def login(auth: Auth, announce: Callable[[str], None]) -> None:
    state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(64)
    result: list[str | AuthError] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            try:
                code = code_from_callback(self.path, state)
            except AuthError as error:
                result.append(error)
                return self._reply(400, "Login was not completed. You can close this tab.")
            if code is None:
                return self._reply(404, "Not found")
            result.append(code)
            self._reply(200, "Logged in. You can close this tab.")

        def _reply(self, status: int, text: str) -> None:
            body = text.encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            pass  # the request line contains the login code

    with HTTPServer(("127.0.0.1", REDIRECT_PORT), Handler) as server:
        server.timeout = 1
        url = authorize_url(auth.client_id, state, verifier)
        announce(url)
        webbrowser.open(url)
        deadline = time.time() + LOGIN_TIMEOUT
        while not result and time.time() < deadline:
            server.handle_request()
    if not result:
        raise AuthError("Login timed out. Run: cratekeeper login")
    if isinstance(result[0], AuthError):
        raise result[0]
    auth.exchange(result[0], verifier)
