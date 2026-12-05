# Brief: ws-connectors-b (spotify, strava, apple_health, mqtt)

Read `.agents/tasks/_RULES.md` first. Branch: `feat/ws-connectors-b`.

## Goal
Implement four connectors against the `Connector` ABC (`contracts.py`, CONTRACTS.md §2). Each one is a folder
`backend/statquest/connectors/<id>/` whose `__init__.py` exports `CONNECTOR`, with tests in `backend/tests/connectors/<id>/`
and user docs in `docs/connectors/<id>.md` (what it collects, metric kinds, step-by-step credential setup, env vars,
privacy notes, troubleshooting).

## Owned paths
`backend/statquest/connectors/{spotify,strava,apple_health,mqtt}/**`,
`backend/tests/connectors/{spotify,strava,apple_health,mqtt}/**`, `docs/connectors/{spotify,strava,apple_health,mqtt}.md`.
If `backend/tests/connectors/__init__.py`/`conftest.py` don't exist on your branch, put fixtures in your own
per-connector `conftest.py` instead (ws-connectors-a owns the shared ones).

## Connectors
1. **spotify** (PULL, interval 30 min). Config: `client_id`, `client_secret` (secret), `refresh_token` (secret).
   Refresh access tokens via the token endpoint. `GET /v1/me/player/recently-played?limit=50&after=<cursor ms>`.
   Each play → `music_listen` (minutes = `duration_ms` / 60000; ts = `played_at` minus duration; attributes: track,
   artist; id = `played_at` + track id). Keep the cursor in `state`. Note that the API only returns the last 50 plays,
   so explain the 30-min interval in the docs. Helper CLI `python -m statquest.connectors.spotify.authorize`:
   local authorization-code flow on `http://127.0.0.1:<port>/callback` (scope `user-read-recently-played`); it
   prints the refresh token for the user to paste into `.env`. Use a `state` param (CSRF), bind to 127.0.0.1 only,
   and never write the token to disk.
2. **strava** (PULL, interval 60 min). Config: `client_id`, `client_secret` (secret), `refresh_token` (secret).
   Token refresh (Strava rotates refresh tokens, so keep the newest one in `state`, never in logs; document this).
   `GET /athlete/activities?after=&per_page=100&page=` → `workout` (moving_time minutes; attributes: sport type,
   attributes only `sport` and `distance_m`: no activity names, no GPS, for privacy), plus `distance` (meters) and
   `active_energy` (kcal, if present). id = activity id (+ suffix per kind). Respect the 15-min rate limit headers.
   Authorize helper like Spotify's (scope `activity:read_all`).
3. **apple_health** (PUSH).
   (a) Import of `export.zip` (contains `apple_health_export/export.xml`) or a bare `export.xml` via
   `PushPayload.file_path`. **Streaming** parse (`iterparse`, clear elements, memory flat for multi-GB files) using
   defusedxml protections (no DTD/entities: Apple exports have an internal DTD, so handle that safely, e.g. defusedxml
   with `forbid_dtd=False` but entities forbidden, or strip the DTD while streaming; document the choice). Zip safety:
   only read the expected member, guard against zip bombs (cap the uncompressed size/ratio) and path traversal.
   Map: `HKQuantityTypeIdentifierStepCount`→steps, `…DistanceWalkingRunning`/`…DistanceCycling`→distance (convert units
   to meters), `…ActiveEnergyBurned`→active_energy (kcal; convert kJ), `…RestingHeartRate`→resting_hr,
   `…HeartRateVariabilitySDNN`→hrv, `HKCategoryTypeIdentifierSleepAnalysis` (asleep values only, not InBed; merge
   overlapping segments from multiple sources into sessions)→sleep, `Workout` elements→workout (+ attributes sport),
   `HKCategoryTypeIdentifierMindfulSession`→deep_work? (no: leave it unmapped and document it). Parse Apple date
   strings with offsets. Deduplicate overlapping Watch/iPhone step samples: prefer one source per hour bucket, or document
   the strategy. Deterministic ids (hash of type+start+end+source+value). Return events in batches; very large exports
   may produce millions of events, so return a list but keep the parse streaming (memory is dominated by the events, so
   aggregate step/energy/distance samples into hourly buckets per source to keep counts sane).
   (b) Shortcuts JSON push: `{"samples":[{"type":"steps","value":1234,"start":"…","end":"…"}]}` with types that are
   metric kinds; document an example iOS Shortcut step by step (Get Health Samples → Get Contents of URL with the
   Bearer token).
4. **mqtt** (STREAM). Config: `host`, `port` (default 1883), `username`/`password` (optional, password secret),
   `tls` (default false), `topics` = comma list of `topic=kind` mappings, e.g.
   `home/office/co2=co2,home/office/temp=temperature`; a mapping may use the JSON form `home/office/scd40=json` where the
   payload is `{"co2": 812, "temperature": 22.4, "humidity": 41}`. Use `aiomqtt`; reconnect with backoff; honour `stop`.
   Batch emits (flush every ≤ 5 s or 100 events). Downsample to at most 1 sample/minute per kind+topic (average) so
   chatty sensors don't flood DuckDB. Validate ranges and drop garbage with a debug log. Units fixed per §3.1. ids =
   `topic:kind:minute`. Include an ESP32 + SCD40 example (Arduino/ESPHome YAML snippet) in the docs.

## Tests (required)
respx for Spotify/Strava (token refresh, pagination, cursor, 401/429). apple_health: small realistic fixture XML
(fake data) incl. DTD, sleep overlap merge, unit conversion, zip handling, zip-bomb/traversal rejection, XXE attempt
rejected, a generated ~50 MB file parsed with bounded memory (tracemalloc assertion), Shortcuts JSON. mqtt: payload parsing
and downsampling as pure functions + a stream test with a fake client (no broker needed). No network.

## Definition of done
All four connectors + docs + authorize helpers, `_RULES.md` checks green, report written.
