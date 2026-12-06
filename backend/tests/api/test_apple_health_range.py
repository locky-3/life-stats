from datetime import UTC, datetime, timedelta
from io import BytesIO
from unittest.mock import Mock
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from statquest.connectors.apple_health import CONNECTOR, EXPORT_MEMBER, SLEEP_TYPE
from statquest.contracts import METRIC_KINDS, Event
from statquest.core import storage
from statquest.core.game import NullGameService
from statquest.core.settings import Settings
from statquest.main import create_app

API = "/api/v1"
HEALTH = f"{API}/connectors/apple_health"
EVENTS = f"{HEALTH}/events"
HEADERS = {"Authorization": "Bearer fixture-only"}
DAY = "2026-03-29"
DAY_QUERY = {"start": DAY, "end": DAY}


def health_app(tmp_path, *, engine=False):
    settings = Settings(
        data_dir=tmp_path,
        timezone="Europe/Warsaw",
        demo="false",
        connectors="apple_health",
        webhook_token="fixture-only",
    )
    return create_app(settings, connectors=[CONNECTOR], game_service=None if engine else NullGameService())


@pytest.fixture
def client(tmp_path):
    with TestClient(health_app(tmp_path)) as client:
        yield client


def delete(client, **params):
    response = client.delete(EVENTS, params={**DAY_QUERY, **params}, headers=HEADERS)
    assert response.status_code == 200, response.text
    return response.json()["deleted"]


def source_metrics(client, day):
    response = client.get(f"{API}/metrics/daily", params={"source": "apple_health", "start": day, "end": day})
    assert response.status_code == 200, response.text
    return {row["kind"]: (row["sum"], row["count"]) for row in response.json()}


@pytest.mark.parametrize(
    ("day", "start", "end"),
    [
        ("2026-03-29", "2026-03-28T23:00:00Z", "2026-03-29T22:00:00Z"),
        ("2026-10-25", "2026-10-24T22:00:00Z", "2026-10-25T23:00:00Z"),
    ],
)
def test_delete_matches_local_metrics_on_dst_days(client, caplog, monkeypatch, day, start, end):
    first, after = datetime.fromisoformat(start), datetime.fromisoformat(end)
    before, last = first - timedelta(microseconds=1), after - timedelta(microseconds=1)
    runtime = client.app.state.runtime
    recompute = Mock()
    monkeypatch.setattr(runtime.ingestion, "request_recompute", recompute)

    def event(id, kind, ts, end_ts=None, source="apple_health"):
        return Event(
            source=source,
            source_event_id=id,
            kind=kind,
            ts=ts,
            end_ts=end_ts,
            value=1,
            unit=METRIC_KINDS[kind].unit,
        )

    rows = [
        event("before", "steps", before),
        event("first", "steps", first),
        event("last", "steps", last),
        event("after", "steps", after),
        event("woke-today", "sleep", first - timedelta(hours=2), first + timedelta(hours=6)),
        event("wakes-tomorrow", "sleep", last, after),
        event("sleep-without-end", "sleep", last),
        event("workout-started-yesterday", "workout", before, first),
        event("workout-started-today", "workout", last, after),
        event("first", "steps", first, source="manual"),
        event("first", "steps", first, source="webhook"),
    ]
    with storage.transaction(runtime.db) as con:
        storage.upsert_events(con, rows, datetime.now(UTC))

    assert source_metrics(client, day) == {"sleep": (2, 2), "steps": (2, 2), "workout": (1, 1)}
    assert delete(client, start=day, end=day, kinds="steps, sleep") == 4
    assert source_metrics(client, day) == {"workout": (1, 1)}
    assert delete(client, start=day, end=day, kinds="steps, sleep") == 0
    recompute.assert_called_once_with()
    assert [record.getMessage() for record in caplog.records if record.name == "statquest.api.data"] == [
        "Deleted 4 Apple Health events",
        "Deleted 0 Apple Health events",
    ]
    with runtime.db.connect() as con:
        remaining = set(con.execute("SELECT source, source_event_id FROM raw_events").fetchall())
    assert remaining == {
        ("apple_health", "before"),
        ("apple_health", "after"),
        ("apple_health", "wakes-tomorrow"),
        ("apple_health", "workout-started-yesterday"),
        ("apple_health", "workout-started-today"),
        ("manual", "first"),
        ("webhook", "first"),
    }


def test_delete_requires_token_and_enforces_origin_guard(client, monkeypatch):
    for headers in ({}, {"Authorization": "Bearer wrong"}):
        response = client.delete(EVENTS, params=DAY_QUERY, headers=headers)
        assert response.status_code == 401
        assert response.headers["WWW-Authenticate"] == "Bearer"
    response = client.delete(EVENTS, params=DAY_QUERY, headers={**HEADERS, "Origin": "https://other.invalid"})
    assert response.status_code == 403
    monkeypatch.setattr(client.app.state.runtime.settings, "webhook_token", None)
    assert client.delete(EVENTS, params=DAY_QUERY, headers=HEADERS).status_code == 503


@pytest.mark.parametrize(
    "params",
    [
        {"start": "2026-03-30"},
        {"start": "2026-02-29"},
        {"start": "1774738800"},
        {"start": "2016-03-21"},
        {"kinds": "steps,unrecognized"},
        {"kinds": ""},
        {"origin": "phone"},
    ],
)
def test_delete_rejects_invalid_query(client, params):
    assert client.delete(EVENTS, params={**DAY_QUERY, **params}, headers=HEADERS).status_code == 422


def test_delete_unknown_kinds_are_named(client):
    response = client.delete(EVENTS, params={**DAY_QUERY, "kinds": "steps, foo,bar"}, headers=HEADERS)
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail.startswith("unknown kinds 'foo', 'bar'; allowed: steps, workout,")


def test_delete_accepts_shortcuts_only_kinds(client):
    assert delete(client, kinds="mood,temperature,humidity,co2") == 0


def test_delete_allows_3660_inclusive_days(client):
    assert delete(client, start="2016-03-22") == 0


def quantity(record_type, unit, start, end, value):
    return (
        f'<Record type="HKQuantityTypeIdentifier{record_type}" unit="{unit}" sourceName="Watch" '
        f'startDate="{DAY}T{start}+02:00" endDate="{DAY}T{end}+02:00" value="{value}"/>'
    )


def step(start, end, value):
    return quantity("StepCount", "count", start, end, value)


def sleep(start, end):
    return (
        f'<Record type="{SLEEP_TYPE}" value="1" startDate="{DAY}T{start}+02:00" endDate="{DAY}T{end}+02:00"/>'
    )


def workout(start, end):
    return (
        f'<Workout workoutActivityType="HKWorkoutActivityTypeRunning" '
        f'startDate="{DAY}T{start}+02:00" endDate="{DAY}T{end}+02:00"/>'
    )


def upload(client, *records, zip_export=False, **params):
    xml = "<HealthData>" + "".join(records) + "</HealthData>"
    name, body = "export.xml", xml.encode()
    if zip_export:
        buffer = BytesIO()
        with ZipFile(buffer, "w") as archive:
            archive.writestr(EXPORT_MEMBER, body)
        name, body = "export.zip", buffer.getvalue()
    return client.post(f"{HEALTH}/import", params=params, files={"file": (name, body)})


def push(client, kind, start, end, value, *, aggregate=False, end_day=DAY):
    sample = {
        "type": kind,
        "start": f"{DAY}T{start}+02:00",
        "end": f"{end_day}T{end}+02:00",
        "value": value,
        "aggregate": aggregate,
    }
    response = client.post(f"{HEALTH}/push", json={"samples": [sample]}, headers=HEADERS)
    assert response.status_code == 200, response.text
    assert response.json() == {"accepted": 1}


def test_upload_window_filters_samples_before_aggregation(client):
    response = upload(
        client,
        step("08:10:00", "08:11:00", 1),
        step("08:15:00", "08:23:00", 2),
        step("08:20:00", "08:21:00", 4),
        step("08:21:00", "08:22:00", 8),
        sleep("08:09:00", "08:10:00"),
        sleep("08:14:00", "08:15:00"),
        sleep("08:19:00", "08:20:00"),
        sleep("08:20:00", "08:21:00"),
        workout("08:00:00", "08:10:00"),
        workout("08:00:00", "08:20:00"),
        workout("08:15:00", "08:21:00"),
        zip_export=True,
        since=f"{DAY}T06:10:00Z",
        until=f"{DAY}T08:20:00+02:00",
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"accepted": 3}
    assert source_metrics(client, DAY) == {"steps": (6, 1), "sleep": (2, 1), "workout": (20, 1)}


@pytest.mark.parametrize(
    "params",
    [
        {"until": f"{DAY}T08:20:00"},
        {"since": DAY},
        {"until": "1774738800"},
        {"since": f"{DAY}T08:21:00+02:00", "until": f"{DAY}T06:20:00Z"},
        {"since": f"{DAY}T08:20:00+02:00", "until": f"{DAY}T06:20:00Z"},
    ],
)
def test_upload_rejects_invalid_windows(client, params):
    assert upload(client, **params).status_code == 422


KIND_ERROR = {
    "steps,unrecognized": "unknown kind 'unrecognized';",
    "": "unknown kind '';",
    "steps,,sleep": "unknown kind '';",
}


@pytest.mark.parametrize("kinds", ["steps,unrecognized", "", "steps,,sleep"])
def test_upload_rejects_invalid_kinds(client, kinds):
    response = client.post(f"{HEALTH}/import", params={"kinds": kinds})
    assert response.status_code == 422
    assert response.json()["detail"].startswith(KIND_ERROR[kinds])
    assert "allowed: steps, workout, distance," in response.json()["detail"]


@pytest.mark.parametrize("kinds", ["mood", "mood, screen_time"])
def test_upload_rejects_kinds_the_export_cannot_produce(client, kinds):
    response = upload(client, step("08:25:00", "08:26:00", 200), kinds=kinds)
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert "export import does not support" in detail
    assert "'mood'" in detail
    assert ("'screen_time'" in detail) == ("screen_time" in kinds)
    assert "supported: steps, workout, distance, active_energy, sleep, resting_hr, hrv" in detail
    assert source_metrics(client, DAY) == {}


def test_upload_filters_kinds_without_time_bounds(client):
    response = upload(
        client,
        step("08:25:00", "08:26:00", 200),
        sleep("08:15:00", "08:45:00"),
        workout("08:00:00", "08:20:00"),
        quantity("DistanceWalkingRunning", "m", "08:15:00", "08:16:00", 100),
        kinds="steps, sleep, mood",
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"accepted": 2}
    assert source_metrics(client, DAY) == {"sleep": (30, 1), "steps": (200, 1)}


def test_upload_combines_kinds_with_both_time_bounds(client):
    response = upload(
        client,
        step("08:10:00", "08:11:00", 1),
        step("08:15:00", "08:16:00", 2),
        step("08:20:00", "08:21:00", 4),
        step("08:21:00", "08:22:00", 8),
        sleep("08:15:00", "08:16:00"),
        kinds="steps",
        since=f"{DAY}T06:10:00Z",
        until=f"{DAY}T08:20:00+02:00",
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"accepted": 1}
    assert source_metrics(client, DAY) == {"steps": (6, 1)}


def test_delete_shortcut_sample_preserves_export(client):
    response = upload(client, workout("08:00:00", "08:20:00"))
    assert response.status_code == 200, response.text
    push(client, "workout", "08:00:00", "08:20:00", 20)
    assert source_metrics(client, DAY) == {"workout": (40, 2)}
    assert delete(client, origin="shortcuts") == 1
    assert source_metrics(client, DAY) == {"workout": (20, 1)}
    assert delete(client, origin="shortcuts") == 0
    assert delete(client, origin="export") == 1
    assert source_metrics(client, DAY) == {}


def test_overlap_recovery_recomputes_single_count_metrics(tmp_path):
    kinds = "steps,sleep,workout"
    records = (
        step("08:15:00", "08:16:00", 100),
        step("08:25:00", "08:26:00", 200),
        sleep("07:45:00", "08:15:00"),
        sleep("08:15:00", "08:45:00"),
        workout("07:55:00", "08:15:00"),
        workout("08:10:00", "08:35:00"),
        quantity("DistanceWalkingRunning", "m", "08:15:00", "08:16:00", 100),
        quantity("DistanceWalkingRunning", "m", "08:25:00", "08:26:00", 200),
        quantity("ActiveEnergyBurned", "kcal", "08:15:00", "08:16:00", 10),
        quantity("ActiveEnergyBurned", "kcal", "08:25:00", "08:26:00", 20),
    )
    with TestClient(health_app(tmp_path, engine=True)) as client:
        response = upload(client, *records, zip_export=True)
        assert response.status_code == 200, response.text
        push(client, "steps", "08:15:00", "00:00:00", 200, aggregate=True, end_day="2026-03-30")
        push(client, "sleep", "08:15:00", "12:00:00", 30, aggregate=True)
        push(client, "workout", "08:10:00", "08:35:00", 25)

        def dashboard_metrics():
            recompute = client.post(f"{API}/recompute")
            assert recompute.status_code == 200, recompute.text
            assert recompute.json()["ok"], recompute.text
            response = client.get(f"{API}/metrics/daily", params=DAY_QUERY)
            assert response.status_code == 200, response.text
            rows = response.json()
            metrics = {row["kind"]: (row["sum"], row["count"]) for row in rows}
            assert len(metrics) == len(rows)
            return metrics

        def untouched_rows():
            with client.app.state.runtime.db.connect() as con:
                return con.execute("""
                    SELECT * FROM raw_events
                    WHERE source = 'apple_health' AND kind IN ('distance', 'active_energy')
                    ORDER BY source_event_id
                """).fetchall()

        untouched_metrics = {"active_energy": (30, 1), "distance": (300, 1)}
        assert dashboard_metrics() == {
            **untouched_metrics,
            "sleep": (90, 2),
            "steps": (500, 2),
            "workout": (70, 3),
        }
        before = untouched_rows()
        assert len(before) == 2
        assert delete(client, origin="export", kinds=kinds) == 4
        state = client.get(f"{API}/connectors").json()
        assert next(row for row in state if row["id"] == "apple_health")["events_total"] == 5
        assert source_metrics(client, DAY) == {
            **untouched_metrics,
            "sleep": (30, 1),
            "steps": (200, 1),
            "workout": (25, 1),
        }
        response = upload(client, *records, zip_export=True, kinds=kinds, until=f"{DAY}T08:15:00+02:00")
        assert response.status_code == 200, response.text
        assert response.json() == {"accepted": 3}
        assert untouched_rows() == before
        assert dashboard_metrics() == {
            **untouched_metrics,
            "sleep": (60, 2),
            "steps": (300, 2),
            "workout": (45, 2),
        }
