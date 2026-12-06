# Status board

_Last updated: 2026-12-06 paused for the night._

| Workstream | Provider / model | Branch | Phase | Doing now |
|---|---|---|---|---|
| ws-core | Codex | main | 3 · merged | Demo cleanup `d5012ed` integrated after tests and orchestrator approval. The user accepted proceeding without the additional review after Opus hit its usage limit. |
| ws-engine | Claude Opus / Codex review | integration | 3 · integrated | XP-floor amendment complete. Codex and orchestrator approved. |
| ws-connectors-a | Codex / Claude review | main @07333d3 | 3 · merged | Mock follow-up (decision 0009) merged with Claude and orchestrator approval. |
| ws-frontend | Claude Opus; Codex takeover | integration | 3 · integrated | Final timestamp correction independently rechecked and approved. |
| ws-connectors-b | Codex / Claude review | main @2a94d89 | 3 · merged | Claude and orchestrator approved. |
| ws-devops-docs | Claude Opus; Codex takeover | integration | 3 · integrated | Three review rounds complete. Codex and orchestrator approved. |
| macos-backend | Codex gpt-6.2-sol / Claude Sonnet 5.5 review | main | 3 · merged | Desktop reads (CONTRACTS §11, decision 0013). Claude r2 APPROVE + orchestrator. |
| macos-app | Claude Opus 5.5 / Codex gpt-6.2-sol review | main | 3 · merged | Native SwiftUI client. Codex r3 REQUEST_CHANGES (sync deadline) → merged by decision 0014. |
| health-docs | Claude Opus 5.5 / Codex review | feat/health-docs @ 73badc8 | closed · not merged | Guided repair procedures lose data in edge cases (Codex r3); held per decision 0017. Safe parts shipped as health-docs-safe. |
| history-test-date | Claude Sonnet 5.5 / Codex review | main | 3 · merged | History page anchored ranges on browser date before /character loaded (flicker + double fetch; tests failed from 2026-12-06). Now waits ≤3 s for as_of, then local-date fallback. Codex r2 APPROVE. |
| health-docs-safe | Claude Sonnet 5.5 / Codex review | main | 3 · merged | Install sync wording, Apple Health API reference (0016 kinds rules, DELETE warnings), Shortcuts guide coverage corrections. Codex r3 wording fixed by orchestrator (decision 0018). |
| health-nits | Claude Sonnet 5.5 / Codex review | main | 3 · merged | kinds= 422 names bad kinds; import-only unsupported kinds → 422 (decision 0016); Store.swift comment. Codex r2 APPROVE. |
| health-import-kinds | Codex gpt-6.2-sol / Claude Sonnet 5.5 review | main | 3 · merged | `kinds=` on Apple Health import (0015 amendment); recovery keeps other kinds intact. Claude r1 APPROVE. |
| health-range | Codex gpt-6.2-sol / Claude Sonnet 5.5 review | main | 3 · merged | Apple Health DELETE by local-day range + import since/until (decision 0015). Claude r1 APPROVE. Guide update queued (health-docs). |
| macos-app-followup | Claude Opus 5.5 + Claude Sonnet 5.5 / Codex review | main | 3 · merged | Total-time transport deadline, button released before reload, strict noon sleep filter. Codex r1 REQUEST_CHANGES → r2 APPROVE. 69 Swift checks. |

The combined candidate (including the pending demo cleanup) passed 513 backend tests, 178 frontend tests,
14 script tests, 11 Playwright tests, lint, type checks, the production build and Gitleaks. Playwright passed
again after the final DevOps correction, with `COMPOSE_PROFILES=mqtt` set and only the isolated app started.
A fresh-clone Docker run verified the default demo on localhost and confirmed that disabling demo preserved
a manual entry and edited rules. GitHub-hosted CI was not run and nothing was pushed during this takeover.
The final gate passed on a fresh clone of integration at `9effc33`: 513 backend, 178 frontend,
14 script, and 11 Playwright tests, plus lint, type checks, production build, and Gitleaks.
The same clone booted a default demo on localhost and produced a character with five stats.

Agents run as T3 Code child threads (`delegate_task`, worktree isolation). See PLAN.md › Mechanics.

## Phase log
- **history-test-date merged** (2026-12-06): make check green (592 backend, 182 frontend, gitleaks), make e2e-ci 11/11 on Docker. Test sweep same day: Docker backup → range DELETE → restore drill on a throwaway stack passed; macOS app rendered live data from the Docker stack (debug renderer). Open nits: stalled-/character test doesn't pin the exact 3 s bound; StatBreakdown.tsx:61 duplicate fetch; npm audit (dev-only) tinypool/@vitest/mocker criticals need a vitest major upgrade.
- **health-docs-safe merged** (2026-12-06): docs only; 592 backend tests, gitleaks (Swift gate not re-run, no Swift changes; Codex r3 ran 69 checks). CONTRACTS.md §2 recovery sentence replaced (no guided repair). health-docs closed unmerged (0017). Open: safe guided repair needs backend support (dry-run counts / origin-identity dedupe), awaiting user go-ahead.
- **health-nits merged** (2026-12-06): 592 backend tests, 69 Swift checks, app build + codesign, gitleaks. CONTRACTS.md §3 kinds text updated; decision 0016. Follow-up (unscheduled): share workout/sleep kind constants between validator and importer.
- **Resumed** (2026-12-06). health-docs re-review r2 relaunched → REQUEST_CHANGES; fix r2 running.
- **Paused** (2026-12-06, user request). Codex re-review r2 of health-docs cancelled before finishing; relaunch it on resume. Also pending: fix stale comment macos/Sources/StatquestKit/Store.swift:175 ("Nothing was started"); nits from health-import-kinds review (422 should name the bad kind; `kinds=mood` on import accepts 0 instead of erroring).
- **health-import-kinds merged** (2026-12-06): 588 backend tests, gitleaks. User docs (docs/macos + docs/connectors/apple_health.md) still pending in health-docs.
- **health-range merged** (2026-12-06, user-approved feature): 582 backend tests, gitleaks. Follow-ups: guide rewrite + install wording (Claude, health-docs); `kinds=` on import so the recovery re-import does not truncate cutover-hour distance/energy (Codex, health-import-kinds).
- **Worktrees cleaned up** (2026-12-06, user-approved): 54 agent and integration worktrees removed. All were clean and every commit was already in main; branches and `.agents/` kept.
- **macos-app-followup merged** (2026-12-06): closes decision 0014. Gate: 69/69 Swift checks, release build, signed .app, gitleaks. Open follow-up (docs nit): state that polling starts when the 202 is decoded. Proposal: Apple Health range delete/import cut-off (awaiting user).
- **macOS client merged** (2026-12-06): macos-backend (Codex; Claude Sonnet r1 REQUEST_CHANGES → r2 APPROVE) and macos-app (Claude Opus; Codex r1/r2/r3 REQUEST_CHANGES → decision 0014). Integration gate: 563 backend tests, 57 Swift checks, release build, signed .app, gitleaks. Docker smoke of the app not run (Colima down).
- Codex took over outstanding Opus fixes after the rate limit. A disposable candidate combines engine, frontend, DevOps and demo cleanup for full local testing while reviews proceed. No push.
- ws-engine fix r2 done (6b0009b, 486 tests). Exact floor gave 0.7+0.1 per 0.1 → 7; decision 0011 amended to floor(q + 1e-9) (9f2a413) → fix r2b (Claude).
- ws-frontend fix r2 done (a858804) → orchestrator APPROVE, Codex re-review r3 (final) launched.
- connectors-a follow-up: Claude REQUEST_CHANGES (install-day short night overwritten by 2nd pull) → Codex fix r1 (9d1fbcf) → orchestrator r2 APPROVE, Claude re-review r2 running.
- ws-devops-docs built (d5b4bd8; local trial e2e 11/11) → Codex review launched. Proposal demo-data-cleanup accepted (decision 0012, contract §4 amended); ws-core follow-up queued.
- ws-frontend Codex r2: REQUEST_CHANGES (3) → fix r2 (Claude). Connectors-a follow-up 0009 launched (Codex).
- **ws-connectors-b merged** → integration → main (2a94d89), pushed. ws-frontend fix r1 done (d5eba25) → Codex re-review r2 launched.
- ws-engine Codex r2: REQUEST_CHANGES (1-day window morning reset, stale fallback cache across failed rebuild, history vs day-read mismatch after midnight, float version, numeric edges). Decision 0011 narrows numeric edges → contract §7.1 9–10 amended (297d0cb). Fix r2 launched (Claude).
- ws-connectors-b fix r1 done (372c332, green) → Claude re-review r2 launched.
- ws-engine fix r1 done; ws-core test assumed the engine stub → orchestrator test-only fix on main (decision 0010, a3560a4). Engine rebased (c1d9e2c), orchestrator trial: APPROVE; Codex re-review r2 launched.
- ws-connectors-b Claude review: REQUEST_CHANGES (sleep split across awake gaps, import aborts on one bad record, Shortcuts double count); orchestrator adds Spotify local-file crash → fix r1 (Codex).
- **ws-connectors-a merged** → integration → main (7d52052), pushed. Devops builder resumed. Decision 0009 (mock forced workout follow-up).
- Claude usage limit hit (~17:xx); engine fix r1 + devops builder failed mid-run. After reset (18:20) relaunched: engine fix r1, connectors-a re-review r2, connectors-b review, frontend fix r1. Devops queued (4-agent cap). ws-connectors-a fix r1 done (0a9183c). Codex frontend review: REQUEST_CHANGES (6).
- **ws-core merged** → integration → main (bae788a), pushed to origin. Codex frontend review launched.
- ws-connectors-a Claude review: REQUEST_CHANGES (3 data-loss bugs with xfails) → fix r1 launched (Codex).
- ws-core fix r1 done; orchestrator rebased on main (fixed a ruff line-length slip in its own schema commit, 9d0161a) → APPROVE; Claude round-2 review launched. Orchestrator frontend review: REQUEST_CHANGES (adopt 0006).
- ws-frontend built (a2f7a85), proposal → decision 0006 (HistoryDay.buff_kinds). ws-engine Codex review: REQUEST_CHANGES → fix r1 (Claude). ws-connectors-a Claude review launched. ws-connectors-b built (6c74a7d), proposals deferred (0007). ws-devops-docs launched.
- ws-core review by Claude: REQUEST_CHANGES → fix r1 launched (Codex). ws-engine built (6466ba8) → Codex review launched; orchestrator integration trial (engine+connectors-a): REQUEST_CHANGES. Decisions 0004 (rules semantics) and 0005 (incomplete today) added to the contract.
- ws-core built (231ac23). Claude review launched. Proposals event-cursor + demo-enablement accepted → contracts updated on main (20ee9a4, decision 0003). Repaired brew's libgit2/eza, which the llhttp upgrade had broken.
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
- [0003](decisions/0003-core-proposals.md): events cursor, demo auto mode
- [0004](decisions/0004-rules-semantics.md): rules semantics §7.1
- [0005](decisions/0005-incomplete-today.md): incomplete current day
- [0006](decisions/0006-history-buff-kinds.md): HistoryDay.buff_kinds
- [0013](decisions/0013-desktop-reads.md): desktop reads for the macOS client
- [0014](decisions/0014-macos-app-merge-after-round-3.md): merge macos-app after round 3 with follow-up
- [0015](decisions/0015-apple-health-range-delete.md): Apple Health range delete and import window
- [0016](decisions/0016-apple-health-kinds-errors.md): Apple Health kinds= errors; mixed import lists stay accepted
- [0017](decisions/0017-health-docs-narrowed-after-round-3.md): ship safe health docs, hold guided repair
- [0018](decisions/0018-health-docs-safe-merge-after-round-3.md): merge health-docs-safe after round 3 with orchestrator wording fix
- [0007](decisions/0007-connectors-b-proposals.md): batch import + credential store deferred
- [0012](decisions/0012-demo-data-cleanup.md): demo cleanup when demo turns off
- [0011](decisions/0011-engine-numeric-range.md): engine numeric range
- [0010](decisions/0010-core-test-engine-stub.md): core test vs engine stub
- [0009](decisions/0009-mock-forced-workout.md): demo mock follow-up
- [0008](decisions/0008-incremental-merge-gate.md): merge gate until e2e exists
- [ADR 0001](../docs/ADR/0001-architecture-baseline.md): architecture baseline
