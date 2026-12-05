"""Apple Health export imports and iOS Shortcuts pushes."""

import asyncio
import hashlib
import json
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
from pydantic import BaseModel, StrictFloat

from statquest.contracts import METRIC_KINDS, Connector, ConnectorMode, Event, PayloadError, PushPayload

MAX_XML_BYTES = 8 * 1024**3
MAX_COMPRESSION_RATIO = 250
MAX_SHORTCUT_BYTES = 5 * 1024**2
EXPORT_MEMBER = "apple_health_export/export.xml"
SLEEP_TYPE = "HKCategoryTypeIdentifierSleepAnalysis"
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
UNIT_FACTORS = {
    "steps": {"count": 1.0},
    "distance": {"m": 1.0, "km": 1000.0, "mi": 1609.344, "ft": 0.3048, "cm": 0.01},
    "active_energy": {"kcal": 1.0, "kJ": 1.0 / 4.184, "J": 1.0 / 4184},
    "resting_hr": {"bpm": 1.0, "count/min": 1.0},
    "hrv": {"ms": 1.0, "s": 1000.0},
    "workout": {"min": 1.0, "hr": 60.0, "h": 60.0, "s": 1.0 / 60},
}
DEVICE_MODEL = re.compile(r"(?:^|,\s*)model:\s*([^,>]+)")


def _identity(*parts: object) -> str:
    content = json.dumps(parts, default=str, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(content.encode()).hexdigest()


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
    sessions: list[tuple[datetime, datetime]] = []
    for start, end in sorted(ranges):
        if sessions and start <= sessions[-1][1]:
            first, previous_end = sessions[-1]
            sessions[-1] = (first, max(previous_end, end))
        else:
            sessions.append((start, end))
    for start, end in sessions:
        minutes = (end - start).total_seconds() / 60
        yield _event(_identity(SLEEP_TYPE, start, end), "sleep", start, end, minutes)


def _parse_export(stream: IO[bytes], timezone: ZoneInfo) -> list[Event]:
    events: dict[str, Event] = {}
    totals: dict[tuple[str, datetime], dict[tuple[str, str], float]] = {}
    sleep: set[tuple[datetime, datetime]] = set()
    for element in _top_level_records(stream):
        attr = element.attrib
        workout = element.tag == "Workout"
        record_type = attr.get("workoutActivityType", "Workout") if workout else attr.get("type", "")
        kind = "workout" if workout else QUANTITY_TYPES.get(record_type)
        if kind is None and (record_type != SLEEP_TYPE or attr.get("value") not in ASLEEP):
            continue

        start, end = _interval(attr["startDate"], attr["endDate"], timezone)
        if kind is None:
            if end > start:
                sleep.add((start, end))
            continue
        device = DEVICE_MODEL.search(attr.get("device", ""))
        source = (attr.get("sourceName", ""), device[1].strip() if device else "")
        if workout:
            value = (
                _quantity(kind, attr["duration"], attr.get("durationUnit", "min"))
                if "duration" in attr
                else (end - start).total_seconds() / 60
            )
            identity = _identity(record_type, start, end, source, value)
            events[identity] = _event(
                identity, kind, start, end, value, record_type.removeprefix("HKWorkoutActivityType")
            )
        else:
            value = _quantity(kind, attr["value"], attr["unit"])
            if kind in AGGREGATE_KINDS:
                hour = start.astimezone(timezone).replace(minute=0, second=0, microsecond=0).astimezone(UTC)
                by_source = totals.setdefault((record_type, hour), {})
                by_source[source] = by_source.get(source, 0) + value
            else:
                identity = _identity(record_type, start, end, source, value)
                events[identity] = _event(identity, kind, start, end, value)

    result = list(events.values())
    result.extend(_sleep_events(sleep))
    for (record_type, hour), by_source in sorted(totals.items()):
        identity = _identity(record_type, hour)
        result.append(
            _event(
                identity,
                QUANTITY_TYPES[record_type],
                hour,
                hour + timedelta(hours=1),
                max(by_source.values()),
            )
        )
    return result


def _read_zip(stream: IO[bytes], timezone: ZoneInfo) -> list[Event]:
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
            return _parse_export(xml, timezone)


def _read_export(path: Path, timezone: ZoneInfo) -> list[Event]:
    try:
        with path.open("rb") as stream:
            if os.fstat(stream.fileno()).st_size > MAX_XML_BYTES:
                raise PayloadError("Apple Health upload exceeds 8 GiB")
            zipped = is_zipfile(stream)
            stream.seek(0)
            if zipped:
                return _read_zip(stream, timezone)
            return _parse_export(stream, timezone)
    except DefusedXmlException:
        raise PayloadError("XML entities and external references are forbidden") from None
    except (OSError, EOFError, BadZipFile, RuntimeError, ParseError):
        raise PayloadError("Unable to read the Apple Health XML or ZIP export") from None
    except (KeyError, ValueError, OverflowError):
        raise PayloadError("Apple Health export contains an invalid supported record") from None


class ShortcutSample(BaseModel):
    type: str
    value: StrictFloat
    start: str
    end: str


class ShortcutPayload(BaseModel):
    samples: list[ShortcutSample]


def _read_shortcut(body: bytes, timezone: ZoneInfo) -> list[Event]:
    if len(body) > MAX_SHORTCUT_BYTES:
        raise PayloadError("Apple Health Shortcuts payload exceeds 5 MiB")
    try:
        samples = ShortcutPayload.model_validate_json(body).samples
        events: dict[str, Event] = {}
        for sample in samples:
            start, end = _interval(sample.start, sample.end, timezone)
            identity = _identity("shortcut", sample.type, start, end, sample.value)
            events[identity] = _event(identity, sample.type, start, end, sample.value)
    except (KeyError, ValueError, OverflowError):
        raise PayloadError("Invalid Apple Health Shortcuts sample or JSON payload") from None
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
            return await asyncio.to_thread(_read_export, payload.file_path, timezone)
        if payload.body is not None and payload.file_path is None:
            return await asyncio.to_thread(_read_shortcut, payload.body, timezone)
        raise PayloadError("Provide either an Apple Health export file or Shortcuts JSON")


CONNECTOR = AppleHealthConnector
