# Codex review of health-docs-safe, round 1

**REQUEST_CHANGES**

Reviewed `feat/health-docs-safe` at `61aea72` against `main` at `460ac63`.

## Findings

1. **Blocker — An identical DELETE can remove data that arrived after the first request.**
   `docs/connectors/apple_health.md:98–101`. The reference promises that repeating the call
   returns zero and therefore says a retry is safe. Each call selects the rows that match at
   execution time. In TestClient an authenticated `screen_time` DELETE returned 1, an immediate
   repeat returned 0, and the same request after a Shortcuts push returned 1 and removed the
   newly arrived 35-minute total. An automatic retry after a lost response can erase a matching
   upload or push that the first request never touched. State that a repeat returns zero when
   no rows match and that new matching rows are eligible for deletion on every call.

2. **Nit — Import upserts depend on surviving buckets and session boundaries.**
   `docs/connectors/apple_health.md:66–70`. A bounded upload replaces a stored bucket if the upload
   emits a row for that record type and hour. With no surviving sample in the hour, the probe
   returned `{"accepted": 0}` and kept the existing total. Sleep IDs use the session's start and
   end. Removing an interior segment with fixed boundaries changed the total from 90 to 60
   minutes in one row. Changing the end added a second row. The paragraph should describe
   replacement for emitted buckets and a new sleep ID when the session boundaries change.

3. **Nit — Delete schedules game recomputation.**
   `docs/connectors/apple_health.md:118–120`. Apple Health source totals are read directly from
   the stored rows and reflected the delete on the next read in TestClient. The game totals
   update after the scheduled recompute completes. The debouncer limits how frequently a
   recompute starts and the job's runtime varies, so “a few seconds later” is an unreliable
   description of both reads.

4. **Nit — Clarify what starts and stops when the Mac syncs.**
   `docs/macos/install.md:60–64` and `docs/macos/install.md:80–84`. HTTP 202 can return the ID
   of an existing run. Two POSTs during a synthetic startup pull returned that startup run's
   ID, with one run in history. Switching addresses cancels the app's requests and polling.
   The backend owns an already accepted pull and keeps running it independently. Say that the
   app starts or joins a run and that switching addresses stops the app from waiting for it.

5. **Nit — Describe the proposal's kind filter independently of deletion.**
   `.agents/proposals/macos-app-api.md:18–22`. “Limit a re-import to the deleted kinds” frames the
   option as part of a repair. DELETE can select kinds such as `screen_time` that have no export
   mapping. Describe this option as filtering the export rows by kind. The recompute in the
   preceding bullet is scheduled only when the DELETE removes rows.

6. **Nit — The existing cutover walkthrough overstates the recipes' coverage.**
   `docs/macos/apple-health-shortcuts.md:201–212`, unchanged from `main`. Turning the
   automations on later can miss activity because the steps recipe reads today and yesterday,
   sleep reads one noon-to-noon window, and workouts filter by start in the last two days.
   The introduction to the table generalizes the end-time filter to steps, which use start
   time. A workout underway during export reaches Shortcuts only if it also meets Recipe 3's
   two-day lookback at the time the automation runs. State those limits where the guide describes
   the initial cutover.

7. **Nit — Settings usually shows the measurement time once data has arrived.**
   `docs/macos/apple-health-shortcuts.md:244–247`, unchanged from `main`. The Apple Health row
   in `macos/Sources/Statquest/SettingsView.swift:113–119` shows the latest measurement when it
   has one and falls back to the event count. The check should tell readers to look for the
   latest measurement time.

## Scope and prior findings

The four-file diff contains the range API reference, a backup warning, and the same-window
aggregate workaround. It has no range-delete repair sequence, backup script, coverage script,
or instructions to delete and re-import the same kind list. The proposal records all three
round-3 data-loss cases, and the Shortcuts guide says guided repair is open. The retry assurance
above is a separate destructive claim.

Round-3 nit 4 is fixed. The kind list section distinguishes unknown or empty entries,
DELETE's support for all built-in kinds, and the import requirement for at least one exportable
kind. I read the rest of the Shortcuts guide. It no longer says an import cannot be bounded.
Its warning about importing a newer **full** export is consistent with the bounded API.

## Verification

- Ran `git diff main...feat/health-docs-safe` and `git diff --check main...feat/health-docs-safe`.
  The diff check passed.
- Ran `python -m pytest -p no:cacheprovider <backend>/tests/api/test_apple_health_range.py <backend>/tests/connectors/apple_health`
  with Python 3.12.16 and the locked dependencies in a temporary environment. The isolated
  run passed 57 tests with two dependency deprecation warnings. TestClient used synthetic
  XML, ZIPs, Shortcuts JSON and temporary DuckDB databases. The tests cover the inclusive
  range limit, Warsaw DST days and metric anchors, origin filtering, other-source preservation,
  authentication and cross-site errors, bound and kind validation, and recompute scheduling.
- Ran two additional Python probes from a temp directory with FastAPI TestClient and fresh
  DuckDB files. The Apple Health probe verified encoded positive offsets and the exact upper
  bound, 422 for a literal plus, 403 for a cross-site import, kind filtering, the same-window
  zero and restore for steps, hourly and sleep upserts, and the DELETE retry behavior above.
  The synthetic pull probe verified the 202 response and active run reuse against the real
  ingestion queue.
- Ran `swift run --package-path macos --scratch-path <temporary-path> StatquestKitChecks`.
  All 69 checks passed. They exercised sync outcomes, failed history reads, elapsed timeouts,
  button release, server switching and sleep window boundaries with fixture transports or
  synthetic loopback responses. The linker reported missing optional Command Line Tools
  search paths and completed the build.
- Read `CONTRACTS.md`, decisions 0015–0017, the prior round-3 review, the Apple Health parser,
  API routes, storage, recompute and origin guard, the web upload client, Compose and the
  reverse-proxy example, and the relevant Swift client, store and settings sources. Source
  and documentation review covered iPhone automations, the native GUI, live connector syncs,
  proxy deployment, and Docker backup and restore.
