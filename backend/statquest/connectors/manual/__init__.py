"""Manual measurements entered through the local API."""

from datetime import datetime
from math import isfinite
from uuid import uuid4
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from statquest.api.schemas import ManualEntryIn
from statquest.contracts import (
    METRIC_KINDS,
    Connector,
    ConnectorMode,
    Event,
    PayloadError,
    PushPayload,
    is_valid_kind,
)


class ManualConnector(Connector):
    id = "manual"
    display_name = "Manual Entry"
    description = "Record measurements and notes by hand."
    modes = frozenset({ConnectorMode.PUSH})
    docs_url = "docs/connectors/manual.md"

    async def handle_push(self, payload: PushPayload) -> list[Event]:
        if payload.body is None:
            raise PayloadError("manual entry requires a JSON body")
        if len(payload.body) > 5 * 1024 * 1024:
            raise PayloadError("manual entry body exceeds 5 MiB")
        try:
            entry = ManualEntryIn.model_validate_json(payload.body)
        except ValidationError as exc:
            error = exc.errors(include_input=False, include_context=False)[0]
            field = error["loc"]
            message = f"invalid {field[0]}" if field else "expected a JSON manual entry object"
            raise PayloadError(message) from None

        if not is_valid_kind(entry.kind):
            raise PayloadError("unknown metric kind")
        metric = METRIC_KINDS.get(entry.kind)
        unit = entry.unit if entry.unit is not None else (metric.unit if metric else None)
        if not unit:
            raise PayloadError("unit is required")
        timezone = ZoneInfo(self.settings.timezone)
        ts = _localize(entry.ts, timezone) if entry.ts else datetime.now(timezone)
        end_ts = _localize(entry.end_ts, timezone) if entry.end_ts else None
        try:
            return [
                Event(
                    source=self.id,
                    source_event_id=str(uuid4()),
                    kind=entry.kind,
                    ts=ts,
                    end_ts=end_ts,
                    value=entry.value,
                    unit=unit,
                    attributes={"note": entry.note} if entry.note is not None else {},
                )
            ]
        except ValidationError:
            if metric and unit != metric.unit:
                raise PayloadError(f"{metric.id} requires unit {metric.unit!r}") from None
            if end_ts is not None and end_ts < ts:
                raise PayloadError("end_ts must be >= ts") from None
            if not isfinite(entry.value):
                raise PayloadError("value must be finite") from None
            raise PayloadError("invalid metric kind or measurement") from None


def _localize(value: datetime, timezone: ZoneInfo) -> datetime:
    return value.replace(tzinfo=timezone) if value.tzinfo is None else value


CONNECTOR = ManualConnector
