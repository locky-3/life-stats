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
   generation guards makes these checks fail.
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
