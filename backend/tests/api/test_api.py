from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient

from statquest.api import schemas
from statquest.api.upload import MIB
from statquest.contracts import (
    METRIC_KINDS,
    ConfigField,
    Connector,
    ConnectorMode,
    Event,
    PayloadError,
    PullResult,
    RulesValidationError,
)
from statquest.core.settings import Settings
from statquest.main import create_app

API = "/api/v1"
NOW = datetime(2026, 12, 5, 12, tzinfo=UTC)
HEADERS = {"Authorization": "Bearer FAKE_WEBHOOK_TOKEN"}
TOKEN = "FAKE_CONNECTOR_SECRET"


class FakeGame:
    text = "version: 1"

    def recompute(self):
        return schemas.RecomputeResult(started_at=NOW, finished_at=NOW, days_computed=1, ok=True)

    def character(self, day=None):
        return schemas.Character(
            name="Tester",
            title="Apprentice",
            level=1,
            total_xp=0,
            xp_into_level=0,
            xp_for_next_level=100,
            xp_today=0,
            stats=[],
            active_buffs=[],
            streaks=[],
            as_of=day or NOW.date(),
        )

    def stat_breakdown(self, stat_id, day=None):
        if stat_id != "STR":
            raise KeyError(stat_id)
        return schemas.StatBreakdown(
            stat_id=stat_id,
            name="Strength",
            day=day or NOW.date(),
            value=1,
            base_value=1,
            daily_score=1,
            window_days=7,
            inputs=[],
            modifiers=[],
            explanation=[],
        )

    def history(self, start, end):
        self.history_window = (start, end)
        return [schemas.HistoryDay(day=end, level=1, total_xp=0, xp_gained=0, stats={}, buffs=[])]

    def daily_metrics(self, start, end, kinds=None):
        self.metric_filter = kinds
        return [schemas.DailyMetric(day=end, kind="steps", unit="count", sum=0, avg=0, min=0, max=0, count=0)]

    def quests(self, day=None):
        return [
            schemas.Quest(
                id="walk",
                title="Walk",
                description="",
                stat="STR",
                day=day or NOW.date(),
                metric="steps",
                target=10,
                progress=1,
                unit="count",
                completed=False,
                xp_reward=10,
            )
        ]

    def achievements(self):
        return [
            schemas.Achievement(
                id="first",
                title="First",
                description="",
                icon=None,
                unlocked=False,
                unlocked_on=None,
                progress=0,
            )
        ]

    def buffs(self, day=None):
        return [
            schemas.Buff(
                id="strong",
                name="Strong",
                description="",
                kind="buff",
                icon=None,
                effects=[],
                affected_stats=["STR"],
                day=day or NOW.date(),
                reason="Walked",
            )
        ]

    def rules_text(self):
        return self.text

    def validate_rules(self, text):
        return [] if text.startswith("version:") else ["version is required"]

    def save_rules(self, text):
        if errors := self.validate_rules(text):
            raise RulesValidationError(errors)
        self.text = text
        self.recompute()


class Manual(Connector):
    id = "manual"
    display_name = "Manual"
    description = ""
    modes = frozenset({ConnectorMode.PUSH})

    async def handle_push(self, payload):
        entry = schemas.ManualEntryIn.model_validate_json(payload.body)
        return [
            Event(
                source=self.id,
                source_event_id=str(uuid4()),
                kind=entry.kind,
                ts=entry.ts or NOW,
                end_ts=entry.end_ts,
                value=entry.value,
                unit=entry.unit or METRIC_KINDS[entry.kind].unit,
                attributes={"note": entry.note},
            )
        ]


class Webhook(Connector):
    id = "webhook"
    display_name = "Webhook"
    description = "Fake receiving connector"
    modes = frozenset({ConnectorMode.PUSH})
    config_fields = (ConfigField("key", "Test credential", secret=True, example=TOKEN),)

    async def handle_push(self, payload):
        if payload.file_path is not None:
            assert payload.file_path.parent == self.settings.data_dir / "tmp"
            self.upload = payload
            with payload.file_path.open("rb") as file:
                body = file.read(3)
        else:
            assert "authorization" not in payload.headers
            body = payload.body[:3]
        if body == b"bad":
            raise PayloadError(f"Invalid event using {self.settings.require('key')}")
        return [
            Event(
                source=self.id,
                source_event_id="fixed",
                kind="steps",
                ts=NOW,
                value=5,
                unit="count",
            )
        ]


class Pull(Connector):
    id = "poll"
    display_name = "Poll"
    description = ""
    modes = frozenset({ConnectorMode.PULL})
    default_interval_minutes = 60

    async def pull(self, since, state):
        return PullResult([])


class Disabled(Pull):
    id = "disabled"
    config_fields = (ConfigField("key", "Missing setting"),)


@pytest.fixture
def settings(tmp_path):
    return Settings(
        data_dir=tmp_path,
        timezone="Europe/Warsaw",
        webhook_token=HEADERS["Authorization"].split()[1],
        connector_environment={"STATQUEST_WEBHOOK_KEY": TOKEN},
        max_upload_mb=1,
    )


@pytest.fixture
def app(settings):
    return create_app(settings, connectors=[Manual, Webhook, Pull, Disabled], game_service=FakeGame())


@pytest.fixture
def client(app):
    with TestClient(app) as client:
        yield client


def test_system_and_game_routes(client, app):
    assert client.get(API + "/health").json() | {"last_recompute_at": None} == {
        "status": "ok",
        "version": "0.1.0",
        "timezone": "Europe/Warsaw",
        "demo_mode": False,
        "last_recompute_at": None,
    }
    kinds = {metric["id"]: metric for metric in client.get(API + "/metric-kinds").json()}
    assert kinds["sleep"]["day_anchor"] == "end"
    assert client.get(API + "/character?day=2026-09-11").json()["as_of"] == "2026-09-11"
    assert client.get(API + "/stats/STR/breakdown").json()["name"] == "Strength"
    assert client.get(API + "/stats/UNKNOWN/breakdown").status_code == 404
    assert client.get(API + "/history?end=2026-12-05").json()[0]["day"] == "2026-12-05"
    assert app.state.runtime.game.service.history_window == (date(2026, 11, 6), NOW.date())
    query = "?start=2026-01-01&end=2026-12-05&kinds=steps,custom.foo"
    assert client.get(API + "/metrics/daily" + query).json()[0]["kind"] == "steps"
    assert app.state.runtime.game.service.metric_filter == ["steps", "custom.foo"]
    assert client.get(API + "/quests?day=2026-09-11").json()[0]["day"] == "2026-09-11"
    assert client.get(API + "/achievements").json()[0]["id"] == "first"
    assert client.get(API + "/buffs?day=2026-09-12").json()[0]["day"] == "2026-09-12"
    assert client.post(API + "/recompute").json()["days_computed"] == 1
    assert client.get(API + "/health").json()["last_recompute_at"].startswith("2026-12-05")
    assert client.get(API + "/health").headers.get("access-control-allow-origin") is None


@pytest.mark.parametrize(
    "route",
    [
        "/history?start=2026-12-06&end=2026-12-05",
        "/history?start=2025-01-01&end=2026-12-05",
        "/metrics/daily?kinds=bad",
        "/character?day=bad",
        "/events?limit=501",
        "/events?before=2026-12-06T12:00:00",
        "/connectors/poll/runs?limit=101",
    ],
)
def test_query_validation(client, route):
    response = client.get(API + route)
    assert response.status_code == 422
    assert set(response.json()) == {"detail", "errors"}


def test_rules(client, settings):
    assert client.get(API + "/rules").json() == {"text": "version: 1", "path": str(settings.rules_path)}
    assert client.post(API + "/rules/validate", json={"text": "bad"}).json() == {
        "valid": False,
        "errors": ["version is required"],
    }
    bad = client.put(API + "/rules", json={"text": "bad"})
    assert bad.status_code == 422
    assert bad.json() == {"detail": "Invalid rules", "errors": ["version is required"]}
    good = client.put(API + "/rules", json={"text": "version: 2"})
    assert good.json() == {"valid": True, "errors": []}
    assert client.get(API + "/rules").json()["text"] == "version: 2"


def test_manual_events_pagination_filters_and_delete(client):
    for day in ("2026-12-04", "2026-12-05"):
        response = client.post(
            API + "/manual-entries",
            json={
                "kind": "steps",
                "value": 21,
                "note": "Test note",
                "ts": f"{day}T08:00:00Z",
            },
        )
        assert response.status_code == 201
        assert response.json()["attributes"] == {"note": "Test note"}

    page = client.get(API + "/events?source=manual&kind=steps&limit=1").json()
    assert datetime.fromisoformat(page["items"][0]["ts"]) == datetime(2026, 12, 5, 8, tzinfo=UTC)
    assert page["next_before"] == page["items"][0]["ts"]
    previous = client.get(API + "/events", params={"before": page["next_before"], "limit": 1}).json()
    assert datetime.fromisoformat(previous["items"][0]["ts"]) == datetime(2026, 12, 4, 8, tzinfo=UTC)
    assert previous["next_before"] is None
    assert client.get(API + "/events?kind=sleep").json()["items"] == []
    event_id = page["items"][0]["source_event_id"]
    assert client.delete(API + f"/events/webhook/{event_id}").status_code == 403
    assert client.delete(API + f"/events/manual/{event_id}").status_code == 204
    assert client.delete(API + f"/events/manual/{event_id}").status_code == 404
    assert len(client.get(API + "/events").json()["items"]) == 1
    states = {c["id"]: c for c in client.get(API + "/connectors").json()}
    assert states["manual"]["events_total"] == 1


@pytest.mark.parametrize(
    "body",
    [
        {"kind": "bad", "value": 1},
        {"kind": "steps", "unit": "meters", "value": 1},
        {"kind": "custom.test", "value": 1},
        {"kind": "steps", "ts": "2026-12-05T14:00:00", "value": 1},
    ],
)
def test_bad_manual_entries(client, body):
    assert client.post(API + "/manual-entries", json=body).status_code == 422


def test_connector_metadata_and_runs(client):
    listing = client.get(API + "/connectors")
    assert TOKEN not in listing.text
    webhook = next(entry for entry in listing.json() if entry["id"] == "webhook")
    assert webhook["push_url"] == API + "/connectors/webhook/push"
    assert webhook["config_fields"][0]["is_set"]
    assert client.post(API + "/connectors/webhook/sync").status_code == 409
    assert client.post(API + "/connectors/disabled/sync").status_code == 409
    assert client.post(API + "/connectors/missing/sync").status_code == 404
    assert client.get(API + "/connectors/missing/runs").status_code == 404
    response = client.post(API + "/connectors/poll/sync")
    assert response.status_code == 202
    runs = client.get(API + "/connectors/poll/runs?limit=1").json()
    assert len(runs) == 1 and runs[0]["id"] == response.json()["run_id"]


def test_push_auth_and_errors(client):
    path = API + "/connectors/webhook/push"
    for headers in ({}, {"Authorization": "Basic wrong"}, {"Authorization": "Bearer wrong"}):
        response = client.post(path, headers=headers, content=b"ok")
        assert response.status_code == 401
        assert response.headers["WWW-Authenticate"] == "Bearer"
    assert client.post(path, headers=HEADERS, content=b"ok").json() == {"accepted": 1}
    bad = client.post(path, headers=HEADERS, content=b"bad")
    assert bad.status_code == 400
    assert TOKEN not in bad.text
    assert TOKEN not in client.get(API + "/connectors/webhook/runs").text
    assert TOKEN not in client.get(API + "/connectors").text
    assert client.get(API + "/events").json()["items"][0]["source"] == "webhook"


def test_import_success_failure_and_cleanup(client, app, settings):
    path = API + "/connectors/webhook/import"
    response = client.post(path, files={"file": ("../../export.xml", b"xml", "text/xml")})
    assert response.json() == {"accepted": 1}
    webhook = app.state.runtime.registry.entries["webhook"].instance
    assert webhook.upload.filename.endswith("export.xml")
    assert webhook.upload.content_type == "text/xml"
    assert not webhook.upload.file_path.exists()
    assert client.post(path, files={"file": ("bad.xml", b"bad")}).status_code == 400
    assert client.post(path, files={"other": ("bad.xml", b"xml")}).status_code == 400
    assert client.post(path, content=b"xml").status_code == 400
    assert client.post(path, files={"file": ("big", b"x" * MIB)}).status_code == 200
    assert client.post(path, files={"file": ("big", b"x" * (MIB + 1))}).status_code == 413
    assert list((settings.data_dir / "tmp").iterdir()) == []


async def test_limits_abort_before_reading_tail(app, settings):
    async def push_chunks():
        for _ in range(6):
            yield b"x" * MIB
        pytest.fail("The push limit should interrupt reading the request")

    async def multipart_chunks():
        yield b'--test\r\nContent-Disposition: form-data; name="file"; filename="export.xml"\r\n\r\n'
        yield b"x" * MIB
        yield b"x" * 100
        pytest.fail("The file limit should interrupt reading the request")

    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        result = await client.post(API + "/connectors/webhook/push", headers=HEADERS, content=push_chunks())
        assert result.status_code == 413
        result = await client.post(
            API + "/connectors/webhook/import",
            headers={"Content-Type": "multipart/form-data; boundary=test"},
            content=multipart_chunks(),
        )
        assert result.status_code == 413
        assert list((settings.data_dir / "tmp").iterdir()) == []


async def test_multipart_split_boundaries_and_incomplete_body(app, settings):
    raw = (
        b'--test\r\nContent-Disposition: form-data; name="file"; filename="export.xml"\r\n\r\n'
        b"xml\r\n--test--\r\n"
    )

    async def chunks(body):
        for byte in body:
            yield bytes([byte])

    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        options = {"headers": {"Content-Type": "multipart/form-data; boundary=test"}}
        path = API + "/connectors/webhook/import"
        assert (await client.post(path, content=chunks(raw), **options)).json() == {"accepted": 1}
        assert (await client.post(path, content=chunks(raw[:-10]), **options)).status_code == 400
        assert list((settings.data_dir / "tmp").iterdir()) == []


def test_engine_connector_and_token_fallback(settings):
    settings.webhook_token = None
    app = create_app(settings, connectors=[])
    with TestClient(app) as client:
        assert client.get(API + "/health").status_code == 200
        assert client.get(API + "/connectors").json() == []
        assert client.post(API + "/connectors/webhook/push").status_code == 503
        assert client.post(API + "/manual-entries", json={"kind": "steps", "value": 1}).status_code == 503
        response = client.get(API + "/character")
        assert response.status_code == 503
        assert response.json() == {"detail": "The game engine is unavailable", "errors": []}
        assert client.post(API + "/recompute").status_code == 503


def test_spa_assets_fallback_and_traversal(settings, tmp_path):
    static = tmp_path / "dist"
    static.mkdir()
    (static / "index.html").write_text("<h1>Statquest</h1>")
    (static / "bundle.js").write_text("window.statquest=true")
    secret = tmp_path / "private.txt"
    secret.write_text("FAKE_PRIVATE_FILE_CONTENT")
    (static / "escape").symlink_to(secret)
    settings.static_dir = static
    with TestClient(create_app(settings, connectors=[])) as client:
        for path in ("/", "/stats/STR"):
            assert client.get(path).text == "<h1>Statquest</h1>"
        assert client.head("/stats/STR").status_code == 200
        assert client.get("/bundle.js").text == "window.statquest=true"
        for path in ("/api", "/api/v1/missing", "/%2e%2e/private.txt", "/..%5cprivate.txt", "/escape"):
            response = client.get(path)
            assert response.status_code == 404
            assert secret.read_text() not in response.text


# --- Added by review ws-core-by-claude -------------------------------------------------------


def test_same_origin_import_still_works(client):
    response = client.post(
        API + "/connectors/webhook/import",
        files={"file": ("export.xml", b"xml")},
        headers={"Origin": "http://testserver", "Sec-Fetch-Site": "same-origin"},
    )
    assert response.json() == {"accepted": 1}


@pytest.mark.xfail(
    strict=True,
    reason=(
        "review ws-core-by-claude #2: a multipart form POST is a CORS simple request, so any website "
        "can inject an import into a local instance."
    ),
)
def test_cross_site_import_is_rejected(client):
    response = client.post(
        API + "/connectors/webhook/import",
        files={"file": ("export.xml", b"xml")},
        headers={"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"},
    )
    assert response.status_code == 403
    assert client.get(API + "/events").json()["items"] == []
