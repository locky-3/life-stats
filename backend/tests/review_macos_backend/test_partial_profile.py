"""Repro for review finding M1: GraphQL partial data (errors + usable data) fails the whole profile.

Spec (docs/superpowers/specs/2026-12-05-native-macos-design.md, GitHub section): missing access to private
data must not block the other sections. Remove the xfail marker once the profile degrades instead of 502.
"""

import httpx
import pytest
from fastapi.testclient import TestClient

from statquest.connectors.github import CONNECTOR
from statquest.core.game import NullGameService
from statquest.core.settings import Settings
from statquest.main import create_app


@pytest.mark.xfail(strict=True, reason="review M1: any GraphQL `errors` entry makes the profile 502")
def test_profile_survives_forbidden_calendar(tmp_path, respx_mock):
    settings = Settings(
        data_dir=tmp_path,
        demo="false",
        connector_environment={
            "STATQUEST_GITHUB_TOKEN": "fixture-token",
            "STATQUEST_GITHUB_USERNAME": "tester",
        },
    )
    empty = {"total_count": 0, "incomplete_results": False, "items": []}
    respx_mock.get("https://api.github.com/search/commits").respond(json=empty)
    respx_mock.get("https://api.github.com/search/issues").respond(json=empty)
    respx_mock.post("https://api.github.com/graphql").mock(
        return_value=httpx.Response(
            200,
            json={
                "errors": [
                    {"type": "FORBIDDEN", "path": ["user", "contributionsCollection"], "message": "x"}
                ],
                "data": {
                    "user": {"login": "tester", "name": "T", "databaseId": 5, "contributionsCollection": None}
                },
            },
        )
    )
    app = create_app(settings, connectors=[CONNECTOR], game_service=NullGameService())
    with TestClient(app) as client:
        response = client.get("/api/v1/connectors/github/profile")
    assert response.status_code == 200
    assert response.json()["login"] == "tester"
