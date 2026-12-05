"""HTTP and loopback authorization shared by the Spotify and Strava connectors."""

import argparse
import asyncio
import os
import secrets
import sys
import time
import webbrowser
from collections.abc import Callable, Coroutine
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
from pydantic import BaseModel, Field, ValidationError

from statquest.contracts import (
    ConfigField,
    Connector,
    ConnectorAuthError,
    ConnectorConfigError,
    ConnectorError,
    ConnectorMode,
    HealthStatus,
)

HTTP_TIMEOUT = 20.0


def retry_seconds(headers: httpx.Headers, fallback: int) -> int:
    value = headers.get("Retry-After", "")
    return int(value) if value.isascii() and value.isdecimal() and len(value) <= 9 else fallback


async def request_json(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    params: dict[str, int] | None = None,
    data: dict[str, str] | None = None,
    auth: httpx.BasicAuth | None = None,
    access_token: str | None = None,
    retry_hint: Callable[[httpx.Headers], int] | None = None,
) -> tuple[object, httpx.Headers]:
    headers = {"Authorization": f"Bearer {access_token}"} if access_token else None
    try:
        response = await client.request(method, url, params=params, data=data, auth=auth, headers=headers)
    except httpx.HTTPError:
        raise ConnectorError("OAuth provider request failed") from None
    if response.status_code == 429:
        delay = retry_hint(response.headers) if retry_hint else retry_seconds(response.headers, 60)
        raise ConnectorError(f"OAuth provider rate limit reached. Retry in {delay} seconds.")
    if response.status_code in {401, 403} or (data is not None and response.status_code == 400):
        raise ConnectorAuthError(
            "OAuth authorization failed. Check credentials and reauthorize the connector."
        )
    if not response.is_success:
        raise ConnectorError(f"OAuth provider returned HTTP {response.status_code}")
    try:
        return response.json(), response.headers
    except ValueError:
        raise ConnectorError("OAuth provider returned invalid JSON") from None


class Tokens(BaseModel):
    access_token: str = Field(min_length=1, repr=False)
    refresh_token: str | None = Field(default=None, min_length=1, repr=False)


def parse_tokens(payload: object) -> Tokens:
    try:
        return Tokens.model_validate(payload)
    except ValidationError:
        raise ConnectorError("OAuth provider returned an invalid token response") from None


class OAuthPullConnector(Connector):
    modes = frozenset({ConnectorMode.PULL})
    config_fields = (
        ConfigField("client_id", "OAuth application client ID"),
        ConfigField("client_secret", "OAuth application client secret", secret=True),
        ConfigField("refresh_token", "OAuth refresh token", secret=True),
    )

    async def check(self) -> HealthStatus:
        try:
            for field in self.config_fields:
                self.settings.require(field.name)
        except ConnectorConfigError as exc:
            return HealthStatus(False, str(exc))
        return HealthStatus(True, "OAuth credentials are configured")


def callback_result(target: str, state: str, scope: str) -> tuple[str | None, bool] | None:
    try:
        url = urlsplit(target)
        params = parse_qs(url.query, max_num_fields=16)
    except ValueError:
        return None
    states = params.get("state", [])
    if (
        url.path != "/callback"
        or len(states) != 1
        or not secrets.compare_digest(states[0].encode(), state.encode())
    ):
        return None
    scopes = params.get("scope")
    codes = params.get("code", [])
    if "error" in params or len(codes) != 1 or (scopes and scope not in scopes[0].replace(",", " ").split()):
        return None, True
    return codes[0], True


def receive_code(authorize_url: str, client_id: str, scope: str, port: int) -> tuple[str, str]:
    state = secrets.token_urlsafe(32)
    redirect = f"http://127.0.0.1:{port}/callback"
    auth_query = urlencode(
        {
            "client_id": client_id,
            "scope": scope,
            "redirect_uri": redirect,
            "response_type": "code",
            "state": state,
        }
    )
    code: str | None = None
    finished = False

    class CallbackHandler(BaseHTTPRequestHandler):
        timeout = 2

        def log_message(self, format: str, *args: object) -> None:
            # The standard log includes the OAuth authorization code in the URL.
            return

        def do_GET(self) -> None:
            nonlocal code, finished
            result = callback_result(self.path, state, scope)
            if result is not None:
                code, finished = result
            message = (
                b"Authorization received. You can close this window."
                if result and code
                else b"Authorization failed. Return to the terminal."
            )
            self.send_response(200 if result and code else 400)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(message)))
            self.end_headers()
            self.wfile.write(message)

    with HTTPServer(("127.0.0.1", port), CallbackHandler) as server:
        server.timeout = 1
        print(
            f"Open this URL in your browser if it does not open automatically:\n{authorize_url}?{auth_query}",
            file=sys.stderr,
        )
        webbrowser.open(f"{authorize_url}?{auth_query}")
        deadline = time.monotonic() + 180
        while not finished and time.monotonic() < deadline:
            server.handle_request()
    if not code:
        raise ConnectorAuthError("Authorization was denied, missing the requested scope, or timed out")
    return code, redirect


def authorize_cli(
    provider: str,
    authorize_url: str,
    scope: str,
    exchange: Callable[[str, str, str, str], Coroutine[Any, Any, Tokens]],
) -> None:
    parser = argparse.ArgumentParser(description=f"Authorize the Statquest {provider} connector")
    parser.add_argument("--port", type=int, default=8765, help="Loopback callback port (default: 8765)")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")

    prefix = f"STATQUEST_{provider.upper()}"
    client_id = os.environ.get(f"{prefix}_CLIENT_ID")
    client_secret = os.environ.get(f"{prefix}_CLIENT_SECRET")
    if not client_id or not client_secret:
        parser.error(f"Set {prefix}_CLIENT_ID and {prefix}_CLIENT_SECRET before running this helper")
    try:
        code, redirect = receive_code(authorize_url, client_id, scope, args.port)
        token = asyncio.run(exchange(client_id, client_secret, code, redirect)).refresh_token
        if not token:
            raise ConnectorAuthError("OAuth provider did not issue a refresh token")
    except ConnectorError as exc:
        parser.exit(1, f"{exc}\n")
    except OSError:
        parser.exit(1, "Could not start the loopback callback. Check whether the port is available.\n")
    print(f"{prefix}_REFRESH_TOKEN={token}")


def aware_timestamp(value: datetime, timezone: str) -> datetime:
    from zoneinfo import ZoneInfo

    return value if value.tzinfo is not None else value.replace(tzinfo=ZoneInfo(timezone))
