"""Poll GitHub search and pull-request review activity."""

import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import httpx
from pydantic import AwareDatetime, BaseModel, Field, TypeAdapter, ValidationError

from statquest.contracts import (
    ConfigField,
    Connector,
    ConnectorAuthError,
    ConnectorConfigError,
    ConnectorError,
    ConnectorMode,
    ConnectorSettings,
    Event,
    HealthStatus,
    PullResult,
)

_API = httpx.URL("https://api.github.com")
_SECOND = timedelta(seconds=1)
_SEARCH_CAP = 1000
_PAGE_SIZE = 100
_SEARCH_REQUEST_LIMIT = 30
_REPO_URL = re.compile(r"https://api\.github\.com/repos/([\w-]+/[\w.-]+)", re.ASCII)
type _PullAction = Literal["opened", "merged", "reviewed"]
_PR_DATE_FIELD: dict[_PullAction, str] = {"opened": "created", "merged": "merged", "reviewed": "updated"}


class _Repo(BaseModel):
    full_name: str


class _CommitDate(BaseModel):
    date: AwareDatetime


class _CommitDetails(BaseModel):
    committer: _CommitDate


class _Commit(BaseModel):
    sha: str = Field(min_length=1, max_length=256)
    repository: _Repo
    commit: _CommitDetails


class _PullDetails(BaseModel):
    merged_at: AwareDatetime | None = None


class _PullRequest(BaseModel):
    id: int = Field(gt=0)
    number: int = Field(gt=0)
    repository_url: str
    created_at: AwareDatetime
    pull_request: _PullDetails


class _User(BaseModel):
    login: str


class _Review(BaseModel):
    id: int = Field(gt=0)
    user: _User | None
    submitted_at: AwareDatetime | None = None


class _SearchPage[T: BaseModel](BaseModel):
    total_count: int
    incomplete_results: bool
    items: list[T]


class _SearchWindow(BaseModel):
    action: Literal["commit"] | _PullAction
    start: AwareDatetime
    end: AwareDatetime


class _PendingSearches(BaseModel):
    username: str
    end: AwareDatetime
    pr_start: AwareDatetime
    windows: list[_SearchWindow]


class _SplitSearch(Exception):
    """The search window needs to be divided to fit the result cap."""


class _SearchBudget:
    remaining = _SEARCH_REQUEST_LIMIT

    async def record_response(self, response: httpx.Response) -> None:
        if response.request.url.path not in {"/search/commits", "/search/issues"}:
            return
        self.remaining -= 1
        remaining = response.headers.get("X-RateLimit-Remaining", "")
        if response.headers.get("X-RateLimit-Resource") == "search" and re.fullmatch(
            r"[0-9]{1,9}", remaining
        ):
            self.remaining = min(self.remaining, int(remaining))


def _decode[T](adapter: TypeAdapter[T], response: httpx.Response) -> T:
    try:
        return adapter.validate_json(response.content)
    except ValidationError:
        raise ConnectorError("GitHub returned an invalid response") from None


_COMMIT_PAGE = TypeAdapter(_SearchPage[_Commit])
_PR_PAGE = TypeAdapter(_SearchPage[_PullRequest])
_PULL_DETAILS = TypeAdapter(_PullDetails)
_REVIEWS = TypeAdapter(list[_Review])
_USER = TypeAdapter(_User)


def github_credentials(settings: ConnectorSettings) -> tuple[str, str]:
    token = settings.require("token")
    username = settings.require("username")
    if not re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,37}[a-zA-Z0-9])?", username):
        raise ConnectorConfigError("invalid GitHub username")
    if not re.fullmatch(r"[!-~]+", token):
        raise ConnectorConfigError("invalid GitHub token format")
    return username, token


def _retry_hint(response: httpx.Response) -> str:
    after = response.headers.get("Retry-After", "")
    if re.fullmatch(r"[0-9]{1,9}", after):
        return f"retry after {int(after)} seconds"
    reset = response.headers.get("X-RateLimit-Reset", "")
    if response.headers.get("X-RateLimit-Remaining") == "0" and re.fullmatch(r"[0-9]{1,12}", reset):
        return f"retry after the rate limit reset (Unix timestamp {int(reset)})"
    return "retry after at least 60 seconds"


async def _get(
    client: httpx.AsyncClient, url: str | httpx.URL, params: dict[str, str] | None = None
) -> httpx.Response:
    try:
        response = await client.get(url, params=params)
    except httpx.RequestError:
        raise ConnectorError("GitHub request failed") from None

    if response.status_code == 401:
        raise ConnectorAuthError("GitHub rejected the token")
    if response.status_code == 422 and response.request.url.path in {"/search/commits", "/search/issues"}:
        raise ConnectorConfigError(
            "GitHub could not search for this account; check STATQUEST_GITHUB_USERNAME"
        )
    if response.status_code == 403:
        rate_limited = (
            response.headers.get("X-RateLimit-Remaining") == "0"
            or "Retry-After" in response.headers
            or b"rate limit" in response.content.lower()
        )
        if not rate_limited:
            raise ConnectorAuthError("GitHub denied permission to access this resource")
    if response.status_code in {403, 429}:
        raise ConnectorError(f"GitHub rate limit reached; {_retry_hint(response)}")
    if not response.is_success:
        raise ConnectorError(f"GitHub returned HTTP {response.status_code}")
    return response


async def _remaining_pages(client: httpx.AsyncClient, first: httpx.Response) -> AsyncIterator[httpx.Response]:
    response = first
    seen = {response.url}
    while next_link := response.links.get("next"):
        try:
            url = response.url.join(next_link["url"])
        except httpx.InvalidURL:
            raise ConnectorError("GitHub returned an invalid pagination link") from None
        if url.scheme != _API.scheme or url.netloc != _API.netloc or url.userinfo or url in seen:
            raise ConnectorError("GitHub returned an invalid pagination link")
        seen.add(url)
        response = await _get(client, url)
        yield response


def _search_date(ts: datetime) -> str:
    return ts.strftime("%Y-%m-%dT%H:%M:%SZ")


async def _search[T: BaseModel](
    client: httpx.AsyncClient,
    path: str,
    qualifiers: str,
    date_field: str,
    start: datetime,
    end: datetime,
    adapter: TypeAdapter[_SearchPage[T]],
) -> AsyncIterator[T]:
    query = f"{qualifiers} {date_field}:{_search_date(start)}..{_search_date(end)}"
    first = await _get(client, path, {"q": query, "per_page": str(_PAGE_SIZE)})
    page = _decode(adapter, first)
    if page.total_count > _SEARCH_CAP:
        if start >= end:
            raise ConnectorError("GitHub search cap exceeded for one second of activity")
        raise _SplitSearch

    if page.incomplete_results:
        raise ConnectorError("GitHub search results were incomplete; retry the sync")
    for item in page.items:
        yield item
    async for response in _remaining_pages(client, first):
        page = _decode(adapter, response)
        if page.incomplete_results or page.total_count > _SEARCH_CAP:
            raise ConnectorError("GitHub search results changed during pagination; retry the sync")
        for item in page.items:
            yield item


def _pr_event(source: str, identifier: str, repo: str, action: str, ts: datetime) -> Event:
    return Event(
        source=source,
        source_event_id=identifier,
        kind="pull_request",
        ts=ts,
        unit="count",
        value=1,
        attributes={"repo": repo, "action": action},
    )


def _window_start(
    now: datetime, since: datetime | None, state: dict[str, Any], overlap_days: int
) -> datetime:
    earliest = now - timedelta(days=90)
    if since is None:
        return earliest
    baseline = since
    cursor = state.get("cursor")
    if isinstance(cursor, str):
        try:
            parsed = datetime.fromisoformat(cursor)
        except ValueError:
            pass
        else:
            if parsed.tzinfo is not None and parsed <= now:
                baseline = parsed
    # Search indexing can lag, so replay a bounded overlap with the last successful pull.
    replay_start = min(baseline.astimezone(UTC), now) - timedelta(days=overlap_days)
    return max(earliest, replay_start.replace(microsecond=0))


def _pending_searches(
    now: datetime, since: datetime | None, state: dict[str, Any], username: str
) -> _PendingSearches:
    if "pending_searches" in state:
        try:
            pending = _PendingSearches.model_validate(state["pending_searches"])
        except ValidationError:
            pass
        else:
            if pending.username == username and pending.end <= now:
                return pending
    commit_start = _window_start(now, since, state, overlap_days=30)
    pr_start = _window_start(now, since, state, overlap_days=1)
    return _PendingSearches(
        username=username,
        end=now,
        pr_start=pr_start,
        windows=[
            _SearchWindow(action="commit", start=commit_start, end=now),
            *[_SearchWindow(action=action, start=pr_start, end=now) for action in _PR_DATE_FIELD],
        ],
    )


class GitHubConnector(Connector):
    id = "github"
    display_name = "GitHub"
    description = "Track commits and pull request activity on GitHub."
    modes = frozenset({ConnectorMode.PULL})
    config_fields = (
        ConfigField("token", "GitHub personal access token", secret=True),
        ConfigField("username", "GitHub username"),
    )
    default_interval_minutes = 60
    docs_url = "docs/connectors/github.md"

    def _client(self) -> tuple[httpx.AsyncClient, str]:
        username, token = github_credentials(self.settings)
        return (
            httpx.AsyncClient(
                base_url=_API,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                },
                timeout=20,
            ),
            username,
        )

    async def check(self) -> HealthStatus:
        try:
            client, _ = self._client()
            async with client:
                _decode(_USER, await _get(client, "/user"))
        except ConnectorError as exc:
            return HealthStatus(False, str(exc))
        return HealthStatus(True)

    async def pull(self, since: datetime | None, state: dict[str, Any]) -> PullResult:
        now = datetime.now(UTC).replace(microsecond=0)
        events: dict[str, Event] = {}
        client, username = self._client()
        pending = _pending_searches(now, since, state, username)
        budget = _SearchBudget()
        client.event_hooks["response"].append(budget.record_response)
        async with client:
            # A result window can require up to ten pages. Save unopened windows
            # before using up the search quota.
            while pending.windows and budget.remaining >= _SEARCH_CAP // _PAGE_SIZE:
                window = pending.windows[0]
                try:
                    async for event in self._window_events(client, pending, window):
                        events[event.source_event_id] = event
                except _SplitSearch:
                    middle = window.start + ((window.end - window.start) // _SECOND // 2) * _SECOND
                    pending.windows[:1] = [
                        _SearchWindow(action=window.action, start=window.start, end=middle),
                        _SearchWindow(action=window.action, start=middle + _SECOND, end=window.end),
                    ]
                else:
                    pending.windows.pop(0)
        next_state = (
            {"pending_searches": pending.model_dump(mode="json")}
            if pending.windows
            else {"cursor": pending.end.isoformat()}
        )
        return PullResult(list(events.values()), next_state)

    async def _window_events(
        self, client: httpx.AsyncClient, pending: _PendingSearches, window: _SearchWindow
    ) -> AsyncIterator[Event]:
        action, start, end = window.action, window.start, window.end
        username = pending.username
        if action == "commit":
            async for item in _search(
                client, "/search/commits", f"author:{username}", "committer-date", start, end, _COMMIT_PAGE
            ):
                committed_at = item.commit.committer.date
                if start <= committed_at <= end:
                    yield Event(
                        source=self.id,
                        source_event_id=item.sha,
                        kind="commit",
                        ts=committed_at,
                        unit="count",
                        value=1,
                        attributes={"repo": item.repository.full_name},
                    )
            return

        qualifier = "reviewed-by" if action == "reviewed" else "author"
        seen: set[int] = set()
        async for pr in _search(
            client,
            "/search/issues",
            f"is:pr {qualifier}:{username}",
            _PR_DATE_FIELD[action],
            start,
            end,
            _PR_PAGE,
        ):
            if pr.id in seen:
                continue
            seen.add(pr.id)
            match = _REPO_URL.fullmatch(pr.repository_url)
            if match is None:
                raise ConnectorError("GitHub returned an invalid repository URL")
            repo = match[1]
            path = f"/repos/{repo}/pulls/{pr.number}"
            if action == "reviewed":
                async for review in self._reviews(client, path, username):
                    ts = review.submitted_at
                    # The review timestamp can precede this window's PR update.
                    if ts is not None and pending.pr_start <= ts <= pending.end:
                        yield _pr_event(self.id, f"review:{review.id}", repo, action, ts)
                continue
            ts = pr.created_at if action == "opened" else pr.pull_request.merged_at
            if action == "merged" and ts is None:
                ts = _decode(_PULL_DETAILS, await _get(client, path)).merged_at
            if ts is not None and start <= ts <= end:
                yield _pr_event(self.id, f"pr:{pr.id}:{action}", repo, action, ts)

    async def _reviews(self, client: httpx.AsyncClient, path: str, username: str) -> AsyncIterator[_Review]:
        response = await _get(client, f"{path}/reviews", {"per_page": "100"})
        login = username.lower()
        for review in _decode(_REVIEWS, response):
            if review.user and review.user.login.lower() == login:
                yield review
        async for page in _remaining_pages(client, response):
            for review in _decode(_REVIEWS, page):
                if review.user and review.user.login.lower() == login:
                    yield review


CONNECTOR = GitHubConnector
