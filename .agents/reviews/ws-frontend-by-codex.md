# Review of ws-frontend by Codex

## Round 1

At `a2f7a85` I requested fixes for phone overflow, delayed 503 feedback, connector docs and push examples, event paging, valid YAML being blocked, and simulated upload code shipping in production. The orchestrator also required Decision 0006 history effect kinds.

## Round 2

Reviewed `feat/ws-frontend` at `d5eba251e19806b5e4bb6a96b4802e485290d912`. The merge-base diff contains only owned frontend paths and permitted review, report and proposal files. CONTRACTS.md, the Python contracts and schemas, and the shared TypeScript types match `main`.

### Checks

| Check | Result |
| --- | --- |
| `npm ci` | Passed using the committed lockfile. npm reported deprecation and install-script notices and three dev dependency advisories. |
| `npm run lint`, `npm run typecheck`, `npm run format:check` | Passed. |
| `npm test -- --run` | 152 passed in 15 files. Node emitted experimental `localStorage` warnings. |
| `npm run build` and standalone bundle check | Passed with mock mode off. All six production JS chunks passed the mock marker checks. Rollup's emitted module lists contained zero `src/mocks` and zero `node_modules/yaml` modules. The corresponding mock build contained both, including 68 modules from the `yaml` package. |
| `npm run build:mock` and standalone mock bundle check | Passed with `VITE_DOCS_BASE_URL` set to a test origin. The positive control found the mock markers in the eight-chunk build. |
| `npm run test:layout` | Passed. All eight routes fit at 360, 390, 768, 1024 and 1360 CSS px, including the connectors with run tables open. The mock Apple Health upload reached 100% and showed the import result. |
| `gitleaks detect --no-banner --redact` | 278 commits scanned with zero leaks. |
| `npm audit --omit=dev` | Zero production advisories. |

### Findings

#### Major

1. **The startup 503 notice disappears during each poll.** `frontend/src/pages/CharacterSheet.tsx:98`, `frontend/src/api/hooks.ts:63`, `frontend/src/pages/__tests__/CharacterSheet.test.tsx:143`. With the production build served by the real `main` backend (`cb3d1be`, via `uv run --locked statquest` from an isolated export), the first `/character` request returned 503 at 83 ms and the UI showed the server detail and five-second retry cadence at 94 ms. I held only the second response for 650 ms while preserving the backend's 503 body. During the pending poll the engine notice was absent and the page announced “Loading character…”. The 503 notice returned when the response arrived. With no cached data, TanStack resets the query to pending and clears the error when the refetch starts. The current component test settles the response before asserting that the notice is present, leaving the in-flight status untested. Keep the error visible during that request and test the state before releasing the retry response.
2. **A valid manual entry can break the mock event list.** `frontend/src/mocks/handlers.ts:190`, `frontend/src/mocks/handlers.ts:232`, `frontend/src/mocks/eventCursor.ts:31`. Posting `{"kind":"mood","value":4,"ts":"2026-01-01T10:00:00"}` to `/manual-entries` on the real UTC backend returned 201 with `ts` normalized to `2026-01-01T10:00:00Z`. The mock also returned 201 but stored the timestamp verbatim. Its next `GET /events?source=manual&limit=1` threw in `eventKey` before it could return a page. Normalize supported entry timestamps at ingestion and reject invalid timestamps before inserting them.
3. **The mock can reject a cursor it emitted for a valid event ID.** `frontend/src/mocks/eventCursor.ts:38`, `frontend/src/mocks/eventCursor.ts:79`. With a 129-emoji ID on the first row and `limit=1`, the mock returned a cursor from page one, then returned 400 when that cursor was used on page two. Python's decoder accepts the same 129-code-point ID under the 256-character contract, whereas JavaScript's `id.length` counts 258 UTF-16 units. The same UTF-16 assumption changes tie order. At identical timestamp and source, DuckDB sorts U+1F600 before U+E000 in descending order and the mock returns them in reverse. Use the backend's ID length and binary ordering semantics and test the exact IDs returned across those page boundaries.

### Other verification

- Connector links resolve against the exact repository's default docs base. All nine targets exist in `main`. I exercised the `VITE_DOCS_BASE_URL` override with a base path and confirmed it resolves the Manual and Apple Health docs beneath that path. The generated examples were accepted by the real Manual and Apple Health handlers in the `main` export, which includes the Apple Health implementation from `feat/ws-connectors-b`. The example bodies produced one mood event and one steps event, respectively. Manual also succeeded through the real authenticated push endpoint.
- The mock paging tests assert exact identities over multiple page sizes, exclusive `before` across equivalent offsets, microseconds, ties on source and ID, and stability after a newer insertion. The scenarios above extend that coverage to actual entry ingestion and the full event ID range.
- The Rules component test sends the exact quoted-version YAML to both `POST /rules/validate` and `PUT /rules`. It asserts successful validation and persistence in the mock server. Tab-indented YAML reaches the server and its reported line appears in the editor. The `main` engine stub limited the live backend check to its unavailable response.
- Decision 0006 is implemented in the mock history and timeline. The test uses effects absent from today's active list, verifies both kinds and checks their accessible labels. The fixture test requires one kind per effect ID.
- Decision 0004 explicitly calls for `current + (active_today ? 1 : 0)`. Section 7.1 item 4 gives `current` through yesterday and reports separately whether the requested day qualifies, so the display counts the requested day exactly once. The test covers both states. Decision 0011's zero next-level cost displays “Max level” and suppresses the level-1001 target. Native history radios respond to arrow keys and manual entry rejects the Warsaw spring-forward gap.
- Reviewed the changed assertions and ran all six page suites. The old length-only paging test has stronger identity coverage, the mock progress test moved alongside the mock uploader with XHR tested independently, and obsolete client-side YAML validation assertions were replaced with request and error-display assertions. No tests were skipped or weakened. The review found no new raw HTML sink, secret input, runtime CDN load or external font request.

VERDICT: REQUEST_CHANGES
1. Keep the engine 503 notice and an accurate retry status visible during the first in-flight poll, with a production-client test that holds the response pending.
2. Normalize valid manual-entry timestamps before storing them in the mock and reject invalid timestamps without breaking subsequent event queries.
3. Make the mock event cursor round-trip every valid ID and match DuckDB's tie ordering for Unicode IDs.
