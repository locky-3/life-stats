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
