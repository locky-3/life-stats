from __future__ import annotations

import asyncio
import threading
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from statquest.contracts import ConfigField, Connector, ConnectorMode, Event, PayloadError, PullResult
from statquest.core import registry, storage
from statquest.core.ingestion import Ingestion
from statquest.core.registry import Registry
from statquest.core.scheduler import RecomputeDebouncer, Scheduler, supervise_stream
from statquest.core.settings import Settings


class PullConnector(Connector):
    id = "test_pull"
    display_name = "Test pull"
    description = ""
    modes = frozenset({ConnectorMode.PULL})
    config_fields = (ConfigField("token", "Test credential", secret=True),)
    default_interval_minutes = 13

    async def pull(self, since, state):
        self.calls = [*getattr(self, "calls", []), (since, state)]
        return PullResult([metric(self.id, value=len(self.calls))], {"cursor": len(self.calls)})


class MockConnector(PullConnector):
    id = "mock"
    config_fields = ()


class ManualConnector(Connector):
    id = "manual"
    display_name = "Manual"
    description = ""
    modes = frozenset({ConnectorMode.PUSH})


class PassiveWebhook(ManualConnector):
    id = "webhook"


class AppleHealth(ManualConnector):
    id = "apple_health"


class ConfigurablePush(ManualConnector):
    id = "configured_push"
    config_fields = (ConfigField("channel", "Optional routing value", required=False),)


class CredentialedPush(ManualConnector):
    id = "credentialed_push"
    config_fields = (ConfigField("account", "Required account"),)


class StreamConnector(ManualConnector):
    id = "measurements"
    modes = frozenset({ConnectorMode.STREAM})

    async def stream(self, emit, stop):
        self.attempts = getattr(self, "attempts", 0) + 1
        if self.attempts < 3:
            raise RuntimeError("Test stream disconnected")
        await emit([metric(self.id)])
        stop.set()


def metric(source: str, *, value: int = 1, source_event_id: str = "stable") -> Event:
    return Event(
        source=source,
        source_event_id=source_event_id,
        kind="steps",
        ts=datetime(2026, 12, 5, tzinfo=UTC),
        value=value,
        unit="count",
        attributes={"value": value, "active": True},
    )


def test_settings_env_and_paths(tmp_path, monkeypatch, caplog):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text(
        "STATQUEST_DATA_DIR=./custom\nSTATQUEST_TIMEZONE=Europe/Warsaw\n"
        "STATQUEST_TEST_PULL_TOKEN=FAKE_DOTENV_TOKEN\n"
        "STATQUEST_DEMO=FALSE\nSTATQUEST_LOG_LEVEL=debug\nSTATQUEST_PORT=8900\n"
    )
    monkeypatch.setenv("STATQUEST_TEST_PULL_TOKEN", "FAKE_ENV_TOKEN")
    monkeypatch.setenv("STATQUEST_PORT", "8901")
    default = tmp_path / "default.yaml"
    default.write_text("version: 1\n")
    settings = Settings(default_rules_path=default)
    assert settings.db_path == settings.data_dir / "statquest.duckdb"
    assert settings.rules_path == settings.data_dir / "rules.yaml"
    assert settings.connector_environment["STATQUEST_TEST_PULL_TOKEN"] == "FAKE_ENV_TOKEN"
    assert "FAKE_ENV_TOKEN" not in repr(settings)
    assert "connector_environment" not in settings.model_dump()
    assert (settings.demo, settings.log_level, settings.port, settings.timezone) == (
        "false",
        "DEBUG",
        8901,
        "Europe/Warsaw",
    )
    settings.prepare_paths()
    assert settings.rules_path.read_text() == "version: 1\n"
    settings.rules_path.write_text("existing rules")
    settings.prepare_paths()
    assert settings.rules_path.read_text() == "existing rules"
    default.unlink()
    settings.rules_path.unlink()
    settings.prepare_paths()
    assert "Default rules file is missing" in caplog.text
    with pytest.raises(ValidationError):
        Settings(timezone="Never/Here")


@pytest.mark.parametrize(
    ("demo", "configured", "allow", "expected"),
    [
        ("auto", False, "", {"manual", "mock"}),
        ("auto", True, "", {"manual", "test_pull"}),
        ("auto", True, "manual", {"manual"}),
        ("true", True, "test_pull", {"manual", "mock", "test_pull"}),
        ("false", False, "mock,test_pull", {"manual"}),
    ],
)
def test_registry_enablement(tmp_path, demo, configured, allow, expected):
    env = {"STATQUEST_TEST_PULL_INTERVAL_MINUTES": "7"}
    if configured:
        env["STATQUEST_TEST_PULL_TOKEN"] = "FAKE_REGISTRY_TOKEN"
    settings = Settings(
        data_dir=tmp_path, timezone="Europe/Warsaw", demo=demo, connectors=allow, connector_environment=env
    )
    found = Registry(settings, [ManualConnector, PullConnector, MockConnector])
    assert {key for key, entry in found.entries.items() if entry.instance is not None} == expected
    assert found.demo_mode == ("mock" in expected)
    entry = found.entries["test_pull"]
    assert entry.interval_minutes == 7
    assert entry.configured == configured
    assert entry.settings.data_dir == tmp_path
    assert entry.settings.timezone == "Europe/Warsaw"
    assert entry.info(storage.ConnectorState({})).config_fields[0].is_set == configured


def test_discovery_skips_invalid_packages_and_entry_points(monkeypatch, caplog):
    monkeypatch.setattr(
        registry.pkgutil,
        "iter_modules",
        lambda _: [SimpleNamespace(name=name, ispkg=True) for name in ("mock", "wrong_id", "broken")],
    )

    def import_package(name):
        if name.endswith(".broken"):
            raise ImportError("FAKE_PRIVATE_IMPORT_DETAIL")
        return SimpleNamespace(CONNECTOR=MockConnector)

    monkeypatch.setattr(registry, "import_module", import_package)
    monkeypatch.setattr(
        registry,
        "entry_points",
        lambda **_: [
            SimpleNamespace(name="test_pull", load=lambda: PullConnector),
            SimpleNamespace(name="other", load=lambda: object()),
        ],
    )
    assert list(registry.discover_connectors()) == [MockConnector, PullConnector]
    assert "wrong_id" in caplog.text
    assert "broken" in caplog.text
    assert "other" in caplog.text
    assert "FAKE_PRIVATE_IMPORT_DETAIL" not in caplog.text


@pytest.mark.parametrize(
    ("allowlist", "token", "demo"),
    [
        ("", None, True),
        ("webhook", None, False),
        ("", "FAKE_DEMO_WEBHOOK_TOKEN", False),
    ],
)
def test_passive_webhook_does_not_disable_demo_until_configured(allowlist, token, demo):
    found = Registry(
        Settings(connectors=allowlist, webhook_token=token),
        [MockConnector, ManualConnector, PassiveWebhook, AppleHealth],
    )
    assert found.demo_mode is demo
    assert found.entries["webhook"].instance is not None


@pytest.mark.parametrize(
    ("connectors", "allowlist", "env", "demo"),
    [
        ([AppleHealth], "", {}, True),
        ([AppleHealth], "apple_health", {}, False),
        ([ConfigurablePush], "", {}, True),
        ([ConfigurablePush], "", {"STATQUEST_CONFIGURED_PUSH_CHANNEL": "local"}, False),
        ([CredentialedPush], "", {}, True),
        ([CredentialedPush], "credentialed_push", {}, False),
        ([StreamConnector], "", {}, False),
        ([StreamConnector], "manual", {}, False),
    ],
)
def test_demo_auto_real_sources(connectors, allowlist, env, demo):
    found = Registry(
        Settings(connectors=allowlist, connector_environment=env),
        [MockConnector, ManualConnector, *connectors],
    )
    assert found.demo_mode is demo
    assert found.entries["manual"].instance is not None


@pytest.fixture
def ingestion(db, tmp_path):
    settings = Settings(
        data_dir=tmp_path,
        connector_environment={"STATQUEST_TEST_PULL_TOKEN": "FAKE_PULL_TOKEN"},
    )
    found = Registry(settings, [PullConnector, StreamConnector])
    return Ingestion(db, found, Mock())


async def test_ingestion_idempotent_cursor_and_status(db, ingestion):
    connector = ingestion.registry.entries["test_pull"].instance
    first = await ingestion.run_pull(connector.id, "startup")
    second = await ingestion.run_pull(connector.id, "manual")
    runs = storage.sync_runs(db, "test_pull", 10)
    assert [(run.id, run.status, run.events_ingested) for run in runs] == [
        (second, "ok", 1),
        (first, "ok", 1),
    ]
    assert connector.calls == [(None, {}), (runs[1].started_at, {"cursor": 1})]
    state = storage.connector_state(db, "test_pull")
    assert (state.events_total, state.state, state.last_status) == (1, {"cursor": 2}, "ok")
    page = storage.events_page(db, "test_pull", "steps", None, 100)
    assert len(page.items) == 1
    assert page.items[0].attributes == {"value": 2, "active": True}
    assert ingestion.request_recompute.call_count == 2


async def test_ingestion_rejects_batch_and_redacts_errors(db, ingestion, caplog, monkeypatch):
    connector = ingestion.registry.entries["test_pull"].instance
    await ingestion.run_pull(connector.id, "startup")
    previous = storage.connector_state(db, connector.id)

    async def mixed(*_):
        return PullResult([metric(connector.id, value=99), metric("other")], {"cursor": "invalid"})

    monkeypatch.setattr(connector, "pull", mixed)
    await ingestion.run_pull(connector.id, "manual")
    assert storage.events_page(db, None, None, None, 100).items[0].value == 1
    assert storage.connector_state(db, connector.id).last_error == "Event source must match the connector id"

    async def broken(*_):
        raise PayloadError("FAKE_PULL_TOKEN " + "x" * 1000)

    monkeypatch.setattr(connector, "pull", broken)
    await ingestion.run_pull(connector.id, "manual")
    history = storage.sync_runs(db, connector.id, 1)
    assert history[0].status == "error"
    assert len(history[0].error) == 500
    assert history[0].error.startswith("[redacted]")
    assert "FAKE_PULL_TOKEN" not in caplog.text
    assert "FAKE_PULL_TOKEN" not in history[0].error
    current = storage.connector_state(db, connector.id)
    assert current.state == previous.state
    assert current.last_sync_at == previous.last_sync_at
    assert current.events_total == previous.events_total


async def test_pull_requests_share_pending_run(ingestion, monkeypatch):
    connector = ingestion.registry.entries["test_pull"].instance
    started, release = asyncio.Event(), asyncio.Event()

    async def blocking(*_):
        started.set()
        await release.wait()
        return PullResult([])

    monkeypatch.setattr(connector, "pull", blocking)
    first, task = await ingestion.queue_pull(connector.id, "startup")
    await started.wait()
    second, same_task = await ingestion.queue_pull(connector.id, "manual")
    assert (second, same_task) == (first, task)
    release.set()
    await task


async def test_failed_transaction_restores_events_and_cursor(db, ingestion, monkeypatch):
    connector = ingestion.registry.entries["test_pull"].instance
    await ingestion.run_pull(connector.id, "startup")

    async def invalid_state(*_):
        return PullResult([metric(connector.id, value=99)], {"cursor": object()})

    monkeypatch.setattr(connector, "pull", invalid_state)
    await ingestion.run_pull(connector.id, "manual")
    assert storage.events_page(db, None, None, None, 100).items[0].value == 1
    assert storage.connector_state(db, connector.id).state == {"cursor": 1}
    assert storage.sync_runs(db, connector.id, 1)[0].status == "error"


def test_startup_recovers_interrupted_runs(tmp_path):
    db = storage.StatquestDatabase(tmp_path / "existing.duckdb")
    db.initialize()
    run_id = storage.begin_run(db, "test_pull", "startup")
    db.initialize()
    run = storage.sync_runs(db, "test_pull", 1)[0]
    assert (run.id, run.status, run.error) == (run_id, "error", "Sync interrupted")
    assert run.finished_at is not None
    assert storage.connector_state(db, "test_pull").last_status == "error"


def test_prepare_paths_cleans_leftover_import_files(tmp_path):
    tmp_dir = tmp_path / "tmp"
    tmp_dir.mkdir()
    stale = tmp_dir / "import-stale"
    stale.touch()
    other = tmp_dir / "other-file"
    other.touch()
    directory = tmp_dir / "import-directory"
    directory.mkdir()
    rules = tmp_path / "rules.yaml"
    rules.write_text("version: 1")
    Settings(data_dir=tmp_path).prepare_paths()
    assert not stale.exists()
    assert other.is_file() and directory.is_dir()


async def test_stream_restarts_and_saves_events(db, ingestion):
    connector = ingestion.registry.entries["measurements"].instance
    async with asyncio.timeout(2):
        await supervise_stream(connector, ingestion, asyncio.Event(), initial_delay=0.005)
    assert connector.attempts == 3
    runs = storage.sync_runs(db, connector.id, 10)
    assert [run.status for run in runs] == ["ok", "error", "error"]
    assert storage.connector_state(db, connector.id).events_total == 1


async def test_invalid_batch_keeps_the_stream_connected(db, ingestion, monkeypatch):
    connector = ingestion.registry.entries["measurements"].instance
    attempts = 0

    async def stream(emit, stop):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            await emit([metric("wrong_source")])
        await emit([metric(connector.id)])
        stop.set()

    monkeypatch.setattr(connector, "stream", stream)
    async with asyncio.timeout(2):
        await supervise_stream(connector, ingestion, asyncio.Event(), initial_delay=0.005)
    assert attempts == 1
    assert [run.status for run in storage.sync_runs(db, connector.id, 10)] == ["ok", "error"]
    assert storage.connector_state(db, connector.id).events_total == 1


async def test_debouncer_coalesces_work_off_event_loop():
    loop = asyncio.get_running_loop()
    main_thread = threading.get_ident()
    calls = []
    recomputed = asyncio.Event()

    def recalculate():
        loop.call_soon_threadsafe(record, threading.get_ident())

    def record(thread_id):
        calls.append((loop.time(), thread_id))
        recomputed.set()

    debouncer = RecomputeDebouncer(recalculate, interval=0.05)
    try:
        for _ in range(10):
            debouncer.request()
        await asyncio.wait_for(recomputed.wait(), 2)
        assert len(calls) == 1
        recomputed.clear()
        for _ in range(10):
            debouncer.request()
        await asyncio.wait_for(recomputed.wait(), 2)
        assert len(calls) == 2
        assert calls[1][0] - calls[0][0] >= 0.045
        assert all(thread != main_thread for _, thread in calls)
    finally:
        await debouncer.close()


async def test_debouncer_logs_exception_type_and_recovers(caplog):
    recomputed = asyncio.Event()
    loop = asyncio.get_running_loop()
    attempts = 0

    def recalculate():
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            loop.call_soon_threadsafe(recomputed.set)
            raise RuntimeError("FAKE_PRIVATE_RECOMPUTE_DETAIL")
        loop.call_soon_threadsafe(recomputed.set)

    debouncer = RecomputeDebouncer(recalculate, interval=0)
    try:
        debouncer.request()
        await asyncio.wait_for(recomputed.wait(), 2)
        recomputed.clear()
        debouncer.request()
        await asyncio.wait_for(recomputed.wait(), 2)
        assert "RuntimeError" in caplog.text
        assert "FAKE_PRIVATE_RECOMPUTE_DETAIL" not in caplog.text
    finally:
        await debouncer.close()


async def test_scheduler_configures_jobs_and_starts_pull(ingestion):
    debouncer = RecomputeDebouncer(Mock())
    scheduler = Scheduler(ingestion, debouncer, "Europe/Warsaw")
    await scheduler.start()
    try:
        jobs = scheduler.jobs.get_jobs()
        assert len(jobs) == 3
        pull = next(job for job in jobs if job.id == "pull:test_pull")
        assert pull.coalesce and pull.max_instances == 1
        assert pull.trigger.interval == timedelta(minutes=13)
        cron = next(job for job in jobs if str(job.trigger).startswith("cron"))
        assert str(cron.trigger.timezone) == "Europe/Warsaw"
    finally:
        await scheduler.close()
    assert storage.sync_runs(ingestion.db, "test_pull", 1)[0].trigger == "startup"


# --- Added by review ws-core-by-claude -------------------------------------------------------


def test_duplicate_ids_in_one_batch_keep_the_last_event(db):
    # Put the two versions on opposite sides of a staging batch boundary.
    fillers = [metric("test_pull", source_event_id=f"filler-{index}") for index in range(1_000)]
    run_id = storage.begin_run(db, "test_pull", "push")
    storage.finish_run(
        db, run_id, "test_pull", events=[metric("test_pull", value=1), *fillers, metric("test_pull", value=2)]
    )
    page = storage.events_page(db, "test_pull", None, None, 1)
    assert [(item.source_event_id, item.value) for item in page.items] == [("stable", 2)]
    assert storage.connector_state(db, "test_pull").events_total == 1_001


def test_batch_upsert_is_bulk_not_row_by_row(db):
    import time

    events = [metric("test_pull", source_event_id=f"bulk-{index}") for index in range(3000)]
    run_id = storage.begin_run(db, "test_pull", "push")
    started = time.perf_counter()
    storage.finish_run(db, run_id, "test_pull", events=events)
    elapsed = time.perf_counter() - started
    assert storage.connector_state(db, "test_pull").events_total == 3000
    assert elapsed < 1.0
