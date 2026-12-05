# ws-core follow-up — demo data cleanup

- `core/registry.py` exposes the resolved demo setting for startup. Demo data is preserved when the setting resolves to on, even if the mock connector is unavailable.
- `core/storage.py` deletes `mock` events, connector state, and sync history in one DuckDB transaction when mock events exist. It returns the deleted event count.
- `main.py` runs cleanup before the scheduler starts. It logs the count once at INFO after a successful deletion. The scheduler's existing startup request runs recompute on a worker thread after the transaction releases its connection.
- `tests/api/test_api.py` covers `auto` with a configured source, preservation of manual and webhook data, `true` and `auto` with demo on, a second startup, and a fresh startup pull after re-enabling demo. A blocked sync history deletion verifies rollback. The tests inject game services explicitly and use no network.

## Verification

Run the backend commands from `backend/` with `uv` and Python 3.12. Run Gitleaks from the repository root.

| Command | Output summary |
| --- | --- |
| `uv run --offline ruff check .` | `All checks passed!` |
| `uv run --offline ruff format --check .` | `52 files already formatted` |
| `uv run --offline mypy` | `Success: no issues found in 33 source files` |
| `uv run --offline pytest` | `235 passed, 2 warnings in 13.76s` |
| `gitleaks detect --no-banner --redact` | `no leaks found` |

The two dependency deprecation warnings from OpenTelemetry and Starlette were present in the baseline. The worktree base still contains the engine stub, so the startup regression tests use an injected game service to verify recompute visibility.

No contract deviations, dependencies, proposals, or open issues for this follow-up.
