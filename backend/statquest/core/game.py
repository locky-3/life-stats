"""Game service fallback and runtime recompute status."""

from __future__ import annotations

import contextlib
from datetime import UTC, date, datetime
from typing import NoReturn

from statquest.api.schemas import RecomputeResult
from statquest.contracts import GameService


class GameUnavailable(Exception):
    pass


class NullGameService:
    def recompute(self) -> NoReturn:
        raise GameUnavailable("The game engine is unavailable")

    def character(self, day: date | None = None) -> NoReturn:
        self.recompute()

    def stat_breakdown(self, stat_id: str, day: date | None = None) -> NoReturn:
        self.recompute()

    def history(self, start: date, end: date) -> NoReturn:
        self.recompute()

    def daily_metrics(self, start: date, end: date, kinds: list[str] | None = None) -> NoReturn:
        self.recompute()

    def quests(self, day: date | None = None) -> NoReturn:
        self.recompute()

    def achievements(self) -> NoReturn:
        self.recompute()

    def buffs(self, day: date | None = None) -> NoReturn:
        self.recompute()

    def rules_text(self) -> NoReturn:
        self.recompute()

    def validate_rules(self, text: str) -> NoReturn:
        self.recompute()

    def save_rules(self, text: str) -> NoReturn:
        self.recompute()


class GameRuntime:
    def __init__(self, service: GameService) -> None:
        self.service = service
        self.last_recompute_at: datetime | None = None

    def recompute(self) -> RecomputeResult:
        # Callers enter here with no DuckDB connection open in this thread. dbt opens its own.
        result = self.service.recompute()
        if result.ok:
            self._mark_recompute(result.finished_at)
        return result

    def recompute_scheduled(self) -> None:
        with contextlib.suppress(GameUnavailable):
            self.recompute()

    def save_rules(self, text: str) -> None:
        self.service.save_rules(text)
        self._mark_recompute(datetime.now(UTC))

    def _mark_recompute(self, finished: datetime) -> None:
        self.last_recompute_at = max(self.last_recompute_at or finished, finished)
