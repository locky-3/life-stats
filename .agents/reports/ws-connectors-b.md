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
