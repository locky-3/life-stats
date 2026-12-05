# Review: ws-connectors-b by claude (round 2)

I reviewed `feat/ws-connectors-b` at head `372c332`. The author is Codex. It was rebased onto `main`, which includes
ws-core and ws-connectors-a. The review branch is `review/ws-connectors-b-claude`, recreated from that head.

## Round 1 (summary)

Round 1 was at head `6c74a7d` and ended in REQUEST_CHANGES. Three findings were major:

- **M1:** Apple Health sleep split on Awake bouts, so part of a night landed on the wrong day.
- **M2:** One record with an unsupported unit or a bad value aborted the whole export import.
- **M3:** The documented Shortcuts flow double-counted steps for Watch and iPhone owners.

The orchestrator agreed with all three. It also made the Spotify local-file finding (m3) required, which made four
required fixes. My two `xfail(strict=True)` tests demonstrated M1 and M2.

## Summary (round 2)

All four required fixes are in place and correct. I found no new defects. The rebase left ws-connectors-a and the
frozen contracts intact. I added 6 regression tests for the edge cases asked about in this round. They all pass on the
author's code without changes.

## Check results (run by me, `backend/`, Python 3.12.16 via uv)

```text
uv sync --locked                       OK
uv run ruff check .                    All checks passed!
uv run ruff format --check .           52 files already formatted (51 + my test file)
uv run mypy                            Success: no issues found in 33 source files
uv run pytest                          221 passed, 2 warnings (215 at the author's head + my 6)
gitleaks detect --no-banner --redact   no leaks found
git diff --check main...feat           clean
```

The 2 warnings are dependency deprecations: FastAPI's OpenTelemetry import and Starlette's HTTPX test client.

### Rebase and ownership

- **Branch base.** `main` advanced by one commit after the rebase, `a79fecd`, which touches only an agents status file.
  The merge base is `35f47b4`.
- **Frozen files.** `git diff main feat/ws-connectors-b` shows nothing for `CONTRACTS.md`, `contracts.py`, `api/`,
  `core/` (registry included), `pyproject.toml` or `uv.lock`.
- **Ownership.** `git diff --stat main...feat/ws-connectors-b` lists only owned paths: the four connector packages,
  their tests and docs, this workstream's report and proposals, and this review.
- **Discovery.** `discover_connectors()` returns all nine connectors: `apple_health`, `github`, `manual`, `mock`, `mqtt`,
  `spotify`, `strava`, `wakatime` and `webhook`. ws-connectors-a's tests pass unchanged.

### No tests were weakened

I diffed `backend/tests` from my round-1 review commit (`ceb3411`) to the head. Two old assertions were removed, and
both were replaced by stricter ones:

- **Sleep fixture.** The `(45)` and `(300)` sessions became a single session of `345` ending `04:00Z`. This is the
  intended M1 behaviour, and the old expectation encoded the bug.
- **Unsupported-unit test.** `("steps", 500) in events` became an exact `== [("steps", 500)]`, with four malformed
  records and a check on the log message. My original `Cal` example moved into a separate conversion test, because
  `Cal` is now supported.

The two xfail markers are gone. My M1 test also asserts exactly one event now. No connector test has a skip or xfail
marker.

## Verification of required fixes

**1. Sleep grouping: fixed.** (`apple_health/__init__.py:134-161`)

- Segments are sorted by start. A new session starts only when `start - session_end > 2 h`, so the 2-hour limit is
  inclusive and tested.
- The asleep total adds only `end - max(start, session_end)`, which is a correct union over sorted intervals.
- InBed and Awake records are filtered out before grouping, at `:174`.
- `ts` is the first asleep start and `end_ts` is the last asleep end, so core anchors the whole session to the wake day.

I probed further and added tests for each case:

- Two consecutive nights stay separate, at 480 minutes each, on their own wake days.
- An afternoon nap stays a separate 30-minute session on the same day.
- iPhone `Asleep` plus Watch stages that overlap, with InBed 22:00–08:00 and an Awake bout, give exactly the union,
  22:30–07:00 = 510 minutes. InBed does not extend the session.
- A night across the spring DST change counts real minutes: 120 + 240 = 360.

The docs describe the rule accurately.

**2. Malformed records: fixed.** (`:177-208`, `:196-201`, `:259-262`)

- Per-record `KeyError`, `ValueError` and `OverflowError` are caught inside the loop and counted. One warning reports
  only the count.
- `DefusedXmlException`, `ParseError`, root and depth `PayloadError`, ZIP errors and truncated XML are raised by the
  iterator, outside the per-record `try`, so they still reject the upload. The new `test_malformed_xml_still_rejects…`
  test covers this.
- `Cal` (1.0), `cal` (0.001) and `yd` (0.9144) are added and tested.
- The new overflow guards keep `hour + HOUR` and the bucket sums from crashing later on absurd input.

**3. Shortcuts double counting: fixed.** (`:276-298`, docs "Send steps from iOS Shortcuts")

- For `aggregate: true`, the ID is `sha256(["shortcut-total", type, start_utc, end_utc])`, with no value.
- `_time` normalises every boundary to UTC before hashing. My parametrised test shows the same local day produces one ID
  whether it is written as `+01:00`, `Z`, naive (interpreted in `STATQUEST_TIMEZONE`) or `+0100`. The same holds on
  23-hour and 25-hour DST days.
- The author's DuckDB test shows a resent total replaces the old one through `upsert_events`, and the next day's total
  stays separate.
- Steps are start-anchored, so a total for local midnight to midnight lands on the correct day.
- `aggregate` is `StrictBool`. A string `"true"` gets a clear 400 instead of silently falling back to raw-sample IDs.

The guide is clear enough for a new user:

- It warns about iPhone + Watch summing.
- It offers a single-source sum, or manual entry of Health's combined total.
- It fixes `end` to the start of today, so repeated runs keep the same boundaries.
- It covers the raw-to-aggregate overlap trap.

**4. Spotify local files: fixed.** (`spotify/__init__.py:34-40`, `:104-111`)

- A track whose `id` is null or missing validates as `UnidentifiedTrack` and is skipped.
- `newest` is now updated for every play before the `played_ms > after` filter, so the cursor advances past skipped
  local plays. The test asserts this. A malformed track that has a string `id` still fails both union arms and raises,
  which is correct.

## Findings

### Blocker / Major

None.

### Minor (suggestions, not required)

- **m1. An evening nap within 2 h of bedtime is merged into the night.** Example: a nap 20:00–20:30, then sleep from
  22:00. The 30 minutes count toward the next day's sleep. This follows from the requested gap rule, and the docs state
  the rule. Mentioning naps explicitly in the docs would help.
- **m2. Shortcuts sleep is undocumented.** The guide covers steps only. A user who sends raw sleep stage samples gets
  one end-anchored event per sample, which brings back the round-1 split and the Watch + iPhone overlap for sleep.
  Suggest one sentence: send sleep as one `aggregate: true` sample per night, with `start` at bedtime and `end` at wake
  time.
- **m3. Shortcuts step 2 is terse.** It does not name the actions that build "start of yesterday" and "start of today".
  Naming them would help first-time Shortcuts users: **Date**, **Adjust Date** › *Get Start of Day*, and **Format Date**
  › *ISO 8601*.
- **m4. Carry-overs from round 1.** These are still open and remain optional:
  - Spotify refresh-token rotation.
  - `int()` rounding of the cursor in milliseconds, which is harmless.
  - An MQTT custom CA file setting.
  - Sleep-session IDs that hash boundaries. A late-syncing source that extends a night leaves the old row in place.
    This is more likely now that gaps are bridged. The docs mention it.

## Tests added by this review

`backend/tests/connectors/apple_health/test_review_claude_round2.py` (6 tests, all passing):

- consecutive nights and an afternoon nap stay separate;
- overlapping sources count once, and InBed and Awake are excluded;
- a night across a DST change counts real minutes;
- a resent period total keeps its ID across offset, UTC, naive and basic-offset forms, and on both DST days.

VERDICT: APPROVE
