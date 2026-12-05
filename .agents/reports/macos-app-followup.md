# Report: macos-app-followup

Branch `feat/macos-app-followup` from `main` @ `acb2220` (decision 0014). Owned paths only:
`macos/**`, `docs/macos/**`, this report.

## 1. Blocking (round 3): in-flight history read bounded by the sync deadline

Cause: URLSession's request timeout is an idle timeout. It restarts whenever bytes arrive, so a
trickling history response could keep *Sync now* busy past the documented bound (or forever).

Fix (`macos/Sources/StatquestKit/Client.swift`):
- `HTTPTransport` contract: `request.timeoutInterval` limits the request's **total** elapsed
  time. `URLSessionTransport.send` races `session.data(for:)` against a `Task.sleep` of that
  interval in a task group. If the timer wins, the request is cancelled and the call throws
  `URLError(.timedOut)`.
- `Client.requestTimeout = 15 s` is the default total limit for every request, including the
  sync POST. A response that does not trickle behaves as before, because the idle and total
  limits are equal.
- `waitForRun` computes the time left before each history read and passes
  `min(requestTimeout, remaining)` as that read's timeout (`runs(_:limit:timeout:)`). It also
  stops when no time is left, now before the first read too. A read still running at the
  deadline is cut off and the loop ends with `syncPending`, so the button is released at the
  deadline.
- Docs now match the code (`docs/macos/install.md`): the button is released at most three
  minutes after the server accepts the sync. From the button press it is at most 3 min 15 s,
  because the POST that starts the sync is also limited to 15 s in total. The `waitForRun` and
  `Store.sync` comments were updated to match.

New checks (`macos/Sources/StatquestKitChecks/main.swift`). The real-transport checks use
`TrickleServer.swift`, a POSIX-socket HTTP/1.1 server on 127.0.0.1 with an ephemeral port. It
runs only threads the check creates and stops them in `stop()`.
- **control**: plain URLSession with a 0.6 s request timeout on a response that trickles one
  byte every 150 ms is still running after 1.5 s. This shows the defect is real and that the
  checks below are not vacuous.
- **real transport**: `URLSessionTransport` with a 0.6 s timeout on the same trickle throws
  `.timedOut` after 0.55 to 1.2 s, while bytes keep arriving. A normal POST through the same
  transport still answers 202. A 3 s real-time guard is in place, so a regression fails
  instead of hanging.
- **real transport, Store**: `Store` uses its default `URLSessionTransport` with a 900 ms
  deadline and 300 ms pauses. The first history read answers "running" and the second
  trickles forever. The store is released 0.88 to 1.6 s after *Sync now*, with 1 POST and
  2 reads. The result is `unconfirmed` with no reload, under a 5 s guard.
- **injected clock**: the reviewer's scenario. 178 s pass between reads and the final read
  would trickle for 21 s. The read timeouts are `[15, 2]` and the release is at exactly 180 s,
  not 199 s.
- **injected clock**: every read hangs until its timeout, with the production defaults. The
  timeouts are ten 15 s reads and then 10 s, and the release is at exactly 180 s. The
  existing 185 s check is kept unchanged.
- **injected clock**: a run that finishes in time is still confirmed, and every read gets 15 s.

All existing checks are unchanged. The existing round-2 checks still pass: their fake
transports ignore the timeout, which is the old worst case.

Mutation sensitivity (each mutation applied in place, then restored and verified):
- Transport timer set to 3600 s: 62 passed, 2 failed. The real-transport and real Store
  checks fail through their guards.
- Client passes a fixed 15 s instead of `min(15 s, remaining)`: 61 passed, 3 failed. The real
  Store check and both injected-clock timeout checks fail.

## 2. Follow-up: sleep model and nap checks match the guide's strict noon exclusion

- `SleepWindow` comment (`Days.swift`): windows neither overlap nor leave a gap. With the
  guide's strict filters, *End Date is after* start and *is before* end, a sample end strictly
  between boundaries is in exactly one window. A sample ending exactly at 12:00:00 is in
  none: it is skipped and never counted twice.
- New `SleepWindow.counts(sampleEnd:in:)` uses the open interval `start < end < window.end`,
  exactly step 5 of `docs/macos/apple-health-shortcuts.md`. The 29 March and 25 October nap
  checks now use it instead of the half-open `[start, end)` filter.
- New check: a sample ending exactly at the 12:00:00 boundary is counted in neither window on
  29 March (23 h), 25 October (25 h) and 5 December (ordinary day). Samples ending 1 s before
  or after are counted in exactly the earlier or the later window, and the window start is
  excluded. Mutation: changing the filter to `start <= end` fails this check (63 passed,
  1 failed).
- Guide: the sentence "every sleep sample belongs to exactly one window" now names the 12:00:00
  exception, and the checks paragraph says the strict filters and the boundary case are
  covered.

## Gate (real results, Apple Swift 6.4.2, `/Library/Developer/CommandLineTools`, no Xcode)

- `swift build -c release`: Build complete. Only the existing CLT linker search-path warnings
  appeared.
- `swift run StatquestKitChecks`: **64 passed, 0 failed** in 5 sequential runs. A further run
  with three copies of the binary at once was also 64/0, and all three exited 0.
- `./build-app.sh`: built `dist/Statquest.app`. `codesign --verify --strict dist/Statquest.app`
  passed and `plutil -lint` reported OK.
- `gitleaks detect --no-banner` at the root, run after committing this branch: no leaks found.
- No stray processes: one mutation run hung before the transport check had its guard. I
  stopped it by its own task ID and confirmed with `pgrep` that no `StatquestKitChecks` was
  left.

## Not verified

- Shortcuts parsing offset-free `yyyy-MM-dd 12:00` text as local noon on an iPhone.
- Native window clicks, live GitHub/Spotify accounts, and a Docker-based smoke test of the app.
