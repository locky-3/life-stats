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

## 3. Fix round 1 (review `macos-app-followup-by-codex.md`, 2 blocking)

**Finding 1: Sync now stayed busy during the post-sync reload.** `Store.runSync` now releases
the `syncTasks` slot as soon as the note is known (terminal or unconfirmed), before
`await refresh()`. The reload still runs and is published only by the generation-guarded
`drain()`. Because the user can start a new sync while the old task is still reloading, the task
clears the slot at most once (a `released` flag) and only for its own generation, so its end
cannot clear the newer sync. `docs/macos/install.md` now says the bound (3 min after acceptance,
3 min 15 s after the press) holds for **every** outcome and covers the button only; the reload
continues in the background.

**Finding 2: a response could be accepted after the total timeout.**
- `URLSessionTransport.send` fixes an absolute `ContinuousClock` deadline when it starts. The
  timer is `Task.sleep(until:tolerance: .zero, clock:)`, and the shared `bounded(until:...)`
  discards a result that completed at or after the deadline (`URLError(.timedOut)`).
- `waitForRun` checks the deadline right after each history read, before looking at the run: a
  terminal `ok` or `error` read that completes past the deadline ends the loop as
  `syncPending` (unconfirmed). A read ending exactly at the deadline is still accepted.

New checks (69 in total, 5 added):
- Terminal `ok` 179 s into the budget plus a reload held on a gate: `syncing` is empty and
  `refreshing` is true while the reload is blocked; the finished note is visible; a second sync
  started during the reload is not cleared when the old reload finishes; the reload is published.
- Server switch during the post-sync reload: A's result is not published for B.
- `waitForRun`: terminal `ok` and `error` reads ending 1 ms past a 15 s budget give
  `syncPending` after one read; a read ending exactly at 15 s is accepted.
- Store: terminal `ok` read at 181 s gives the unconfirmed note, a free button, no reload.
- `bounded`: a timer that never fires plus an operation answering 40 ms after the deadline
  gives `.timedOut`; an early answer is returned; a hung operation on the real timer times out
  between 200 and 450 ms.

Mutations (applied in place, then restored): releasing after the reload fails 2 checks; dropping
the transport's post-deadline check fails 1; dropping the `waitForRun` check fails 2. Removing
`tolerance: .zero` is **not** detected: timer coalescing is not deterministic in a check, so the
zero tolerance rests on the reviewer's reproduction and the code comment.

## Gate (real results, Apple Swift 6.4.2, `/Library/Developer/CommandLineTools`, no Xcode)

- `swift build -c release`: Build complete. Only the existing CLT linker search-path warnings
  appeared.
- `swift run StatquestKitChecks`: **69 passed, 0 failed** (64 before fix round 1) in 5 sequential
  runs. A further run with three copies of the binary at once was also 69/0.
- `./build-app.sh`: built `dist/Statquest.app`. `codesign --verify --strict dist/Statquest.app`
  passed and `plutil -lint` reported OK.
- `gitleaks detect --no-banner` at the root, run after committing this branch: no leaks found.
- No stray processes: one mutation run hung before the transport check had its guard. I
  stopped it by its own task ID and confirmed with `pgrep` that no `StatquestKitChecks` was
  left.

## Not verified

- Shortcuts parsing offset-free `yyyy-MM-dd 12:00` text as local noon on an iPhone.
- Native window clicks, live GitHub/Spotify accounts, and a Docker-based smoke test of the app.
