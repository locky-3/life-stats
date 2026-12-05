# Proposal (ws-frontend): expose buff metadata for past days

## Problem
`HistoryDay.buffs` is a list of buff **ids** only. The History page marks buff/debuff days on a timeline and wants to
colour them green (buff) or red (debuff) and show their display names. The only source of `kind`/`name` is
`Character.active_buffs` (today) or `GET /buffs?day=` (one call per day). For a 365-day range that is up to 365
requests, so the UI currently colours ids that are not active today in a neutral gold and humanises the id
(`well_rested` → "Well rested").

## Proposed change (additive, backwards compatible)
Either of:
1. **Preferred:** `GET /api/v1/buffs/catalog` → `list[BuffDef]` with `{id, name, kind, icon, description}` straight from
   `rules.yaml` (no per-day data). One cached request; also useful for the Rules page and docs.
2. Or extend `HistoryDay` with `buff_kinds: dict[str, "buff" | "debuff"]` (keeps one request per range).

## Impact
- ws-core: one small route (option 1) reading the parsed rules through `GameService`; or none for option 2.
- ws-engine: expose the parsed buff definitions via `GameService` (option 1) or fill `buff_kinds` (option 2).
- ws-frontend: replace the fallback in `src/pages/History.tsx` (`EffectsTimeline` `known` map); about 10 lines.
- Contract files: `schemas.py` + `types.ts` (+ CONTRACTS.md §4 table) updated together by the orchestrator.
