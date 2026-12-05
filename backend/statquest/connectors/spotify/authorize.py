"""Run with python -m statquest.connectors.spotify.authorize."""

import httpx

from statquest.connectors.spotify import request_tokens
from statquest.connectors.spotify._oauth import HTTP_TIMEOUT, Tokens, authorize_cli


async def exchange(client_id: str, client_secret: str, code: str, redirect: str) -> Tokens:
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
        return await request_tokens(
            client,
            client_id,
            client_secret,
            {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect},
        )


if __name__ == "__main__":
    authorize_cli("spotify", "https://accounts.spotify.com/authorize", "user-read-recently-played", exchange)
