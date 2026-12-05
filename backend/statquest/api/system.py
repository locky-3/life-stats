"""Runtime status and the normalized metric catalogue."""

from fastapi import APIRouter

from statquest import __version__
from statquest.api import schemas
from statquest.api.runtime import CurrentRuntime
from statquest.contracts import METRIC_KINDS

router = APIRouter()


@router.get("/health", response_model=schemas.Health)
def health(runtime: CurrentRuntime) -> schemas.Health:
    return schemas.Health(
        version=__version__,
        timezone=runtime.settings.timezone,
        demo_mode=runtime.registry.demo_mode,
        last_recompute_at=runtime.game.last_recompute_at,
    )


@router.get("/metric-kinds", response_model=list[schemas.MetricKindInfo])
def metric_kinds() -> list[schemas.MetricKindInfo]:
    return [
        schemas.MetricKindInfo(
            id=metric.id, unit=metric.unit, description=metric.description, day_anchor=metric.day_anchor
        )
        for metric in METRIC_KINDS.values()
    ]
