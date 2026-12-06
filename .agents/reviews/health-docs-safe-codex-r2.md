# Codex review of health-docs-safe, round 2

**REQUEST_CHANGES**

Reviewed `feat/health-docs-safe` at `f69e976` against `main` at `460ac63` and the round-one review at `2bb98bb`. The round-one DELETE blocker is resolved. The cutover explanation still needs a correction.

## Findings

1. **Nit — The recipe windows limit Shortcuts coverage.** `docs/macos/apple-health-shortcuts.md:222–232`. If the first steps run is on March 31 after a March 29 cutover, the recipe reads March 30 and 31. The uncovered portion is the post-cutover part of March 29. March 30 is the intervening day and can be sent. A synthetic export also retained 7 steps from before cutover on March 29, outside the two windows. Say that activity missing from the original export can also be missed by Shortcuts when its recipe window has passed. Describe which portion of the cutover day can be missed.
2. **Nit — Qualify the seam table where readers use it.** `docs/macos/apple-health-shortcuts.md:214–215`. Recipe 2 uses the later of yesterday at noon and `Cutover` as its lower bound. If the run's window starts after `Cutover`, the first window cannot pick up the intervening sleep. A workout underway during export reaches Recipe 3 only if it ends strictly after the rounded `Cutover` and its start still meets the two-day lookback at run time. A workout that ends after the export but before the rounded cutover can be missing from both sources. Put those conditions in the corresponding table rows.
3. **Nit — A bound can leave an entire hourly total intact.** `docs/connectors/apple_health.md:68–71`. The emitted-bucket rule is right, but the next clause guarantees a partial total. With 100 steps anchored at 08:10 and 200 at 08:30, an inclusive 08:30 bound emitted the full 300-step bucket. An 08:29:59 bound emitted 100. Say a bound *can* produce a partial total and that the emitted bucket replaces the existing bucket for that record type and hour.
4. **Nit — The Shortcuts guide changes extend past Decision 0017's stated scope.** `docs/macos/apple-health-shortcuts.md:202`, `docs/macos/apple-health-shortcuts.md:217`, and `docs/macos/apple-health-shortcuts.md:264`. `.agents/decisions/0017-health-docs-narrowed-after-round-3.md:25` limits guide changes to replacing the outdated repair text. The cutover and Settings edits respond to round-one observations outside that section. Confirm that the scope includes these factual corrections or move them to a follow-up.

## Round-one findings

1. **Blocker resolved** (`docs/connectors/apple_health.md:106`). Both the Shortcuts-only and export-only DELETE probes returned 1, then 0, then 1 after a matching row arrived.
2. **Nit substantially addressed** (`docs/connectors/apple_health.md:66`). An emitted partial step bucket replaced its old value. An excluded hour and an import that emitted zero rows retained their existing values. A sleep session changed from 90 to 60 minutes under the same ID when the interior changed. Changing the end added a distinct ID. See finding 3 for the remaining wording.
3. **Nit resolved** (`docs/connectors/apple_health.md:128`). A nonempty delete requested game recomputation and the empty repeat made no additional request. The source-filtered totals reflected the delete on the next read. In the probe, the saved game totals caught up when the scheduled job ran.
4. **Nit resolved** (`docs/macos/install.md:60` and `docs/macos/install.md:80`). Two POSTs returned HTTP 202 and the ID of the same active startup run. The server finished it independently of client polling. The Swift generation checks covered switching during polling and suppressing a queued POST after a switch.
5. **Nit resolved** (`.agents/proposals/macos-app-api.md:18` and `.agents/proposals/macos-app-api.md:22`). The proposal describes an import filter and a conditional recompute. Mixed kind lists worked in TestClient and an import selecting only `screen_time` returned 422.
6. **Nit remains open** (`docs/macos/apple-health-shortcuts.md:202–232`). Prompt activation and the step start-time anchor are now documented. The remaining coverage claims are in findings 1 and 2.
7. **Nit resolved in the wording** (`docs/macos/apple-health-shortcuts.md:264`). `macos/Sources/Statquest/SettingsView.swift:113–119` uses the latest measurement from live Apple Health data first and falls back to the event count or empty text. Checking the push response is useful when the same aggregate window is resent and the displayed measurement time stays the same.

## Decision 0017

The branch diff contains an API reference, a backup warning, and the reversible same-window aggregate workaround. It adds no step-by-step destructive repair, delete-and-reimport sequence, or backup or repair script. The existing sentence at `CONTRACTS.md:113–114` still describes a delete-and-reimport sequence. That sentence was already present on `main` and is outside this diff.

## Verification

- Ran `git diff 2bb98bb..f69e976` and `git diff main...feat/health-docs-safe`. Both ranges passed `git diff --check`. The branch changes Markdown only.
- Ran `python -m pytest -p no:cacheprovider --basetemp <temporary-directory> <backend>/tests/api/test_apple_health_range.py <backend>/tests/connectors/apple_health` with Python 3.12.16 and the locked dependencies. **57 passed** with two dependency deprecation warnings. TestClient used synthetic XML, ZIP files, pushes, and temporary DuckDB databases.
- Ran additional in-process TestClient probes with synthetic inputs and a fresh temporary DuckDB for each scenario. They covered intervening pushes and uploads between repeated DELETEs, hourly and sleep upserts, kind validation, a modeled late first steps run, and replacement and restoration of a same-window sleep aggregate. The recompute probe shortened the debouncer interval and captured the callback until after the first reads to observe both states with the real game engine. A gated synthetic pull exercised active-run reuse and completion in the real ingestion queue.
- Ran `swift run --package-path macos --scratch-path <temporary-directory> StatquestKitChecks`. **69 passed, 0 failed** with linker warnings for missing Command Line Tools search paths. The checks use fixture transports and synthetic loopback responses.
- Read the recipes, proposal, contracts, decisions 0015–0017, prior review, FastAPI routes and origin guard, Apple Health parser and identity logic, storage and scheduler, Swift client, store, models and views, web upload client, Compose and proxy example. iPhone Shortcuts behavior was checked by reading the recipe and modeling its filters. The native GUI, live connector services, proxy deployment, and Docker backup and restore were inspected through source and documentation only.
