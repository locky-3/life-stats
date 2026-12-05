# Brief: ws-frontend (React UI)

Read `.agents/tasks/_RULES.md` first. Branch: `feat/ws-frontend`.

## Goal
A **polished, game-like character-sheet UI** for Statquest that talks only to `/api/v1` using the types in
`frontend/src/api/types.ts` (a contract you must not edit). The backend is built in parallel, so ship a mock API mode
with realistic fixtures. Follow CONTRACTS.md §4 and §8 exactly, especially routes and `data-testid`s.

## Owned paths
`frontend/**` except `frontend/src/api/types.ts`.

## Stack
React + Vite + TypeScript (strict) + Tailwind. Suggested: react-router, TanStack Query, Recharts (or a similar
lightweight chart lib), CodeMirror 6 with YAML mode for the rules editor, vitest + Testing Library (+ MSW for the mock API).
Fonts and icons are **bundled locally** (e.g. `@fontsource/*`, inline SVG). No external CDN calls at runtime
(privacy/local-first).

## Required npm scripts
`dev`, `build`, `preview`, `lint` (eslint), `typecheck` (`tsc --noEmit`), `test` (vitest; `npm test -- --run`
must work), `format` (prettier). Commit `package-lock.json`. Vite dev proxy: `/api` → `http://127.0.0.1:8000`.
`VITE_MOCK_API=1 npm run dev` serves fixtures (MSW in the browser or a fetch layer). Mock mode must also work
in `npm run preview` for screenshots.

## Pages (CONTRACTS §8)
1. **Character sheet `/`**: name, title, level badge, XP bar (into/next), today's XP, five stat cards
   (value 0–100, base vs modified, buff/debuff chips with ×multiplier, 7-day delta, stat level), active buffs/debuffs
   with reasons, streaks, today's quests preview, recent achievements. Clicking a stat goes to its breakdown.
   Show `demo-badge` when `health.demo_mode`.
2. **Stat breakdown `/stats/:statId`**: answers "why is my VIT low?": the inputs table (raw vs target, score,
   contribution bars), modifiers, the explanation bullets, and a mini history of that stat.
3. **History `/history`**: range picker (7/30/90/365 days), stats line chart, XP/level chart, buff days marked,
   a daily metrics explorer (pick a metric kind).
4. **Quests `/quests`**: today's quests with progress bars; the achievements grid (locked/unlocked, progress).
5. **Connectors `/connectors`**: a card per connector: status, last sync, events total, last error, modes, config
   fields with is_set ✓/✗ and their env var names (with copy buttons; explain that keys go in `.env`; never ask for
   secret values in the UI), a "Sync now" button (PULL), the push URL and a curl example (PUSH), an Apple Health upload
   (`/connectors/apple_health/import` multipart with a progress bar), recent runs, docs link, and the manual entry form
   (kind select from `/metric-kinds`, value, unit, time, note).
6. **Rules `/rules`**: YAML editor, validate (shows errors), save (→ PUT; recompute feedback), reset to the loaded text.

## Design
Make it look like a real game UI, not a generic admin template: a cohesive theme (e.g. dark fantasy/parchment or
neon-retro, your call, but consistent), stat colours from the API (`color`), satisfying micro-animations (XP bar fill,
level badge), good typography. It must stay accessible: contrast ≥ AA, keyboard navigation, focus styles,
`prefers-reduced-motion`, aria labels on charts/bars. Responsive from 360 px phone width to desktop. Handle
loading/empty/error states everywhere (including 503 "engine not ready").

## Tests (required)
Component tests for every page in mock mode (renders key data + testids), API client tests (errors map to
`ErrorResponse`), form validation (manual entry, rules editor), formatting utils (durations, numbers).
Fixtures must type-check against `types.ts`.

## Definition of done
All pages, `npm run lint && npm run typecheck && npm test -- --run && npm run build` green, gitleaks clean, a few
screenshots of mock mode saved under `frontend/docs/screenshots/` (Playwright or any headless browser you install
locally as a devDependency is fine), report written.
