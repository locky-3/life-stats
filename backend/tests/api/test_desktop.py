import asyncio
import gzip
import json
from datetime import UTC, datetime

import httpx
import pytest
import time_machine
from fastapi.testclient import TestClient

from statquest.api import schemas
from statquest.connectors.github import CONNECTOR
from statquest.connectors.github import profile as github_reads
from statquest.contracts import Event
from statquest.core import storage
from statquest.core.game import NullGameService
from statquest.core.settings import Settings
from statquest.main import create_app

API = "/api/v1"
METRICS = f"{API}/metrics/daily"
PROFILE = f"{API}/connectors/github/profile"
AVATAR = f"{API}/connectors/github/avatar"
GRAPHQL = "https://api.github.com/graphql"
AVATAR_UPSTREAM = "https://avatars.githubusercontent.com/u/42?s=128"
TOKEN = "fixture-only-statquest-token"


@pytest.fixture
def metrics_client(tmp_path):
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
                ]
                + [
                    Event(
                        source="apple_health",
                        source_event_id=kind,
                        kind=kind,
                        ts=start,
                        end_ts=sample_end,
                        value=30,
                        unit="minutes",
                    )
                    for kind, sample_end in [("workout", end), ("sleep", None)]
                ],
                end,
            )
        yield client


def test_daily_metrics_filter_by_source_and_use_local_end_day(metrics_client):
    response = metrics_client.get(
        METRICS,
        params={"source": "apple_health", "start": "2026-12-05", "end": "2026-12-05", "kinds": "sleep"},
    )
    assert response.status_code == 200
    assert [(row["day"], row["sum"]) for row in response.json()] == [("2026-12-05", 150)]
    assert response.json() == [
        {
            "day": "2026-12-05",
            "kind": "sleep",
            "unit": "minutes",
            "sum": 150,
            "avg": 150,
            "min": 150,
            "max": 150,
            "count": 1,
        }
    ]
    manual = metrics_client.get(
        METRICS, params={"source": "manual", "start": "2026-12-04", "end": "2026-12-05"}
    )
    assert manual.status_code == 200
    assert [(row["day"], row["sum"]) for row in manual.json()] == [("2026-12-05", 100)]


def test_daily_metrics_uses_start_for_workouts_and_sleep_without_an_end(metrics_client):
    response = metrics_client.get(
        METRICS, params={"source": "apple_health", "start": "2026-12-04", "end": "2026-12-04"}
    )
    assert response.status_code == 200
    assert [(row["day"], row["kind"], row["sum"]) for row in response.json()] == [
        ("2026-12-04", "sleep", 30),
        ("2026-12-04", "workout", 30),
    ]


def test_daily_metrics_defaults_to_current_local_day(metrics_client):
    with time_machine.travel(datetime(2026, 12, 4, 23, 45, tzinfo=UTC), tick=False):
        response = metrics_client.get(METRICS, params={"source": "apple_health", "kinds": "workout, sleep"})
    assert response.status_code == 200
    assert [row["day"] for row in response.json()] == ["2026-12-04", "2026-12-04", "2026-12-05"]


@pytest.mark.parametrize("source", ["apple_health", "unknown_source"])
def test_daily_metrics_empty_range(metrics_client, source):
    response = metrics_client.get(
        METRICS, params={"source": source, "start": "2026-12-06", "end": "2026-12-08"}
    )
    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.parametrize("source", ["../invalid", "", "GitHub"])
def test_daily_metrics_rejects_bad_source_id(metrics_client, source):
    response = metrics_client.get(METRICS, params={"source": source})
    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid connector id", "errors": []}


def test_daily_metrics_rejects_backwards_range(metrics_client):
    response = metrics_client.get(
        METRICS, params={"source": "apple_health", "start": "2026-12-06", "end": "2026-12-05"}
    )
    assert response.status_code == 422


@pytest.fixture
def github_settings(tmp_path):
    return Settings(
        data_dir=tmp_path,
        demo="false",
        log_level="DEBUG",
        connector_environment={"STATQUEST_GITHUB_TOKEN": TOKEN, "STATQUEST_GITHUB_USERNAME": "tester"},
    )


@pytest.fixture
def github_app(github_settings, respx_mock):
    empty_page = {"total_count": 0, "incomplete_results": False, "items": []}
    respx_mock.get("https://api.github.com/search/commits").respond(json=empty_page)
    respx_mock.get("https://api.github.com/search/issues").respond(json=empty_page)
    return create_app(github_settings, connectors=[CONNECTOR], game_service=NullGameService())


def test_github_profile_converts_authorized_graphql_response(github_app, respx_mock, caplog):
    route = respx_mock.post(GRAPHQL).respond(
        json={
            "data": {
                "user": {
                    "login": "tester",
                    "name": "Test Profile",
                    "databaseId": 42,
                    "repositories": {
                        "nodes": [
                            {"nameWithOwner": "tester/project", "isPrivate": False},
                            None,
                            {"nameWithOwner": "tester/private", "isPrivate": True},
                        ]
                    },
                    "contributionsCollection": {
                        "contributionCalendar": {
                            "totalContributions": 2,
                            "weeks": [{"contributionDays": [{"date": "2026-12-01", "contributionCount": 2}]}],
                        }
                    },
                }
            },
        },
    )
    with TestClient(github_app) as client:
        response = client.get(PROFILE)
    assert route.called
    request = route.calls.last.request
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert json.loads(request.content)["variables"] == {"login": "tester"}
    assert response.status_code == 200
    assert schemas.GitHubProfile.model_validate(response.json()).login == "tester"
    assert response.json() == {
        "login": "tester",
        "name": "Test Profile",
        "avatar_id": 42,
        "repositories": [
            {"name": "tester/project", "private": False},
            {"name": "tester/private", "private": True},
        ],
        "total_contributions": 2,
        "days": [{"day": "2026-12-01", "count": 2}],
        "partial": False,
    }
    assert TOKEN not in response.text
    assert TOKEN not in caplog.text
    assert all(call.request.url.host != "avatars.githubusercontent.com" for call in respx_mock.calls)


def test_github_profile_allows_unavailable_optional_data(github_app, respx_mock):
    respx_mock.post(GRAPHQL).respond(json={"data": {"user": {"login": "tester"}}})
    with TestClient(github_app) as client:
        response = client.get(PROFILE)
    assert response.status_code == 200
    assert response.json() == {
        "login": "tester",
        "name": None,
        "avatar_id": None,
        "repositories": [],
        "total_contributions": None,
        "days": [],
        "partial": False,
    }


def test_github_profile_preserves_available_data_with_graphql_errors(github_app, respx_mock, caplog):
    respx_mock.post(GRAPHQL).respond(
        json={
            "errors": [{"path": ["user", "repositories", "nodes", 1], "message": TOKEN}],
            "data": {
                "user": {
                    "login": "tester",
                    "name": "Test Profile",
                    "databaseId": 42,
                    "repositories": {
                        "nodes": [{"nameWithOwner": "tester/project", "isPrivate": False}, None],
                    },
                    "contributionsCollection": {
                        "contributionCalendar": {
                            "totalContributions": 2,
                            "weeks": [{"contributionDays": [{"date": "2026-12-01", "contributionCount": 2}]}],
                        }
                    },
                }
            },
        }
    )
    with TestClient(github_app) as client:
        response = client.get(PROFILE)
    assert response.status_code == 200
    assert response.json() == {
        "login": "tester",
        "name": "Test Profile",
        "avatar_id": 42,
        "repositories": [{"name": "tester/project", "private": False}],
        "total_contributions": 2,
        "days": [{"day": "2026-12-01", "count": 2}],
        "partial": True,
    }
    assert TOKEN not in response.text
    assert TOKEN not in caplog.text


@pytest.mark.parametrize("configuration", ["missing", "disabled", "invalid"])
def test_github_reads_with_unavailable_configuration(github_settings, respx_mock, configuration):
    if configuration == "missing":
        github_settings.connector_environment["STATQUEST_GITHUB_TOKEN"] = ""
    if configuration == "disabled":
        github_settings.connectors = "spotify"
    if configuration == "invalid":
        github_settings.connector_environment["STATQUEST_GITHUB_TOKEN"] = f"{TOKEN}\n"
    app = create_app(github_settings, connectors=[CONNECTOR], game_service=NullGameService())

    with TestClient(app) as client:
        response = client.get(PROFILE)
        assert response.status_code == 409
        assert TOKEN not in response.text
        if configuration != "invalid":
            assert client.get(f"{AVATAR}/42").status_code == 409
    assert not respx_mock.calls


@pytest.mark.parametrize(
    "upstream",
    [
        httpx.Response(401, text=TOKEN, extensions={"reason_phrase": TOKEN.encode()}),
        httpx.Response(403, text=TOKEN),
        httpx.Response(429, text=TOKEN),
        httpx.Response(200, text=TOKEN),
        httpx.Response(200, json={"data": {"user": None}}),
        httpx.Response(200, json={"data": {"user": {"login": "tester", "databaseId": 0}}}),
        httpx.Response(200, json={"data": {"user": {"login": "tester", "name": TOKEN}}}),
        httpx.Response(200, json={"errors": [{"message": TOKEN}]}),
        httpx.Response(200, json={"errors": [{"message": TOKEN}], "data": {"user": None}}),
        httpx.Response(200, json={"errors": [{"message": TOKEN}], "data": {"user": {"login": ""}}}),
        httpx.Response(200, json={"errors": [{"message": "partial"}], "data": {"user": {"login": TOKEN}}}),
        httpx.ReadTimeout(TOKEN),
    ],
    ids=[
        "unauthorized",
        "forbidden",
        "rate-limit",
        "invalid-json",
        "unknown-user",
        "invalid-avatar-id",
        "reflected-token",
        "graphql-errors-without-data",
        "graphql-errors-with-null-user",
        "graphql-errors-with-invalid-user",
        "graphql-errors-with-reflected-token",
        "timeout",
    ],
)
def test_github_profile_sanitizes_upstream_failures(github_app, respx_mock, caplog, upstream):
    route = respx_mock.post(GRAPHQL)
    if isinstance(upstream, httpx.Response):
        route.mock(return_value=upstream)
    else:
        route.mock(side_effect=upstream)
    with TestClient(github_app) as client:
        response = client.get(PROFILE)
    assert response.status_code == 502
    assert response.json() == {"detail": "GitHub profile is unavailable", "errors": []}
    assert TOKEN not in response.text
    assert TOKEN not in caplog.text


def test_github_profile_failure_does_not_block_event_sync(github_app, respx_mock):
    committed_at = datetime.now(UTC).replace(microsecond=0)
    respx_mock.get("https://api.github.com/search/commits").respond(
        json={
            "total_count": 1,
            "incomplete_results": False,
            "items": [
                {
                    "sha": "test-commit",
                    "repository": {"full_name": "tester/project"},
                    "commit": {"committer": {"date": committed_at.isoformat()}},
                }
            ],
        }
    )
    profile = respx_mock.post(GRAPHQL).respond(503)
    with TestClient(github_app) as client:
        assert client.get(PROFILE).status_code == 502
        response = client.post(f"{API}/connectors/github/sync")
        assert response.status_code == 202

    db = github_app.state.runtime.db
    runs = storage.sync_runs(db, "github", 10)
    assert all(run.status == "ok" for run in runs)
    run = next(run for run in runs if run.id == response.json()["run_id"])
    assert run.events_ingested == 1
    events = storage.events_page(db, "github", "commit", None, 10)
    assert [event.source_event_id for event in events.items] == ["test-commit"]
    assert profile.call_count == 1


def test_github_avatar_proxies_allowed_type_and_max_size_without_token(github_app, respx_mock):
    body = b"x" * (256 * 1024)
    route = respx_mock.get(AVATAR_UPSTREAM).respond(
        200,
        headers={"Content-Type": "Image/PNG; charset=binary", "Set-Cookie": "upstream-only"},
        content=body,
    )
    with TestClient(github_app) as client:
        response = client.get(f"{AVATAR}/42")
    assert response.status_code == 200
    assert response.content == body
    assert response.headers["Content-Type"] == "image/png"
    assert response.headers["Cache-Control"] == "private, max-age=3600"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert "Set-Cookie" not in response.headers
    assert "Authorization" not in route.calls.last.request.headers
    assert route.calls.last.request.headers["Accept-Encoding"] == "identity"


class OversizedAvatar(httpx.AsyncByteStream):
    async def __aiter__(self):
        yield b"x" * (256 * 1024)
        yield b"x"
        pytest.fail("the proxy kept reading after the size limit")


def test_github_avatar_stops_reading_when_stream_exceeds_limit(github_app, respx_mock):
    respx_mock.get(AVATAR_UPSTREAM).respond(
        200, headers={"Content-Type": "image/png"}, stream=OversizedAvatar()
    )
    with TestClient(github_app) as client:
        response = client.get(f"{AVATAR}/42")
    assert response.status_code == 502
    assert response.json() == {"detail": "GitHub avatar is unavailable", "errors": []}


@pytest.mark.parametrize(
    ("status", "headers", "body"),
    [
        (200, {"Content-Type": "image/svg+xml"}, b"<svg></svg>"),
        (200, {"Content-Type": "image/png", "Content-Encoding": "gzip"}, gzip.compress(b"encoded")),
        (200, {"Content-Type": "image/png"}, b""),
        (200, {}, b"untyped"),
        (302, {"Location": "https://example.test/redirect"}, b""),
        (404, {"Content-Type": "image/png"}, b"upstream error"),
    ],
    ids=["unsafe-type", "compressed", "empty", "no-type", "redirect", "upstream-error"],
)
def test_github_avatar_rejects_unusable_upstream(github_app, respx_mock, status, headers, body):
    respx_mock.get(AVATAR_UPSTREAM).respond(status, headers=headers, content=body)
    with TestClient(github_app) as client:
        response = client.get(f"{AVATAR}/42")
    assert response.status_code == 502
    assert response.json() == {"detail": "GitHub avatar is unavailable", "errors": []}


@pytest.mark.parametrize(
    "avatar_id", ["0", "-1", "abc", str(2**63), "+42", "4_2", "42.0", "042", "\uff14\uff12", "42%0A"]
)
def test_github_avatar_rejects_invalid_id_before_fetching(github_app, respx_mock, avatar_id):
    with TestClient(github_app) as client:
        assert client.get(f"{AVATAR}/{avatar_id}").status_code == 422
    assert all(call.request.url.host != "avatars.githubusercontent.com" for call in respx_mock.calls)


class StalledBody(httpx.AsyncByteStream):
    def __init__(self, body):
        self.body = body

    async def __aiter__(self):
        yield self.body[:1]
        await asyncio.sleep(0.5)
        yield self.body[1:]


@pytest.mark.parametrize(
    ("method", "url", "path", "media_type", "body", "deadline", "detail"),
    [
        (
            "POST",
            GRAPHQL,
            PROFILE,
            "application/json",
            b'{"data":{"user":{"login":"tester"}}}',
            "_PROFILE_DEADLINE_SECONDS",
            "GitHub profile is unavailable",
        ),
        (
            "GET",
            AVATAR_UPSTREAM,
            f"{AVATAR}/42",
            "image/png",
            b"image",
            "_AVATAR_DEADLINE_SECONDS",
            "GitHub avatar is unavailable",
        ),
    ],
    ids=["profile", "avatar"],
)
def test_github_reads_enforce_total_deadline(
    github_app, respx_mock, monkeypatch, method, url, path, media_type, body, deadline, detail
):
    monkeypatch.setattr(github_reads, deadline, 0.25)
    route = respx_mock.request(method, url).respond(
        200, headers={"Content-Type": media_type}, stream=StalledBody(body)
    )
    with TestClient(github_app) as client:
        response = client.get(path)
    assert route.called
    assert response.status_code == 502
    assert response.json() == {"detail": detail, "errors": []}
