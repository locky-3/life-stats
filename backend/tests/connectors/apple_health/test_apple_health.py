import json
import tracemalloc
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from statquest.connectors.apple_health import CONNECTOR
from statquest.contracts import ConnectorSettings, PayloadError, PushPayload

FIXTURE = Path(__file__).with_name("export.xml")
MEMBER = "apple_health_export/export.xml"


@pytest.fixture
def health():
    return CONNECTOR(ConnectorSettings({}, timezone="Europe/Warsaw"))


async def test_xml_maps_records_and_dedupes_watch_and_phone(health):
    payload = PushPayload("application/xml", {}, file_path=FIXTURE)
    events = await health.handle_push(payload)
    assert events == await health.handle_push(payload)
    assert len({event.source_event_id for event in events}) == len(events)
    assert sorted((event.kind, event.value, event.unit) for event in events) == [
        ("active_energy", pytest.approx(100), "kcal"),
        ("distance", 1500, "meters"),
        ("distance", 1609.344, "meters"),
        ("hrv", 48.5, "ms"),
        ("resting_hr", 54, "bpm"),
        ("sleep", 45, "minutes"),
        ("sleep", 300, "minutes"),
        ("steps", 300, "count"),
        ("workout", 30, "minutes"),
    ]
    first_sleep = next(event for event in events if event.kind == "sleep" and event.value == 300)
    assert first_sleep.ts.isoformat() == "2025-02-01T22:00:00+00:00"
    assert first_sleep.end_ts.isoformat() == "2025-02-02T03:00:00+00:00"
    workout = next(event for event in events if event.kind == "workout")
    assert workout.attributes == {"sport": "Running"}


async def test_zip_reads_only_export_xml(health, tmp_path):
    path = tmp_path / "upload.tmp"
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        archive.write(FIXTURE, MEMBER)
        archive.writestr("apple_health_export/workout-routes/ignored.gpx", "private route")
    events = await health.handle_push(PushPayload("application/octet-stream", {}, file_path=path))
    assert events == await health.handle_push(PushPayload("application/xml", {}, file_path=FIXTURE))
    assert path.exists()


@pytest.mark.parametrize(
    ("name", "extra", "match"),
    [
        (MEMBER, ("../unused.txt", b"fixture"), "unsafe path"),
        (MEMBER, ("other/file.txt", b"fixture"), "compression ratio"),
        ("export.xml", None, "exactly one"),
    ],
)
async def test_unsafe_zip_is_rejected(health, tmp_path, name, extra, match):
    path = tmp_path / "export.zip"
    data = b"x" * (2 * 1024 * 1024) if match == "compression ratio" else FIXTURE.read_bytes()
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        archive.writestr(name, data)
        if extra:
            archive.writestr(*extra)
    with pytest.raises(PayloadError, match=match):
        await health.handle_push(PushPayload("application/zip", {}, file_path=path))


async def test_entity_declarations_are_rejected(health, tmp_path):
    path = tmp_path / "export.xml"
    path.write_text('<!DOCTYPE HealthData [<!ENTITY fixture SYSTEM "urn:fixture">]><HealthData/>')
    with pytest.raises(PayloadError, match="entities"):
        await health.handle_push(PushPayload("application/xml", {}, file_path=path))


async def test_large_xml_does_not_retain_parsed_elements(health, tmp_path):
    path = tmp_path / "export.xml"
    record = (
        b'<Record type="HKQuantityTypeIdentifierStepCount" sourceName="Fixture Watch" value="1" '
        b'unit="count" startDate="2025-02-02 08:00:00 +0100" endDate="2025-02-02 08:01:00 +0100"/>\n'
    )
    chunk = record * 3000
    with path.open("wb") as stream:
        stream.write(b"<HealthData>\n")
        for _ in range(100):
            stream.write(chunk)
        stream.write(b"</HealthData>")
    assert path.stat().st_size >= 50_000_000

    tracemalloc.start()
    try:
        events = await health.handle_push(PushPayload("application/xml", {}, file_path=path))
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert len(events) == 1
    assert events[0].value == 300_000
    assert peak < 8 * 1024 * 1024


async def test_shortcut_samples_have_stable_ids_and_canonical_units(health):
    samples = {
        "samples": [
            {"type": "steps", "value": 1234, "start": "2025-02-02T08:00:00", "end": "2025-02-02T08:10:00"}
        ]
    }
    payload = PushPayload("application/json", {}, body=json.dumps(samples).encode())
    events = await health.handle_push(payload)
    assert events == await health.handle_push(payload)
    assert [(event.kind, event.value, event.unit) for event in events] == [("steps", 1234, "count")]
    assert events[0].ts.isoformat() == "2025-02-02T07:00:00+00:00"


@pytest.mark.parametrize(
    "body",
    [
        b"broken json",
        b'{"samples":[{"type":"unknown","value":12}]}',
        b'{"samples":[{"type":"steps","value":true,"start":"2025-01-01","end":"2025-01-02"}]}',
        b'{"samples":[{"type":"steps","value":12,"start":"2025-01-02","end":"2025-01-01"}]}',
    ],
)
async def test_invalid_shortcut_payload(health, body):
    with pytest.raises(PayloadError, match="Shortcuts"):
        await health.handle_push(PushPayload("application/json", {}, body=body))
