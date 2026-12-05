"""Run the dbt project in-process (raw_events -> stg_events -> daily_metrics).

DuckDB allows a single writer process, so dbt runs inside the app process
(`dbt.cli.main.dbtRunner`) while the caller holds `Database.lock` and no other DuckDB
connection is open from this process (CONTRACTS.md §1, ADR 0001).

The dbt profile is generated at runtime in a private temp dir and points at `db.path`.
`keep_open: false` makes dbt-duckdb close its DuckDB handle at the end of the run;
we also drop its cached environment explicitly so nothing keeps the file locked.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import tempfile
import threading
import time
import weakref
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

from statquest.contracts import METRIC_KINDS

log = logging.getLogger(__name__)

DBT_PROJECT_DIR = Path(__file__).resolve().parents[2] / "dbt"
"""backend/dbt. The Docker image must ship this directory next to the `statquest` package."""

PROFILE_NAME = "statquest"
_TZ_RE = re.compile(r"^[A-Za-z0-9_+\-/]{1,64}$")

# dbt keeps global state (flags, adapter registry); never run two invocations at once.
_DBT_GLOBAL_LOCK = threading.Lock()


class DbtError(RuntimeError):
    """dbt failed. The message is safe to show to users (no secrets are involved)."""


@dataclass(frozen=True, slots=True)
class DbtRunResult:
    seconds: float


def end_anchored_kinds() -> list[str]:
    """Kinds whose local day comes from `end_ts`, generated from the contract catalogue."""
    return sorted(k.id for k in METRIC_KINDS.values() if k.day_anchor == "end")


def validate_timezone(tz: str) -> str:
    if not _TZ_RE.match(tz):
        raise ValueError(f"invalid timezone {tz!r}")
    try:
        ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"unknown timezone {tz!r}") from exc
    return tz


class DbtRunner:
    """Owns a private work dir (profile, target, logs) reused across runs (partial parsing)."""

    def __init__(self, db_path: Path, timezone: str, project_dir: Path = DBT_PROJECT_DIR) -> None:
        self.db_path = Path(db_path)
        self.timezone = validate_timezone(timezone)
        self.project_dir = Path(project_dir)
        self._work_dir = Path(tempfile.mkdtemp(prefix="statquest-dbt-"))
        self._finalizer = weakref.finalize(self, shutil.rmtree, self._work_dir, True)
        self._write_profile()

    @property
    def work_dir(self) -> Path:
        return self._work_dir

    def close(self) -> None:
        self._finalizer()

    def _write_profile(self) -> None:
        profile = {
            PROFILE_NAME: {
                "target": "app",
                "outputs": {
                    "app": {
                        "type": "duckdb",
                        "path": str(self.db_path.resolve()),
                        "threads": 1,
                        "keep_open": False,
                    }
                },
            }
        }
        (self._work_dir / "profiles.yml").write_text(yaml.safe_dump(profile, sort_keys=False))

    def _args(self) -> list[str]:
        dbt_vars = {"tz": self.timezone, "end_anchored_kinds": end_anchored_kinds()}
        return [
            "build",
            "--project-dir",
            str(self.project_dir),
            "--profiles-dir",
            str(self._work_dir),
            "--target-path",
            str(self._work_dir / "target"),
            "--log-path",
            str(self._work_dir / "logs"),
            "--vars",
            json.dumps(dbt_vars),
            "--quiet",
            "--no-use-colors",
            "--no-send-anonymous-usage-stats",
            "--no-version-check",
        ]

    def run(self) -> DbtRunResult:
        """Build the models and run their tests. Raises DbtError on any failure.

        The caller must hold `Database.lock` and have no DuckDB connection open.
        """
        if not self.project_dir.is_dir():
            raise DbtError(f"dbt project not found at {self.project_dir}")
        from dbt.cli.main import dbtRunner

        started = time.perf_counter()
        with _DBT_GLOBAL_LOCK:
            try:
                res = dbtRunner().invoke(self._args())
            finally:
                _release_duckdb_handles()
        if not res.success:
            raise DbtError(_failure_message(res))
        return DbtRunResult(seconds=time.perf_counter() - started)


def _release_duckdb_handles() -> None:
    """Make sure dbt-duckdb no longer holds the database file open."""
    try:
        from dbt.adapters.duckdb.connections import DuckDBConnectionManager
    except ImportError:  # pragma: no cover - adapter always installed
        return
    env = DuckDBConnectionManager._ENV
    if env is not None:
        try:
            env.close()  # type: ignore[no-untyped-call]
        except Exception:  # pragma: no cover - best effort
            log.debug("ignoring error while closing dbt-duckdb environment", exc_info=True)
        DuckDBConnectionManager.close_all_connections()  # type: ignore[no-untyped-call]


def _failure_message(res: Any) -> str:
    if res.exception is not None:
        return f"dbt failed: {_one_line(str(res.exception))}"
    messages: list[str] = []
    results = getattr(res.result, "results", None) or []
    for r in results:
        status = str(getattr(r, "status", ""))
        if status.lower() in {"error", "fail", "runtime error"}:
            node = getattr(getattr(r, "node", None), "name", "?")
            messages.append(f"{node}: {_one_line(str(getattr(r, 'message', '') or status))}")
    if not messages:
        return "dbt failed (no details)"
    return "dbt failed: " + "; ".join(messages[:5])


def _one_line(text: str, limit: int = 500) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"
