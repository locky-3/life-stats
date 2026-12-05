"""Shared dependencies and errors for API routers."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Annotated, cast

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from statquest.api.schemas import ErrorResponse
from statquest.contracts import Database, RulesValidationError
from statquest.core.game import GameRuntime, GameUnavailable
from statquest.core.ingestion import Ingestion, IngestionError
from statquest.core.registry import Registry
from statquest.core.settings import Settings


@dataclass(slots=True)
class Runtime:
    settings: Settings
    db: Database
    registry: Registry
    ingestion: Ingestion
    game: GameRuntime


def get_runtime(request: Request) -> Runtime:
    return cast(Runtime, request.app.state.runtime)


CurrentRuntime = Annotated[Runtime, Depends(get_runtime)]


def error_response(
    request: Request,
    status: int,
    detail: str,
    errors: list[str] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    runtime = getattr(request.app.state, "runtime", None)
    if runtime is not None:
        detail = runtime.registry.redact(detail)
        errors = [runtime.registry.redact(error) for error in errors or []]
    body = ErrorResponse(detail=detail, errors=errors or [])
    return JSONResponse(body.model_dump(), status_code=status, headers=headers)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        return error_response(request, exc.status_code, str(exc.detail), headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [".".join(map(str, error["loc"])) + ": " + error["msg"] for error in exc.errors()]
        return error_response(request, 422, "Request validation failed", errors)

    @app.exception_handler(RulesValidationError)
    async def rules_error(request: Request, exc: RulesValidationError) -> JSONResponse:
        return error_response(request, 422, "Invalid rules", exc.errors)

    @app.exception_handler(GameUnavailable)
    async def unavailable(request: Request, exc: GameUnavailable) -> JSONResponse:
        return error_response(request, 503, str(exc))

    @app.exception_handler(IngestionError)
    async def ingestion_error(request: Request, exc: IngestionError) -> JSONResponse:
        return error_response(request, 500, str(exc))

    @app.exception_handler(Exception)
    async def internal_error(request: Request, exc: Exception) -> JSONResponse:
        return error_response(request, 500, "Internal server error")
