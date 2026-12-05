# Review of ws-frontend by Codex

## Rounds 1–2

- Round 1 (`a2f7a85`) requested fixes for phone overflow, delayed 503 feedback, connector docs and push examples, event paging, valid YAML being blocked, and simulated upload code in production. The orchestrator also required Decision 0006 history effect kinds.
- Round 2 (`d5eba25`) verified those changes and found three remaining defects. The 503 notice vanished during a poll, a valid offset-free manual entry broke mock event queries, and Unicode IDs could break cursor paging and tie ordering.

## Round 3

Reviewed `feat/ws-frontend` at `a8588041e224e6bec97904ca6099dcccd8904fe1`. The merge-base diff contains owned frontend paths and workstream reports, proposals and reviews. The branch leaves the contracts, Python schemas, and shared TypeScript API types untouched. I found no removed, weakened, or skipped tests in the second fix round. The only deletion in the test diff replaced an import with a larger import block.

### Checks

| Check | Result |
| --- | --- |
| `npm ci` | Passed. npm reported deprecation and install-script notices. |
| `npm run lint`, `npm run typecheck`, `npm run format:check` | Passed. |
| `npm test -- --run` | 172 tests passed in 15 files. Node emitted experimental `localStorage` warnings. |
| `TZ=Europe/Warsaw` and `TZ=America/St_Johns` event cursor suite | All 29 tests passed in each timezone. |
| `npm run build` | Passed the production bundle guard across six JS chunks. |
| `npm run build:mock` and `npm run test:layout` | Passed the mock bundle guard across eight JS chunks. All eight routes fit at 360, 390, 768, 1024 and 1360 CSS px. The mock Apple Health upload reached 100% and displayed its import result. |
| `gitleaks detect --no-banner --redact` | 377 commits scanned with zero leaks. |
| `npm audit --omit=dev` | Zero production findings. The full audit reported three findings in the existing test-runner dependencies. |

### Rechecks

1. **503 retry and recovery.** I served the production build from an isolated export of the `main` backend on an OS-assigned loopback port. The first `/character` 503 notice appeared 118 ms after navigation with the backend detail and five-second cadence. I held the second real 503 response for 650 ms. The notice stayed visible with “Checking again now…” throughout the hold, then returned to the five-second cadence. The new production-client component test also asserts the pending state before releasing the retry and checks that a first request still shows the loader. On `/quests`, I returned the real initial 503, held its retry, then supplied a successful quest response because the engine on `main` is a stub. The quest card replaced the notice. It stayed visible, with no error or loading placeholder, during a held refresh after navigating away and back. The shared hook only substitutes an error for a data-less pending result and clears the remembered error on a successful fetch. I stopped only the backend process I launched and confirmed its shutdown.
2. **Manual-entry normalization.** Posting the round-two offset-free example returned 201 with `2026-01-01T10:00:00Z` on both the UTC backend and mock. The mock returned the entry from its next `GET /events?source=manual&limit=1`. February 30 returned 422, inserted zero mock rows and left the event list readable. The out-of-range case below still breaks the event list.
3. **Unicode cursor and tie ordering.** The cursor tests page across the 129-emoji tie, accept 256 Unicode code points, and reject 257 and lone surrogates. I also round-tripped a 256-code-point ID containing astral characters, private-use characters, NUL and line separators. A DuckDB query using identical timestamps and sources ordered nine sample IDs exactly like descending UTF-8 bytes, including astral/BMP ties and a NUL-containing ID. The mock compares valid strings by code point, which preserves that ordering.

### Major

1. **An out-of-range manual timestamp still makes the mock event list unreadable.** `frontend/src/mocks/eventCursor.ts:58`, `frontend/src/mocks/eventCursor.ts:72`, `frontend/src/mocks/handlers.ts:242`, `frontend/src/mocks/handlers.ts:192`. Post `{"kind":"mood","value":4,"ts":253402300800000}` to `/manual-entries`. The real backend returns 422 because Unix timestamps cannot resolve to a year after 9999. The mock returns 201 and inserts `+010000-01-01T00:00.00.000Z` because the range check uses JavaScript's wider `Date` range and the formatter slices fixed-width fields. The next `GET /events?source=manual&limit=1` throws while computing sort keys, so the Connectors page loses access to all its recent manual entries for that mock session. The mock also stores a year-zero ISO timestamp that the backend rejects. Validate the normalized UTC range for both `ts` and `end_ts` before insertion and cover the rejected requests and subsequent successful event query in a regression test.

### Minor suggestions

- The backend also accepts numeric strings such as `"1767261600"` and `_` between the date and time. The mock returns 422 for these spellings. Consider covering those forms if the mock is used to test raw API payloads. The app form sends offset ISO strings.
- Update the existing Vitest dependencies separately. The production-only audit returned zero findings.

VERDICT: REQUEST_CHANGES
1. Reject out-of-range manual-entry timestamps with 422 before storing them. Test both start and end timestamps and confirm that the next mock `GET /events` still returns 200 with the prior entries.

## Round 4

Reviewed `feat/ws-frontend` at `e94579080c7daf2c6948e8ee81fc3d047c6f1583` for the remaining Round 3 finding. Claude authored the frontend workstream, and the Codex orchestrator made this final correction at the user's request.

The mock validates ISO timestamps and Unix numbers against the UTC range for years 0001 through 9999. The handler returns a field-specific 422 for an invalid `ts` or `end_ts` before it inserts an event or updates the manual connector. The six regression cases preserve a prior event and confirm that the next `GET /events` still returns it with HTTP 200.

I ran eight additional cases through the mock handlers. Offset ISO values normalized to the first and last supported UTC microseconds, and Unix milliseconds at both boundaries were accepted as both start and end timestamps. Each valid event appeared in the following event query with its timestamps intact. The invalid cases covered offset overflow on the start, offset underflow on the end, year zero on the end even when the offset would normalize it into year 0001, and Unix millisecond underflow on the end. Each returned a field-specific 422, preserved the full mock state, and left the prior event readable.

All 178 frontend tests passed across 15 files. The focused suite with the eight temporary review cases passed all 43 tests in each of `Europe/Warsaw` and `America/St_Johns`. Lint, typecheck, formatting, and the production and mock builds with their bundle guards passed.

VERDICT: APPROVE
