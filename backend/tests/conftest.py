"""Shared fixtures (owned by the orchestrator). Workstreams add fixtures in their own
`tests/<area>/conftest.py`."""

from __future__ import annotations

from pathlib import Path

import pytest

from statquest.contracts import SimpleDatabase


@pytest.fixture
def db(tmp_path: Path) -> SimpleDatabase:
    """A fresh DuckDB file with the raw schema applied."""
    database = SimpleDatabase(tmp_path / "test.duckdb")
    database.init_schema()
    return database
