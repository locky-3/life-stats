# ws-connectors-b handoff

## Delivered

- **Spotify** refreshes OAuth access, pulls recently played tracks on a
  30-minute schedule, and stores the millisecond cursor. It emits
  `music_listen` with track and artist and provides a loopback authorization
  helper.
- **Strava** refreshes OAuth access, saves the rotated token in connector state,
  and pages activity summaries on a 60-minute schedule. It emits workout,
  distance, and available active energy. It replays 24 hours for late uploads
  and resumes pagination across reported read or overall quotas. It also
  provides a loopback authorization helper.
- **Apple Health** reads the expected ZIP member or bare XML in a worker thread
  using a streaming parser. It aggregates dense samples per source and hour,
  merges overlapping asleep ranges, and accepts normalized Shortcuts JSON.
  Tests cover entities, ZIP path and compression limits, and peak parser memory
  below 8 MiB for a generated export above 50 MB.
- **MQTT** subscribes to literal topics through aiomqtt, validates scalar and
  JSON readings, averages by topic/kind/minute, and emits batches of at most
  100 completed events on a five-second timer. It reconnects with backoff and
  flushes a partial minute on graceful stop. The docs include an ESP32/SCD40
  ESPHome example.

Setup, privacy details, and troubleshooting are in
[Spotify](../../docs/connectors/spotify.md),
[Strava](../../docs/connectors/strava.md),
[Apple Health](../../docs/connectors/apple_health.md), and
[MQTT](../../docs/connectors/mqtt.md).

## Run and test

```sh
cd backend
uv sync
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest
```

From the repository root, run `gitleaks detect --no-banner --redact`. OAuth
tests use respx, MQTT tests use a fake broker client, and Apple Health tests use
generated or synthetic files. The OAuth helper `--help` entry points were
checked locally. Live provider sign-in, device firmware, and real health
exports were outside the offline verification.

## Contract notes and gaps

- Apple Health returns a list as required by `handle_push`. The XML tree is
  discarded as it is parsed, while normalized events and aggregate state still
  consume memory. The XML importer skips mindfulness and has no Screen Time
  export mapping. Shortcuts accepts the normalized `screen_time` metric.
- Hourly Apple Health IDs identify the record type and hour so reimporting an
  updated bucket replaces its value. Record IDs incorporate type, interval,
  source, and value. Merged sleep IDs use the merged interval and can change
  when a later export extends or joins sessions.
- Strava only emits calories when they appear in the activity summary. The
  connector instance retains a rotated token across failed fetches. Core
  persists it after a successful pull, so a process exit before persistence can
  require reauthorization.
- A Strava activity uploaded more than 24 hours after its start can fall
  outside the recurring poll window. The initial poll looks back 90 days.

No dependencies were added. The branch uses the existing HTTP, XML, MQTT, and
test packages. No frozen contract files were changed.

Proposals filed

- [Persist rotated credentials independently of fetch success](../proposals/ws-connectors-b-rotating-credentials.md)
- [Allow bounded batches from file imports](../proposals/ws-connectors-b-apple-health-batch-import.md)

## Final check summary

```text
uv sync                      Resolved 96 packages in 3ms; Checked 96 packages in 1ms
uv run ruff check .          All checks passed!
uv run ruff format --check . 23 files already formatted
uv run mypy                  Success: no issues found in 16 source files
uv run pytest                55 passed in 7.46s
gitleaks detect              56 commits scanned; no leaks found
git diff --check             No whitespace errors
```

## Fix round 1

- **Apple Health sleep.** Asleep segments at most two hours apart form one
  end-anchored session. Only the union of asleep ranges contributes minutes.
  The review regression for a pre-midnight awake bout now runs normally.
- **Apple Health export.** Individual malformed supported records are skipped
  and counted in one warning with no record contents. Structural XML and ZIP
  errors still reject the upload. The importer accepts `Cal`, `cal`, and `yd`.
  The review regression now runs normally and checks that valid records survive.
- **Shortcuts.** The guide sums one selected source per day or accepts the
  combined daily total displayed by Health. An `aggregate: true` sample uses
  its metric and interval as its identity, so a corrected total replaces the
  previous value. The DuckDB regression verifies this across separate pushes.
  Range errors identify the sample index. Existing raw samples can overlap
  with aggregate totals for the same dates, so the guide starts totals on a
  fresh period.
- **Spotify.** Plays with missing or null track IDs advance the cursor and
  are skipped. The mocked pull verifies that normal plays still come through.

The rebase kept the frozen contracts and discovery registry identical to
`main`. A registry smoke test discovered all nine built-in connectors.
No dependencies or proposals were added. Large bare XML imports still parse
in a worker thread and may briefly stall the event loop. The Shortcuts guide
and Spotify change were verified with local tests and mocks. A live iPhone
Shortcut and live Spotify sign-in were outside this check.

Run the Apple Health and Spotify regressions from `backend/` with
`uv run pytest tests/connectors/apple_health tests/connectors/spotify`.
The full checks on Python 3.12.16 returned the following summary.

```text
uv sync --locked             Resolved 96 packages in 2ms; Checked 96 packages in 9ms
uv run ruff check .          All checks passed!
uv run ruff format --check . 51 files already formatted
uv run mypy                  Success: no issues found in 33 source files
uv run pytest                215 passed, 2 warnings in 11.59s
gitleaks detect              no leaks found
git diff --check             No whitespace errors
```

The warnings are dependency deprecations from FastAPI's OpenTelemetry import
and Starlette's HTTPX test client.
