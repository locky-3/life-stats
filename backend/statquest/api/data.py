"""Event, connector, and ingestion endpoints."""

from __future__ import annotations

import hmac
from datetime import datetime
from typing import Annotated

import httpx
from anyio import to_thread
from fastapi import APIRouter, HTTPException, Path, Query, Request, Response
from starlette.requests import ClientDisconnect

from statquest.api import schemas
from statquest.api.runtime import CurrentRuntime
from statquest.api.upload import MIB, payload_headers, read_upload
from statquest.connectors.github.profile import get_profile
from statquest.contracts import (
    METRIC_KINDS,
    Connector,
    ConnectorMode,
    PayloadError,
    PushPayload,
    is_valid_kind,
)
from statquest.core import storage
from statquest.core.registry import CONNECTOR_ID, Registration

router = APIRouter()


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


@router.get("/connectors/github/profile", response_model=schemas.GitHubProfile)
async def github_profile(runtime: CurrentRuntime) -> schemas.GitHubProfile:
    entry = registration(runtime, "github")
    require_connector(entry, ConnectorMode.PULL)
    login = entry.settings.get("username")
    token = entry.settings.get("token")
    if not login or not token:
        raise HTTPException(409, "GitHub is not configured")
    try:
        return await get_profile(login, token)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in {401, 403}:
            raise HTTPException(502, "GitHub refused profile access; check the configured token") from None
        raise HTTPException(502, "GitHub profile is unavailable") from None
    except (httpx.HTTPError, ValueError):
        raise HTTPException(502, "GitHub profile is unavailable") from None


@router.get("/connectors/github/avatar/{avatar_id}")
async def github_avatar(
    avatar_id: Annotated[int, Path(gt=0, le=2**63 - 1)], runtime: CurrentRuntime
) -> Response:
    require_connector(registration(runtime, "github"), ConnectorMode.PULL)
    try:
        async with (
            httpx.AsyncClient(timeout=5) as client,
            client.stream("GET", f"https://avatars.githubusercontent.com/u/{avatar_id}?s=128") as upstream,
        ):
            upstream.raise_for_status()
            media_type = upstream.headers.get("content-type", "").split(";")[0]
            if media_type not in {"image/png", "image/jpeg", "image/webp", "image/gif"}:
                raise HTTPException(502, "GitHub avatar is unavailable")
            body = bytearray()
            async for chunk in upstream.aiter_bytes(chunk_size=16_384):
                body.extend(chunk)
                if len(body) > 256 * 1024:
                    raise HTTPException(502, "GitHub avatar is unavailable")
    except httpx.HTTPError:
        raise HTTPException(502, "GitHub avatar is unavailable") from None
    return Response(bytes(body), media_type=media_type, headers={"Cache-Control": "private, max-age=3600"})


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


@router.post("/connectors/{connector_id}/push", response_model=schemas.PushAccepted)
async def push(connector_id: str, request: Request, runtime: CurrentRuntime) -> schemas.PushAccepted:
    token = runtime.settings.webhook_token
    if token is None or not token.get_secret_value():
        raise HTTPException(503, "Webhook token is not configured")
    scheme, _, supplied = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(
        supplied.encode(), token.get_secret_value().encode()
    ):
        raise HTTPException(401, "Invalid bearer token", headers={"WWW-Authenticate": "Bearer"})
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
async def import_file(connector_id: str, request: Request, runtime: CurrentRuntime) -> schemas.PushAccepted:
    connector = require_connector(registration(runtime, connector_id), ConnectorMode.PUSH)
    async with read_upload(
        request, runtime.settings.data_dir / "tmp", runtime.settings.max_upload_mb * MIB
    ) as payload:
        return await accept_push(connector, payload, runtime)
