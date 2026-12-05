# Statquest: multi-agent build plan

Orchestrator: Claude Code (Opus 5.5), on `main`. Builders and reviewers: `claude` and `codex` CLIs
(see PROVIDERS.md). Contracts: `/CONTRACTS.md`. Live board: `STATUS.md`.

## Workstreams

| ws | Scope | Owned paths (CONTRACTS §9) | Depends on | Author | Reviewer |
|---|---|---|---|---|---|
| **ws-core** | settings, storage (`Database` impl + schema init), ingestion (validate/upsert/state/sync_runs), connector registry + enablement + demo mode, APScheduler jobs, debounced recompute, every `/api/v1` route, push token auth, streaming upload, SPA static serving, `main.py` | `statquest/core/**`, `statquest/api/**` (not schemas), `main.py`, `tests/core`, `tests/api` | contracts only (uses a fake `GameService` and fake connectors in tests) | **codex** | claude + orchestrator |
| **ws-engine** | dbt project (`stg_events`, `daily_metrics`), in-process dbt runner, strict rules YAML loader/validator, evaluator (XP, levels, stats + windows, buffs, quests, streaks, achievements, titles), `explanation` text, `GameService` impl, default `config/rules.yaml` | `statquest/engine/**`, `backend/dbt/**`, `config/rules.yaml`, `tests/engine` | contracts only (seeds `raw_events` directly in tests) | **claude** | codex + orchestrator |
| **ws-connectors-a** | `mock` (90-day realistic demo data), `manual`, `webhook`, `github`, `wakatime` + docs | `connectors/{mock,manual,webhook,github,wakatime}`, tests, `docs/connectors/…` | contracts only | **codex** | claude + orchestrator |
| **ws-frontend** | character-sheet UI (game-like, polished), stat breakdown, history charts, quests/achievements, connectors page (sync, push URL, upload, manual entry), rules editor, mock API mode, vitest | `frontend/**` (not `src/api/types.ts`) | contracts only (mock API) | **claude** | codex + orchestrator |
| **ws-connectors-b** | `spotify`, `strava` (OAuth refresh + authorize helpers), `apple_health` (streaming export.zip/xml + Shortcuts JSON), `mqtt` (aiomqtt stream) + docs | `connectors/{spotify,strava,apple_health,mqtt}`, tests, `docs/connectors/…` | contracts only | **codex** | claude + orchestrator |
| **ws-devops-docs** | multi-stage `Dockerfile`, `docker-compose.yml` (127.0.0.1:8080, demo by default, `mqtt` profile with mosquitto), `.env.example` (+ script that regenerates it from connector `config_fields`, checked in CI), full CI (backend, frontend, e2e, docker build, gitleaks), Playwright `e2e/` against compose in demo mode, README (quickstart, keys, architecture diagram, screenshots), `CONNECTORS.md`, Makefile | see CONTRACTS §9 | builds on contracts; final verification needs all of the above (done in integration) | **claude** | codex + orchestrator |

Provider spread: codex authors the 3 "integration-heavy" Python streams; claude authors engine,
frontend and devops. Every branch is reviewed by the *other* provider, plus my own review, because only
2 providers exist.

## Schedule (≤ 4 concurrent agents)

```
Wave 1 (start together):  ws-core[codex]  ws-engine[claude]  ws-connectors-a[codex]  ws-frontend[claude]
Wave 2 (as slots free):   ws-connectors-b[codex]  ws-devops-docs[claude]
Reviews:                  start per branch as soon as its author finishes; they use free slots
                          (reviews count toward the 4-agent limit).
```
ws-devops-docs goes in wave 2 on purpose. By then core/engine/frontend branches exist, and the
agent can read them in sibling worktrees (read-only) to write accurate Dockerfile/e2e, while its
owned files stay disjoint.

## Mechanics (revised 2026-12-05 by the user: T3 Code `delegate_task` instead of headless CLIs)

* Every builder/reviewer is a **T3 Code child thread** started with `delegate_task`, with an explicit provider + model:
  * Codex: `providerInstanceId=codex`, model `gpt-6.2-sol`, `reasoningEffort=high`
  * Claude: `providerInstanceId=claudeAgent`, model `claude-opus-5-5`, `effort=high`
  * Thread titles: `<ws> · builder · <Provider>` / `<ws> · review · <Provider>`.
* `isolation: "worktree"`: T3 prepares a separate checkout from the current `main` commit. The child's first step
  is `git switch -c feat/<ws>`. Briefs are committed to `main` **before** delegating so the worktree contains them.
* Brief: `.agents/tasks/<ws>.md` + common rules `.agents/tasks/_RULES.md`; the delegated prompt is short and points to them.
* Monitoring: T3 notifies the orchestrator when a child finishes; no polling. If a child stalls or loops,
  `task_cancel` it and relaunch (switching provider after a second failure).
* The status table (workstream | provider/model | branch | phase | doing now) is posted in the orchestrator thread
  after every launch, finish, review verdict and merge, and mirrored in `STATUS.md`.
* Contract proposals: builders write `.agents/proposals/<ws>-<topic>.md` on their branch. I decide, record the
  decision in `.agents/decisions/`, update `main`, and send rebase instructions in a follow-up delegated task.
* Dependency additions: add-only edits to `backend/pyproject.toml`/`uv.lock`; I resolve lock conflicts at merge.
* **After every successful merge to `main`: `git push origin main`** (user instruction).

## Review (Phase 2)

* Reviewer = the other provider, in its own worktree `../statquest-review-<ws>` (detached at the branch head),
  with the brief `.agents/tasks/review-<ws>.md`. It runs every check, verifies compliance with CONTRACTS and the brief,
  hunts bugs and security issues (secrets, injection, unsafe deserialisation, path traversal, XXE, zip bombs),
  checks tests and docs, and may add **test/doc-only** commits. Output: `.agents/reviews/<ws>-by-<provider>.md`
  ending in `VERDICT: APPROVE` or `VERDICT: REQUEST_CHANGES` + a numbered list of fixes.
* I also review: `.agents/reviews/<ws>-by-orchestrator.md`.
* REQUEST_CHANGES → the fix list goes back to the author (relaunched in its worktree), then re-review. Max 3
  rounds, then I decide (`.agents/decisions/`) or escalate product/architecture questions to the user.

## Merge (Phase 3)

Order: **core → engine → connectors-a → connectors-b → frontend → devops-docs**.
For each branch: all reviewers APPROVE → rebase on `main` → lint/type/tests + gitleaks green → merge into
`integration`. After all branches: `docker compose up` (demo) + Playwright e2e on `integration`. Green → fast-forward
`main`. Red → bisect by reverting branches from `integration`, then send the culprit back.

## Phase 4

Fresh clone → `docker compose up` → e2e green. README screenshots taken from that run. Remove worktrees, keep
`.agents/`. `main` is pushed to `origin` after each successful merge.

## Known risks

| Risk | Mitigation |
|---|---|
| dbt + DuckDB single-writer lock inside one process | contract: dbt runs in-process under `Database.lock`; engine tests must exercise it; ADR 0001 |
| duckdb 2.0.1 / dbt-duckdb 1.11 compatibility | engine verifies in its first step; falls back to pinning `duckdb<2` via proposal |
| 1 GB+ Apple Health exports | streaming upload to a temp file + `iterparse` with element clearing; test with a synthetic large file |
| e2e flakiness from time-dependent demo data | mock connector is seeded and deterministic relative to "today"; e2e asserts structure, not exact numbers |
| Two providers only | orchestrator review is mandatory as the second reviewer |
