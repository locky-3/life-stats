import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx
import time_machine

from statquest.connectors.github import CONNECTOR
from statquest.contracts import ConnectorAuthError, ConnectorConfigError, ConnectorError, ConnectorSettings

_API = "https://api.github.com"
_REPO = "demo/lantern-cli"
_USER = "demo-user"
_TOKEN = "ghp_FAKE_TEST_TOKEN"
_NOW = datetime(2026, 12, 5, 12, tzinfo=UTC)
_CREATED = "2026-12-03T08:30:00Z"
_MERGED = "2026-12-04T09:30:00Z"
_REVIEWED = "2026-12-04T11:30:00Z"


def connector() -> CONNECTOR:
    return CONNECTOR(ConnectorSettings({"token": _TOKEN, "username": _USER}))


def commit(sha: str, timestamp: str = _CREATED) -> dict[str, object]:
    return {
        "sha": sha,
        "repository": {"id": 1296269, "full_name": _REPO, "private": False},
        "commit": {
            "message": "Draft the first lantern",
            "author": {"name": "Demo User", "date": timestamp},
            "committer": {"name": "Demo User", "date": timestamp},
        },
        "author": {"login": _USER},
    }


def pr(number: int, created: str = _CREATED) -> dict[str, object]:
    return {
        "id": 5000 + number,
        "number": number,
        "repository_url": f"{_API}/repos/{_REPO}",
        "pull_request": {"url": f"{_API}/repos/{_REPO}/pulls/{number}", "merged_at": None},
        "user": {"login": _USER},
        "title": "Tune the lantern's glow",
        "created_at": created,
        "updated_at": _REVIEWED,
    }


def review(review_id: int, user: str, submitted: str | None) -> dict[str, object]:
    return {
        "id": review_id,
        "user": {"login": user},
        "submitted_at": submitted,
        "state": "APPROVED" if submitted else "PENDING",
        "body": "Looks good",
        "commit_id": "a" * 40,
    }


def search(*items: dict[str, object], count: int | None = None) -> dict[str, object]:
    return {
        "total_count": len(items) if count is None else count,
        "incomplete_results": False,
        "items": items,
    }


@time_machine.travel(_NOW, tick=False)
@respx.mock
async def test_pull_paginates_search_and_reviews_and_reuses_ids() -> None:
    def commits(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == f"Bearer {_TOKEN}"
        query = request.url.params
        if query.get("page") == "2":
            return httpx.Response(200, json=search(commit("b" * 40, _REVIEWED), count=2))
        expected_start = "2026-09-06T12:00:00Z" if not start_dates else start_dates[-1]
        assert f"committer-date:{expected_start}.." in query["q"]
        link = request.url.copy_merge_params({"page": 2})
        return httpx.Response(
            200, json=search(commit("a" * 40), count=2), headers={"Link": f'<{link}>; rel="next"'}
        )

    def prs(request: httpx.Request) -> httpx.Response:
        q = request.url.params["q"]
        if "created:" in q:
            return httpx.Response(200, json=search(pr(12)))
        if "merged:" in q:
            return httpx.Response(200, json=search(pr(12)))
        assert f"reviewed-by:{_USER}" in q
        return httpx.Response(200, json=search(pr(13, "2024-01-01T00:00:00Z")))

    def reviews(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("page") == "2":
            return httpx.Response(200, json=[review(51, _USER, _REVIEWED), review(52, _USER, None)])
        link = request.url.copy_merge_params({"page": 2})
        return httpx.Response(
            200, json=[review(50, "another-user", _MERGED)], headers={"Link": f'<{link}>; rel="next"'}
        )

    start_dates: list[str] = []
    respx.get(f"{_API}/search/commits").mock(side_effect=commits)
    respx.get(f"{_API}/search/issues").mock(side_effect=prs)
    respx.get(f"{_API}/repos/{_REPO}/pulls/12").respond(
        json={"id": 5012, "number": 12, "merged_at": _MERGED, "state": "closed"}
    )
    respx.get(f"{_API}/repos/{_REPO}/pulls/13/reviews").mock(side_effect=reviews)

    first = await connector().pull(None, {})
    assert first.state == {"cursor": _NOW.isoformat()}
    events = {event.source_event_id: event for event in first.events}
    assert set(events) == {"a" * 40, "b" * 40, "pr:5012:opened", "pr:5012:merged", "review:51"}
    assert events["a" * 40].kind == "commit"
    assert events["a" * 40].attributes == {"repo": _REPO}
    assert events["pr:5012:merged"].ts == datetime.fromisoformat(_MERGED)
    assert events["review:51"].attributes == {"repo": _REPO, "action": "reviewed"}
    assert events["review:51"].ts == datetime.fromisoformat(_REVIEWED)
    assert (await connector().pull(None, {})).events == first.events

    start_dates.append("2026-11-05T12:00:00Z")
    with time_machine.travel(_NOW + timedelta(hours=1), tick=False):
        result = await connector().pull(_NOW - timedelta(days=7), first.state)
    assert {event.source_event_id for event in result.events} == {"a" * 40, "b" * 40}
    assert result.state == {"cursor": (_NOW + timedelta(hours=1)).isoformat()}


@respx.mock
async def test_check_calls_authenticated_user_endpoint() -> None:
    respx.get(f"{_API}/user", headers={"Authorization": f"Bearer {_TOKEN}"}).respond(
        json={"login": _USER, "id": 2}
    )
    assert (await connector().check()).ok


@pytest.mark.parametrize(
    ("code", "headers", "error", "match"),
    [
        (401, {}, ConnectorAuthError, "token"),
        (403, {}, ConnectorAuthError, "permission"),
        (403, {"Retry-After": "75"}, ConnectorError, "75 seconds"),
        (403, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1796472300"}, ConnectorError, "reset"),
        (422, {}, ConnectorConfigError, "STATQUEST_GITHUB_USERNAME"),
        (429, {"Retry-After": "90"}, ConnectorError, "90 seconds"),
        (502, {}, ConnectorError, "HTTP 502"),
    ],
)
@respx.mock
async def test_maps_http_errors_without_exposing_credentials(
    code: int, headers: dict[str, str], error: type[ConnectorError], match: str
) -> None:
    respx.get(f"{_API}/search/commits").respond(code, headers=headers, json={"message": _TOKEN})
    with pytest.raises(error, match=match) as exc:
        await connector().pull(None, {})
    assert _TOKEN not in str(exc.value)


@respx.mock
async def test_body_only_secondary_rate_limit() -> None:
    respx.get(f"{_API}/search/commits").respond(
        403, json={"message": "You have exceeded a secondary rate limit"}
    )
    with pytest.raises(ConnectorError, match="retry after at least 60 seconds") as exc:
        await connector().pull(None, {})
    assert not isinstance(exc.value, ConnectorAuthError)


@respx.mock
async def test_incomplete_search_is_reported() -> None:
    respx.get(f"{_API}/search/commits").respond(json=search() | {"incomplete_results": True})
    with pytest.raises(ConnectorError, match="results were incomplete"):
        await connector().pull(None, {})


@time_machine.travel(_NOW, tick=False)
@respx.mock
async def test_overfull_single_second_is_reported() -> None:
    respx.get(f"{_API}/search/commits").respond(json=search(count=1001))
    partial = await connector().pull(None, {})
    with pytest.raises(ConnectorError, match="cap exceeded for one second"):
        await connector().pull(_NOW, partial.state)


@respx.mock
async def test_rejects_a_pagination_link_outside_github() -> None:
    respx.get(f"{_API}/search/commits").respond(
        json=search(commit("a" * 40), count=2),
        headers={"Link": '<https://untrusted.invalid/search/commits?page=2>; rel="next"'},
    )
    with pytest.raises(ConnectorError, match="pagination"):
        await connector().pull(None, {})


@respx.mock
async def test_transport_timeout_is_safe() -> None:
    respx.get(f"{_API}/search/commits").mock(side_effect=httpx.ReadTimeout(_TOKEN))
    with pytest.raises(ConnectorError, match="request failed") as exc:
        await connector().pull(None, {})
    assert _TOKEN not in str(exc.value)


@pytest.mark.parametrize("values", [{}, {"token": _TOKEN}, {"token": _TOKEN, "username": "demo repo:other"}])
async def test_missing_or_invalid_config(values: dict[str, str]) -> None:
    configured = CONNECTOR(ConnectorSettings(values))
    with pytest.raises(ConnectorConfigError):
        await configured.pull(None, {})
    assert not (await configured.check()).ok


@respx.mock
async def test_invalid_api_response_fails_without_exposing_body() -> None:
    respx.get(f"{_API}/search/commits").respond(json={"items": [{"sha": _TOKEN}]})
    with pytest.raises(ConnectorError, match="response") as exc:
        await connector().pull(None, {})
    assert _TOKEN not in str(exc.value)


@time_machine.travel(_NOW, tick=False)
@respx.mock
async def test_splits_search_ranges_that_exceed_the_github_cap() -> None:
    ranges: list[tuple[datetime, datetime]] = []

    def commits(request: httpx.Request) -> httpx.Response:
        interval = request.url.params["q"].split("committer-date:", 1)[1]
        lower, upper = (datetime.fromisoformat(value) for value in interval.split(".."))
        ranges.append((lower, upper))
        if len(ranges) == 1:
            return httpx.Response(200, json=search(count=1001))
        if len(ranges) == 2:
            return httpx.Response(200, json=search(commit("a" * 40, lower.isoformat())))
        return httpx.Response(200, json=search(commit("b" * 40, upper.isoformat())))

    respx.get(f"{_API}/search/commits").mock(side_effect=commits)
    respx.get(f"{_API}/search/issues").respond(json=search())
    result = await connector().pull(None, {})
    assert {event.source_event_id for event in result.events} == {"a" * 40, "b" * 40}
    full, first, second = ranges
    assert (first[0], second[1]) == full
    assert second[0] - first[1] == timedelta(seconds=1)


@time_machine.travel(_NOW, tick=False)
@respx.mock
async def test_large_backfill_resumes_unsearched_windows_with_a_fresh_quota() -> None:
    requested: set[tuple[datetime, datetime, int]] = set()
    requests_this_minute = 0

    def commits(request: httpx.Request) -> httpx.Response:
        nonlocal requests_this_minute
        requests_this_minute += 1
        if requests_this_minute > 30:
            return httpx.Response(403, headers={"X-RateLimit-Remaining": "0"})
        interval = request.url.params["q"].split("committer-date:", 1)[1]
        lower, upper = (datetime.fromisoformat(value) for value in interval.split(".."))
        page = int(request.url.params.get("page", "1"))
        assert (lower, upper, page) not in requested
        requested.add((lower, upper, page))
        if upper - lower > timedelta(days=23):
            return httpx.Response(200, json=search(count=1001))
        link = request.url.copy_merge_params({"page": page + 1})
        return httpx.Response(
            200,
            json=search(commit(f"{int(lower.timestamp())}-{page}", lower.isoformat()), count=1000),
            headers={"Link": f'<{link}>; rel="next"'} if page < 10 else {},
        )

    respx.get(f"{_API}/search/commits").mock(side_effect=commits)
    prs = respx.get(f"{_API}/search/issues").respond(json=search())
    first = await connector().pull(None, {})
    assert 0 < len(first.events) < 40
    assert "cursor" not in first.state
    requests_this_minute = 0
    with time_machine.travel(_NOW + timedelta(hours=1), tick=False):
        second = await connector().pull(_NOW, json.loads(json.dumps(first.state)))
    assert 0 < len(second.events) < 40
    requests_this_minute = 0
    with time_machine.travel(_NOW + timedelta(hours=2), tick=False):
        third = await connector().pull(_NOW + timedelta(hours=1), second.state)
    assert third.state == {"cursor": _NOW.isoformat()}
    assert prs.call_count == 3
    assert len({event.source_event_id for event in first.events + second.events + third.events}) == 40
