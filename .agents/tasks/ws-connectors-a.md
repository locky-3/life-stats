# Brief: ws-connectors-a (mock, manual, webhook, github, wakatime)

Read `.agents/tasks/_RULES.md` first. Branch: `feat/ws-connectors-a`.

## Goal
Implement five connectors against the `Connector` ABC (`contracts.py`, CONTRACTS.md §2). Each is one folder
`backend/statquest/connectors/<id>/` with `__init__.py` exporting `CONNECTOR`, tests in
`backend/tests/connectors/<id>/`, and user docs in `docs/connectors/<id>.md` (what it collects, which metric kinds,
how to get credentials step by step, env vars, privacy notes, troubleshooting).

## Owned paths
`backend/statquest/connectors/{mock,manual,webhook,github,wakatime}/**`,
`backend/tests/connectors/{mock,manual,webhook,github,wakatime}/**`, `docs/connectors/{mock,manual,webhook,github,wakatime}.md`.
You may also create `backend/tests/connectors/__init__.py` and `backend/tests/connectors/conftest.py`
(ws-connectors-b may also need them; keep them minimal and generic).

## Connectors
1. **mock** (PULL, no config, interval 15 min). This is what everyone sees first, so it has to be good.
   - First pull (`since=None`): 90 days of history for EVERY kind in `METRIC_KINDS`, realistic and correlated:
     weekday/weekend patterns, an arc (e.g. improving fitness), occasional bad nights, sick days, coding streaks,
     hourly step buckets, sleep sessions crossing midnight (ts in the evening, end_ts in the morning), CO2 samples every
     15 min with a daily rhythm (high in a closed room at night/afternoon), mood 1–5, music sessions, PRs/commits with
     fake repo names, etc.
   - Later pulls: "today so far" up to the current time. **Deterministic**: the same day yields the same events and the same
     `source_event_id`s (seed derived from the date), so re-pulls are idempotent.
   - Must guarantee at least one short-sleep night (< 6h) within the last 3 days and at least one great day, so the
     demo shows a buff and a debuff (see CONTRACTS §7 default rules).
   - Use the configured timezone for local-time patterns. Keep the volume reasonable (≈ < 50k events for 90 days).
2. **manual** (PUSH, no config). Payload = JSON `ManualEntryIn` (see `api/schemas.py`). Unit defaults to the kind's
   canonical unit; required for `custom.*`; validate it via `Event`. `source_event_id` = uuid4,
   `attributes.note` = note. Raise `PayloadError` on invalid input.
3. **webhook** (PUSH, no config). Generic JSON as in CONTRACTS §2: a single object or `{"events":[…]}`, ≤ 1000 events
   per payload. Fields `kind, value, unit?, ts?, end_ts?, id?, attributes?`. Dedupe id = `id` if given, else a
   sha256 of the canonical JSON of the event. Clear `PayloadError` messages that include the index of the bad event.
4. **github** (PULL, interval 60 min). Config: `token` (secret), `username`. Commits → `commit` (attributes: repo,
   `source_event_id` = sha) and PR opened/merged/reviewed → `pull_request` with `action`. Use the REST API
   (e.g. the search API for commits `author:<user> committer-date:>=…` and PRs; handle pagination, rate limit headers
   → `ConnectorError` with retry info, 401 → `ConnectorAuthError`). Use `state` for the cursor. `check()` calls `/user`.
5. **wakatime** (PULL, interval 60 min). Config: `api_key` (secret), optional `base_url` (default
   `https://wakatime.com/api/v1`, so Wakapi users can point it elsewhere). Daily summaries → `coding_time` per
   language (attributes: language, project when available), deterministic ids `date:language`. Re-pulls the last 2 days
   (today changes). Basic auth per the WakaTime docs.

## Tests (required)
Every connector: happy path, idempotency (same input → same ids), error mapping, config handling. Mock:
determinism, volume bounds, every kind present, the short-sleep guarantee, sleep crossing midnight, all events valid,
nothing in the future. HTTP connectors: `respx` fixtures modelled on real API responses (fake data), pagination,
401/403/429. No network.

## Definition of done
All five connectors + docs, `_RULES.md` checks green, report written.
