"""Receive normalized measurements from external clients."""

import json
from datetime import datetime
from hashlib import sha256
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from statquest.contracts import (
    METRIC_KINDS,
    AttributeValue,
    Connector,
    ConnectorMode,
    Event,
    PayloadError,
    PushPayload,
    is_valid_kind,
)


class _WebhookEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    kind: str
    value: float
    unit: str | None = None
    ts: datetime | None = None
    end_ts: datetime | None = None
    id: str | None = Field(default=None, min_length=1, max_length=256)
    attributes: dict[str, AttributeValue] = Field(default_factory=dict, max_length=32)


class WebhookConnector(Connector):
    id = "webhook"
    display_name = "Webhook"
    description = "Receive measurements from scripts, devices, and automations."
    modes = frozenset({ConnectorMode.PUSH})
    docs_url = "docs/connectors/webhook.md"

    async def handle_push(self, payload: PushPayload) -> list[Event]:
        if payload.body is None:
            raise PayloadError("webhook requires a JSON body")
        if len(payload.body) > 5 * 1024 * 1024:
            raise PayloadError("webhook body exceeds 5 MiB")
        try:
            decoded = json.loads(payload.body)
        except (ValueError, RecursionError):
            raise PayloadError("invalid webhook JSON") from None

        if isinstance(decoded, dict) and "events" in decoded:
            entries = decoded["events"]
            if not isinstance(entries, list):
                raise PayloadError("events must be an array")
        else:
            entries = [decoded]
        if len(entries) > 1000:
            raise PayloadError("webhook accepts at most 1000 events")

        timezone = ZoneInfo(self.settings.timezone)
        now = datetime.now(timezone)
        events = []
        for index, entry in enumerate(entries):
            try:
                events.append(self._parse_event(entry, now, timezone))
            except PayloadError as exc:
                raise PayloadError(f"event[{index}]: {exc}") from None
        return events

    def _parse_event(self, entry: object, now: datetime, timezone: ZoneInfo) -> Event:
        if not isinstance(entry, dict):
            raise PayloadError("expected an object")
        try:
            item = _WebhookEvent.model_validate(entry)
        except ValidationError as exc:
            error = exc.errors(include_input=False, include_context=False)[0]
            field = error["loc"][0]
            if field not in _WebhookEvent.model_fields:
                raise PayloadError("unexpected field") from None
            if error["type"] == "finite_number":
                raise PayloadError(f"{field} must be finite") from None
            raise PayloadError(f"missing or invalid {field}") from None

        if not is_valid_kind(item.kind):
            raise PayloadError("unknown metric kind")
        metric = METRIC_KINDS.get(item.kind)
        unit = item.unit if item.unit is not None else (metric.unit if metric else None)
        if not unit:
            raise PayloadError("unit is required")
        ts = _localize(item.ts, timezone) if item.ts else now
        end_ts = _localize(item.end_ts, timezone) if item.end_ts else None
        event_id = item.id
        if event_id is None:
            # Keep existing IDs for clients that already send explicit timestamps.
            resolved = entry if item.ts is not None else entry | {"ts": ts.isoformat()}
            try:
                canonical = json.dumps(resolved, sort_keys=True, separators=(",", ":"), allow_nan=False)
            except (ValueError, OverflowError, RecursionError):
                raise PayloadError("invalid JSON event values") from None
            event_id = sha256(canonical.encode()).hexdigest()

        try:
            return Event(
                source=self.id,
                source_event_id=event_id,
                kind=item.kind,
                ts=ts,
                end_ts=end_ts,
                value=item.value,
                unit=unit,
                attributes=item.attributes,
            )
        except ValidationError:
            if metric and unit != metric.unit:
                raise PayloadError(f"{metric.id} requires unit {metric.unit!r}") from None
            if end_ts is not None and end_ts < ts:
                raise PayloadError("end_ts must be >= ts") from None
            raise PayloadError("invalid measurement") from None


def _localize(value: datetime, timezone: ZoneInfo) -> datetime:
    return value.replace(tzinfo=timezone) if value.tzinfo is None else value


CONNECTOR = WebhookConnector
