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
- `SourceMode.resolve`: enabled GitHub/Spotify → live; Apple Health → live once it has events
  (it is enabled even in demo mode); otherwise demo mode reads `source=mock`; else unconfigured.
  Demo data never replaces a configured source. The fixed demo GitHub profile is shown only in
  demo mode while GitHub is not enabled, and the profile API is not called then.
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
the wake-up day via a fixed 18:00–12:00 window, how to avoid overlap with a ZIP import).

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
