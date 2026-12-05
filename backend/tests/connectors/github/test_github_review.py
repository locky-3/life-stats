"""Reviewer-added regression tests (ws-connectors-a, claude review). Remove the xfail marks once fixed."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx
import time_machine

from statquest.connectors.github import CONNECTOR
from statquest.contracts import ConnectorSettings

_API = "https://api.github.com"
_NOW = datetime(2026, 12, 5, 12, tzinfo=UTC)
_SHA = "c" * 40


@pytest.mark.xfail(
    strict=True,
    reason="review: commit search filters on committer-date and only covers default branches; "
    "commits made on a feature branch days ago reach the index only when the PR is merged "
    "(merge commit / rebase keeps their dates), but later pulls replay just one day",
)
@time_machine.travel(_NOW, tick=False)
@respx.mock
async def test_commits_merged_later_with_older_committer_dates_are_counted() -> None:
    # A feature-branch commit authored 5 days ago, merged to the default branch 30 minutes ago:
    # it becomes searchable only now, but keeps its committer date.
    committed = _NOW - timedelta(days=5)

    def commits(request: httpx.Request) -> httpx.Response:
        interval = request.url.params["q"].split("committer-date:", 1)[1]
        lower, upper = (datetime.fromisoformat(v) for v in interval.split(".."))
        items = []
        if lower <= committed <= upper:
            items.append(
                {
                    "sha": _SHA,
                    "repository": {"full_name": "demo/lantern-cli"},
                    "commit": {"committer": {"date": committed.isoformat()}},
                }
            )
        return httpx.Response(
            200, json={"total_count": len(items), "incomplete_results": False, "items": items}
        )

    respx.get(f"{_API}/search/commits").mock(side_effect=commits)
    respx.get(f"{_API}/search/issues").respond(
        json={"total_count": 0, "incomplete_results": False, "items": []}
    )
    connector = CONNECTOR(ConnectorSettings({"token": "ghp_FAKE_TEST_TOKEN", "username": "demo-user"}))
    last_sync = _NOW - timedelta(hours=1)
    result = await connector.pull(last_sync, {"cursor": last_sync.isoformat()})
    assert _SHA in {event.source_event_id for event in result.events}
