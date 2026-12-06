"""Event, connector, and ingestion endpoints."""

from __future__ import annotations

import hmac
import logging
from dataclasses import replace
from datetime import UTC, date, datetime
from typing import Annotated, Any

from anyio import to_thread
from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from starlette.requests import ClientDisconnect

from statquest.api import schemas
from statquest.api.runtime import CurrentRuntime
from statquest.api.upload import MIB, payload_headers, read_upload
from statquest.connectors.apple_health import KindsError, parse_kinds
from statquest.connectors.github.profile import AVATAR_MEDIA_TYPES, MAX_AVATAR_ID, get_avatar, get_profile
from statquest.contracts import (
    METRIC_KINDS,
    Connector,
    ConnectorConfigError,
    ConnectorError,
    ConnectorMode,
    PayloadError,
    PushPayload,
    is_valid_kind,
)
from statquest.core import storage
from statquest.core.registry import CONNECTOR_ID, Registration

router = APIRouter()
logger = logging.getLogger(__name__)
LocalDay = Annotated[str, Query(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")]
AppleHealthKinds = Annotated[str | None, Query(description="Comma-separated built-in metric kinds.")]


def registration(runtime: CurrentRuntime, connector_id: str) -> Registration:
    entry = runtime.registry.entries.get(connector_id)
    if entry is None:
        raise HTTPException(404, "Unknown connector")
    return entry


def require_connector(entry: Registration, mode: ConnectorMode) -> Connector:
    if entry.instance is None or mode not in entry.plugin.modes:
        raise HTTPException(409, f"Connector must be enabled and support {mode}")
    return entry.instance


@router.get("/events", response_model=schemas.EventsPage)
def events(
    runtime: CurrentRuntime,
    source: str | None = None,
    kind: str | None = None,
    before: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    cursor: str | None = None,
) -> schemas.EventsPage:
    if source is not None and not CONNECTOR_ID.fullmatch(source):
        raise HTTPException(422, "Invalid connector id")
    if kind is not None and not is_valid_kind(kind):
        raise HTTPException(422, "Invalid metric kind")
    if before is not None and before.utcoffset() is None:
        raise HTTPException(422, "The before cursor requires a timezone offset")
    position = None
    if cursor is not None:
        try:
            position = storage.decode_event_cursor(cursor)
            if not CONNECTOR_ID.fullmatch(position[1]):
                raise ValueError("Invalid source")
        except (ValueError, OverflowError, RecursionError):
            raise HTTPException(400, "Invalid event cursor") from None
    return storage.events_page(runtime.db, source, kind, before, limit, cursor=position)


@router.delete("/events/{source}/{source_event_id}", status_code=204)
async def delete_event(source: str, source_event_id: str, runtime: CurrentRuntime) -> Response:
    if source != "manual":
        raise HTTPException(403, "Only manual events can be deleted")
    if not await to_thread.run_sync(storage.delete_manual_event, runtime.db, source_event_id):
        raise HTTPException(404, "Unknown event")
    runtime.ingestion.request_recompute()
    return Response(status_code=204)


@router.post("/manual-entries", response_model=schemas.EventOut, status_code=201)
async def manual_entry(body: schemas.ManualEntryIn, runtime: CurrentRuntime) -> schemas.EventOut:
    entry = runtime.registry.entries.get("manual")
    if entry is None:
        raise HTTPException(503, "The manual connector is unavailable")
    connector = require_connector(entry, ConnectorMode.PUSH)
    metric = METRIC_KINDS.get(body.kind)
    if not is_valid_kind(body.kind):
        raise HTTPException(422, "Invalid metric kind")
    if (metric is None and not body.unit) or (
        metric is not None and body.unit is not None and body.unit != metric.unit
    ):
        raise HTTPException(422, "Invalid metric unit")
    try:
        _, event = await runtime.ingestion.ingest_push(
            connector.id,
            PushPayload(content_type="application/json", headers={}, body=body.model_dump_json().encode()),
            manual_entry=True,
        )
    except PayloadError as exc:
        raise HTTPException(422, str(exc)) from None
    assert event is not None
    return event


def github_read_registration(runtime: CurrentRuntime) -> Registration:
    entry = runtime.registry.entries.get("github")
    if entry is None or not entry.configured:
        raise HTTPException(409, "GitHub is not configured")
    require_connector(entry, ConnectorMode.PULL)
    return entry


_GITHUB_READ_ERRORS: dict[int | str, dict[str, Any]] = {
    409: {"model": schemas.ErrorResponse},
    502: {"model": schemas.ErrorResponse},
}


@router.get("/connectors/github/profile", response_model=schemas.GitHubProfile, responses=_GITHUB_READ_ERRORS)
async def github_profile(runtime: CurrentRuntime) -> schemas.GitHubProfile:
    entry = github_read_registration(runtime)
    try:
        return await get_profile(entry.settings)
    except ConnectorConfigError:
        raise HTTPException(409, "GitHub configuration is invalid") from None
    except ConnectorError:
        raise HTTPException(502, "GitHub profile is unavailable") from None


@router.get(
    "/connectors/github/avatar/{avatar_id}",
    response_class=Response,
    responses={
        **_GITHUB_READ_ERRORS,
        200: {
            "content": {
                media_type: {"schema": {"type": "string", "format": "binary"}}
                for media_type in sorted(AVATAR_MEDIA_TYPES)
            }
        },
    },
)
async def github_avatar(
    avatar_id: Annotated[str, Path(pattern=r"^[1-9][0-9]{0,18}$")], runtime: CurrentRuntime
) -> Response:
    parsed_id = int(avatar_id)
    if parsed_id > MAX_AVATAR_ID:
        raise HTTPException(422, "Invalid GitHub avatar id")
    github_read_registration(runtime)
    try:
        body, media_type = await get_avatar(parsed_id)
    except ConnectorError:
        raise HTTPException(502, "GitHub avatar is unavailable") from None
    return Response(
        body,
        media_type=media_type,
        headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"},
    )


@router.get("/connectors", response_model=list[schemas.ConnectorInfo])
def connectors(runtime: CurrentRuntime) -> list[schemas.ConnectorInfo]:
    items = []
    for connector_id, entry in sorted(runtime.registry.entries.items()):
        state = storage.connector_state(runtime.db, connector_id)
        if state.last_error:
            state.last_error = runtime.registry.redact(state.last_error)
        items.append(entry.info(state))
    return items


@router.post("/connectors/{connector_id}/sync", response_model=schemas.SyncAccepted, status_code=202)
async def sync(connector_id: str, runtime: CurrentRuntime) -> schemas.SyncAccepted:
    connector = require_connector(registration(runtime, connector_id), ConnectorMode.PULL)
    run_id, _ = await runtime.ingestion.queue_pull(connector.id, "manual")
    return schemas.SyncAccepted(run_id=run_id)


@router.get("/connectors/{connector_id}/runs", response_model=list[schemas.SyncRun])
def runs(
    connector_id: str, runtime: CurrentRuntime, limit: Annotated[int, Query(ge=1, le=100)] = 20
) -> list[schemas.SyncRun]:
    registration(runtime, connector_id)
    items = storage.sync_runs(runtime.db, connector_id, limit)
    for run in items:
        if run.error:
            run.error = runtime.registry.redact(run.error)
    return items


async def accept_push(
    connector: Connector, payload: PushPayload, runtime: CurrentRuntime
) -> schemas.PushAccepted:
    try:
        count, _ = await runtime.ingestion.ingest_push(connector.id, payload)
    except PayloadError as exc:
        raise HTTPException(400, str(exc)) from None
    return schemas.PushAccepted(accepted=count)


async def require_webhook_token(request: Request, runtime: CurrentRuntime) -> None:
    token = runtime.settings.webhook_token
    if token is None or not token.get_secret_value():
        raise HTTPException(503, "Webhook token is not configured")
    scheme, _, supplied = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(
        supplied.encode(), token.get_secret_value().encode()
    ):
        raise HTTPException(401, "Invalid bearer token", headers={"WWW-Authenticate": "Bearer"})


def parse_apple_health_kinds(kinds: str | None, *, export_import: bool = False) -> list[str] | None:
    try:
        return parse_kinds(kinds, export_import=export_import)
    except KindsError as exc:
        raise HTTPException(422, str(exc)) from None


@router.delete(
    "/connectors/apple_health/events",
    response_model=schemas.AppleHealthEventsDeleted,
    dependencies=[Depends(require_webhook_token)],
)
async def delete_apple_health_events(
    runtime: CurrentRuntime,
    start: LocalDay,
    end: LocalDay,
    kinds: AppleHealthKinds = None,
    origin: storage.AppleHealthOrigin = "all",
) -> schemas.AppleHealthEventsDeleted:
    try:
        first, last = date.fromisoformat(start), date.fromisoformat(end)
    except ValueError:
        raise HTTPException(422, "Invalid calendar date") from None
    if not 0 <= (last - first).days < 3660:
        raise HTTPException(422, "Dates must span 1 to 3660 calendar days")
    selected = parse_apple_health_kinds(kinds)
    deleted = await to_thread.run_sync(
        storage.delete_apple_health_events,
        runtime.db,
        runtime.settings.timezone,
        first,
        last,
        selected,
        origin,
    )
    if deleted:
        runtime.ingestion.request_recompute()
    logger.info("Deleted %d Apple Health events", deleted)
    return schemas.AppleHealthEventsDeleted(deleted=deleted)


@router.post(
    "/connectors/{connector_id}/push",
    response_model=schemas.PushAccepted,
    dependencies=[Depends(require_webhook_token)],
)
async def push(connector_id: str, request: Request, runtime: CurrentRuntime) -> schemas.PushAccepted:
    connector = require_connector(registration(runtime, connector_id), ConnectorMode.PUSH)
    body = bytearray()
    try:
        async for chunk in request.stream():
            if len(body) + len(chunk) > 5 * MIB:
                raise HTTPException(413, "Push body exceeds 5 MB")
            body.extend(chunk)
    except ClientDisconnect:
        raise HTTPException(400, "Incomplete push body") from None
    return await accept_push(
        connector,
        PushPayload(
            content_type=request.headers.get("content-type", "application/octet-stream"),
            headers=payload_headers(request),
            body=bytes(body),
        ),
        runtime,
    )


def parse_import_bound(value: str | None, name: str) -> datetime | None:
    if value is None:
        return None
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.utcoffset() is not None:
            return parsed.astimezone(UTC)
    except (ValueError, OverflowError):
        pass
    raise HTTPException(422, f"{name} must be an ISO-8601 timestamp with an offset")


@router.post(
    "/connectors/{connector_id}/import",
    response_model=schemas.PushAccepted,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["file"],
                        "properties": {"file": {"type": "string", "format": "binary"}},
                    }
                }
            },
        }
    },
)
async def import_file(
    connector_id: str,
    request: Request,
    runtime: CurrentRuntime,
    since: Annotated[
        str | None, Query(description="Apple Health only. Exclusive ISO-8601 lower bound.")
    ] = None,
    until: Annotated[
        str | None, Query(description="Apple Health only. Inclusive ISO-8601 upper bound.")
    ] = None,
    kinds: AppleHealthKinds = None,
) -> schemas.PushAccepted:
    if (since is not None or until is not None) and connector_id != "apple_health":
        raise HTTPException(422, "Import time bounds are only supported for Apple Health")
    if kinds is not None and connector_id != "apple_health":
        raise HTTPException(422, "Import kinds are only supported for Apple Health")
    lower, upper = parse_import_bound(since, "since"), parse_import_bound(until, "until")
    if lower is not None and upper is not None and lower >= upper:
        raise HTTPException(422, "since must be earlier than until")
    selected = parse_apple_health_kinds(kinds, export_import=True)
    import_kinds = frozenset(selected) if selected is not None else None
    connector = require_connector(registration(runtime, connector_id), ConnectorMode.PUSH)
    async with read_upload(
        request, runtime.settings.data_dir / "tmp", runtime.settings.max_upload_mb * MIB
    ) as payload:
        return await accept_push(
            connector,
            replace(payload, import_since=lower, import_until=upper, import_kinds=import_kinds),
            runtime,
        )
