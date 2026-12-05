# Review: ws-connectors-b by claude (round 1)

Reviewed `feat/ws-connectors-b` at head `6c74a7d` (author: Codex). The review branch is `review/ws-connectors-b-claude`.
I read CONTRACTS.md, `contracts.py`, `api/schemas.py`, `_RULES.md`, the brief, the report, and decision 0007. Batched
imports and a credential store are deferred, so this review does not ask for them.

## Summary

The workstream is solid. The XML hardening, ZIP limits, streaming parse, OAuth secret handling, Strava rate-limit and
resume logic, and the MQTT reconnect and downsampling loop are all good. On a synthetic 892 MB export, the Apple Health
importer peaked at about 209 MiB RSS and finished in 11 s off the event loop. Three defects affect real-world data
correctness, all in Apple Health:

1. Sleep sessions split on Awake bouts. Part of a night can land on the wrong day.
2. One record with an unexpected unit aborts the whole import.
3. The documented Shortcuts flow double-counts steps for Apple Watch owners.

I added two `xfail(strict=True)` tests that demonstrate #1 and #2.

## Check results (run by me)

On the branch head, in `backend/`, after `uv sync`:

```text
uv run ruff check .            All checks passed!
uv run ruff format --check .   23 files already formatted (24 with my test file)
uv run mypy                    Success: no issues found
uv run pytest                  55 passed (with my tests: 55 passed, 2 xfailed)
gitleaks detect --no-banner --redact   145 commits scanned, no leaks found
```

Integration smoke test: I ran a no-commit merge of the current `integration` branch (ws-core merged) into this head.
ruff and mypy were clean and `pytest` showed 203 passed. I then aborted the merge, so nothing was committed. Core calls
`handle_push` and `pull` the way these connectors expect. It persists `PullResult.state` only on success, which matches
the Strava note in decision 0007.

Ownership (`git diff --stat main...feat/ws-connectors-b`): every file is under the owned connector, test and doc paths,
plus this workstream's report and two proposals. No contract files were touched and no dependencies were added. OK.

## Measurements (synthetic data only)

To check memory and event-loop blocking, I wrote a generator in the scratchpad (not committed). It produces a realistic
export:

- a DTD;
- Watch and iPhone steps and distance every 5 min;
- active energy;
- a HeartRate record every minute with a `MetadataEntry` child (unmapped, but this is what dominates real exports);
- daily resting HR;
- Watch sleep stages with Awake bouts;
- `&lt;`-escaped `device` strings, as Apple writes them.

| input | records | events | time | peak RSS | longest event-loop stall |
|---|---|---|---|---|---|
| 296 MB XML (1 year) | ~2.1 M | 28,105 | 3.6 s | 95 MiB | 140 ms |
| 892 MB XML (3 years) | ~6.3 M | 84,700 | 11.2 s | 209 MiB | 0.3–2.0 s (varies by run) |
| same, as 34 MB `export.zip` | | 84,700 | 11.2 s | 209 MiB | 45 ms |

Memory stays flat with respect to XML size: the tree is discarded as it streams, and dense samples collapse to
hour × type buckets. Peak memory is the normalized event list, as decision 0007 expects. The parse runs in
`asyncio.to_thread` (`apple_health/__init__.py:266`), so the loop is not blocked outright. GIL contention still causes
stalls of up to about 1 s on the bare 892 MB XML (minor, see m1).

## Findings

### Blocker

None.

### Major

**M1. Apple Watch Awake bouts split a night into several sessions, and a pre-midnight piece is anchored to the wrong
day.** (`backend/statquest/connectors/apple_health/__init__.py:123-133`, `:145-152`)

`_sleep_events` merges only overlapping or touching asleep ranges, and Awake/InBed records are dropped before merging.
A modern Watch export records Awake segments between stages almost every night, so one night becomes 2–6 `sleep`
events. Sleep is end-anchored (CONTRACTS §3.1: "a night's sleep counts toward the day you wake up"). Any session that
ends before local midnight therefore goes to the previous day.

Scenario: asleep 22:30–23:50, Awake 23:50–00:05, asleep 00:05–07:00 (Europe/Warsaw). Today Feb 1 gets 80 min and Feb 2
gets 415 min. The correct result is 495 min on Feb 2.

The default `sleep_deprived` debuff (`sleep < 360`) and the `well_rested` streak then misjudge both days, and VIT's
sleep input is wrong. The fixture already shows the split: the 04:15 REM segment comes out as a separate 45-min
"session". My synthetic export produced 4 sleep events per night.

Demonstrated by
`tests/connectors/apple_health/test_review_claude.py::test_night_with_awake_bout_before_midnight_counts_toward_wake_day`
(xfail strict).

Fix: group asleep segments into sessions that bridge gaps up to a tolerance (for example ≤ 60–90 min, or bounded by the
enclosing InBed range). Emit one event per session with `ts` = first asleep start and `end_ts` = last asleep end. Set
`value` to the union of asleep minutes, not end − start. Document the rule in `docs/connectors/apple_health.md`.

**M2. One record with an unsupported unit, bad number or inverted interval aborts the entire multi-GB import.**
(`apple_health/__init__.py:95-96`, `:148`, `:157`, `:166`, `:226-227`)

`UNIT_FACTORS[kind][unit]` raises `KeyError` on any unit not in the table. `_interval` raises on `endDate < startDate`,
and `float()` raises on a non-numeric value. `_read_export` turns any of these into
`PayloadError("Apple Health export contains an invalid supported record")`, which rejects the whole upload with no hint
of which record or unit failed.

Real exports carry records written by many third-party apps. Plausible units the table lacks include `Cal` (the unit
string of `HKUnit.largeCalorie()`, Health's "Calories" setting), `cal`, `kcal`-equivalent variants, and `yd` for
distance. I could not confirm from a public source which unit strings Apple's exporter writes, so I don't claim `Cal`
appears in every US export. Either way, it takes one such record among millions to make the import impossible, and the
user cannot fix their export.

Demonstrated by `test_review_claude.py::test_one_unsupported_unit_does_not_abort_the_whole_import` (xfail strict).

Fix: skip unconvertible records (and optionally count them in a log line without values), rather than failing the
import. Add `Cal` → 1.0, `cal` → 1/1000 and `yd` → 0.9144 to `UNIT_FACTORS`. Keep `PayloadError` for structural
problems: not HealthData, entities, a broken ZIP.

**M3. The documented Shortcuts flow double-counts steps (and sleep) for anyone with an Apple Watch.**
(`docs/connectors/apple_health.md` "Send steps from iOS Shortcuts", `apple_health/__init__.py:241-253`)

**Find Health Samples** returns the raw samples from every source. The iPhone and the Watch each write overlapping step
samples, and the Health app deduplicates them only in its own totals. The documented shortcut posts every sample. Each
sample gets its own ID, and `ShortcutSample` has no `source` field, so the connector cannot apply the per-source hourly
dedup that the XML path uses (`:167-170`). Daily steps come out roughly 1.5–2× too high. The same applies to sleep stages
pushed from both sources.

Fix (either is fine):

- (a) docs: tell users to add a **Source** filter in Find Health Samples, or to send one aggregated sample per period.
  A Shortcuts "Statistics"-style sum from Health is already deduplicated. Warn about Watch + iPhone duplication
  explicitly.
- (b) code: accept an optional `source` per sample and reuse the XML path's per-source/hour max for
  `steps`/`distance`/`active_energy` and the sleep union.

### Minor (suggestions, not required)

- **m1. Event-loop stalls during big imports.** The XML parse holds the GIL in long stretches. On a bare 892 MB XML the
  API loop stalled for 0.3–2 s several times (the ZIP path stalled less, at 45 ms). This is acceptable for v1. Consider
  `sys.setswitchinterval` or a process pool later, and mention in the docs that the UI may be sluggish during an import.
- **m2. Shortcuts values are not range-checked.** `{"type":"steps","value":-500}` or `mood: 42` is accepted
  (`:241-253`). The XML path rejects negatives in `_quantity`. Add `value >= 0` and `1 ≤ mood ≤ 5`.
- **m3. Spotify local files.** For local files the Web API returns `track.id: null` (`is_local: true`). `Track.id: str`
  (`spotify/__init__.py:28`) then fails validation and the whole pull raises "invalid play history". The pull keeps
  failing while that play is in the window, and plays can be lost when it scrolls out. Skip items with `id is None`, or
  fall back to `played_at` alone for the ID.
- **m4. Spotify refresh-token rotation.** Spotify's refresh response may include a new `refresh_token`. Today it is
  ignored. Spotify keeps the old token valid in the non-PKCE flow, but persisting it like Strava does (or documenting
  that it's ignored) would be more robust.
- **m5. Spotify cursor precision.** `int(end_ts.timestamp() * 1000)` (`spotify/__init__.py:104`) can round down by 1 ms,
  so the newest play is re-fetched on the next pull. That's harmless because IDs are idempotent. `round()` would be
  cleaner.
- **m6. MQTT TLS needs a system-trusted CA.** It uses `ssl.create_default_context()` with no option for a custom CA file,
  so the common self-signed home-broker case needs the CA installed in the container. The docs say this. A
  `STATQUEST_MQTT_CA_FILE` setting would be a nice follow-up.
- **m7. Changed sleep-session IDs.** The XML sleep-session ID hashes the merged interval. If a later export extends a
  session (for example, a source syncs late), the old session row stays next to the new one. The docs mention this.
  Once M1 bridges gaps this becomes more likely, so consider anchoring the ID on the wake date
  (`hash(SLEEP_TYPE, local end date)`) so re-imports overwrite.

### Verified OK (specific asks)

**Apple Health XML security.** `defusedxml.ElementTree.iterparse(forbid_dtd=False, forbid_entities=True,
forbid_external=True)`. Apple's internal DTD (ELEMENT/ATTLIST) is accepted. Any `<!ENTITY>` is rejected, including
internal billion-laughs entities and parameter entities, which go through `EntityDeclHandler`. External references are
also rejected (tested). The root must be `HealthData`, nesting is capped at 64, and only depth-2 `Record`/`Workout` are
read. That makes it correct to skip nested `Correlation` children (BP/food) and `ActivitySummary`.

**Apple Health streaming.** Each depth-2 element is removed from the root and cleared after use, so the tree stays empty
(see the measurements).

**Apple Health ZIPs:**

- Only `apple_health_export/export.xml` is opened, and it must appear exactly once.
- Absolute, `..`, backslash, colon and NUL names are rejected.
- `file_size` is capped at 8 GiB and the compression ratio at 250:1.
- `ZipExtFile` stops at the declared `file_size` and CRC-checks, so a lying header cannot inflate output beyond
  `file_size`.
- The upload temp file is not deleted (tested).

**Apple Health parsing.** Apple's `YYYY-MM-DD HH:MM:SS +ZZZZ` dates parse with `fromisoformat` (3.12). Naive Shortcuts
times fall back to `STATQUEST_TIMEZONE`. Hour buckets are computed in local time, so DST fall-back keeps two distinct UTC
hours, and +05:30 zones work. kJ, km and mi conversions are tested.

**Shortcuts webhook.** It inherits core's Bearer auth and 5 MB cap and enforces its own 5 MiB cap. IDs are deterministic
(type, interval and value), so re-posting the same samples is idempotent. Sleep pushed with `end` is end-anchored
through `end_ts`.

**Strava:**

- The rotated refresh token is kept in memory and in `state`. A credential fingerprint resets state when the user
  re-authorizes.
- `X-RateLimit-*` and `X-ReadRateLimit-*` quarter and daily windows are honoured, and paused pagination resumes from
  `after/before/page`.
- 429 is handled through `Retry-After`, with the retry time held in memory.
- Backfill is capped at 90 days, with a 24 h late-upload replay. IDs use the `<id>:<kind>` form.
- Activity names and GPS are not stored. Secrets never appear in errors (`from None` and fixed messages, tested with a
  provider body).

**Spotify:**

- Basic-auth refresh, `after` cursor in milliseconds, at most 50 plays, and `next`-link validation against the expected
  URL with repeated-cursor detection.
- The authorize helpers bind 127.0.0.1 only, check `state` with `compare_digest`, suppress request logging (the code is
  in the URL), and print the token without writing it to disk.

**MQTT:**

- Literal topics only (no `+`/`#`), with unique mappings.
- Payloads are capped at 4 KiB, NaN, inf, out-of-range values and bools are rejected, and JSON is limited to known
  kinds.
- Readings average per topic, kind and minute, with ID `topic:kind:minute` (≤ 241 chars). A 2-second publisher yields
  1 event per minute per kind.
- Completed minutes flush every 5 s in batches of ≤ 100.
- When the broker is down at startup, the connector backs off exponentially from 1 to 60 s, resetting after a
  connection that lasted 60 s or more. `stop` is honoured promptly, and the partial minute is flushed on stop.
- The password field is `repr=False` and logs never include payloads or credentials.
- Retained messages are skipped. Brokers clear the retain flag on live delivery for MQTT 3.1.1, so this only drops the
  stale replay on subscribe.

**Manual entry.** The `manual` connector belongs to ws-connectors-a, and this branch does not touch it. Nothing in
ws-connectors-b changes manual-entry behaviour.

**Required tests (brief).** respx tests cover token refresh, pagination, cursor, 401 and 429 for both OAuth
connectors. Apple Health has tests for the DTD fixture, sleep overlap merge, units, ZIP, ZIP-bomb ratio, traversal, XXE,
the ≥ 50 MB tracemalloc case (< 8 MiB peak) and Shortcuts. MQTT has pure-function tests and a fake-client stream test.
Nothing touches the network.

**Docs.** All four docs cover what each connector collects, setup, env vars, privacy and troubleshooting. The Strava doc
covers the rotated-token recovery that decision 0007 requires, and the MQTT doc has the ESPHome SCD40 example. M3 needs
a doc change.

VERDICT: REQUEST_CHANGES
1. M1: Group Apple Health asleep segments into one session per night, bridging short Awake/gap periods, so the whole
   night is end-anchored to the wake day. Make `test_night_with_awake_bout_before_midnight_counts_toward_wake_day` pass
   and remove its xfail.
2. M2: Don't abort an export import because one record has an unsupported unit or an invalid value or interval. Skip it
   (and add `Cal`, `cal` and `yd` conversions). Make `test_one_unsupported_unit_does_not_abort_the_whole_import` pass and
   remove its xfail.
3. M3: Fix the Shortcuts double counting for Watch and iPhone, either by changing the documented shortcut (Source filter
   or deduplicated aggregate) or by accepting an optional per-sample `source` and deduplicating as the XML path does.
