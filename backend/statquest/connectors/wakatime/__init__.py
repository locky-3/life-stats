"""Poll daily language totals from WakaTime or a compatible Wakapi server."""

import re
from base64 import b64encode
from collections.abc import AsyncGenerator
from contextlib import aclosing
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError

from statquest.contracts import (
    AttributeValue,
    ConfigField,
    Connector,
    ConnectorAuthError,
    ConnectorConfigError,
    ConnectorError,
    ConnectorMode,
    Event,
    HealthStatus,
    PullResult,
)

_DEFAULT_URL = "https://wakatime.com/api/v1"
_SUMMARIES = "users/current/summaries"
_DAY = timedelta(days=1)


class _Range(BaseModel):
    day: date | AwareDatetime = Field(alias="date")
    start: AwareDatetime | None = None

    def local_day(self, zone: ZoneInfo) -> date:
        # Wakapi can use the response time for range.date. Its range.start
        # represents the day being summarized.
        if self.start is not None:
            return self.start.astimezone(zone).date()
        if isinstance(self.day, datetime):
            return self.day.astimezone(zone).date()
        return self.day


class _Language(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    name: str = Field(min_length=1, max_length=245)
    total_seconds: float = Field(ge=0)
    project: str | None = None


class _Project(BaseModel):
    name: str = Field(min_length=1)


class _Summary(BaseModel):
    range: _Range
    languages: list[_Language]
    projects: list[_Project] = Field(default_factory=list)
    project: str | None = None


class _Page(BaseModel):
    data: list[_Summary]
    next_page: int | None = Field(default=None, ge=1)


async def _get(
    client: httpx.AsyncClient, url: str | httpx.URL, params: dict[str, str] | None = None
) -> httpx.Response:
    try:
        response = await client.get(url, params=params)
    except httpx.RequestError:
        raise ConnectorError("WakaTime request failed") from None

    if response.status_code == 401:
        raise ConnectorAuthError("WakaTime rejected the API key or access token")
    if response.status_code == 403:
        raise ConnectorAuthError("WakaTime denied permission to access this resource")
    if response.status_code == 429:
        retry_after = response.headers.get("Retry-After", "")
        if re.fullmatch(r"[0-9]{1,9}", retry_after):
            raise ConnectorError(f"WakaTime rate limit reached; retry after {int(retry_after)} seconds")
        raise ConnectorError("WakaTime rate limit reached; retry on the next sync")
    if not response.is_success:
        raise ConnectorError(f"WakaTime returned HTTP {response.status_code}")
    return response


async def _summaries(
    client: httpx.AsyncClient, start: date, end: date, zone: ZoneInfo
) -> AsyncGenerator[tuple[date, _Summary]]:
    params = {"start": start.isoformat(), "end": end.isoformat(), "timezone": zone.key}
    first = await _get(client, _SUMMARIES, params)
    response = first
    seen = {first.url}
    while True:
        try:
            page = _Page.model_validate_json(response.content)
        except ValidationError:
            raise ConnectorError("WakaTime returned an invalid summaries response") from None
        for summary in page.data:
            day = summary.range.local_day(zone)
            if start <= day <= end:
                yield day, summary

        if next_link := response.links.get("next"):
            try:
                url = response.url.join(next_link["url"])
            except httpx.InvalidURL:
                raise ConnectorError("WakaTime returned an invalid pagination link") from None
        elif page.next_page is not None:
            url = first.url.copy_merge_params({"page": str(page.next_page)})
        else:
            return
        if (
            url.scheme != first.url.scheme
            or url.netloc != first.url.netloc
            or url.path != first.url.path
            or url.userinfo
            or url in seen
        ):
            raise ConnectorError("WakaTime returned an invalid pagination link")
        seen.add(url)
        response = await _get(client, url)


class WakaTimeConnector(Connector):
    id = "wakatime"
    display_name = "WakaTime"
    description = "Track total coding time per language from WakaTime or Wakapi."
    modes = frozenset({ConnectorMode.PULL})
    config_fields = (
        ConfigField("api_key", "WakaTime personal OAuth token or Wakapi API key", secret=True),
        ConfigField("base_url", "WakaTime-compatible API URL", required=False, default=_DEFAULT_URL),
    )
    default_interval_minutes = 60
    docs_url = "docs/connectors/wakatime.md"

    def _client(self) -> httpx.AsyncClient:
        key = self.settings.require("api_key")
        base_url = self.settings.get("base_url") or _DEFAULT_URL
        try:
            url = httpx.URL(base_url)
        except httpx.InvalidURL:
            raise ConnectorConfigError("invalid WakaTime base_url") from None
        if url.scheme not in {"https", "http"} or not url.host or url.userinfo or url.query or url.fragment:
            raise ConnectorConfigError("invalid WakaTime base_url")
        if key.startswith("waka_tok_"):
            if not re.fullmatch(r"[!-~]+", key):
                raise ConnectorConfigError("invalid WakaTime access token format")
            authorization = f"Bearer {key}"
        else:
            authorization = f"Basic {b64encode(key.encode()).decode('ascii')}"
        return httpx.AsyncClient(base_url=url, headers={"Authorization": authorization}, timeout=20)

    async def check(self) -> HealthStatus:
        try:
            zone = self._timezone()
            today = datetime.now(zone).date()
            async with (
                self._client() as client,
                aclosing(_summaries(client, today, today, zone)) as summaries,
            ):
                await anext(summaries, None)
        except ConnectorError as exc:
            return HealthStatus(False, str(exc))
        return HealthStatus(True)

    def _timezone(self) -> ZoneInfo:
        try:
            return ZoneInfo(self.settings.timezone)
        except (ValueError, ZoneInfoNotFoundError):
            raise ConnectorConfigError("WakaTime requires a valid IANA timezone") from None

    async def pull(self, since: datetime | None, state: dict[str, Any]) -> PullResult:
        zone = self._timezone()
        today = datetime.now(zone).date()
        start = today - timedelta(days=89) if since is None else today - _DAY
        events: dict[str, Event] = {}

        async with self._client() as client:
            while start <= today:
                end = min(start + timedelta(days=6), today)
                async for day, summary in _summaries(client, start, end, zone):
                    project = summary.project
                    if project is None and len(summary.projects) == 1:
                        project = summary.projects[0].name
                    stamp = datetime.combine(day, time(), tzinfo=zone)
                    for language in summary.languages:
                        identifier = f"{day}:{language.name}"
                        attributes: dict[str, AttributeValue] = {"language": language.name}
                        name = language.project or project
                        if name:
                            attributes["project"] = name
                        events[identifier] = Event(
                            source=self.id,
                            source_event_id=identifier,
                            kind="coding_time",
                            ts=stamp,
                            value=language.total_seconds / 60,
                            unit="minutes",
                            attributes=attributes,
                        )
                start = end + _DAY
        return PullResult(list(events.values()))


CONNECTOR = WakaTimeConnector
