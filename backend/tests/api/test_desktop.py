from datetime import UTC, datetime

import httpx
import respx
from fastapi.testclient import TestClient

from statquest.api import schemas
from statquest.contracts import Event
from statquest.core import storage
from statquest.core.game import NullGameService
from statquest.core.settings import Settings
from statquest.main import create_app

API = "/api/v1"


def test_daily_metrics_filter_by_source_and_use_local_end_day(tmp_path):
    settings = Settings(data_dir=tmp_path, timezone="Europe/Warsaw", demo="false")
    start = datetime(2026, 12, 4, 21, tzinfo=UTC)
    end = datetime(2026, 12, 4, 23, 30, tzinfo=UTC)
    app = create_app(settings, connectors=[], game_service=NullGameService())
    with TestClient(app) as client:
        with storage.transaction(app.state.runtime.db) as con:
            storage.upsert_events(
                con,
                [
                    Event(
                        source=source,
                        source_event_id=source,
                        kind="sleep",
                        ts=start,
                        end_ts=end,
                        value=value,
                        unit="minutes",
                    )
                    for source, value in [("apple_health", 150), ("manual", 100)]
                ],
                end,
            )
        response = client.get(
            f"{API}/metrics/daily",
            params={"source": "apple_health", "start": "2026-12-05", "end": "2026-12-05", "kinds": "sleep"},
        )
        assert response.status_code == 200
        assert [(row["day"], row["sum"]) for row in response.json()] == [("2026-12-05", 150)]
        response = client.get(f"{API}/metrics/daily", params={"source": "../invalid"})
        assert response.status_code == 422


@respx.mock
def test_github_profile_converts_authorized_graphql_response(tmp_path):
    route = respx.post("https://api.github.com/graphql").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": {
                    "user": {
                        "login": "tester",
                        "name": "Test Profile",
                        "databaseId": 42,
                        "repositories": {"nodes": [{"nameWithOwner": "tester/project", "isPrivate": False}]},
                        "contributionsCollection": {
                            "contributionCalendar": {
                                "totalContributions": 2,
                                "weeks": [
                                    {"contributionDays": [{"date": "2026-12-01", "contributionCount": 2}]}
                                ],
                            }
                        },
                    }
                }
            },
        ),
    )
    settings = Settings(
        data_dir=tmp_path,
        demo="false",
        connector_environment={"STATQUEST_GITHUB_TOKEN": "test-token", "STATQUEST_GITHUB_USERNAME": "tester"},
    )
    from statquest.connectors.github import CONNECTOR

    app = create_app(settings, connectors=[CONNECTOR], game_service=NullGameService())
    with TestClient(app) as client:
        response = client.get(f"{API}/connectors/github/profile")
    assert route.called
    assert route.calls.last.request.headers["Authorization"] == "Bearer test-token"
    assert response.status_code == 200
    assert schemas.GitHubProfile.model_validate(response.json()).login == "tester"
    assert response.json()["total_contributions"] == 2
    assert response.json()["days"] == [{"day": "2026-12-01", "count": 2}]
    assert "test-token" not in response.text
