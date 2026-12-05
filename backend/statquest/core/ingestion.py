"""Run connectors, validate their events, and record ingestion outcomes."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from typing import Any, Literal

from pydantic import ValidationError

from statquest.api.schemas import EventOut
from statquest.contracts import Connector, Database, Event, PayloadError, PushPayload
from statquest.core import storage
from statquest.core.registry import Registry

logger = logging.getLogger(__name__)
PullTrigger = Literal["startup", "schedule", "manual"]
Fetch = Callable[[], Awaitable[tuple[list[Event], dict[str, Any] | None]]]


class IngestionError(Exception):
    """Sanitized failure reported by an ingestion run."""


class Ingestion:
    def __init__(self, db: Database, registry: Registry, request_recompute: Callable[[], None]) -> None:
        self.db = db
        self.registry = registry
        self.request_recompute = request_recompute
        self._pulls: dict[str, tuple[int, asyncio.Task[None]]] = {}
        self._pull_lock = asyncio.Lock()
        self._closed = False

    def enabled_connector(self, connector_id: str) -> Connector:
        connector = self.registry.entries[connector_id].instance
        if connector is None:
            raise IngestionError("Connector is disabled")
        return connector

    async def queue_pull(self, connector_id: str, trigger: PullTrigger) -> tuple[int, asyncio.Task[None]]:
        async with self._pull_lock:
            if self._closed:
                raise IngestionError("Ingestion is shutting down")
            connector = self.enabled_connector(connector_id)
            active = self._pulls.get(connector_id)
            if active is not None and not active[1].done():
                return active
            run_id = await asyncio.to_thread(storage.begin_run, self.db, connector_id, trigger)
            task = asyncio.create_task(self._pull(connector, run_id), name=f"pull:{connector_id}")
            self._pulls[connector_id] = (run_id, task)
            return run_id, task

    async def run_pull(self, connector_id: str, trigger: PullTrigger) -> int:
        run_id, task = await self.queue_pull(connector_id, trigger)
        await asyncio.shield(task)
        return run_id

    async def close(self) -> None:
        async with self._pull_lock:
            self._closed = True
            tasks = [task for _, task in self._pulls.values() if not task.done()]
        if tasks:
            _, pending = await asyncio.wait(tasks, timeout=5)
            for task in pending:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _pull(self, connector: Connector, run_id: int) -> None:
        async def fetch() -> tuple[list[Event], dict[str, Any]]:
            state = await asyncio.to_thread(storage.connector_state, self.db, connector.id)
            since = await asyncio.to_thread(storage.last_pull_started_at, self.db, connector.id)
            result = await connector.pull(since, state.state)
            return result.events, result.state

        with contextlib.suppress(IngestionError, PayloadError):
            await self._process(connector.id, run_id, fetch)

    async def ingest_push(
        self, connector_id: str, payload: PushPayload, *, manual_entry: bool = False
    ) -> tuple[int, EventOut | None]:
        connector = self.enabled_connector(connector_id)

        async def fetch() -> tuple[list[Event], None]:
            return await connector.handle_push(payload), None

        run_id = await asyncio.to_thread(storage.begin_run, self.db, connector_id, "push")
        return await self._process(connector_id, run_id, fetch, manual_entry=manual_entry)

    async def emit(self, connector_id: str, events: list[Event]) -> None:
        async def fetch() -> tuple[list[Event], None]:
            return events, None

        run_id = await asyncio.to_thread(storage.begin_run, self.db, connector_id, "stream")
        await self._process(connector_id, run_id, fetch)

    async def _process(
        self, connector_id: str, run_id: int, fetch: Fetch, *, manual_entry: bool = False
    ) -> tuple[int, EventOut | None]:
        try:
            events, state = await fetch()
            validated = await asyncio.to_thread(validate_events, connector_id, events, manual_entry)
            write = asyncio.create_task(
                asyncio.to_thread(
                    storage.finish_run,
                    self.db,
                    run_id,
                    connector_id,
                    events=validated,
                    state=state,
                    return_event=manual_entry,
                )
            )
            try:
                result = await asyncio.shield(write)
            except asyncio.CancelledError:
                await write
                if validated:
                    self.request_recompute()
                raise
        except asyncio.CancelledError:
            await asyncio.to_thread(
                storage.finish_run, self.db, run_id, connector_id, error="Sync interrupted"
            )
            raise
        except Exception as exc:
            message = await self.record_failure(connector_id, run_id, exc)
            if isinstance(exc, (PayloadError, ValidationError)):
                raise PayloadError(message) from None
            raise IngestionError(message) from None
        if validated:
            self.request_recompute()
        return len(validated), result

    async def record_failure(self, connector_id: str, run_id: int, exc: Exception) -> str:
        message = self.error_message(exc)
        await asyncio.to_thread(storage.finish_run, self.db, run_id, connector_id, error=message)
        logger.warning("Connector %s failed: %s", connector_id, message)
        return message

    def error_message(self, exc: Exception) -> str:
        return self.registry.redact(str(exc) or type(exc).__name__)[:500]


def validate_events(connector_id: str, events: list[Event], manual_entry: bool) -> list[Event]:
    if manual_entry and len(events) != 1:
        raise PayloadError("Expected one manual entry")
    validated = [
        Event.model_validate(event.model_dump() if isinstance(event, Event) else event) for event in events
    ]
    if any(event.source != connector_id for event in validated):
        raise PayloadError("Event source must match the connector id")
    return validated
