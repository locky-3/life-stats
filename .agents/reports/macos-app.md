# Report: macos-app

Branch `feat/macos-app` from the WIP checkpoint 7fec373. Owned paths only: `macos/**`,
`docs/macos/**`, this report, `.agents/proposals/macos-app-api.md`. No backend or
CONTRACTS.md edits.

## What was built

**StatquestKit** (library, `macos/Sources/StatquestKit`)
- `ServerAddress`: only `http://` on `127.0.0.1`, `localhost` or `[::1]`; refuses other hosts,
  https, credentials, paths and queries. Every request is checked with `owns(url)` before sending.
  Path segments and query values are percent-encoded (including `+`).
- `Client`: typed reads for `/health`, `/connectors`, `/events`, `/metrics/daily?source=` (always
  with explicit `start`/`end`), `/connectors/github/profile`, the avatar proxy and sync runs.
  Ephemeral `URLSession` (no cookies, credentials, cache; redirects refused) behind an
  `HTTPTransport` protocol so checks can inject responses. Sends no `Authorization` header.
- `sync(_:)` POSTs the sync, then polls `/connectors/{id}/runs` until the **accepted run id** is
  `ok` (returns the run) or `error` (throws with the redacted server error); gives up as pending
  after 90 polls × 2 s.
- `Failure` / `SectionState`: URL connection errors → offline; HTTP 404/409 → unconfigured;
  502/503/504 → upstream failure; anything else → failed. Sections are `loading / offline /
  unconfigured / empty / failed / ready(demo:)`.
- `SourceMode.resolve`: GitHub/Spotify → live when enabled **or when the server stores their
  events**; Apple Health → live once it has events (it is enabled even in demo mode); otherwise
  demo mode reads `source=mock`; else unconfigured. `ProfileMode` (profile) and
  `SourceMode.canSync` (sync button) are resolved separately (fix round 1, finding 1).
- `Loader`: health + connectors, then all sources and the profile in parallel; a failing profile
  does not affect the activity sections.
- `DayRange` (server time zone), gap-filled daily series, week-over-week trend, latest
  measurement per kind (capped at `ingested_at`, so a "today so far" aggregate does not show a
  future time).

**Statquest** (app): `NavigationSplitView` sidebar (Overview; Sources: GitHub, Spotify, Health;
Settings), SF Symbols, Swift Charts, system colors (light and dark), no XP/levels/RPG styling.
- Overview: per source, numbers + trend first, then latest activity; last sync / latest
  measurement per section; own state per section; demo badge.
- GitHub: profile (name, login, avatar via server proxy, total), contribution calendar,
  repositories (private marked), commits-per-day chart, recent commits and PRs, *Sync now*.
- Spotify: listening time / daily average / plays, 30-day listening trend, recent tracks, artists.
- Health: latest measurement per kind (stale > 2 days highlighted), steps / sleep (wake-up day) /
  workouts charts, recent workouts, link to the Shortcuts guide.
- Settings: server address (loopback-validated, persisted), status, time zone, demo mode;
  connector status (Connected / Demo / Disabled / Not configured / Error), last sync, last error,
  *Sync now* for GitHub and Spotify; after a sync the app reloads only once the run finished.
- Offline: a banner with `docker compose up -d`; sections stay quiet instead of repeating it.
- Reload on launch, every 5 minutes, ⌘R; concurrent reloads are queued, not dropped.

**Packaging**: `build-app.sh` builds the release product, generates the icon, bundles
`dist/Statquest.app`, ad-hoc signs and verifies it. Info.plist: English, macOS 14+,
`NSAllowsLocalNetworking`. `macos/.build` and `macos/dist` are gitignored (verified with
`git check-ignore`).

**Docs**: `docs/macos/install.md` (build, install, server, connecting sources, state table,
server address, development and checks) and `docs/macos/apple-health-shortcuts.md` (token and
push-only exposure, steps / sleep / workouts recipes, identity and replacement rules, sleep on
the wake-up day via fixed noon-to-noon windows, an explicit `Cutover` filter so a ZIP import and
Shortcuts never overlap; see fix round 1).

## Toolchain findings

- Only the Command Line Tools are installed: no XCTest, no swift-testing macros. The old
  `Tests/` target was removed and replaced by the `StatquestKitChecks` executable
  (`swift run StatquestKitChecks`): a small harness that prints ok/FAIL per check and exits 1 on
  any failure (seen in practice: a check with a too-strict timestamp comparison printed FAIL
  and "28 passed, 1 failed" before I fixed the comparison).
- In the macOS 27 SDK `@State` is a macro whose plugin (`SwiftUIMacros`) ships only with Xcode;
  `@State` fails to compile with the CLT. Views declare `State(wrappedValue:)` properties
  instead (commented in code). `@Observable` works (its plugin is in the CLT).

## Gate (run on this machine, 2026-12-05)

| Step | Result |
|---|---|
| `rm -rf .build dist && swift build -c release` (macos/) | Build complete, no errors or warnings in our sources |
| `swift run StatquestKitChecks` | **29 passed, 0 failed**, exit 0 |
| `./build-app.sh` | `dist/Statquest.app` built; `codesign --verify --strict` passes; release binary does not contain the debug renderer |
| `gitleaks detect --log-opts 7fec373..HEAD` | no leaks |

Checks cover: decoding of fixtures captured from a real demo server (microsecond UTC and
`+01:00` offsets, null fields, attributes of every JSON type), GitHub profile full/minimal,
loopback acceptance/refusal, escaping, explicit range/source/kinds on requests, no
`Authorization` header, avatar via proxy, server-zone day ranges, gap filling and trends,
error → state mapping, source-mode resolution, full `Loader` runs for offline / demo /
empty / unconfigured / profile 409 / profile 502 / failed source / server 500, sync waiting for
the accepted run, failed run, 409 on sync, pending timeout, and the demo profile.

## Smoke tests (not Docker)

Colima/Docker was not running, so I did **not** run `docker compose up`. Instead I ran the WIP
backend directly (`uv run uvicorn statquest.main:app`) on loopback with isolated scratch data
dirs, and stopped both servers afterwards:
1. Demo mode on `127.0.0.1:8765`: launched the packaged `dist/Statquest.app`
   (`--args -serverAddress http://127.0.0.1:8765`, argument domain only, nothing persisted).
   The server log shows the expected reads (all 200: health, connectors, events per kind with
   `source=mock`, metrics with explicit `start`/`end`; no profile call in demo).
2. Demo off with a webhook token on `127.0.0.1:8766`: pushed the documented example payload
   (accepted 4); `/metrics/daily?source=apple_health` put sleep on the wake-up day.
3. Visual review: screenshots need Screen Recording / Accessibility permissions, which I did not
   request. A **debug-only** `-renderPages <dir>` mode (`PageRenderer.swift`, `#if DEBUG`)
   renders every page with `ImageRenderer` in light and dark. I reviewed Overview, GitHub,
   Spotify, Health and Settings for both servers; this caught and fixed a misleading Apple
   Health "latest measurement" in demo mode, a future timestamp for "today" aggregates, odd
   duration axis ticks and noisy step rows. `ImageRenderer` cannot draw native buttons, text
   fields or scroll views, so those controls and the contribution calendar were **not**
   visually verified.

Not verified: the real window interaction (clicks, Sync now against a live GitHub/Spotify
account), real accounts, and the Shortcuts recipes on an iPhone (they were checked against the
backend parser: the example body parses into the documented events and an aggregate keeps its
identity when resent with a new value).

## Proposals

`.agents/proposals/macos-app-api.md`: document the desktop reads in CONTRACTS.md (status-code
semantics the client depends on), a way to import an Apple Health export for a date range (or
delete a range) to avoid ZIP/Shortcuts double counting, and an optional latest-event endpoint.

## Fix round 1 (Codex review `macos-app-by-codex.md`, REQUEST_CHANGES)

Branch `feat/macos-app` after merging `integration` (CONTRACTS.md §11). All 8 findings addressed;
every testable one has a regression check in `StatquestKitChecks` (29 → 47 checks, none removed
or weakened). Logic that was in the app target moved into StatquestKit so it can be checked.

1. **High, demo hid stored activity.** `SourceMode.resolve` now picks the activity source from
   stored data: an enabled connector **or** `events_total > 0` reads the connector itself, so
   `STATQUEST_DEMO=true` with an allowlist that excludes GitHub/Spotify shows the real history.
   New `ProfileMode` decides the profile on its own: live only when GitHub is enabled; configured
   but disabled → "configured but not enabled" message; the synthetic profile only in demo mode
   with no GitHub settings and no stored GitHub events. `SourceMode.canSync` (enabled pull
   connector) drives *Sync now*; pages with stored-but-not-enabled history say so
   (`Snapshot.isStoredHistoryOnly`). Checks: resolver cases, profile cases, and a full `Loader`
   run against the exact registry response from the review (`configured=true, enabled=false`,
   retained count) asserting `source=github`/`spotify` reads, no profile call, no demo profile.
2. **High, ZIP/Shortcuts overlap and destructive reset.** `docs/macos/apple-health-shortcuts.md`:
   every recipe has a fixed `Cutover` (the minute after the export finished): steps windows are
   clamped to start at `Cutover` and select samples **starting** after it; sleep and workouts
   select samples **ending** after it. Because Health saves a sample when it ends, nothing a
   shortcut sends can be in the export; a per-metric table documents the seam (a few steps open
   at the cutover minute are in neither source; nothing is doubled). The "delete the database"
   advice is gone. The guide now states plainly that the API cannot remove Apple Health events;
   Shortcuts steps/sleep aggregates can be neutralized reversibly by resending the same window
   with value 0 (confirmed: the backend upserts on `(source, source_event_id)`); Shortcuts
   workouts and export rows cannot be fixed without a new endpoint, requested in
   `.agents/proposals/macos-app-api.md` §2 (range delete, or import `until=`). Doc-only; not
   checked on an iPhone.
3. **Medium, `partial` dropped.** `Profile.partial` decoded as required (§11); the card shows
   "GitHub returned incomplete data…" above the fields it did get, and an empty calendar gets a
   partial-specific note. Fixtures `profile.json` / `profile-minimal.json` gained
   `"partial":false`; new `profile-partial.json`. Checks: full/partial/minimal decoding, notice
   texts, a body without `partial` is rejected, a partial profile with a calendar is `ready`.
4. **Medium, work survived a server switch.** New `@MainActor @Observable Store` in StatquestKit
   owns snapshot, reloads, syncs, notes and the avatar cache, all scoped to a server
   `generation`. `setServer` bumps it, clears notes/cache/snapshot and cancels the in-flight
   load, sync tasks and avatar requests; every result is compared with its generation after each
   `await` before it is written. `AppModel` is now a thin wrapper (persistence, `NSImage`).
   Checks (with a gated transport, including one that answers *despite* cancellation so the
   generation check itself is exercised): A's sync poll neither blocks nor writes into B and B
   can sync at once; A's finished note and pending load are dropped and B's load is published;
   an old avatar response neither returns nor refills B's cache. Mutation check: removing the
   generation guards makes these checks fail. *(Corrected in fix round 2: that held only when the
   generation **and** cancellation guards were removed together; removing the generation
   comparisons alone passed. Round 2 adds a check that fails on exactly that mutation.)*
5. **Medium, cancelled refresh.** Reloads now run in a task owned by the store, not by the
   calling window; callers only await it. A closing window can no longer cancel a load or
   publish a cancellation-derived failure, and a reload queued by the reopened window is served
   by the same drain loop. Check: close-while-loading + reopen → online snapshot, two loads
   published, no failure.
6. **Medium, reload before a terminal result.** `Client` split into `startSync` and
   `waitForRun`; failed history reads after a 202 are retried instead of ending the wait. New
   `SyncNote.unconfirmed`: polling limit (or cancellation) → "accepted but no result yet", **no
   reload**. Confirmed `ok` and `error` runs reload; a refused POST (409/offline) shows the error
   without reloading. Checks: running at the limit → unconfirmed, 0 reloads; 500 then ok →
   finished + 1 reload; error run → failed + reload; refused POST → failed, no polling, no
   reload; `waitForRun` retry. Mutation check: reloading on `unconfirmed` fails the check.
7. **Medium, traps on huge values.** New `Quantity` (StatquestKit): durations/counts beyond 1e12
   use compact notation instead of `Int(...)`; non-finite → "–"; duration ticks fall back to
   automatic above 2 880 min; chart values and the y-domain are clamped to ±1e15
   (`chartYScale` set explicitly); series/trend means stay finite; calendar levels are computed
   in floating point and calendar/play totals saturate. Checks cover each function plus a full
   `Loader` run with a 1e20-minute sleep day. Smoke test: a scratch backend (demo off) accepted
   1e20 sleep and steps and 1e19 workout minutes via the real push endpoint; the debug build
   rendered all pages (light and dark) from it without trapping (Health shows "1.666.667T h"
   and capped bars).
8. **Low, nap gap.** Sleep now uses contiguous noon-to-noon windows; the guide has a table of
   exactly which end times count toward which day (afternoon/evening naps count toward the next
   day, with the following night) and notes the one difference from the export import.

### Gate (fix round 1, this machine, 2026-12-06)

| Step | Result |
|---|---|
| `rm -rf .build dist && swift build -c release` (macos/) | Build complete; only the known CLT linker search-path warning |
| `swift run StatquestKitChecks` | **47 passed, 0 failed**, exit 0 (also 5 consecutive runs, all 46/46 before the last check was added, to watch for timing flakiness) |
| `./build-app.sh` + `codesign --verify --strict dist/Statquest.app` | built and verified |
| `gitleaks detect --no-banner` (repo root) | no leaks |

The scratch backend for the smoke test was started on `127.0.0.1:8767` with a throwaway data dir
and a random token held only in the scratchpad; I stopped only that PID (its uvicorn child exited
with it) and deleted the token file. Not verified: real window interaction, live GitHub/Spotify
accounts, the Shortcuts recipes on an iPhone, and Docker (not run).

## Fix round 2 (Codex review round 2, REQUEST_CHANGES at `0e268db`)

All three findings fixed; 47 → 57 checks. The 47 existing check bodies are unchanged (the diff
of `StatquestKitChecks` contains only added lines).

1. **Medium, sleep windows at daylight-saving changes.** The recipe no longer computes midnight
   ± 12 h. `docs/macos/apple-health-shortcuts.md` now builds both boundaries from the calendar
   date: *Format Date* `yyyy-MM-dd` → *Text* `… 12:00` → *Get Dates from Input* (today for
   `Window end`, `Now` − 1 day for `Window start`), so today's end and tomorrow's start are the
   same instant. The guide explains why ± 12 h fails (Warsaw 29 March → 13:00, overlap and double
   count; 25 October → 11:00, gap and lost nap) and has a table of the exact `start`/`end` strings
   for 29/30 March and 25/26 October 2026 (23 h and 25 h windows). The app sends no sleep itself,
   but the new `SleepWindow` in StatquestKit (`Days.swift`) models the construction and the checks
   use it to verify the guide: both DST days in Europe/Warsaw (exact RFC 3339 strings, lengths,
   shared boundary, the reviewer's 12:30 and 11:30 naps each in exactly one window, and that
   midnight + 12 h really gives 13:00 / 11:00), and every day of 2026 in Warsaw, New York,
   Lord Howe (30-minute DST), Santiago and UTC (ends at 12:00:00 local, no gaps or overlaps).
   Not run in Shortcuts on an iPhone: whether *Get Dates from Input* reads `yyyy-MM-dd 12:00` in
   the device zone is per Apple's documentation, not tested on a device.
2. **Medium, a queued sync could POST to the new server.** `Store.sync` now captures the client
   (server) and generation synchronously, in the main-actor turn where the user pressed the
   button, and passes them to the task. `runSync` checks generation **and** cancellation before
   the POST, so a task queued before a `setServer` sends nothing. New check: `sync(.github)` and
   `setServer(B)` in the same turn with a cancellation-ignoring transport → zero POSTs to B,
   zero to A, zero requests at all, no note; then a positive control: a sync started on B
   reaches B exactly once.
3. **Medium, slow history kept the button busy.** `Client.waitForRun` has an elapsed-time
   `deadline` (default `Client.syncDeadline` = 180 s), measured with an injectable monotonic
   `Uptime` clock (`ContinuousClock`, not wall time), next to the existing attempt cap (90).
   History requests count against it, no new read starts after it, and the last pause is
   shortened to end at it, so the button is released within the deadline plus at most one
   history request (≤ 15 s timeout). `Store` takes `pollDeadline` and `uptime`. `install.md`
   states this exactly. Checks: (fake clock) 100 s history reads → 2 reads and pending at 202 s
   instead of 90 reads; 50 s interval → pauses `[50, 50, 50, 30]` and 4 reads; a run that turns
   `ok` just before the deadline is still returned; a `Store` with production defaults and 503s
   that each take 15 s → unconfirmed after 11 reads, ≤ 195 s, no reload; and a real-time run with
   100 ms reads and a 250 ms deadline → released in < 2 s with 2–3 reads.

**Generation comparisons are now independently checked.** New check "an old sync released while
B's sync runs neither ends nor overwrites B's sync": A's poll is held, the server switches,
B's sync starts and is held, A is released. Only the generation comparison in `runSync`'s
`defer` stops A's late unwind from clearing B's `syncTasks` slot (it is the one comparison that
cancellation cannot replace). A further check holds A until B's sync has finished and reloaded,
then releases A: B's note, snapshot and load count stay unchanged.

### Mutation results (isolated scratch copy, each mutation alone, then `swift run StatquestKitChecks`)

| Mutation | Result |
|---|---|
| Remove **only** the generation comparisons in `Store` (all 6, cancellation checks kept) | 56 passed, **1 failed** (A's late unwind ended B's sync) |
| Remove the pre-POST guard (client still bound) | 56 passed, **1 failed** (POST reached A) |
| Round-1 code path: no pre-POST guard, client read when the task starts | 56 passed, **1 failed** (POST reached B, the reviewer's bug) |
| Attempt count only, no deadline | 53 passed, **4 failed** |
| Deadline checked before sleeping only, last pause not shortened | 56 passed, **1 failed** |
| Sleep window = midnight ± 12 h | 54 passed, **3 failed** |
| Remove **only** the cancellation checks in `Store` (generation kept) | 57 passed, 0 failed |

The last row is expected: `setServer` is the only place that cancels this work and it always bumps
the generation, so the generation comparison alone is sufficient. The cancellation checks
duplicate it as a backup. They also stop network work early: the cancel ends the URLSession
request and `waitForRun` calls `checkCancellation`. They do not provide separate protection. In
`drain`, the sync result guards and `avatar`, the generation and cancellation checks each guard
against the same stale results, so removing either one alone is not detected there. The pre-POST
and `defer` positions are covered as shown above.

### Gate (fix round 2, this machine, 2026-12-06, Command Line Tools only, Apple Swift 6.4.2)

| Step | Result |
|---|---|
| `rm -rf .build dist && swift build -c release` (macos/) | Build complete; only the known CLT linker search-path warnings |
| `swift run StatquestKitChecks` | **57 passed, 0 failed**, exit 0, on 8 consecutive runs (plus 5 earlier runs during development) |
| `./build-app.sh` + `codesign --verify --strict dist/Statquest.app` | built and verified; `plutil -lint` Info.plist OK |
| `gitleaks detect --no-banner` (repo root) | no leaks |

No backend was started this round. Not verified: real window interaction, live GitHub/Spotify
accounts, the Shortcuts recipes on an iPhone, Docker.
