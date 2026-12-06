# History date review, Codex round 2

**Verdict** `APPROVE`

Reviewed `da803fe..8637087` and reproduced the regression against `main` at `b3d0082`.

## Findings

- **nit** `frontend/src/pages/__tests__/History.test.tsx:172` — A regression from three seconds to five seconds still passes under the six-second chart wait. In scratch runs, the test passed with a five-second deadline and failed when the deadline was removed. A separate assertion on the scheduled deadline would cover the three-second requirement while leaving room for the charts to render. The real wait is acceptable. The test took 3,140 ms in the full suite and 3,135 ms in Pacific/Kiritimati.

## Behavior verified

- A prompt character response produced one request per range endpoint, both ending on the server's `as_of` (`2026-12-05`). With the response held open, XP and daily metrics rendered on the local date (`2026-12-06`) after the deadline and moved to the server's day when the response arrived.
- The pending-to-400 test rendered both panels on the local date before the deadline. A scratch test confirmed the same fallback with an early 503, kept both panels displayed during a stalled manual retry, and observed both endpoints move to the server date on recovery.
- A scratch test observed `clearTimeout` cancel the exact History timer when navigating to Connectors and again when unmounting after returning to History. Releasing the pending character response after unmount populated the query cache and produced zero History or daily metrics requests. The effect cleanup cancels the component's only pending state update.
- A scratch test confirmed that during a pending character refetch and after HTTP 400, XP and metrics stayed visible on the cached `2026-12-05` range with no additional range requests. A subsequent successful refetch with `as_of: 2026-12-06` fetched both ranges from `2026-11-07` through `2026-12-06`.

## Command results

Ran from `frontend/` with Node `v26.14.0`, npm `11.21.3`, and Vitest `3.2.7`.

| Revision | Command | Observed result |
| --- | --- | --- |
| `8637087` | `npm ci` | Exit 0. Added 504 packages, audited 511. npm reported three vulnerabilities (one moderate and two critical) and three install-script warnings. |
| `8637087` | `npm run lint` | Exit 0. `eslint .` emitted no diagnostics. |
| `8637087` | `npm run typecheck` | Exit 0. `tsc -b --noEmit` emitted no diagnostics. |
| `8637087` | `npx vitest run` | Exit 0. `Test Files  15 passed (15)`, `Tests  182 passed (182)`, duration 5.31 s. |
| `8637087` | `TZ=Pacific/Kiritimati npx vitest run src/pages/__tests__/History.test.tsx --reporter=verbose` | Exit 0. `Test Files  1 passed (1)`, `Tests  11 passed (11)`, duration 4.90 s. |
| `b3d0082` with the round-two History test file | `npx vitest run src/pages/__tests__/History.test.tsx --reporter=verbose` | Exit 1. `Test Files  1 failed (1)`, `Tests  5 failed \| 6 passed (11)`, duration 1.88 s. Filtering to the three date behavior tests gave three failures and eight skips. |
| `da803fe` with the round-two History test file | `npx vitest run src/pages/__tests__/History.test.tsx -t 'does not wait forever' --reporter=verbose` | Exit 1. One failed, ten skipped. `Unable to find an element by: [data-testid="xp-chart"]` at line 172. |
| `8637087` scratch copy with a 5,000 ms deadline | Same stalled-request test | Exit 0. One passed, ten skipped. The test took 5,501 ms. |
| `8637087` scratch copy | `npx vitest run src/pages/__tests__/HistoryReviewProbe.test.tsx --reporter=verbose` | Exit 0. Three probes passed in one file, duration 1.25 s. |

Vitest emitted Node's experimental `localStorage` warning. The scratch copies shared the installed dependencies. The baseline comparisons used the round-two test file.

The three targeted failures against main were the fast path (the matched `Average` element was gone by the assertion at line 123), the early-error path (line 146), and the stalled-request path (line 170). In the latter two cases, main had already sent both range requests with `end=2026-12-06` while the character was pending. The full History run also reproduced the round-one failures in the metric-kind and empty-state tests at lines 201 and 209.
