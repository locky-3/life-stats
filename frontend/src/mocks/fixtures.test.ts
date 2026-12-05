import { describe, expect, it, vi } from "vitest";
import type { Achievement, Character, ConnectorInfo, HistoryDay, Quest, StatBreakdown } from "../api/types";
import {
  achievementsView,
  breakdownView,
  buildWorld,
  characterView,
  dailyMetricsView,
  historyView,
  initialConnectors,
  questsView,
  STAT_DEFS,
} from "./fixtures";
import { disableMockApi, enableMockApi, MOCK_UPLOAD_TICKS, mockUpload } from "./browser";
import { api, setTransport } from "../api/client";

const world = buildWorld("2026-12-05");

describe("mock fixtures", () => {
  it("is deterministic", () => {
    const again = buildWorld("2026-12-05");
    expect(characterView(again, "Wren")).toEqual(characterView(world, "Wren"));
  });

  it("produces a consistent character with five stats in range", () => {
    const c: Character = characterView(world, "Wren")!;
    expect(c.as_of).toBe("2026-12-05");
    expect(c.stats.map((s) => s.id)).toEqual(["STR", "VIT", "INT", "FOCUS", "ENV"]);
    for (const s of c.stats) {
      expect(s.value).toBeGreaterThanOrEqual(0);
      expect(s.value).toBeLessThanOrEqual(100);
      expect(s.xp_into_level).toBeLessThan(s.xp_for_next_level);
      const product = s.modifiers.reduce((a, m) => a * m.multiplier, 1);
      expect(s.value).toBeCloseTo(Math.min(100, s.base_value * product), 0);
    }
    expect(c.xp_into_level).toBeLessThan(c.xp_for_next_level);
  });

  it("has at least one buff and one debuff today (as the brief requires of demo data)", () => {
    const kinds = new Set(characterView(world, "Wren")!.active_buffs.map((b) => b.kind));
    expect(kinds).toEqual(new Set(["buff", "debuff"]));
  });

  it("serves breakdowns whose contributions add up to the daily score", () => {
    for (const def of STAT_DEFS) {
      const b: StatBreakdown = breakdownView(world, def.id)!;
      const total = b.inputs.reduce((a, i) => a + i.contribution, 0);
      expect(total).toBeCloseTo(b.daily_score, 0);
      const weights = b.inputs.reduce((a, i) => a + i.weight, 0);
      expect(weights).toBeCloseTo(1, 1);
      expect(b.explanation.length).toBeGreaterThan(0);
    }
    expect(breakdownView(world, "LUCK")).toBeNull();
  });

  it("serves history, metrics and quests for a range", () => {
    const h: HistoryDay[] = historyView(world, "2026-11-06", "2026-12-05");
    expect(h).toHaveLength(30);
    expect(h.at(-1)!.total_xp).toBeGreaterThan(h[0]!.total_xp);
    // Decision 0006: buff_kinds covers exactly the ids in buffs, and both kinds occur.
    for (const d of h) expect(Object.keys(d.buff_kinds).sort()).toEqual([...d.buffs].sort());
    const kinds = new Set(h.flatMap((d) => Object.values(d.buff_kinds)));
    expect(kinds).toEqual(new Set(["buff", "debuff"]));
    const m = dailyMetricsView(world, ["steps"], "2026-11-06", "2026-12-05");
    expect(m.every((r) => r.kind === "steps" && r.unit === "count")).toBe(true);
    const q: Quest[] = questsView(world);
    expect(q.some((x) => x.completed)).toBe(true);
    expect(q.some((x) => !x.completed)).toBe(true);
  });

  it("serves achievements with valid unlock days", () => {
    const a: Achievement[] = achievementsView(world);
    expect(a.length).toBeGreaterThanOrEqual(12);
    for (const x of a) {
      expect(x.progress).toBeGreaterThanOrEqual(0);
      expect(x.progress).toBeLessThanOrEqual(1);
      if (x.unlocked) expect(x.unlocked_on).toMatch(/^\d{4}-\d{2}-\d{2}$/);
      else expect(x.unlocked_on).toBeNull();
    }
  });

  it("never exposes secret values in connector fixtures", () => {
    const cs: ConnectorInfo[] = initialConnectors(() => "2026-12-05T10:00:00Z");
    for (const c of cs) for (const f of c.config_fields) if (f.secret) expect(f.example).toBeNull();
    expect(JSON.stringify(cs)).not.toMatch(/ghp_|sk-|Bearer [A-Za-z0-9]/);
  });
});

describe("browser mock transport", () => {
  it("answers API calls in-process without the network", async () => {
    enableMockApi();
    try {
      const kinds = await api.metricKinds();
      expect(kinds.find((k) => k.id === "sleep")?.day_anchor).toBe("end");
      await expect(api.statBreakdown("NOPE")).rejects.toMatchObject({ status: 404 });
      await expect(api.recompute()).resolves.toMatchObject({ ok: true });
    } finally {
      disableMockApi();
    }
  });

  it("simulates upload progress in mock mode only, then posts through the transport", async () => {
    vi.useFakeTimers();
    const transport = vi.fn(async (req: Request) => {
      expect(new URL(req.url).pathname).toBe("/api/v1/connectors/apple_health/import");
      expect(req.method).toBe("POST");
      return Response.json({ accepted: 7 });
    });
    setTransport(transport);
    try {
      const progress: number[] = [];
      const p = mockUpload("/connectors/apple_health/import", new File(["x"], "export.zip"), {
        onProgress: (f) => progress.push(f),
      });
      await vi.runAllTimersAsync();
      await expect(p).resolves.toEqual({ accepted: 7 });
      expect(progress).toEqual([...MOCK_UPLOAD_TICKS, 1]);
      expect(transport).toHaveBeenCalledTimes(1);
    } finally {
      setTransport(null);
      vi.useRealTimers();
    }
  });
});

describe("contract semantics mirrored by the mock (CONTRACTS.md §7.1)", () => {
  it("counts streaks up to yesterday and reports today separately", () => {
    const c = characterView(world, "Wren")!;
    const deep = c.streaks.find((s) => s.id === "deep_diver")!;
    // 2h 15m of deep work today: active today, but `current` only covers completed days.
    expect(deep.active_today).toBe(true);
    const yesterday = characterView(world, "Wren", "2026-12-04")!.streaks.find((s) => s.id === "deep_diver")!;
    expect(deep.current).toBe(yesterday.active_today ? yesterday.current + 1 : 0);
  });

  it("skips inputs without data on the current day only", () => {
    const today = breakdownView(world, "STR")!;
    const workout = today.inputs.find((i) => i.metric === "workout")!;
    expect(workout).toMatchObject({ raw_value: null, weight: 0, contribution: 0 });
    expect(today.inputs.find((i) => i.metric === "steps")!.weight).toBe(1);
  });
});
