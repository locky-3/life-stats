# Review of ws-frontend by Codex

Reviewed `feat/ws-frontend` at `a2f7a85` on `review/ws-frontend-codex`. Contract and backend baseline was `main` at `6b38dce`. The branch diff stays within the owned frontend paths and the permitted report and proposal paths. The shared TypeScript contract is untouched.

## Check results

| Check | Result |
| --- | --- |
| `npm ci` | Installed from the committed lockfile. npm reported deprecated dependencies, install-script notices, and dev dependency advisories. |
| `npm run lint` and `npm run typecheck` | Passed. |
| `npm test -- --run` | 118 tests passed across 12 files. Node emitted experimental `localStorage` warnings. |
| `npm run build` | Passed. The build omitted MSW and the fixture chunk, but retained simulated upload progress. |
| `gitleaks detect --no-banner --redact` | 111 commits scanned with zero leaks. |
| `npm audit --omit=dev` | Zero production advisories. The full audit reported three affected dev packages, including the Vitest/Tinypool chain. |
| Real backend through Vite | Exported `main` to a scratch directory, ran `uv sync` and `uv run statquest` with scratch data, and started the reviewed frontend with mock mode off. |
| Mock build through Vite Preview | Opened all six routes at 360 CSS px and checked their contract IDs, resource origins, and layout. |

With the real backend, `/api/v1/health` returned 200 (`status: "ok"`, `version: "0.1.0"`, `demo_mode: false`, `timezone: "UTC"`). The desktop footer showed v0.1.0 and the demo badge was absent. The Connectors route populated the manual-entry kind selector from the 18 real metric kinds. It correctly displayed both empty states from `GET /connectors` and `GET /events?source=manual&limit=10`. The `main` snapshot predates the connector packages and rules engine, limiting the real smoke test to core responses and engine failures. All nine connector cards rendered in mock preview.

The real game routes and recompute returned 503 with `{"detail":"The game engine is unavailable","errors":[]}`. The actual browser retried the sheet requests at three-second intervals and eventually displayed the dedicated engine notice.

The six SPA routes and all required §8 test IDs are present, including uppercase stat IDs, per-connector PULL sync IDs, nav IDs and the health-driven demo badge. Inspected the character sheet and breakdown, history and metrics controls, quests and achievements, connector settings and manual entry, and the Rules editor. The API client uses the shared types, the expected paths and query names, and a consistent `ErrorResponse` mapping. The real UI intentionally displays the latest ten manual entries. The API client can forward an opaque `cursor` unchanged, and the mock paging issues are below. The fixed mock world demonstrates the incomplete-day input treatment and through-yesterday streak semantics from §7.1.

Rules text goes into CodeMirror as a document. Rules validation messages, connector errors and other API messages render as text. No app-owned raw HTML sink, secret-value input, analytics, CDN or remote font load was found. All observed page resources were same-origin. Connector settings display env var names and presence indicators, and suppress secret examples. Focus styles, skip navigation, progress labels, chart summaries and reduced-motion handling are present.

The component tests cover all six pages. Form tests exercise request bodies and rejected input, and client tests cover FastAPI errors, 204, path encoding and multipart progress. The suite also covers formatting, and the application typecheck includes the typed fixtures. The 503 and cursor tests miss the production retry lifecycle and page identity respectively, and the Apple Health component test stubs its transport. The README documents both server modes, and the branch includes eight mock screenshots.

## Blocker

None.

## Major

- **The phone layout overflows at the required 360 px width.** With mock data loaded and fonts ready, the document width was 601 px on Connectors, 570 px on the STR breakdown, and 384 px on Quests. The connector grid expands to fit its cards, the inputs table expands its grid column despite the inner scroll wrapper, and the Achievements filter extends past the viewport. This clips content and controls until the user scrolls the page horizontally. `frontend/src/pages/Connectors.tsx:120`, `frontend/src/pages/StatBreakdown.tsx:167`, `frontend/src/pages/StatBreakdown.tsx:187`, `frontend/src/pages/Quests.tsx:95`, `frontend/src/components/Panel.tsx:28`.
- **The engine-unavailable message appears after about a minute.** The first real `/character` 503 kept the sheet at “Loading character…” while all 20 three-second retries ran. The final message promises another automatic retry after the retry budget is exhausted. The component test explicitly disables retries through its helper and therefore renders the notice immediately. Surface the first 503 while background retrying is active and make the exhausted state accurate. `frontend/src/api/hooks.ts:22`, `frontend/src/api/hooks.ts:39`, `frontend/src/pages/CharacterSheet.tsx:111`, `frontend/src/components/QueryState.tsx:54`, `frontend/src/test/utils.tsx:9`, `frontend/src/pages/__tests__/CharacterSheet.test.tsx:75`.
- **Connector documentation and two push examples are unusable.** All shipped mock `docs_url` values use the repo-relative format defined by §2. The card renders those values as plain text, so the brief's docs link is absent. The same generic webhook payload is also copied for every PUSH connector. Apple Health requires `samples` with typed timestamps, and Manual requires a single `ManualEntryIn` object. The examples on those cards are rejected with HTTP 400 once the connectors and token are configured. `frontend/src/components/ConnectorCard.tsx:297`, `frontend/src/components/ConnectorCard.tsx:340`, `frontend/src/lib/connectors.ts:2`, `feat/ws-connectors-b:backend/statquest/connectors/apple_health/__init__.py:237`, `feat/ws-connectors-a:backend/statquest/connectors/manual/__init__.py:29`.
- **Mock event pagination diverges from §4.** The handler ignores `before`, orders by the literal ISO timestamp string alone, and uses an offset as `next_cursor`. A new manual entry ahead of the first page shifts the second page and can return a duplicate. Different offsets representing equal or nearby instants can also sort incorrectly, and tied timestamps lack the specified source and ID order. The cursor test asserts only page lengths, so it would pass if the wrong event appeared on page two. `frontend/src/mocks/handlers.ts:186`, `frontend/src/mocks/fixtures.test.ts:116`.
- **The Rules form blocks valid YAML.** The local precheck requires an unquoted `version:` at the start of a line. Changing the top-level key to `"version": 1` in an otherwise valid document preserves the parsed model but prevents both Validate and Save from reaching the backend. The regex is not a suitable gate for the backend's YAML contract. `frontend/src/lib/validation.ts:88`, `frontend/src/pages/Rules.tsx:75`.
- **Production still ships mock upload behavior.** The fixture import is eliminated, but `dist/assets/index-BVjatHA5.js` retains the timed fake progress ticks `[.15,.4,.7,.95]` and dispatches to the mock transport branch conditionally. The normal app uses XHR, but this code still ships against the review requirement. Keep simulated progress in the mock-only module or gate it so the production bundle removes it. `frontend/src/main.tsx:8`, `frontend/src/api/client.ts:165`.

## Minor

- The History range picker exposes radio semantics without radio keyboard behavior. With 30 days focused, ArrowRight left both focus and selection unchanged, and all four radios were separate Tab stops. Tab plus Enter works. Native radio inputs would provide the expected interaction. `frontend/src/pages/History.tsx:38`.
- A nonexistent DST wall time is silently shifted during manual entry. In Europe/Warsaw, `2026-03-29T02:30` becomes `03:30+02:00`. Reject normalized wall times so the user can correct the entry. `frontend/src/lib/format.ts:163`.
- Vitest and its transitive dependencies triggered dev-only advisories during installation. Keep the runner and any interactive test tooling local and update the test toolchain to patched versions. `frontend/package.json:60`.

## Nit

None.

VERDICT: REQUEST_CHANGES
1. Contain the connector grid, breakdown table and achievement filter at 360 px and check the rendered document width.
2. Show the real engine 503 promptly, keep active retry messaging accurate, and test with the normal retry policy.
3. Provide working connector documentation links and connector-specific push examples for Apple Health and Manual.
4. Make mock event paging honor the exclusive `before` filter and the timestamp/source/event ID cursor, and assert item identities across pages.
5. Let supported YAML syntax reach server validation and save, with coverage for a quoted top-level version key.
6. Remove fake upload progress and mock transport activation from the production bundle while preserving mock preview uploads.
