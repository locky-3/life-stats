"""Apple Health export imports and iOS Shortcuts pushes."""

import asyncio
import hashlib
import json
import logging
import math
import os
import re
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import IO
from xml.etree.ElementTree import Element, ParseError
from zipfile import BadZipFile, ZipFile, is_zipfile
from zoneinfo import ZoneInfo

from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import iterparse
from pydantic import BaseModel, StrictBool, StrictFloat

from statquest.contracts import METRIC_KINDS, Connector, ConnectorMode, Event, PayloadError, PushPayload

logger = logging.getLogger(__name__)

MAX_XML_BYTES = 8 * 1024**3
MAX_COMPRESSION_RATIO = 250
MAX_SHORTCUT_BYTES = 5 * 1024**2
EXPORT_MEMBER = "apple_health_export/export.xml"
SLEEP_TYPE = "HKCategoryTypeIdentifierSleepAnalysis"
SLEEP_SESSION_GAP = timedelta(hours=2)
HOUR = timedelta(hours=1)
LATEST_HOUR_START = datetime.max.replace(tzinfo=UTC) - HOUR
ASLEEP = frozenset(
    {
        "HKCategoryValueSleepAnalysisAsleep",
        "HKCategoryValueSleepAnalysisAsleepUnspecified",
        "HKCategoryValueSleepAnalysisAsleepCore",
        "HKCategoryValueSleepAnalysisAsleepDeep",
        "HKCategoryValueSleepAnalysisAsleepREM",
        "1",
        "3",
        "4",
        "5",
    }
)
QUANTITY_TYPES = {
    "HKQuantityTypeIdentifierStepCount": "steps",
    "HKQuantityTypeIdentifierDistanceWalkingRunning": "distance",
    "HKQuantityTypeIdentifierDistanceCycling": "distance",
    "HKQuantityTypeIdentifierActiveEnergyBurned": "active_energy",
    "HKQuantityTypeIdentifierRestingHeartRate": "resting_hr",
    "HKQuantityTypeIdentifierHeartRateVariabilitySDNN": "hrv",
}
AGGREGATE_KINDS = frozenset({"steps", "distance", "active_energy"})
# Kinds an export can produce: mapped quantity types, workouts and sleep sessions.
EXPORT_KINDS = frozenset({*QUANTITY_TYPES.values(), "workout", "sleep"})
UNIT_FACTORS = {
    "steps": {"count": 1.0},
    "distance": {"m": 1.0, "km": 1000.0, "mi": 1609.344, "ft": 0.3048, "cm": 0.01, "yd": 0.9144},
    "active_energy": {"kcal": 1.0, "Cal": 1.0, "cal": 0.001, "kJ": 1.0 / 4.184, "J": 1.0 / 4184},
    "resting_hr": {"bpm": 1.0, "count/min": 1.0},
    "hrv": {"ms": 1.0, "s": 1000.0},
    "workout": {"min": 1.0, "hr": 60.0, "h": 60.0, "s": 1.0 / 60},
}
DEVICE_MODEL = re.compile(r"(?:^|,\s*)model:\s*([^,>]+)")
SHORTCUT_VALUE_RANGES = {
    "temperature": (-273.15, math.inf),
    "mood": (1.0, 5.0),
    "humidity": (0.0, 100.0),
}


class KindsError(ValueError):
    """Raised for an invalid Apple Health `kinds` selection; the message is client-safe."""


def _quoted(kinds: list[str]) -> str:
    return ", ".join(f"'{kind}'" for kind in kinds)


def parse_kinds(kinds: str | None, *, export_import: bool = False) -> list[str] | None:
    """Parse a comma-separated `kinds` filter for range deletion or an export import.

    Deletion accepts every built-in kind, because Shortcuts can store any of them. An export import
    also requires at least one kind the export can produce, otherwise it could only ever accept 0.
    Mixed lists stay valid so one list can drive both the delete and the repair import.
    """
    if kinds is None:
        return None
    selected = [kind.strip() for kind in kinds.split(",")]
    unknown = [kind for kind in selected if kind not in METRIC_KINDS]
    if unknown:
        plural = "s" if len(unknown) > 1 else ""
        raise KindsError(f"unknown kind{plural} {_quoted(unknown)}; allowed: {', '.join(METRIC_KINDS)}")
    if export_import and not EXPORT_KINDS.intersection(selected):
        unsupported = _quoted(list(dict.fromkeys(selected)))
        supported = ", ".join(kind for kind in METRIC_KINDS if kind in EXPORT_KINDS)
        raise KindsError(f"export import does not support kind(s) {unsupported}; supported: {supported}")
    return selected


def _identity(*parts: object) -> str:
    content = json.dumps(parts, default=str, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(content.encode()).hexdigest()


def _shortcut_identity(kind: str, start: datetime, end: datetime, value: float | None) -> str:
    if value is None:
        return _identity("shortcut-total", kind, start, end)
    return _identity("shortcut", kind, start, end, value)


def is_shortcut_event(identity: str, kind: str, start: datetime, end: datetime | None, value: float) -> bool:
    if end is None:
        return False
    start, end = start.astimezone(UTC), end.astimezone(UTC)
    if identity in (
        _shortcut_identity(kind, start, end, None),
        _shortcut_identity(kind, start, end, value),
    ):
        return True
    # Storage may normalize signed zero while the JSON used for hashing distinguishes it.
    return value == 0 and identity == _shortcut_identity(kind, start, end, -value)


def _event(
    identity: str, kind: str, start: datetime, end: datetime, value: float, sport: str | None = None
) -> Event:
    return Event(
        source="apple_health",
        source_event_id=identity,
        kind=kind,
        ts=start,
        end_ts=end,
        value=value,
        unit=METRIC_KINDS[kind].unit,
        attributes={"sport": sport} if sport else {},
    )


def _time(value: str, timezone: ZoneInfo) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone)
    return parsed.astimezone(UTC)


def _interval(start: str, end: str, timezone: ZoneInfo) -> tuple[datetime, datetime]:
    begin, finish = _time(start, timezone), _time(end, timezone)
    if finish < begin:
        raise ValueError("invalid interval")
    return begin, finish


def _quantity(kind: str, value: str, unit: str) -> float:
    number = float(value) * UNIT_FACTORS[kind][unit]
    if not math.isfinite(number) or number < 0:
        raise ValueError("invalid quantity")
    return number


def _top_level_records(stream: IO[bytes]) -> Iterator[Element]:
    stack: list[Element] = []
    # Apple exports declare their XML structure in an internal DTD.
    for action, element in iterparse(
        stream, events=("start", "end"), forbid_dtd=False, forbid_entities=True, forbid_external=True
    ):
        if action == "start":
            if not stack and element.tag != "HealthData":
                raise PayloadError("Expected an Apple Health HealthData XML export")
            if len(stack) >= 64:
                raise PayloadError("Apple Health XML is nested too deeply")
            stack.append(element)
            continue
        if len(stack) == 2 and element.tag in {"Record", "Workout"}:
            yield element
        stack.pop()
        if stack:
            stack[-1].remove(element)
        element.clear()


def _sleep_events(ranges: set[tuple[datetime, datetime]]) -> Iterator[Event]:
    segments = iter(sorted(ranges))
    first = next(segments, None)
    if first is None:
        return
    session_start, session_end = first
    asleep = session_end - session_start
    for start, end in segments:
        if start - session_end > SLEEP_SESSION_GAP:
            yield _event(
                _identity(SLEEP_TYPE, session_start, session_end),
                "sleep",
                session_start,
                session_end,
                asleep.total_seconds() / 60,
            )
            session_start, session_end = start, end
            asleep = end - start
        elif end > session_end:
            asleep += end - max(start, session_end)
            session_end = end
    yield _event(
        _identity(SLEEP_TYPE, session_start, session_end),
        "sleep",
        session_start,
        session_end,
        asleep.total_seconds() / 60,
    )


def _parse_export(stream: IO[bytes], timezone: ZoneInfo, payload: PushPayload) -> list[Event]:
    events: dict[str, Event] = {}
    totals: dict[tuple[str, datetime], dict[tuple[str, str], float]] = {}
    sleep: set[tuple[datetime, datetime]] = set()
    skipped = 0
    selected = payload.import_kinds
    for element in _top_level_records(stream):
        attr = element.attrib
        workout = element.tag == "Workout"
        record_type = attr.get("workoutActivityType", "Workout") if workout else attr.get("type", "")
        kind = "workout" if workout else QUANTITY_TYPES.get(record_type)
        if kind is None and record_type == SLEEP_TYPE and attr.get("value") in ASLEEP:
            kind = "sleep"
        if kind is None or (selected is not None and kind not in selected):
            continue

        try:
            start, end = _interval(attr["startDate"], attr["endDate"], timezone)
            # Filter the Health samples before combining them into hours or sleep sessions.
            anchor = end if workout or kind == "sleep" else start
            if (payload.import_since is not None and anchor <= payload.import_since) or (
                payload.import_until is not None and anchor > payload.import_until
            ):
                continue
            if kind == "sleep":
                if end > start:
                    sleep.add((start, end))
                continue
            device = DEVICE_MODEL.search(attr.get("device", ""))
            source = (attr.get("sourceName", ""), device[1].strip() if device else "")
            if workout:
                duration = attr.get("duration")
                value = (
                    _quantity(kind, duration, attr.get("durationUnit", "min"))
                    if duration is not None
                    else (end - start).total_seconds() / 60
                )
            else:
                value = _quantity(kind, attr["value"], attr["unit"])
            if kind in AGGREGATE_KINDS:
                hour = start.astimezone(timezone).replace(minute=0, second=0, microsecond=0).astimezone(UTC)
                if hour > LATEST_HOUR_START:
                    raise ValueError("invalid bucket interval")
                by_source = totals.setdefault((record_type, hour), {})
                total = by_source.get(source, 0) + value
                if not math.isfinite(total):
                    raise ValueError("invalid bucket total")
                by_source[source] = total
            else:
                identity = _identity(record_type, start, end, source, value)
                sport = record_type.removeprefix("HKWorkoutActivityType") if workout else None
                events[identity] = _event(identity, kind, start, end, value, sport)
        except (KeyError, ValueError, OverflowError):
            skipped += 1

    result = list(events.values())
    result.extend(_sleep_events(sleep))
    for (record_type, hour), by_source in sorted(totals.items()):
        identity = _identity(record_type, hour)
        result.append(
            _event(
                identity,
                QUANTITY_TYPES[record_type],
                hour,
                hour + HOUR,
                max(by_source.values()),
            )
        )
    if skipped:
        logger.warning("Apple Health export skipped %d malformed records", skipped)
    return result


def _read_zip(stream: IO[bytes], timezone: ZoneInfo, payload: PushPayload) -> list[Event]:
    with ZipFile(stream) as archive:
        exports = []
        for member in archive.infolist():
            name = member.orig_filename
            path = PurePosixPath(name)
            if path.is_absolute() or ".." in path.parts or any(char in name for char in "\\:\x00"):
                raise PayloadError("Apple Health ZIP contains an unsafe path")
            if name == EXPORT_MEMBER:
                exports.append(member)
        if len(exports) != 1:
            raise PayloadError(f"Apple Health ZIP must contain exactly one {EXPORT_MEMBER}")
        member = exports[0]
        if member.file_size > MAX_XML_BYTES:
            raise PayloadError("Apple Health ZIP export exceeds 8 GiB uncompressed")
        if member.file_size > MAX_COMPRESSION_RATIO * max(member.compress_size, 1):
            raise PayloadError("Apple Health ZIP export exceeds the maximum compression ratio")
        with archive.open(member) as xml:
            return _parse_export(xml, timezone, payload)


def _read_export(path: Path, timezone: ZoneInfo, payload: PushPayload) -> list[Event]:
    try:
        with path.open("rb") as stream:
            if os.fstat(stream.fileno()).st_size > MAX_XML_BYTES:
                raise PayloadError("Apple Health upload exceeds 8 GiB")
            zipped = is_zipfile(stream)
            stream.seek(0)
            if zipped:
                return _read_zip(stream, timezone, payload)
            return _parse_export(stream, timezone, payload)
    except DefusedXmlException:
        raise PayloadError("XML entities and external references are forbidden") from None
    except (OSError, EOFError, BadZipFile, RuntimeError, ParseError, ValueError, OverflowError):
        raise PayloadError("Unable to read the Apple Health XML or ZIP export") from None


class ShortcutSample(BaseModel):
    type: str
    value: StrictFloat
    start: str
    end: str
    aggregate: StrictBool = False


class ShortcutPayload(BaseModel):
    samples: list[ShortcutSample]


def _read_shortcut(body: bytes, timezone: ZoneInfo) -> list[Event]:
    if len(body) > MAX_SHORTCUT_BYTES:
        raise PayloadError("Apple Health Shortcuts payload exceeds 5 MiB")
    try:
        samples = ShortcutPayload.model_validate_json(body).samples
    except ValueError:
        raise PayloadError("Invalid Apple Health Shortcuts JSON payload") from None
    events: dict[str, Event] = {}
    for index, sample in enumerate(samples):
        try:
            start, end = _interval(sample.start, sample.end, timezone)
            lower, upper = SHORTCUT_VALUE_RANGES.get(sample.type, (0.0, math.inf))
            if not math.isfinite(sample.value) or not lower <= sample.value <= upper:
                raise PayloadError(f"Apple Health Shortcuts samples[{index}].value is out of range")
            identity = _shortcut_identity(sample.type, start, end, None if sample.aggregate else sample.value)
            events[identity] = _event(identity, sample.type, start, end, sample.value)
        except (KeyError, ValueError, OverflowError):
            raise PayloadError(f"Invalid Apple Health Shortcuts samples[{index}]") from None
    return list(events.values())


class AppleHealthConnector(Connector):
    id = "apple_health"
    display_name = "Apple Health"
    description = "Import a Health export or push normalized samples from iOS Shortcuts."
    modes = frozenset({ConnectorMode.PUSH})
    docs_url = "docs/connectors/apple_health.md"

    async def handle_push(self, payload: PushPayload) -> list[Event]:
        timezone = ZoneInfo(self.settings.timezone)
        if payload.file_path is not None and payload.body is None:
            return await asyncio.to_thread(_read_export, payload.file_path, timezone, payload)
        if payload.body is not None and payload.file_path is None:
            return await asyncio.to_thread(_read_shortcut, payload.body, timezone)
        raise PayloadError("Provide either an Apple Health export file or Shortcuts JSON")


CONNECTOR = AppleHealthConnector
