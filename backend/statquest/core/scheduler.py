"""Schedule connector work and coalesce game recomputations."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from functools import partial
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from statquest.contracts import Connector, ConnectorMode, Event, PayloadError
from statquest.core import storage
from statquest.core.ingestion import Ingestion, IngestionError

logger = logging.getLogger(__name__)


class RecomputeDebouncer:
    def __init__(self, recompute: Callable[[], object], interval: float = 10) -> None:
        self.recompute = recompute
        self.interval = interval
        self._task: asyncio.Task[None] | None = None
        self._pending = False
        self._closed = asyncio.Event()
        self._next_start = 0.0

    def request(self) -> None:
        if self._closed.is_set():
            return
        self._pending = True
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run(), name="recompute")

    async def _run(self) -> None:
        loop = asyncio.get_running_loop()
        while self._pending and not self._closed.is_set():
            delay = self._next_start - loop.time()
            if delay > 0:
                try:
                    async with asyncio.timeout(delay):
                        await self._closed.wait()
                    return
                except TimeoutError:
                    pass
            self._pending = False
            self._next_start = loop.time() + self.interval
            try:
                await asyncio.to_thread(self.recompute)
            except Exception as exc:
                logger.error("Scheduled game recompute failed (%s)", type(exc).__name__)

    async def close(self) -> None:
        self._closed.set()
        if self._task is not None:
            await self._task


async def supervise_stream(
    connector: Connector,
    ingestion: Ingestion,
    stop: asyncio.Event,
    *,
    initial_delay: float = 1,
    max_delay: float = 60,
) -> None:
    delay = initial_delay

    async def emit(events: list[Event]) -> None:
        nonlocal delay
        try:
            await ingestion.emit(connector.id, events)
        except PayloadError:
            # Ingestion already recorded the rejected batch.
            return
        delay = initial_delay

    while not stop.is_set():
        try:
            await connector.stream(emit, stop)
            if stop.is_set():
                return
            raise RuntimeError("Stream ended unexpectedly")
        except IngestionError:
            # The batch was already recorded by ingestion.
            pass
        except Exception as exc:
            if stop.is_set():
                return
            run_id = await asyncio.to_thread(storage.begin_run, ingestion.db, connector.id, "stream")
            await ingestion.record_failure(connector.id, run_id, exc)

        try:
            async with asyncio.timeout(delay):
                await stop.wait()
        except TimeoutError:
            delay = min(delay * 2, max_delay)


class Scheduler:
    def __init__(self, ingestion: Ingestion, debouncer: RecomputeDebouncer, timezone: str) -> None:
        self.ingestion = ingestion
        self.debouncer = debouncer
        self.jobs = AsyncIOScheduler(
            timezone=ZoneInfo(timezone), job_defaults={"max_instances": 1, "coalesce": True}
        )
        self.stop_streams = asyncio.Event()
        self._streams: list[asyncio.Task[None]] = []
        self._startup: list[asyncio.Task[int]] = []

    async def _request_recompute(self) -> None:
        self.debouncer.request()

    async def start(self) -> None:
        self.jobs.add_job(self._request_recompute, "interval", minutes=15)
        self.jobs.add_job(self._request_recompute, "cron", hour=0, minute=0, second=5)
        for entry in self.ingestion.registry.entries.values():
            connector = entry.instance
            if connector is None:
                continue
            if ConnectorMode.PULL in connector.modes:
                self.jobs.add_job(
                    partial(self.ingestion.run_pull, connector.id, "schedule"),
                    "interval",
                    minutes=entry.interval_minutes,
                    id=f"pull:{connector.id}",
                )
                self._startup.append(asyncio.create_task(self.ingestion.run_pull(connector.id, "startup")))
            if ConnectorMode.STREAM in connector.modes:
                self._streams.append(
                    asyncio.create_task(
                        supervise_stream(connector, self.ingestion, self.stop_streams),
                        name=f"stream:{connector.id}",
                    )
                )
        self.jobs.start()
        self.debouncer.request()

    async def close(self) -> None:
        self.jobs.pause()
        self.stop_streams.set()
        if self._streams:
            _, pending = await asyncio.wait(self._streams, timeout=5)
            for task in pending:
                task.cancel()
            await asyncio.gather(*self._streams, return_exceptions=True)
        await self.ingestion.close()
        await asyncio.gather(*self._startup, return_exceptions=True)
        self.jobs.shutdown()
        await self.debouncer.close()
