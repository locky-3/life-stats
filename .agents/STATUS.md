# Status board

_Last updated: 2026-12-05 (wave 1 running, connectors-a built, connectors-b launched)_

| Workstream | Provider / model | Branch | Phase | Doing now |
|---|---|---|---|---|
| ws-core | Codex / gpt-6.2-sol (high) | feat/ws-core | 1 · building | storage, registry, ingestion, scheduler, API |
| ws-engine | Claude / claude-opus-5-5 (high) | feat/ws-engine | 1 · building | dbt models, rules engine, GameService |
| ws-connectors-a | Codex / gpt-6.2-sol (high) | feat/ws-connectors-a @ae0be5a | 2 · review | built ✅ (73 tests green). Orchestrator: REQUEST_CHANGES (2 mock fixes). Claude reviewer queued for the next free slot |
| ws-frontend | Claude / claude-opus-5-5 (high) | feat/ws-frontend | 1 · building | character-sheet UI + mock API |
| ws-connectors-b | Codex / gpt-6.2-sol (high) | feat/ws-connectors-b | 1 · building | spotify, strava, apple_health, mqtt |
| ws-devops-docs | Claude / claude-opus-5-5 (high) | – | queued (wave 2) | brief ready |

Agents run as T3 Code child threads (`delegate_task`, worktree isolation); see PLAN.md › Mechanics.

## Phase log
- ws-connectors-a built (ae0be5a). ws-connectors-b launched in the freed slot. Orchestrator review: REQUEST_CHANGES (mock backfill gap, periodic short nights). Proposal wakatime-auth accepted (decision 0002).
- **Phase 1 wave 1** ▶ launched 4 builders via T3 `delegate_task` (core, engine, connectors-a, frontend).
- **Phase 0** ✅: providers detected (claude, codex; both smoke-tested), toolchain installed, repo + contracts +
  stubs + CI skeleton committed. Backend: ruff ✅, mypy --strict ✅, pytest 14/14 ✅. Frontend: no
  package yet (owned by ws-frontend).

## Open proposals
_none_

## Decisions
- [0001](decisions/0001-phase0-environment.md): environment, name, git identity
- [0002](decisions/0002-wakatime-auth.md): WakaTime Bearer/Basic auth, same env var
- [ADR 0001](../docs/ADR/0001-architecture-baseline.md): architecture baseline
