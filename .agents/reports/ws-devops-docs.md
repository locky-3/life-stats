# Report: ws-devops-docs (Docker, CI, e2e, docs)

Branch `feat/ws-devops-docs`, rebased on `main` @ 403d7ba (contains ws-core, ws-connectors-a, ws-connectors-b; it differs
from 11d7e72, used in the trial below, only by one orchestrator review file).
Author: Claude Opus 5.5. This run resumed an interrupted builder (head 527850a: Dockerfile, compose, no-BuildKit fix,
`.dockerignore`, `.env.example` generator). Contract files are untouched (`git diff main -- CONTRACTS.md
backend/statquest/contracts.py backend/statquest/api/schemas.py frontend/src/api/types.ts` is empty).

## Review of the inherited commits

Reviewed `71560f3..3c273ca` (rebased SHAs of 0e3c1b3..527850a) and kept them, with these findings:

* **Dockerfile** is sound: locked `uv sync --no-dev`, editable install so `engine/dbt_runner.py` finds
  `/app/backend/dbt` (the wheel does not contain it), non-root uid 10001, HEALTHCHECK, classic-builder compatible.
  Verified that dbt works under compose's `read_only: true` root filesystem (it writes profile/target/logs to a
  private temp dir on the `/tmp` tmpfs). Added `DO_NOT_TRACK=1` and `DBT_SEND_ANONYMOUS_USAGE_STATS=false`.
* **docker-compose.yml** is sound. `env_file.required: false` and inline `configs.content` need Compose ≥ 2.24,
  now stated in README/docs. The `mqtt` profile was smoke-tested (below).
* **`.env.example`** was stale against `main` (only core vars): regenerated, first with connectors-a, then again after
  ws-connectors-b merged. Added setup hints for Spotify/Strava refresh tokens and the MQTT host, plus a test that a hint
  cannot outlive its field.
* **CI skeleton** used a job-level `if: hashFiles(...)`, which GitHub does not evaluate at job level; removed.

## What was done (by deliverable)

| Deliverable | Files | Notes |
|---|---|---|
| 1. Dockerfile | `Dockerfile`, `.dockerignore` | node 22 builds the SPA (`npm ci && npm run build`), uv 0.13.13 on python:3.12-slim, telemetry off. 169 MB compressed / 727 MB on disk (dbt-core + duckdb dominate). |
| 2. Compose | `docker-compose.yml` | `127.0.0.1:8080`, named volume, optional `.env`, `restart: unless-stopped`, read-only root fs, `cap_drop: ALL`, `no-new-privileges`, healthcheck with `start_interval`. Profile `mqtt`: `eclipse-mosquitto:2.0.22`, anonymous on localhost only, caveat documented in compose, README and `docs/security.md`. |
| 3. `.env.example` | `scripts/gen_env_example.py`, `scripts/tests/`, `.env.example` | All core vars (§5) + all 9 connectors; secrets blank, examples only as comments; WakaTime token vs Wakapi key (decision 0002). `--check` in CI and `make env-check`. 14 tests. |
| 4. CI | `.github/workflows/ci.yml` | Jobs: backend (+ scripts lint/tests, `.env.example --check`), frontend, e2e (buildx + gha cache → `docker compose up --no-build --wait` → Playwright; container logs + HTML report/traces uploaded on failure; `down -v` always), gitleaks (checksum-verified v8.30.1 binary, full history). All actions pinned to commit SHAs resolved via the GitHub API (checkout v7.0.1, setup-node v7.2.0, setup-uv v10.4.2, cache v6.1.0, upload-artifact v7.0.2, setup-buildx v4.4.1, build-push v7.4.0). Caches: uv, npm (frontend, e2e), Playwright browsers, Docker layers. |
| gitleaks config | `.gitleaks.toml` | Default rules + one allowlist: a detected secret that contains an upper-case `FAKE_` segment. No path allowlist. Verified that a real-looking `ghp_…` token in `backend/tests/` is still reported and `sk_FAKE_…` is not. (A path+regex `condition = "AND"` variant was tried first and dropped: gitleaks 8.30 then allowed *any* secret in those paths.) |
| 5. e2e | `e2e/` | Playwright 1.65.2 + TS, own `package.json`/lock, `BASE_URL` (default `http://localhost:8080`). 11 tests, serial, no fixed sleeps (global setup polls `/health` until the first recompute has produced a character; fails fast if not in demo mode). Uses **only** §8 testids, plus ARIA roles/labels/text where §8 has no id (Validate button, alerts/status, form labels). Covers: name/level/XP bar/5 stat cards/demo badge; today's debuff; stat breakdown navigation and back; history chart SVG; quests list (ids from the API); connectors page (mock + manual + every connector, mock sync enabled); manual entry (custom kind, appears in the list and via the API, then deleted); rules: invalid edit → errors on Validate and Save, file unchanged; valid edit → "Saved" and persisted, then restored; push without/with wrong token → 401/503 and nothing ingested; SPA deep links. Every mutating test cleans up, so the suite re-runs on the same volume. Types come from `frontend/src/api/types.ts`. |
| 6. Makefile | `Makefile` | `make dev` (backend :8000 + Vite :5173), `test`, `lint`, `e2e`, `e2e-ci`, `up`, `down`, `logs`, `reset`, `env`, `env-check`, `secrets`, `screenshots`, `help`, … Python always via `uv run`. |
| 7. README | `README.md`, `docs/images/*.png` | Pitch, 6 screenshots **captured from the real demo stack** (`make screenshots`, `e2e/screenshots/`), quickstart, bring-your-own-keys table linking `docs/connectors/*`, rules intro, Mermaid architecture, privacy, security summary, development, layout, known limitations (decisions 0007, 0009, demo data), how it was built by agents, license. |
| 8. CONNECTORS.md | `CONNECTORS.md` | Interface, `Event`, metric kinds, `ConfigField` → env var, the 7 connector rules, complete PULL connector + test, PUSH and STREAM examples, entry points, docs template, checklist. The three examples were dropped into a full local merge and passed ruff, ruff format, `mypy --strict` and pytest (3 tests), then removed. |
| 9. docs/ | `docs/rules.md`, `docs/security.md`, `docs/development.md` | Rules cookbook (lifted from the engine report, extended; all examples validated against the engine through `POST /rules/validate`; includes decision 0011's numeric range and `!=` semantics, which CONTRACTS §7.1 says live in the cookbook). Threat model, push-token guidance, Caddy config that forwards only `POST …/push`, MQTT auth caveat. Toolchain, dev loop, tests, Docker notes, CI, troubleshooting. |

## How to run / test

```bash
make up                        # docker compose up --build --detach --wait  -> http://localhost:8080 (demo)
make e2e-install && make e2e   # Playwright against the running stack
make e2e-ci                    # empty volume -> build -> e2e -> logs on failure -> down -v
make test-scripts env-check    # generator tests and .env.example freshness
make lint test                 # everything CI runs except Docker/e2e
```

## Local end-to-end trial

Throwaway worktree branch **`tmp/devops-trial` @ e4a7f7d** (recreated; never merged into this branch):

| Merged | Head |
|---|---|
| `feat/ws-devops-docs` (on `main` @ 11d7e72, which includes ws-core, ws-connectors-a, ws-connectors-b) | 92d0dc5 (code identical to the final head; only this report follows) |
| `feat/ws-engine` | 5b07452 |
| `feat/ws-frontend` | 6a943fc |

All merges were conflict-free. Results on that merge (Colima, Docker 29.5.2, Compose 5.8.1):

| Check | Result |
|---|---|
| backend `ruff check`, `ruff format --check`, `mypy` (38 files), `pytest` | ✅ 449 passed |
| scripts lint + tests, `.env.example --check` | ✅ 14 passed, up to date |
| frontend `npm ci`, lint, typecheck, `vitest`, build | ✅ 152 passed, build ok |
| e2e `tsc --noEmit` | ✅ |
| `gitleaks detect` | ✅ no leaks |
| `docker compose build --no-cache` (cold, classic builder) | ✅ 45 s |
| `make e2e-ci` (empty volume → `up --wait` → Playwright → `down -v`) | ✅ **11/11 passed** (16.9 s), healthy within seconds |
| `docker compose --profile mqtt up` with `STATQUEST_MQTT_HOST=mosquitto` | ✅ broker healthy, `mqtt` connector enabled and connected, demo mode off, `mosquitto_pub` from the compose network accepted |
| `make dev-backend` | ✅ starts from the repo root, reads `./.env`, `/api/v1/health` 200 (smoke only) |

An earlier trial on older heads (engine 65a82ac, connectors-b 6c74a7d, frontend cb8f4e1) also passed 11/11.
Nothing failed because of other workstreams' in-progress state in the final trial.

## Deviations (and why)

* **gitleaks in CI** runs a checksum-verified release binary instead of `gitleaks/gitleaks-action`: same version
  as local, no license key needed if the repo moves to an organisation, and the same command as `make secrets`.
* **e2e selectors:** only §8 testids are used; where §8 has none (Validate button, error/status messages, form
  fields) the tests use ARIA roles and labels rather than non-contract testids such as `rules-errors`.
* **Push test** accepts 401 **or** 503: plain `docker compose up` has no token (push disabled → 503), and setting
  one would turn demo mode off (decision 0003). Either way it asserts that nothing was ingested.
* **e2e job `needs: [backend, frontend]`** to fail fast and save runner minutes.
* **Screenshots** are captured from the real backend in demo mode rather than copied from the frontend's
  mock-mode PNGs, so they show real engine output.
* Compose adds container hardening (read-only root fs, `cap_drop`, `no-new-privileges`) beyond the brief.

## Dependencies added

* Python: none.
* `e2e/package.json` (devDependencies, exact pins): `@playwright/test` 1.65.2, `typescript` 5.9.3, `@types/node` 22.20.7.

## Proposals filed

* `.agents/proposals/ws-devops-docs-demo-data-cleanup.md`: demo (`mock`) events stay in `raw_events` after demo mode
  turns off, with no way to remove them except wiping the volume (which also resets `rules.yaml`). Proposes deleting
  them at startup when demo mode is off (or an endpoint + button). README documents the current behaviour.

## Known gaps / notes for the orchestrator

* **`.env.example` must be regenerated (`make env`) whenever a connector's `config_fields` change.** It is current
  with `main` @ 11d7e72. CI (`--check`) and `scripts/tests` fail on a stale file, by design.
* **CI has not run on GitHub** (no push). The workflow parses as YAML; `actionlint` is not installed here. The buildx
  + gha-cache path is untested locally (Colima has no buildx plugin); the same Dockerfile builds with the classic
  builder, and the Dockerfile uses no BuildKit-only syntax.
* `make dev` (both servers together) was not exercised end to end; `make dev-backend` was.
* Playwright runs Chromium only (desktop viewport).
* Image size is dominated by dbt-core/duckdb (~727 MB on disk). Slimming would mean dropping dbt, an engine decision.
* `frontend/` on Node 26 locally prints `npm warn install-scripts` during `npm ci`; the build is unaffected and the
  Docker/CI builds use Node 22.

## Final check run (branch `feat/ws-devops-docs`, before this report commit)

```
$ cd backend && uv sync && uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest
All checks passed!
52 files already formatted
Success: no issues found in 33 source files
221 passed, 2 warnings in 11.83s
$ make lint-scripts test-scripts env-check
All checks passed!
2 files already formatted
14 passed in 0.07s
.env.example is up to date
$ cd e2e && npm run typecheck        # ok
$ gitleaks detect --no-banner --redact
INF no leaks found
```

Frontend checks do not apply on this branch alone (only the contract `frontend/src/api/types.ts` exists here);
they passed on the trial merge above. The Dockerfile needs `frontend/` and `backend/dbt/`, so the image builds once
ws-frontend and ws-engine are merged, as verified on the trial.
