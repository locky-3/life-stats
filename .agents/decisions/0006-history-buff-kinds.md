# Decision 0006: buff kinds in history (proposal ws-frontend-buff-kinds-in-history)

Accepted 2026-12-05, **option 2**: `HistoryDay.buff_kinds: dict[str, "buff"|"debuff"]` covering every id in `buffs`.
Additive. Only ws-engine changes (it fills the field), whereas option 1 would have touched core, engine and the GameService
protocol. ws-frontend replaces its neutral-gold fallback in its fix round.
