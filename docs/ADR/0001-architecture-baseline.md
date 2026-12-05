# ADR 0001: Architecture baseline

Status: accepted (orchestrator, 2026-12-05)

## Context
The default stack (FastAPI, DuckDB, dbt-duckdb, APScheduler, React/Vite/TS/Tailwind) is kept.
This ADR records the decisions the brief left open.

## Decisions
1. **Rules evaluated in Python, not dbt.** dbt does raw → `stg_events` → `daily_metrics` (pure SQL
   aggregation). XP, stats, buffs, quests, streaks and achievements come from a user-editable YAML
   file with structured conditions. Compiling arbitrary user YAML into SQL would be fragile, would invite
   SQL injection, and would make the error messages poor. A typed Python evaluator over a small daily table
   is fast (≈ 365 × ~20 rows/year) and gives precise validation errors and "why is my stat low?" explanations.
2. **One process, one DuckDB file, dbt in-process.** DuckDB allows a single writer process, so dbt runs via
   `dbtRunner` inside the API process while holding the `Database.lock` RLock. No separate worker container.
3. **Full recompute** of the game state on every recompute (debounced). It is deterministic, needs no
   migrations of derived tables, and changing the rules just works.
4. **Single container.** A multi-stage Docker build compiles the SPA, and FastAPI serves it as static files on
   one port (8080). This keeps `docker compose up` to one obvious service; an optional `mosquitto` service
   for MQTT goes behind a compose profile.
5. **Python packaging with uv** (`uv.lock` committed, Python 3.12 pinned). It is fast, reproducible, and
   fetches the right Python itself.
6. **No auth on the local UI API, token-auth on push endpoints**, with compose binding to `127.0.0.1`.
   The threat model is a single user on their own machine; push endpoints are the ones exposed to phones/LAN.
