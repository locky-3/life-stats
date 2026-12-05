# 0011 — Engine numeric range and `!=` semantics

**Context.** Round-2 Codex review of ws-engine (finding 5) showed edge cases at extreme values: `per: 1e-308`,
level > 1000 at growth 1, per-level costs > 10^15, and `!=` borrowing the `==` tolerance. Most of these are far
outside any realistic rules file; chasing exact semantics for all floats costs complexity for no user value.

**Decision (CONTRACTS §7.1 items 9–10 amended):**
- XP floor is exact (no tolerance) — this IS a real defect and must be fixed.
- `!=` is defined as `not ==` (shares the tolerance); `<`/`>` strict. Current behaviour is correct.
- Supported range: `per` ≥ 1e-6 (validation error below), XP per rule per day clamped at 10^12, level capped at
  1000 (cap shows 0/0 progress), per-level cost exact up to 10^15 and clamped above. Within the range, formulas
  are exact. Document in the cookbook.
Only the exact-floor and the level-cap presentation need code changes in ws-engine fix round 2.
