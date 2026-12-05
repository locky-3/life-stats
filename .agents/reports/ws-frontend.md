# Report: ws-frontend (React UI)

Branch `feat/ws-frontend`, rebased onto local `main` at `527871a` (see Deviations). Builder: Claude Opus 5.5.
Only `frontend/**` and `.agents/{reports,proposals}/ws-frontend*` were changed; `frontend/src/api/types.ts` is untouched.

## What was done (by module)

| Area | Files | Notes |
|---|---|---|
| Tooling | `package.json`, `vite.config.ts`, `tsconfig*.json`, `eslint.config.js`, `.prettierrc.json` | Vite 7, React 19, TS 5.9 strict (`noUncheckedIndexedAccess` too), Tailwind 4 via `@tailwindcss/vite`. Dev **and preview** proxy `/api` → `http://127.0.0.1:8000`. All required scripts (`dev`, `build`, `preview`, `lint`, `typecheck`, `test`, `format`) plus `dev:mock`, `build:mock`, `format:check`, `screenshots`. |
| API client | `src/api/client.ts` | `request<T>()` over a swappable transport. Every non-2xx becomes `ApiError implements ErrorResponse` (`status`, `detail`, `errors`, `isNotReady` for 503, `isNetworkError` for status 0). It also flattens FastAPI `{detail:[{loc,msg}]}` and `RulesValidation`-shaped 422 bodies. `uploadFile()` uses XHR for real upload progress. One typed function per §4 route. |
| Query layer | `src/api/hooks.ts` | TanStack Query hooks. Retry policy: 503 retried every 3 s (≤ 20×), network errors once, other 4xx/5xx never. Mutations (sync, manual entry, delete, upload, rules save, recompute) invalidate the game queries. |
| Mock API | `src/mocks/*` | `fixtures.ts` generates ~400 days of seeded metrics and runs a miniature rules engine (stats with window means, buffs/debuffs, XP, levels, quests, streaks, achievements), so every view is consistent. It follows §7.1 and decision 0005 (incomplete-day skip with renormalised weights, streak `current` through yesterday). `handlers.ts` holds MSW handlers for **every** §4 route over in-memory state (manual entries, syncs, rules save, events cursor). `browser.ts` runs those handlers in-process through `msw.getResponse` as the client transport, with no service worker, so mock mode works in `dev`, `preview` and any static server. The production build contains no mock code (verified). |
| Utils | `src/lib/*` | Formatting (numbers, compact, minutes "5h 10m", durations, metric-aware values, multipliers, deltas, dates without tz drift, relative time, datetime-local ↔ ISO with offset), manual-entry validation, rules precheck (empty, tabs, size cap, missing `version`), curl example, rules-error → CodeMirror diagnostics, `useReducedMotion`. |
| Components | `src/components/*` | Hex level badge with glow, shimmering XP bar, stat cards (API colour, base-value marker, ×multiplier chips, 7-day delta, stat level + stat-XP bar), effect cards, quest rows, achievement cards, connector cards, manual-entry form, CodeMirror 6 YAML editor (custom theme, lint gutter, Mod-S saves), loading/empty/error/503 panels, copy buttons, inline SVG icon set. |
| Pages | `src/pages/*` | `/` sheet, `/stats/:statId` breakdown ("why is my X?": the formula spelled out, inputs table with contribution bars, explanation bullets, modifiers, 30-day sparkline with modifier days shaded), `/history` (7/30/90/365 radio group, stat lines in API colours, buff/debuff day timeline, XP bars + level line, metrics explorer with kind and aggregate pickers), `/quests` (progress summary, quest grid, achievements grid with filters), `/connectors` (cards per CONTRACTS §8 list, Apple Health upload with progress, manual entry + recent entries with delete, recompute button), `/rules` (validate, save → recompute feedback, reset, dirty chip, beforeunload guard), 404. History and Rules are lazy chunks. |
| Design | `src/styles/index.css` | Dark-fantasy theme: void/violet surfaces, gilded panel corners, Cinzel headings, Inter body, JetBrains Mono numbers (all `@fontsource`, bundled). Micro-animations: bar fill, badge pop + glow, card rise, XP shimmer. All of them, including Recharts' JS animations, are disabled under `prefers-reduced-motion`. |
| Accessibility | (throughout) | Skip link, visible gold focus ring, labelled nav landmarks, `progressbar` + `aria-valuetext` on every bar, charts as `role="img"` with text summaries, table captions, `aria-invalid`/`aria-describedby` on form errors, `role=alert/status` live feedback, radio-group semantics on the range picker, `aria-pressed` on filters. Text colours were chosen for ≥ AA on the dark surfaces (body #efe9f7 and muted #a99fbd on #1a1624). Responsive from 360 px (a single `<nav>` becomes a bottom tab bar) to desktop. |
| Privacy | — | No CDN, analytics or external fonts. Secrets are never requested: config fields show `is_set` ✓/✗, the env var name and a copy button, with `.env` guidance; the curl example uses `$STATQUEST_WEBHOOK_TOKEN`. A test asserts that no password inputs exist. |
| Screenshots | `frontend/docs/screenshots/*.png`, `scripts/screenshots.mjs` | Desktop: character-sheet, stat-breakdown, history, quests, connectors, rules. Mobile (390 px): character-sheet, connectors. Captured from `build:mock` + `vite preview` with Playwright Chromium. |

All `data-testid`s from CONTRACTS §8 are present: `character-name`, `character-level`, `xp-bar`, `stat-card-<ID>`,
`stat-value-<ID>`, `buff-<id>`, `quest-<id>`, `achievement-<id>`, `connector-<id>`, `connector-sync-<id>` (PULL
connectors only), `manual-entry-form`, `manual-entry-submit`, `rules-editor`, `rules-save`, `history-chart`,
`nav-{sheet,history,quests,connectors,rules}`, `demo-badge`. Notes for e2e:
- `character-level` and `stat-value-<ID>` contain only the number (rounded for stats).
- `rules-editor` wraps the CodeMirror editor; type into `.cm-content` inside it.
- `rules-save` stays disabled until the text differs from what was loaded.
- `quest-<id>` and `achievement-<id>` appear on both `/` (preview) and `/quests`.

## How to run / test

```bash
cd frontend
npm ci
npm run dev                 # against a backend on :8000
npm run dev:mock            # no backend: fixtures
npm run lint && npm run typecheck && npm test -- --run && npm run build
npm run build:mock && npx playwright install chromium && npm run screenshots
```

Tests (118, vitest + Testing Library + `msw/node`): every page in mock mode (key data and testids, interactions,
empty/error/404/503 states, sync 409, 422 mapping, upload, manual entry validation and submit, delete, rules
validate/save/reset/invalid with gutter markers); API client (URL building, `ErrorResponse` mapping incl. FastAPI and
text bodies, network errors, 204, path encoding, retry policy, XHR upload with progress/errors/abort via a fake XHR,
mock-transport upload); fixtures (determinism, ranges, contribution sums, §7.1 streak/incomplete-day semantics, events
cursor, no secrets); formatting; validation; components. Fixtures are typed against `types.ts`, so `tsc` checks them.

## Deviations from the brief or contract

1. **Rebased onto updated `main`.** `main` gained contract changes while I worked (decisions 0003–0005: `EventsPage.next_cursor`,
   §7.1 semantics). I rebased `feat/ws-frontend` onto local `main` (no merge, nothing pushed, `main` untouched) so the
   branch compiles against the current `types.ts`. Then I added `cursor` to `api.events` and made the mock follow §7.1/0005.
2. **Mock mode uses an in-process transport instead of an MSW service worker.** It uses the same MSW handlers, has no
   `mockServiceWorker.js`, and works in `preview`/static hosting. It is enabled by the build-time `VITE_MOCK_API=1`
   (`npm run build:mock && npm run preview` for screenshots).
3. **Apple Health upload in component tests** stubs `api.importAppleHealth`. jsdom's `FormData`/XHR and Node's fetch/MSW
   live in different realms, so multipart bodies don't survive. The real XHR path is covered by unit tests with a fake XHR.
4. **Docs links:** `docs_url` is a repo-relative path (`docs/connectors/<id>.md`) that the backend doesn't serve, so it is
   shown as a path. Values starting with `http(s)://` become external links.

## Dependencies added (all in `frontend/`)

Runtime: `react`, `react-dom` 19, `react-router` 7, `@tanstack/react-query` 5, `recharts` 3, `codemirror` 6,
`@codemirror/{lang-yaml,state,view,language,lint}`, `@lezer/highlight`, `@fontsource/cinzel`,
`@fontsource-variable/inter`, `@fontsource/jetbrains-mono`.
Dev: `vite` 7, `@vitejs/plugin-react` 5, `typescript` ~5.9, `@types/{react,react-dom}` 19, `@types/node` 22,
`tailwindcss` 4, `@tailwindcss/vite` 4, `vitest` 3, `jsdom` 26, `@testing-library/{react,dom,user-event,jest-dom}`,
`msw` 2, `eslint` 9, `@eslint/js`, `typescript-eslint` 8, `eslint-plugin-{react-hooks,react-refresh,jsx-a11y}`,
`globals`, `prettier` 3, `playwright` 1 (screenshots only; the browser binary is installed separately, not on `npm ci`).
Versions were pinned to majors known to support Node 22 (CI) as well as Node 26 (local).

## Proposals filed

- `.agents/proposals/ws-frontend-buff-kinds-in-history.md`: `HistoryDay.buffs` only has ids, so the history timeline
  can't tell buff from debuff (or show names) for effects that aren't active today without one `/buffs?day=` call per day.
  It proposes `GET /buffs/catalog` (preferred) or `HistoryDay.buff_kinds`. Current workaround: known kinds from today's
  character, others shown in neutral gold with a humanised id.

## Known gaps / open issues

- Not verified against the real backend (being built in parallel). The client follows §4 exactly; e2e (ws-devops-docs)
  should confirm the 422 body shape for `PUT /rules` (both `ErrorResponse` and `RulesValidation` bodies are handled).
- The breakdown page shows **today** only (the API supports `?day=`; a day picker would be a small addition).
- The XP chart's level axis is flat when the level doesn't change in the range (correct, just not exciting).
- `npm` 11 warns that the `esbuild`/`msw` install scripts are "not yet covered by allowScripts". Builds work regardless
  (esbuild ships its binary as an optional dependency); CI's npm 10 runs scripts normally.
- Recent sync runs are fetched lazily when the "Recent runs" disclosure is opened; there is no live polling of a run
  started with "Sync now" beyond the 30 s connectors refetch.

## Final green check (rebased branch, after `npm ci`)

```
npm run lint            → eslint .: 0 errors, 0 warnings
npm run typecheck       → tsc -b --noEmit: ok
npm test -- --run       → Test Files 12 passed (12) · Tests 118 passed (118)
npm run build           → tsc -b && vite build: ✓ built (no mock code, no CDN references in dist/)
npx prettier --check .  → All matched files use Prettier code style!
gitleaks detect --no-banner --redact (repo root) → 53 commits scanned, no leaks found
```

## Fix round 1 (after the Codex and orchestrator reviews)

Rebased onto `main` (now including decisions 0006, 0009–0011 and the ws-connectors-a merge). Contract files are
byte-identical to `main` (`git diff main -- frontend/src/api/types.ts backend CONTRACTS.md` is empty), and the branch
changes only `frontend/**` and `.agents/{reports,proposals,reviews}/ws-frontend*`.

| # | Finding | Fix | Tests |
|---|---|---|---|
| 1 | Overflow at 360 px (connectors 601 px, breakdown 570 px, quests 384 px) | Single-column grids get a shrinkable track (`grid-cols-1` = `minmax(0,1fr)`), `Panel`/connector cards are `min-w-0`, so the inputs table and curl blocks scroll **inside** their panels. Panel headers wrap (achievement filter). The check also found that the inline nav overflowed at 768 px, so it now starts at `lg`. | `npm run test:layout` (new, `scripts/layout-check.mjs`): headless Chromium against the mock build measures `scrollWidth` of every route (8 routes, connectors with all "Recent runs" tables open) at 360/390/768/1024/1360 px and lists offending elements on failure. Before the fix it reported 570/910/384/815 px; it now passes everywhere. |
| 2 | Engine 503 shown after ~60 s, misleading "will retry" text | 503 is no longer retried inside the query, so the first one renders at once. A `refetchInterval` installed by `createQueryClient` polls while a query's last result is a 503: every 5 s for the first 12 errors, then every 30 s, with no limit. The notice shows the server's `detail` and a live status ("Retrying automatically every 5 s." / "Checking again now…"), derived from the same function that schedules the polls (`queryErrorProps`). Health and connectors keep their 60 s and 30 s intervals otherwise. | Page tests now use the **production** query client (the `retry: false` option was removed). The CharacterSheet test returns the real backend body, asserts the notice appears after one call, advances fake timers to see the 5 s polls, then recovers and stops polling. `hooks.test.ts` covers the policy. Against the real backend from `main` (`uv run statquest`, engine not wired), the notice appeared after **99 ms** in a production preview build, with `/character` 503s at 77, 5086 and 10097 ms. |
| 3 | Docs as plain text; webhook payload copied to Apple Health and Manual | `docsHref()` resolves repo-relative `docs_url` against `VITE_DOCS_BASE_URL` (build-time; default `https://github.com/locky-3/life-stats/blob/main/`, the same URL as the image's `org.opencontainers.image.source`). It accepts http(s) as is and drops other schemes, `..`, absolute and empty segments. Per-connector bodies: webhook `{"events":[…]}`, manual one `ManualEntryIn`, Apple Health `{"samples":[{type,value,start,end}]}` with offset timestamps (checked against `apple_health._read_shortcut` and `manual.handle_push` on the connector branches). Unknown push connectors get `--data-binary @payload.json` instead of a guessed body. The mock `manual` connector now has a `push_url`, like `core/registry.py`. | Unit tests parse each example and check its shape. A page test checks the three cards' bodies and that every card has an `https://…/docs/connectors/<id>.md` link with `noopener`. Unsafe docs paths are rejected. |
| 4 | Mock paging ignores `before`, string-sorts, offset cursor | `src/mocks/eventCursor.ts` mirrors `core/storage.py`: order by (instant in µs, source, id) desc. `next_cursor` is urlsafe base64 of `[ts, source, id]`, and the cursor and `before` are exclusive. Inputs are validated (400 bad cursor, 422 naive `before` or limit outside 1–500). | `eventCursor.test.ts` asserts exact item **identities** across pages for limits 1–4, with equal instants in different offsets, ties on source and id, sub-ms ordering and string≠time order. It also covers a new event inserted between pages (page two unchanged), exclusive `before` in three spellings, `before`+cursor+source together, and the error cases. |
| 5 | Regex precheck blocked valid YAML | The client blocks only empty text and the 200,000 code point cap (pydantic `max_length`). Everything else goes to `/rules/validate` / `PUT /rules`. The mock validator now parses real YAML (`yaml` package, mock-only) and reports line-numbered errors (syntax, duplicate keys, unknown top-level keys, version, target/multiplier ≤ 0). | Rules page test: `"version": 1` validates (POST) and saves (PUT), and both request bodies are asserted. Tab-indented YAML reaches the server and its line is reported. Precheck unit tests cover quoted keys, flow style and tabs in scalars. Mock validator tests are included. |
| 6 | Fake progress and mock branch in the production bundle | `uploadFile` always uses XHR (`xhrUpload`). Mock mode installs `mockUpload` (simulated ticks) via `setUploader` from `mocks/browser.ts`, which only the `VITE_MOCK_API` build imports. `npm run build` now runs `scripts/check-bundle.mjs`, which fails if the tick array, mock banner, mock 404 text or MSW strings are in `dist`. `build:mock` asserts they are present, as a control. | Client test: a custom transport never bypasses XHR. Mock test: ticks, then a POST through the transport. `test:layout` uploads a file in the mock preview and checks the progress bar reaches 100% and "Imported N events" appears. |
| 7 | Decision 0006 | Fixtures fill `buff_kinds` for every id in `buffs`. The history timeline colours each day from `buff_kinds` (▲ buff green / ▼ debuff red, buffs listed first). The neutral-gold fallback is gone; a muted "Effect" only appears if the API ever omits a kind. The breakdown chart shading uses `buff_kinds` too. | History test with effects that are **not** active today (so the kind can only come from `buff_kinds`): row and cell kinds, colours, accessible name, ordering. Fixture invariant: `buff_kinds` keys == `buffs`. |

Minors also addressed: the History range picker uses native radios (arrow keys, one Tab stop; test). Manual entry
rejects wall times skipped by DST and explains why (tests run in `Europe/Warsaw`). Streaks display
`current + (active_today ? 1 : 0)` with "today ✓" / "today: not met" wording (orchestrator minor; decision 0004; test).
A max-level display covers `xp_for_next_level = 0` (decision 0011; test). Not addressed: the Vitest dev-only audit
advisories (a major test-runner upgrade felt out of scope for a fix round; `npm audit --omit=dev` reports 0).

**Dependency added:** `yaml@^2.9.1` (dependencies; imported only by the mock layer, so it is tree-shaken from the
production build, which the bundle check confirms).

**Screenshots** were regenerated (`npm run build:mock && npm run screenshots`). Visible changes: the history
timeline colours, connector cards (docs buttons, push examples), and the tab bar now extends to 1023 px.

### Final check run (fix round 1)
```
npm run lint            → clean
npm run typecheck       → clean
npm run format:check    → All matched files use Prettier code style!
npm test -- --run       → Test Files 15 passed (15), Tests 152 passed (152)
npm run build           → built; check-bundle: production bundle is free of mock code (6 JS files).
npm run build:mock      → check-bundle: mock build contains the mock layer (8 JS files).
npm run test:layout     → layout: no horizontal overflow on any route; mock upload works.
gitleaks detect --no-banner --redact → no leaks found
npm audit --omit=dev    → found 0 vulnerabilities
```

## Fix round 2 (Codex round-2 review)

Rebased onto `main` at `193d263` (ws-connectors-b, decisions 0011 and 0012). CONTRACTS.md, the Python contracts and
schemas, and `frontend/src/api/types.ts` are identical to `main`. Decision 0012 (demo cleanup at startup) needs no
frontend change.

| # | Finding | Fix | Test (reviewer's scenario) |
| --- | --- | --- | --- |
| 1 | 503 notice disappears while a poll is in flight | TanStack resets a data-less query to `pending` and clears `error` when it refetches (`fetchState` in query-core). `createQueryClient` now installs a `QueryCache` whose `onError`/`onSuccess` remember each query's last fetch error until a fetch succeeds. Every API hook goes through `useApiQuery`, which, while such a query is pending again, reports `isError` with that error (`isFetching` stays true). The `ErrorPanel` keeps the server's detail and reads "Checking again now…", then shows the 5 s schedule again when the retry also returns 503. The first request of a query that has never failed still shows the skeleton. This is global, so History, Quests, Breakdown, Rules and Connectors get the same behaviour. | `CharacterSheet.test.tsx` uses the production client (`renderRoute`). The first `/character` returns the backend's 503 body. The test advances to the 5 s poll and **holds the second response pending**, then asserts the notice text, "Checking again now…", and no "Loading character…" or busy status. It releases another 503 and asserts "Retrying automatically every 5 s." again. This test fails on the previous `hooks.ts`. A second test checks that a never-failed first load still shows the skeleton. The existing 503 recovery test still passes. |
| 2 | Offset-free manual entry breaks `GET /events` | `POST /manual-entries` in the mock now parses `ts`/`end_ts` as the backend does (checked against pydantic and `manual._localize` on `main`). Offset-free date-times, bare dates (midnight) and `"YYYY-MM-DD HH:MM"` are wall time in the mock's timezone (the one `/health` reports). Offsets with or without a colon, `z`, and Unix numbers (seconds, or milliseconds above 2e10) are also accepted. The mock stores the UTC instant at µs precision (`…Z`), so `GET /events` cannot meet an unparseable stored ts. Anything else (wrong shape, Feb 30, 24:00, offset ≥ 24 h, non-string/number) returns 422 `ts: Input should be a valid datetime` and nothing is stored. `end_ts < ts` returns 422 as in the connector. | `eventCursor.test.ts` "mock POST /manual-entries timestamps": the reviewer's exact body `{"kind":"mood","value":4,"ts":"2026-01-01T10:00:00"}` returns 201 with an offset ts, and `GET /events?source=manual&limit=1` returns 200 with it. Further tests cover offset to UTC with microseconds kept, the other accepted forms, six invalid inputs (422, nothing stored, `GET /events` still 200), and invalid or earlier `end_ts`. The suite also passes under `TZ=Europe/Warsaw` and `TZ=America/St_Johns`. |
| 3 | Cursor rejects a 129-emoji id; Unicode tie order differs from DuckDB | `decodeEventCursor` counts the id in code points (Python `len`, 1–256) and rejects lone surrogates, which the backend rejects via `event_id.encode()`. `compareKeys` orders `source` and `source_event_id` with `compareText`, which compares by code point. That is the UTF-8 byte order DuckDB uses for VARCHAR. JavaScript's `<` compares UTF-16 units and put U+E000…U+FFFF above astral characters. | Exact ids across page boundaries (limits 1, 2, 4) at one instant and source, inserted in reverse: `U+F0000 x`, 129×U+1F600, U+FFFD, U+E000, `é`, `z`. The reviewer's case: 129 emoji on page one at `limit=1`, its cursor decodes to that exact id, and page two returns 200 with U+E000. `compareText` agrees with a byte-wise UTF-8 comparison on every pair from a 13-string sample. The test also asserts that JavaScript's native `<` disagrees on U+1F600 vs U+E000. Limits: 256 emoji accepted, 257 rejected, empty rejected, escaped lone surrogate rejected. |

No existing test was changed or weakened; 20 tests were added (152 → 172).

### Final check run (fix round 2)
```
npm run lint            → clean
npm run typecheck       → clean
npm run format:check    → All matched files use Prettier code style!
npm test -- --run       → Test Files 15 passed (15), Tests 172 passed (172)
npm run build           → built; check-bundle: production bundle is free of mock code (6 JS files).
npm run build:mock      → check-bundle: mock build contains the mock layer (8 JS files).
npm run test:layout     → layout: no horizontal overflow on any route; mock upload works.
gitleaks detect --no-banner --redact → no leaks found
```
