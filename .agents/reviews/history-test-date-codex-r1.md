# History date review, Codex round 1

**Verdict** `REQUEST_CHANGES`

Reviewed `676b950` against `main` at `b3d0082`.

## Findings

- **blocker** `frontend/src/pages/History.tsx:339` — A stalled initial `/character` response blocks XP and daily metrics even when their endpoints are healthy. Both range queries stay disabled until `/character` settles, and `api.character()` has no application deadline (`frontend/src/api/client.ts:214`). With the first character response held open in MSW, the XP chart and Average rendered on `main`. The same test on the feature branch timed out waiting for the XP chart, and a request trace showed zero calls to either range endpoint while `/character` was pending. Bound the initial wait so the existing local-date fallback can load both panels when the character request stalls. Preserve the server day when it arrives promptly and update the range when a later response supplies it.
- **nit** `frontend/src/pages/__tests__/History.test.tsx:88` — The regression test fakes a fixed local day. If `TEST_TODAY` is ever moved to `2026-12-06`, both dates coincide and the old implementation can pass. Derive local noon from the day after `TEST_TODAY`, or assert explicitly that the local and server dates differ.
- **nit** `frontend/src/pages/__tests__/History.test.tsx:107` — The fallback test observes `/history` and the XP chart. It passes against `main`, where the local-date request already runs before `/character` fails. Cover both range endpoints with a controlled character response so the test verifies the fallback transition as well as the date.

## Reproduction and behavior

On 2026-12-06 in Europe/Warsaw, `main` asked both `/history` and `/metrics/daily` for a range ending on `2026-12-06`, then repeated both requests with the fixture's `as_of` of `2026-12-05`. The changed query key removed the first metrics result while the second key was pending. Both reported `findByText` assertions failed because the matched element had left the document by the time `toBeInTheDocument()` ran.

The feature branch's anchoring test failed when run with `main`'s page and hooks in a scratch copy. Waiting for the final chart in that copy also exposed four requests where the test expects two. The feature branch passed all nine History tests in `Pacific/Kiritimati` and `Pacific/Pago_Pago`. Faking only `Date` and restoring it after each test removes dependence on the day the suite runs.

In a scratch test, releasing the pending character request with HTTP 503 let both range queries run with the local date. A failed background refetch with cached character data left XP and metrics on the cached range. A later successful refetch returning `as_of: 2026-12-06` correctly fetched both ranges from `2026-11-07` through `2026-12-06`. The existing query policy refreshes on events such as window focus after staleness. A tab that remains open and focused keeps its last `as_of` until a refetch occurs.

History is the only frontend page that calls `localToday()`. `StatBreakdown` has a related pre-existing duplicate fetch at `frontend/src/pages/StatBreakdown.tsx:61`. It requests an implicit server-default range before character loads, then an explicit range keyed by `as_of`. The first request uses the server clock in that case.

## Command results

Ran with Node `v26.14.0` and npm `11.21.3`.

| Revision | Command in `frontend/` | Observed result |
| --- | --- | --- |
| `main` | `npm ci` | Exit 0, 504 packages added |
| `main` | `npx vitest run` | Exit 1, 14 of 15 files passed, 176 of 178 tests passed. The two failures were “explores daily metrics for a chosen kind” and “shows an empty state when a metric has no data.” |
| `676b950` | `npm ci` | Exit 0, 504 packages added |
| `676b950` | `npm run lint` | Exit 0, `eslint .` emitted no diagnostics |
| `676b950` | `npm run typecheck` | Exit 0, `tsc -b --noEmit` emitted no diagnostics |
| `676b950` | `npx vitest run` | Exit 0, 15 of 15 files and 180 of 180 tests passed |

Both installs reported the same three audit alerts (one moderate and two critical) and npm install-script warnings. Vitest emitted Node's experimental `localStorage` warning on both revisions.
