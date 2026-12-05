# Statquest frontend

React 19 + Vite 7 + TypeScript (strict) + Tailwind 4 single-page app that turns the `/api/v1` game data into a
dark-fantasy character sheet. It talks **only** to `/api/v1`, using the frozen contract in
[`src/api/types.ts`](src/api/types.ts) (CONTRACTS.md §4, §8). Fonts and icons are bundled locally: no CDN, no
telemetry.

## Scripts

| command                                            | what it does                                                                                                                |
| -------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------- |
| `npm run dev`                                      | dev server on :5173, proxies `/api` → `http://127.0.0.1:8000`                                                               |
| `npm run dev:mock` / `VITE_MOCK_API=1 npm run dev` | dev server with the mock API (no backend needed)                                                                            |
| `npm run build`                                    | type-check (`tsc -b`), build to `dist/`, then `scripts/check-bundle.mjs` fails the build if mock code reached it            |
| `npm run build:mock`                               | build with the mock API baked in (for demos / screenshots)                                                                  |
| `npm run preview`                                  | serve `dist/` (also proxies `/api`)                                                                                         |
| `npm run lint` / `typecheck` / `format`            | eslint, `tsc --noEmit`, prettier                                                                                            |
| `npm test -- --run`                                | vitest + Testing Library, all pages against the mock API                                                                    |
| `npm run test:layout`                              | after `build:mock`: headless Chromium checks every route for horizontal overflow at 360–1360 px and does a mock upload      |
| `npm run screenshots`                              | after `build:mock`: starts `vite preview`, saves PNGs to `docs/screenshots/` (needs `npx playwright install chromium` once) |

## Mock API

`VITE_MOCK_API=1` swaps the API client's transport for an in-process one that runs the MSW handlers in
[`src/mocks/handlers.ts`](src/mocks/handlers.ts). No service worker is registered, so it works with `vite preview`
and any static file server. The fixtures ([`src/mocks/fixtures.ts`](src/mocks/fixtures.ts)) generate ~13 months of
seeded data and run a small version of the rules engine over it, so the sheet, breakdowns, history, quests and
achievements agree with each other. State is in memory: manual entries, syncs and rules edits persist until reload.
The same handlers back the test-suite (`msw/node`). Mock uploads (simulated progress) live in
[`src/mocks/browser.ts`](src/mocks/browser.ts); the production client always uploads with XHR.

Connector `docs_url` values are repo-relative (CONTRACTS §2). The UI links them under `VITE_DOCS_BASE_URL`
(build-time, default `https://github.com/locky-3/life-stats/blob/main/`); set it to your own mirror if needed.

## Layout

```
src/api/        client.ts (fetch + ApiError + XHR upload), hooks.ts (TanStack Query), types.ts (contract, do not edit)
src/pages/      CharacterSheet, StatBreakdown, History (lazy, Recharts), Quests, Connectors, Rules (lazy, CodeMirror 6)
src/components/ game widgets (level badge, XP bar, stat/effect/quest/achievement/connector cards), forms, layout
src/lib/        formatting, validation, small helpers (pure, unit-tested)
src/mocks/      fixtures + MSW handlers + browser transport
src/test/       vitest setup, MSW server, render helpers
```

## Accessibility

Keyboard reachable everywhere with visible gold focus rings and a skip link; every bar is a `progressbar` with
`aria-valuetext`; charts are `role="img"` with a text summary; motion (CSS and Recharts) is disabled under
`prefers-reduced-motion`; colour pairs were chosen for ≥ AA contrast on the dark surfaces. Layout works from 360 px
(bottom tab bar) to desktop.
