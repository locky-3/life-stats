# Review: `macos-backend` (round 1) — reviewer: Claude, author: Codex

Branch reviewed: `feat/macos-backend` @ 12b9d89. Diff: `git diff 7fec373^..feat/macos-backend -- backend CONTRACTS.md .agents`
(whole feature, including the content of the 7fec373 checkpoint).

## Gate (run by me, from this worktree)

| Command | Result |
| --- | --- |
| `uv sync` | ok |
| `uv run ruff check .` | All checks passed |
| `uv run ruff format --check .` | 67 files already formatted (68 with my repro test) |
| `uv run mypy statquest` | Success, no issues in 39 source files |
| `uv run pytest -q` | **549 passed**, 2 warnings (dependency deprecations, same as the author's report) |
| `gitleaks detect --no-banner` | 559 commits scanned, no leaks found |

The author's report (`.agents/reports/macos-backend.md`) matches what I measured.

## Findings

### M1 — medium — `backend/statquest/connectors/github/profile.py:96`
Any non-empty GraphQL `errors` array turns the whole profile into 502, even when `data.user` is usable.
The spec (`docs/superpowers/specs/2026-12-05-native-macos-design.md:16`) says: "brak dostępu do danych
prywatnych nie blokuje pozostałych sekcji" (missing access to private data does not block the other sections).
GitHub GraphQL routinely answers partial data plus `errors` (for example `FORBIDDEN` / "Resource not
accessible by personal access token" with a null `path: [user, contributionsCollection]` on a restricted
fine-grained token). The models are already built for this (`repositories` and `contributionsCollection` are
optional and the "optional data" test returns `null` counts), but the `errors` guard defeats it.

Failing scenario: fine-grained PAT without access to the contribution calendar. GitHub returns
`{"errors":[{"type":"FORBIDDEN","path":["user","contributionsCollection"],...}],"data":{"user":{"login":...,"contributionsCollection":null}}}`.
Actual: 502 "GitHub profile is unavailable", so the client loses login, name and avatar too. Expected: 200
with `total_contributions: null`, `days: []`.
Repro (strict xfail, passes as XFAIL now): `backend/tests/review_macos_backend/test_partial_profile.py`.
Note this does not touch the token-safety property: error messages are never surfaced, and the token-reflection
check on login / name / repo names still runs on whatever is returned. Suggested fix: when `data.user` is
present, ignore errors whose `path` starts with `["user", ...]` (or all errors) and keep failing on
`user is null` / validation errors. The existing "graphql-errors-with-data" test case then needs to change to
assert the degraded 200 (that test currently encodes the opposite behaviour, so changing it is intended, not
weakening).

### L1 — low — `CONTRACTS.md:141` (contract drift)
§4's endpoint table still lists `GET /metrics/daily` as `?start=&end=&kinds=a,b`. The new `source` parameter
and the two GitHub endpoints are only documented in the new appendix section. Anyone reading §4 (the
canonical API table, also referenced by the frontend contract) will miss them. Add `source=` to the row and
rows for the two GitHub reads (or one cross-reference line).

### L2 — low — `CONTRACTS.md:366-368`
The new section is not numbered (`## § Desktop reads`) and starts on the line directly after the closing code
fence of §10 with no blank line. It renders, but it is easy to read as part of §10 "definition of green", and
the anchor `#-desktop-reads-macos-client` (used by decision 0013) depends on GitHub's treatment of `§`.
Suggest `## 11. Desktop reads (macOS client)` plus a blank line, and update the link in decision 0013.

### L3 — nit — `backend/statquest/api/data.py:146`
`avatar_id` is parsed with pydantic lax int mode, so `/avatar/+42`, `/avatar/4_2`, `/avatar/42.0` and `/avatar/042`
all return 200 for user 42 (I probed this). The upstream URL is built from the parsed int, so there is no SSRF
or injection; the only effect is multiple cache keys for the same avatar. Optional: `Path(..., pattern=r"^[1-9][0-9]{0,18}$")`
(keep the `le` bound).

### L4 — nit — `profile.py:86`, `profile.py:128`
`httpx.AsyncClient(timeout=N)` is a per-operation timeout, not a total deadline. A slow-drip upstream can hold a
request open well beyond 5 s / 10 s (each read under N). Upstream is a fixed trusted GitHub host and the size cap
(256 KiB) bounds the bytes, so this is not exploitable in practice. If you want a hard bound, wrap in
`anyio.fail_after(...)`. The GraphQL response body is also read unbounded (`response.content`); same reasoning.

## Checked and found correct

**Token confidentiality.** The token is used only to build the `Authorization` header of the GraphQL POST. Every
failure path raises a fixed-message `ConnectorError` (`from None`); `ConnectorConfigError` is mapped to a fixed
409 string, so `require()` / format messages never reach the response. Upstream bodies, reason phrases and
`httpx` exception text are never copied. Reflection of the token in login, name or repo names is rejected
(`profile.py:106`). The avatar request carries no credentials (test asserts no `Authorization`). I mutation-tested the
logger change: removing the `httpx` / `httpcore` WARNING lines in `main.py` makes
`test_github_profile_sanitizes_upstream_failures[unauthorized]` fail (the `reason_phrase` carrying the token is
logged at INFO by httpx), so that test is real and the fix is load-bearing. `ConnectorSettings` has a default
dataclass repr containing the values mapping, but nothing in the new code logs or reprs it (pre-existing, not
introduced here).

**Avatar proxy / SSRF.** Host and path are constants plus a validated integer (`0 < id <= 2**63-1`; 422 before any
outbound call, tested); `follow_redirects=False` and `raise_for_status()` (which also rejects 3xx) give a 502 on
redirect; content type is allow-listed to four image types, `Accept-Encoding: identity` is sent and any other
`Content-Encoding` is rejected; the body is streamed with a 256 KiB cap and aborts at the first overflowing chunk
(test uses a stream that fails the test if read past the limit); empty bodies are rejected; upstream headers
(e.g. `Set-Cookie`) are not forwarded; `nosniff` and `private` cache headers are set. No path for the caller to choose
host, scheme or query.

**Day anchoring.** `source_daily_metrics` uses the same expression as `dbt/models/staging/stg_events.sql`
(`timezone(tz, coalesce(end_ts, ts))` for end-anchored kinds, `ts` otherwise; the end-anchored kind list comes from
`METRIC_KINDS` as in `dbt_runner.end_anchored_kinds`) and the same aggregates (`arg_max(unit, ts)`, sum/avg/min/max/count).
I verified empirically: loaded events straddling both 2026 Europe/Warsaw DST transitions and local midnights
(sleep with / without `end_ts`, workout, steps, plus a second source), ran the real `DbtRunner`, and compared
`daily_metrics` with `source_daily_metrics` — all 15 rows identical (day, kind, unit, sum, avg, min, max, count).
Overnight sleep lands on the wake-up day. The other source's events are excluded by `WHERE source = ?` (and the PK makes
the grouping duplicate-free). Range validation reuses `date_range` (0..365-day difference, i.e. up to 366 inclusive
days) and the contract text matches. Performance: a 1M-row single source scans in ~20 ms, so the "no ts pre-filter"
full scan is not a concern. The DB lock is taken through `db.connect()` like every other read, so it does not
overlap dbt runs.

**Backwards compatibility.** `source` is a new optional query param; without it the code path is byte-for-byte the
previous `runtime.game.service.daily_metrics(...)`. Validation order (kinds, then source) does not change existing
422s. Only the new param can yield "Invalid connector id". The diff does not touch the frontend; dashboard calls do
not send `source`.

**Contract vs code.** Status codes, error shape, `{"detail", "errors": []}`, 24-repo cap, nullable fields, response
headers, 256 KiB cap, media types, 409 vs 502 split, "avatar request not made by the profile call" all match the code
(the last is asserted in the profile test). The `[]`-for-unknown-source behaviour is tested.

**Tests.** No live network: all GitHub traffic goes through `respx_mock` (an unmocked call raises), and I confirmed the
`github_app` fixtures never reach the network. Tests are not weakened: new test file only, existing tests unchanged,
the full suite is green. Minor coverage gaps (not blocking): no test with a DST-day event and no parity test against
the dbt `daily_metrics` model (I did the parity check by hand, see above); no test for `kinds` combined with an
unknown `custom.*` id under `source`.

## Summary

The implementation is careful and the security-sensitive parts (token, avatar proxy, SSRF surface, day anchoring)
hold up under inspection and probing. One behavioural gap versus the design spec (M1) should be fixed before the
macOS client relies on this; the rest is documentation hygiene and nits.

VERDICT: REQUEST_CHANGES


## Round 2

Branch reviewed: `feat/macos-backend` @ 6fc9b45 (fix commit `6fc9b45 fix(backend): preserve partial GitHub profiles`,
range `5c2a555..6fc9b45`). Reviewed on `review/macos-backend-claude-r2`.

### Gate (run by me, from this worktree)

| Command | Result |
| --- | --- |
| `uv sync` | ok |
| `uv run ruff check .` | All checks passed |
| `uv run ruff format --check .` | 68 files already formatted |
| `uv run mypy statquest` | Success, no issues in 39 source files |
| `uv run pytest -q` | **563 passed**, 2 warnings (same dependency deprecations), 46.5 s |
| `gitleaks detect --no-banner` | 562 commits scanned, no leaks found |

This matches the author's updated report (563 passed).

### Finding status

**M1 (GraphQL errors with usable `data.user` became 502): fixed.**
- `profile.py` no longer rejects on `payload.errors`. `errors` stays `list[object]`, so nothing from it is ever
  parsed or echoed. It only sets `partial=bool(payload.errors)`.
- Fatal vs partial is decided by the pydantic model. `data` and `data.user` are required, and `user.login` must be
  non-empty. So `{"errors": [...]}` with no `data`, `data.user: null` and an invalid user all still give a generic
  502. A usable user plus errors gives 200. The token-reflection check on login, name and repository names runs on
  both paths (tested with the token in `login`).
- `contributionCalendar` is now `_Calendar | None`. This covers the case where only the calendar field is forbidden,
  as GitHub reports it with path `user.contributionsCollection.contributionCalendar`.
- When `partial` is true, unavailable contribution data is `total_contributions: null` and `days: []`. Unavailable
  repositories are `[]`, and null repository nodes are skipped. `name` and `avatar_id` are null if GitHub omitted
  them. `partial` is a required `bool` in `schemas.GitHubProfile`. I confirmed it appears in OpenAPI `required`.
- Documentation matches. CONTRACTS §11 defines `partial`, shows it in the example (`"partial":false`) and moves
  GraphQL errors out of the 502 list. It says 502 now means HTTP or network failure, a deadline, or a response
  without a usable profile.
- Repro test `backend/tests/review_macos_backend/test_partial_profile.py`: the `xfail(strict=True)` marker is gone.
  It is parametrized over a null collection and a null calendar. The assertions are stronger than before: it also
  checks `name`, `avatar_id`, `partial is True`, `total_contributions is None` and `days == []`. Nothing was weakened.
- `test_desktop.py` replaced the old `graphql-errors-with-data` 502 case. This is the intended behaviour change, not a
  weakened test. It now has a 200 partial case with a null repository node and a mixed errors-plus-data body. It also
  has four 502 cases: errors without data, errors with a null user, errors with an invalid user, and errors with a
  reflected token. The 200 case asserts the token (used as the GraphQL error message) is absent from the response and
  from the logs.
- Mutation check (mine): forcing `partial=False` makes 3 tests fail, so the flag is covered.

**L1 (CONTRACTS §4 drift): fixed.** The `/metrics/daily` row now lists `source=`. Rows for the profile and avatar
endpoints were added and point to §11.

**L2 (unnumbered section): fixed.** The heading is `## 11. Desktop reads (macOS client)` with a blank line before
it. Decision 0013 links to `#11-desktop-reads-macos-client`.

**L3 (lenient `avatar_id`): fixed.** The path parameter is now `str` with `pattern=^[1-9][0-9]{0,18}$`. The value is
then converted and bounded against `2**63-1` (422 with the shared error shape). The pattern only matches ASCII digits
and uses Rust `$` semantics, so a trailing newline is rejected. The test list covers `0`, `-1`, `abc`, `2**63`, `+42`,
`4_2`, `42.0`, `042`, fullwidth digits and `42%0A`. It asserts 422 and that no avatar request was made. OpenAPI shows
the pattern, and the contract text says "ASCII decimal digits, no sign, no leading zeros". The parameter is now a
string in the schema. This is acceptable, but a generated client sees a string.

**L4 (no total deadline): fixed.**
- Profile: `asyncio.timeout(10)` wraps the POST, the body read and `raise_for_status`.
- Avatar: `asyncio.timeout(5)` wraps connect, the streaming loop and the size check.
- `TimeoutError` is mapped to the same fixed 502 messages. The `except` sits outside the `async with`, so the timeout
  is converted correctly.
- The test stalls the response body for 0.5 s after the first byte, with the deadline monkeypatched to 0.25 s. The
  per-operation httpx timeouts (10 s and 5 s) are far longer, so only the total deadline can produce the 502.
- Mutation check (mine): deleting the two `asyncio.timeout` lines makes both deadline tests fail (the responses come
  back 200). So the deadlines are enforced and tested.
- The contract documents the 10 s and 5 s deadlines. The unbounded `response.content` read remains. That was already
  judged non-blocking in round 1, and the profile deadline now bounds its duration.

### Regression hunt

- **Token leakage in partial paths:** none found. GraphQL `errors` content is never read, logged or returned. The fatal
  and partial paths both use fixed messages with `from None`. The new tests plant the token in an error `message` and in
  `login`, and assert it is absent from the body and the logs.
- **GraphQL error messages echoed to clients:** none. `partial` is a boolean and nothing else from `errors` is exposed.
- **Other callers:** `GitHubProfile` is only built in `profile.py` and used in the API and tests. There is no frontend
  or other consumer of the schema that the new required field could break.

### Non-blocking notes (no action needed)
- A response with `"errors": null` fails validation and gives 502. GitHub omits the key, so this is not a practical case.
- `partial: false` can still come with `total_contributions: null` when GitHub returns a null collection without
  errors. The contract documents this.

All round-1 findings are fixed and verified. The gate is green and I found no regressions.

VERDICT: APPROVE
