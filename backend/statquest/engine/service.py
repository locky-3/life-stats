"""Engine entry point. STUB — ws-engine replaces the body, the signature is a contract."""

from __future__ import annotations

from pathlib import Path

from statquest.contracts import Database, GameService


def create_game_service(
    db: Database,
    rules_path: Path,
    timezone: str,
    character_name: str | None = None,
) -> GameService:
    """Build the engine's GameService implementation (CONTRACTS.md §6)."""
    raise NotImplementedError("ws-engine implements this")
