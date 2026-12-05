"""Regression test for a GraphQL profile with a forbidden contribution calendar."""

import httpx
import pytest
from fastapi.testclient import TestClient

from statquest.connectors.github import CONNECTOR
from statquest.core.game import NullGameService
from statquest.core.settings import Settings
from statquest.main import create_app


@pytest.mark.parametrize(
    ("collection", "error_path"),
    [
        (None, ["user", "contributionsCollection"]),
        ({"contributionCalendar": None}, ["user", "contributionsCollection", "contributionCalendar"]),
    ],
    ids=["null-collection", "null-calendar"],
)
def test_profile_survives_forbidden_calendar(tmp_path, respx_mock, collection, error_path):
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
                "errors": [{"type": "FORBIDDEN", "path": error_path, "message": "x"}],
                "data": {
                    "user": {
                        "login": "tester",
                        "name": "T",
                        "databaseId": 5,
                        "contributionsCollection": collection,
                    }
                },
            },
        )
    )
    app = create_app(settings, connectors=[CONNECTOR], game_service=NullGameService())
    with TestClient(app) as client:
        response = client.get("/api/v1/connectors/github/profile")
    assert response.status_code == 200
    assert response.json()["login"] == "tester"
    assert response.json()["name"] == "T"
    assert response.json()["avatar_id"] == 5
    assert response.json()["partial"] is True
    assert response.json()["total_contributions"] is None
    assert response.json()["days"] == []
