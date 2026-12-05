"""Statquest application and command-line entry point."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI

from statquest import __version__
from statquest.api import data, game, system
from statquest.api.runtime import API_PREFIX, Runtime, install_error_handlers, install_origin_guard
from statquest.api.schemas import ErrorResponse
from statquest.api.static import mount_spa
from statquest.contracts import Connector, GameService
from statquest.core.game import GameRuntime, NullGameService
from statquest.core.ingestion import Ingestion
from statquest.core.registry import Registry
from statquest.core.scheduler import RecomputeDebouncer, Scheduler
from statquest.core.settings import Settings
from statquest.core.storage import StatquestDatabase, remove_demo_data
from statquest.engine.service import create_game_service

logger = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    *,
    connectors: Iterable[type[Connector]] | None = None,
    game_service: GameService | None = None,
) -> FastAPI:
    settings = settings if settings is not None else Settings()
    injected = tuple(connectors) if connectors is not None else None

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        logging.basicConfig(level=settings.log_level)
        logging.getLogger().setLevel(settings.log_level)
        # HTTP client traces can include unsanitized provider response headers and status text.
        logging.getLogger("httpcore").setLevel(logging.WARNING)
        logging.getLogger("httpx").setLevel(logging.WARNING)
        settings.prepare_paths()
        db = StatquestDatabase(settings.db_path)
        db.initialize()
        registry = Registry(settings, injected)
        if not registry.demo_enabled and (deleted := remove_demo_data(db)):
            logger.info("Removed %d mock events at startup because demo mode is off", deleted)
        service = game_service
        if service is None:
            try:
                service = create_game_service(
                    db, settings.rules_path, settings.timezone, settings.character_name
                )
            except NotImplementedError:
                service = NullGameService()
        game_runtime = GameRuntime(service)
        debouncer = RecomputeDebouncer(game_runtime.recompute_scheduled)
        ingestion = Ingestion(db, registry, debouncer.request)
        scheduler = Scheduler(ingestion, debouncer, settings.timezone)
        app.state.runtime = Runtime(settings, db, registry, ingestion, game_runtime)
        await scheduler.start()
        try:
            yield
        finally:
            await scheduler.close()

    app = FastAPI(
        title="Statquest",
        version=__version__,
        lifespan=lifespan,
        telemetry={"tracing": False, "metrics": False, "logs": False, "auto_configure": False},
    )
    install_error_handlers(app)
    install_origin_guard(app)
    api = APIRouter(
        prefix=API_PREFIX, responses={422: {"model": ErrorResponse}, 500: {"model": ErrorResponse}}
    )
    for router in (system.router, game.router, data.router):
        api.include_router(router)
    app.include_router(api)
    if settings.static_dir is not None:
        mount_spa(app, settings.static_dir)
    return app


app = create_app()


def run() -> None:
    import uvicorn

    settings = Settings()
    uvicorn.run(
        create_app(settings), host=settings.host, port=settings.port, log_level=settings.log_level.lower()
    )
