import type { HistoryDay } from "../api/types";

export type EffectKind = "buff" | "debuff";

/** Kind of an effect over a range, from `HistoryDay.buff_kinds` (decision 0006); the latest day wins. */
export function effectKind(days: HistoryDay[], id: string): EffectKind | null {
  for (let i = days.length - 1; i >= 0; i--) {
    const kind = days[i]!.buff_kinds?.[id];
    if (kind) return kind;
  }
  return null;
}

const RANK: Record<string, number> = { buff: 0, debuff: 1 };

/** Effects seen in a range, buffs first, then debuffs, each by number of active days. */
export function effectRows(days: HistoryDay[]): { id: string; count: number; kind: EffectKind | null }[] {
  const counts = new Map<string, number>();
  for (const d of days) for (const b of d.buffs) counts.set(b, (counts.get(b) ?? 0) + 1);
  return [...counts.entries()]
    .map(([id, count]) => ({ id, count, kind: effectKind(days, id) }))
    .sort((a, b) => (RANK[a.kind ?? ""] ?? 2) - (RANK[b.kind ?? ""] ?? 2) || b.count - a.count);
}
