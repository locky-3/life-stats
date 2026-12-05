"""Strava activity summaries with bounded backfill and rate-aware pagination."""

import asyncio
import hashlib
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx
from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from statquest.connectors.spotify._oauth import (
    HTTP_TIMEOUT,
    OAuthPullConnector,
    Tokens,
    aware_timestamp,
    parse_tokens,
    request_json,
    retry_seconds,
)
from statquest.contracts import ConnectorError, ConnectorSettings, Event, PullResult

TOKEN_URL = "https://www.strava.com/api/v3/oauth/token"  # noqa: S105
ACTIVITIES_URL = "https://www.strava.com/api/v3/athlete/activities"
LATE_UPLOAD_WINDOW = 86_400


class Activity(BaseModel):
    id: int
    start_date: datetime
    moving_time: int = Field(ge=0)
    elapsed_time: int | None = Field(default=None, ge=0)
    distance: float = Field(ge=0, allow_inf_nan=False)
    sport_type: str | None = None
    type: str | None = None
    calories: float | None = Field(default=None, ge=0, allow_inf_nan=False)


_ACTIVITIES = TypeAdapter(list[Activity])


async def request_tokens(
    client: httpx.AsyncClient,
    client_id: str,
    client_secret: str,
    data: dict[str, str],
    *,
    retry_hint: Callable[[httpx.Headers], int] | None = None,
) -> Tokens:
    payload, _ = await request_json(
        client,
        "POST",
        TOKEN_URL,
        data={**data, "client_id": client_id, "client_secret": client_secret},
        retry_hint=retry_hint,
    )
    return parse_tokens(payload)


def _rate_limit_delay(headers: httpx.Headers, now: int) -> int:
    delay = 0
    for prefix in ("X-RateLimit", "X-ReadRateLimit"):
        try:
            quarter_limit, day_limit = map(int, headers[f"{prefix}-Limit"].split(","))
            quarter_used, day_used = map(int, headers[f"{prefix}-Usage"].split(","))
        except (KeyError, ValueError):
            continue
        if quarter_used >= quarter_limit:
            delay = max(delay, 900 - now % 900)
        if day_used >= day_limit:
            delay = max(delay, 86_400 - now % 86_400)
    return delay


class StravaConnector(OAuthPullConnector):
    id = "strava"
    display_name = "Strava"
    description = "Track workout duration, distance and available active energy."
    default_interval_minutes = 60
    docs_url = "docs/connectors/strava.md"

    def __init__(self, settings: ConnectorSettings) -> None:
        super().__init__(settings)
        self._pull_lock = asyncio.Lock()
        self._refresh_token: str | None = None
        self._retry_at = 0

    async def pull(self, since: datetime | None, state: dict[str, object]) -> PullResult:
        async with self._pull_lock:
            return await self._pull(since, state)

    async def _pull(self, since: datetime | None, state: dict[str, object]) -> PullResult:
        now = int(datetime.now(UTC).timestamp())
        configured = self.settings.require("refresh_token")
        fingerprint = hashlib.sha256(configured.encode()).hexdigest()
        if state.get("credential_fingerprint") not in (None, fingerprint):
            state = {}
            since = None
        retry_at = state.get("retry_at")
        if isinstance(retry_at, int):
            self._retry_at = max(self._retry_at, retry_at)
        if self._retry_at > now:
            raise ConnectorError(f"Strava rate limit reached. Retry in {self._retry_at - now} seconds.")

        saved = state.get("refresh_token")
        refresh_token = self._refresh_token or (saved if isinstance(saved, str) and saved else configured)
        floor = now - 90 * 86_400
        after = floor
        cursor = state.get("cursor")
        if isinstance(cursor, int):
            after = max(floor, cursor - LATE_UPLOAD_WINDOW)
        elif since is not None:
            since_seconds = int(aware_timestamp(since, self.settings.timezone).timestamp())
            after = max(floor, since_seconds - LATE_UPLOAD_WINDOW)
        before, page = now, 1
        pending_after, pending_before, pending_page = (
            state.get("after"),
            state.get("before"),
            state.get("page"),
        )
        if (
            isinstance(pending_after, int)
            and isinstance(pending_before, int)
            and isinstance(pending_page, int)
            and pending_page > 1
        ):
            after, before, page = pending_after, pending_before, pending_page

        events: dict[str, Event] = {}
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            tokens = await request_tokens(
                client,
                self.settings.require("client_id"),
                self.settings.require("client_secret"),
                {"grant_type": "refresh_token", "refresh_token": refresh_token},
                retry_hint=self._record_rate_limit,
            )
            if tokens.refresh_token is None:
                raise ConnectorError("Strava did not return a refresh token")
            # Keep rotated credentials even if the following activity request fails.
            self._refresh_token = tokens.refresh_token
            for _ in range(100):
                payload, headers = await request_json(
                    client,
                    "GET",
                    ACTIVITIES_URL,
                    params={"after": after, "before": before, "per_page": 100, "page": page},
                    access_token=tokens.access_token,
                    retry_hint=self._record_rate_limit,
                )
                now = int(datetime.now(UTC).timestamp())
                delay = _rate_limit_delay(headers, now)
                if delay:
                    self._retry_at = now + delay
                try:
                    activities = _ACTIVITIES.validate_python(payload)
                    for activity in activities:
                        for event in self._events(activity):
                            events[event.source_event_id] = event
                except (ValidationError, OverflowError):
                    raise ConnectorError("Strava returned an invalid activity") from None
                if not activities:
                    return PullResult(
                        list(events.values()),
                        {
                            "cursor": before - 1,
                            "retry_at": self._retry_at,
                            "refresh_token": tokens.refresh_token,
                            "credential_fingerprint": fingerprint,
                        },
                    )
                page += 1
                if delay:
                    break
        return PullResult(
            list(events.values()),
            {
                "after": after,
                "before": before,
                "page": page,
                "retry_at": self._retry_at,
                "refresh_token": tokens.refresh_token,
                "credential_fingerprint": fingerprint,
            },
        )

    def _record_rate_limit(self, headers: httpx.Headers) -> int:
        now = int(datetime.now(UTC).timestamp())
        delay = max(retry_seconds(headers, 0), _rate_limit_delay(headers, now))
        if not delay:
            delay = 900 - now % 900
        self._retry_at = now + delay
        return delay

    def _events(self, activity: Activity) -> list[Event]:
        start = aware_timestamp(activity.start_date, self.settings.timezone).astimezone(UTC)
        elapsed = activity.elapsed_time if activity.elapsed_time is not None else activity.moving_time
        return [
            Event(
                source=self.id,
                source_event_id=f"{activity.id}:workout",
                kind="workout",
                ts=start,
                end_ts=start + timedelta(seconds=elapsed),
                value=activity.moving_time / 60,
                unit="minutes",
                attributes={
                    "sport": activity.sport_type or activity.type or "Unknown",
                    "distance_m": activity.distance,
                },
            ),
            Event(
                source=self.id,
                source_event_id=f"{activity.id}:distance",
                kind="distance",
                ts=start,
                value=activity.distance,
                unit="meters",
            ),
            *(
                [
                    Event(
                        source=self.id,
                        source_event_id=f"{activity.id}:active_energy",
                        kind="active_energy",
                        ts=start,
                        value=activity.calories,
                        unit="kcal",
                    )
                ]
                if activity.calories is not None
                else []
            ),
        ]


CONNECTOR = StravaConnector
