"""Game and rules endpoints."""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException

from statquest.api import schemas
from statquest.api.runtime import CurrentRuntime
from statquest.contracts import is_valid_kind
from statquest.core.registry import CONNECTOR_ID
from statquest.core.storage import source_daily_metrics

router = APIRouter()


def date_range(runtime: CurrentRuntime, start: date | None, end: date | None) -> tuple[date, date]:
    end = end or datetime.now(ZoneInfo(runtime.settings.timezone)).date()
    if start is None:
        start = date.fromordinal(max(1, end.toordinal() - 29))
    if not 0 <= (end - start).days < 366:
        raise HTTPException(422, "Dates must span 1 to 366 calendar days")
    return start, end


@router.get("/character", response_model=schemas.Character)
def character(runtime: CurrentRuntime, day: date | None = None) -> schemas.Character:
    return runtime.game.service.character(day)


@router.get("/stats/{stat_id}/breakdown", response_model=schemas.StatBreakdown)
def breakdown(stat_id: str, runtime: CurrentRuntime, day: date | None = None) -> schemas.StatBreakdown:
    try:
        return runtime.game.service.stat_breakdown(stat_id, day)
    except KeyError:
        raise HTTPException(404, "Unknown stat") from None


@router.get("/history", response_model=list[schemas.HistoryDay])
def history(
    runtime: CurrentRuntime, start: date | None = None, end: date | None = None
) -> list[schemas.HistoryDay]:
    start, end = date_range(runtime, start, end)
    return runtime.game.service.history(start, end)


@router.get("/metrics/daily", response_model=list[schemas.DailyMetric])
def daily_metrics(
    runtime: CurrentRuntime,
    start: date | None = None,
    end: date | None = None,
    kinds: str | None = None,
    source: str | None = None,
) -> list[schemas.DailyMetric]:
    start, end = date_range(runtime, start, end)
    selected = None if kinds is None else [kind.strip() for kind in kinds.split(",")]
    if selected is not None and not all(map(is_valid_kind, selected)):
        raise HTTPException(422, "Invalid metric kind")
    if source is not None:
        if not CONNECTOR_ID.fullmatch(source):
            raise HTTPException(422, "Invalid connector id")
        return source_daily_metrics(runtime.db, source, runtime.settings.timezone, start, end, selected)
    return runtime.game.service.daily_metrics(start, end, selected)


@router.get("/quests", response_model=list[schemas.Quest])
def quests(runtime: CurrentRuntime, day: date | None = None) -> list[schemas.Quest]:
    return runtime.game.service.quests(day)


@router.get("/achievements", response_model=list[schemas.Achievement])
def achievements(runtime: CurrentRuntime) -> list[schemas.Achievement]:
    return runtime.game.service.achievements()


@router.get("/buffs", response_model=list[schemas.Buff])
def buffs(runtime: CurrentRuntime, day: date | None = None) -> list[schemas.Buff]:
    return runtime.game.service.buffs(day)


@router.post("/recompute", response_model=schemas.RecomputeResult)
def recompute(runtime: CurrentRuntime) -> schemas.RecomputeResult:
    return runtime.game.recompute()


@router.get("/rules", response_model=schemas.RulesDoc)
def rules(runtime: CurrentRuntime) -> schemas.RulesDoc:
    return schemas.RulesDoc(text=runtime.game.service.rules_text(), path=str(runtime.settings.rules_path))


@router.post("/rules/validate", response_model=schemas.RulesValidation)
def validate_rules(body: schemas.RulesIn, runtime: CurrentRuntime) -> schemas.RulesValidation:
    errors = [runtime.registry.redact(error) for error in runtime.game.service.validate_rules(body.text)]
    return schemas.RulesValidation(valid=not errors, errors=errors)


@router.put("/rules", response_model=schemas.RulesValidation)
def save_rules(body: schemas.RulesIn, runtime: CurrentRuntime) -> schemas.RulesValidation:
    runtime.game.save_rules(body.text)
    return schemas.RulesValidation(valid=True, errors=[])
