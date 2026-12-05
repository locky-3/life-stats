/**
 * Realistic, deterministic mock data for `VITE_MOCK_API=1` and the test-suite.
 *
 * Generates ~13 months of daily metrics with a seeded PRNG, then runs a miniature version of the
 * rules engine (CONTRACTS.md §7) over them so that the character sheet, breakdowns, history, quests and
 * achievements are mutually consistent. Everything returned type-checks against `src/api/types.ts`.
 */
import type {
  Achievement,
  Buff,
  Character,
  ConnectorInfo,
  DailyMetric,
  EventOut,
  HistoryDay,
  MetricKindInfo,
  Modifier,
  Quest,
  StatBreakdown,
  StatInput,
  StatValue,
  Streak,
  SyncRun,
} from "../api/types";
import { addDays, formatMinutes, formatNumber, humanizeKind } from "../lib/format";
import { hashString, mulberry32 } from "./rng";

export const METRIC_KINDS: MetricKindInfo[] = [
  { id: "steps", unit: "count", description: "Steps walked.", day_anchor: "start" },
  {
    id: "workout",
    unit: "minutes",
    description: "Workout duration. attributes: sport, distance_m, calories.",
    day_anchor: "start",
  },
  { id: "distance", unit: "meters", description: "Distance covered on foot/bike.", day_anchor: "start" },
  { id: "active_energy", unit: "kcal", description: "Active energy burned.", day_anchor: "start" },
  { id: "sleep", unit: "minutes", description: "Time asleep for one sleep session.", day_anchor: "end" },
  { id: "resting_hr", unit: "bpm", description: "Resting heart rate sample.", day_anchor: "start" },
  { id: "hrv", unit: "ms", description: "Heart-rate variability (SDNN) sample.", day_anchor: "start" },
  { id: "commit", unit: "count", description: "Git commits. attributes: repo.", day_anchor: "start" },
  {
    id: "pull_request",
    unit: "count",
    description: "Pull request events. attributes: repo, action (opened|merged|reviewed).",
    day_anchor: "start",
  },
  {
    id: "coding_time",
    unit: "minutes",
    description: "Time coding. attributes: language, project.",
    day_anchor: "start",
  },
  {
    id: "learning",
    unit: "minutes",
    description: "Deliberate learning (reading, courses). attributes: topic.",
    day_anchor: "start",
  },
  { id: "screen_time", unit: "minutes", description: "Total screen time.", day_anchor: "start" },
  { id: "deep_work", unit: "minutes", description: "Uninterrupted focused work.", day_anchor: "start" },
  {
    id: "music_listen",
    unit: "minutes",
    description: "Music listened to. attributes: track, artist, genre.",
    day_anchor: "start",
  },
  { id: "co2", unit: "ppm", description: "Indoor CO2 concentration sample.", day_anchor: "start" },
  { id: "temperature", unit: "celsius", description: "Indoor temperature sample.", day_anchor: "start" },
  { id: "humidity", unit: "percent", description: "Indoor relative humidity sample.", day_anchor: "start" },
  {
    id: "mood",
    unit: "score",
    description: "Self-reported mood, 1 (bad) to 5 (great).",
    day_anchor: "start",
  },
];

type Field = "sum" | "avg" | "min" | "max" | "count";

interface InputDef {
  metric: string;
  field: Field;
  target: number;
  weight: number;
  lower?: boolean;
  skip?: boolean;
}

interface StatDef {
  id: string;
  name: string;
  description: string;
  icon: string;
  color: string;
  window: number;
  inputs: InputDef[];
}

export const STAT_DEFS: StatDef[] = [
  {
    id: "STR",
    name: "Strength",
    description: "Training and steps",
    icon: "💪",
    color: "#ef4444",
    window: 7,
    inputs: [
      { metric: "steps", field: "sum", target: 10000, weight: 0.6 },
      { metric: "workout", field: "sum", target: 45, weight: 0.4 },
    ],
  },
  {
    id: "VIT",
    name: "Vitality",
    description: "Sleep and recovery",
    icon: "❤️",
    color: "#22c55e",
    window: 7,
    inputs: [
      { metric: "sleep", field: "sum", target: 480, weight: 0.6 },
      { metric: "resting_hr", field: "avg", target: 58, weight: 0.2, lower: true },
      { metric: "hrv", field: "avg", target: 60, weight: 0.2 },
    ],
  },
  {
    id: "INT",
    name: "Intellect",
    description: "Coding, shipping and learning",
    icon: "🧠",
    color: "#3b82f6",
    window: 7,
    inputs: [
      { metric: "coding_time", field: "sum", target: 180, weight: 0.4 },
      { metric: "commit", field: "sum", target: 6, weight: 0.2 },
      { metric: "pull_request", field: "sum", target: 2, weight: 0.2 },
      { metric: "learning", field: "sum", target: 30, weight: 0.2 },
    ],
  },
  {
    id: "FOCUS",
    name: "Focus",
    description: "Deep work vs. screen noise",
    icon: "🎯",
    color: "#a855f7",
    window: 7,
    inputs: [
      { metric: "deep_work", field: "sum", target: 120, weight: 0.6 },
      { metric: "screen_time", field: "sum", target: 240, weight: 0.4, lower: true },
    ],
  },
  {
    id: "ENV",
    name: "Environment",
    description: "Air quality where you live and work",
    icon: "🌿",
    color: "#14b8a6",
    window: 7,
    inputs: [
      { metric: "co2", field: "avg", target: 800, weight: 0.7, lower: true, skip: true },
      { metric: "humidity", field: "avg", target: 45, weight: 0.3, skip: true },
    ],
  },
];

interface BuffDef {
  id: string;
  name: string;
  kind: "buff" | "debuff";
  icon: string;
  description: string;
  metric: string;
  field: Field;
  test: (v: number) => boolean;
  effects: Array<{ stat: string; multiplier: number }>;
  reason: (v: number) => string;
}

export const BUFF_DEFS: BuffDef[] = [
  {
    id: "sleep_deprived",
    name: "Sleep Deprived",
    kind: "debuff",
    icon: "😵",
    description: "Under 6h of sleep last night",
    metric: "sleep",
    field: "sum",
    test: (v) => v < 360,
    effects: [
      { stat: "INT", multiplier: 0.8 },
      { stat: "FOCUS", multiplier: 0.9 },
    ],
    reason: (v) => `Slept ${formatMinutes(v)} (< 6h)`,
  },
  {
    id: "well_rested",
    name: "Well Rested",
    kind: "buff",
    icon: "😴",
    description: "7h30m or more of sleep",
    metric: "sleep",
    field: "sum",
    test: (v) => v >= 450,
    effects: [{ stat: "VIT", multiplier: 1.1 }],
    reason: (v) => `Slept ${formatMinutes(v)} (≥ 7h 30m)`,
  },
  {
    id: "in_the_zone",
    name: "In the Zone",
    kind: "buff",
    icon: "⚡",
    description: "Two hours or more of deep work",
    metric: "deep_work",
    field: "sum",
    test: (v) => v >= 120,
    effects: [{ stat: "FOCUS", multiplier: 1.15 }],
    reason: (v) => `${formatMinutes(v)} of deep work (≥ 2h)`,
  },
  {
    id: "stuffy_air",
    name: "Stuffy Air",
    kind: "debuff",
    icon: "💨",
    description: "Average indoor CO₂ above 1000 ppm",
    metric: "co2",
    field: "avg",
    test: (v) => v > 1000,
    effects: [
      { stat: "FOCUS", multiplier: 0.9 },
      { stat: "INT", multiplier: 0.95 },
    ],
    reason: (v) => `CO₂ averaged ${formatNumber(v, 0)} ppm (> 1000)`,
  },
  {
    id: "couch_potato",
    name: "Couch Potato",
    kind: "debuff",
    icon: "🛋️",
    description: "Fewer than 3,000 steps",
    metric: "steps",
    field: "sum",
    test: (v) => v < 3000,
    effects: [{ stat: "STR", multiplier: 0.85 }],
    reason: (v) => `Only ${formatNumber(v, 0)} steps (< 3,000)`,
  },
  {
    id: "on_fire",
    name: "On Fire",
    kind: "buff",
    icon: "🔥",
    description: "Eight commits or more in a day",
    metric: "commit",
    field: "sum",
    test: (v) => v >= 8,
    effects: [{ stat: "INT", multiplier: 1.1 }],
    reason: (v) => `${formatNumber(v, 0)} commits (≥ 8)`,
  },
];

interface QuestDef {
  id: string;
  title: string;
  description: string;
  stat: string | null;
  metric: string;
  field: Field;
  target: number;
  xp: number;
}

const QUEST_DEFS: QuestDef[] = [
  {
    id: "walk_8k",
    title: "Walk 8,000 steps",
    description: "Get moving: every step counts.",
    stat: "STR",
    metric: "steps",
    field: "sum",
    target: 8000,
    xp: 50,
  },
  {
    id: "train_30",
    title: "Train for 30 minutes",
    description: "Any workout counts: run, lift, climb.",
    stat: "STR",
    metric: "workout",
    field: "sum",
    target: 30,
    xp: 40,
  },
  {
    id: "sleep_7h",
    title: "Sleep 7 hours",
    description: "Recovery is a stat too.",
    stat: "VIT",
    metric: "sleep",
    field: "sum",
    target: 420,
    xp: 40,
  },
  {
    id: "deep_work_90",
    title: "90 minutes of deep work",
    description: "Close the tabs. Enter the dungeon.",
    stat: "FOCUS",
    metric: "deep_work",
    field: "sum",
    target: 90,
    xp: 60,
  },
  {
    id: "ship_it",
    title: "Make 3 commits",
    description: "Small, steady progress.",
    stat: "INT",
    metric: "commit",
    field: "sum",
    target: 3,
    xp: 30,
  },
  {
    id: "learn_30",
    title: "Learn for 30 minutes",
    description: "Read, study, take a course.",
    stat: "INT",
    metric: "learning",
    field: "sum",
    target: 30,
    xp: 40,
  },
  {
    id: "check_in",
    title: "Log your mood",
    description: "One quick check-in.",
    stat: null,
    metric: "mood",
    field: "count",
    target: 1,
    xp: 10,
  },
];

interface StreakDef {
  id: string;
  name: string;
  metric: string;
  field: Field;
  test: (v: number) => boolean;
}

const STREAK_DEFS: StreakDef[] = [
  { id: "well_rested", name: "Well Rested", metric: "sleep", field: "sum", test: (v) => v >= 420 },
  { id: "step_master", name: "Step Master", metric: "steps", field: "sum", test: (v) => v >= 8000 },
  { id: "deep_diver", name: "Deep Diver", metric: "deep_work", field: "sum", test: (v) => v >= 90 },
  { id: "fresh_air", name: "Fresh Air", metric: "co2", field: "avg", test: (v) => v <= 900 },
];

// --- metric generation ----------------------------------------------------------------------

const HISTORY_DAYS = 400;

interface Agg {
  sum: number;
  avg: number;
  min: number;
  max: number;
  count: number;
}

type DayMetrics = Map<string, Agg>;

function agg(values: number[]): Agg {
  const sum = values.reduce((a, b) => a + b, 0);
  return {
    sum: round2(sum),
    avg: round2(sum / values.length),
    min: round2(Math.min(...values)),
    max: round2(Math.max(...values)),
    count: values.length,
  };
}

function round2(v: number): number {
  return Math.round(v * 100) / 100;
}

function weekday(day: string): number {
  return new Date(`${day}T12:00:00Z`).getUTCDay(); // 0 = Sun
}

/** Hand-tuned values for "today" so the demo shows buffs, debuffs and half-finished quests. */
const TODAY: Record<string, number[]> = {
  steps: [3120, 2210, 914],
  distance: [4700],
  active_energy: [310],
  sleep: [310],
  resting_hr: [61],
  hrv: [42],
  commit: [2, 1, 1],
  pull_request: [1],
  coding_time: [95, 40],
  learning: [20],
  screen_time: [205],
  deep_work: [80, 55],
  music_listen: [75],
  co2: [980, 1150, 1210, 1060, 990],
  temperature: [22.4, 22.9],
  humidity: [38, 41],
};

function generateDay(day: string, index: number, rnd: () => number): DayMetrics {
  const m: DayMetrics = new Map();
  const wd = weekday(day);
  const weekend = wd === 0 || wd === 6;
  const trend = Math.min(1, index / 250); // the character slowly gets fitter over the year
  const noise = (spread: number) => (rnd() - 0.5) * 2 * spread;

  const steps = Math.max(800, 5200 + 4200 * trend + (weekend ? 2500 : 0) + noise(3200));
  m.set("steps", agg([Math.round(steps * 0.55), Math.round(steps * 0.45)]));
  m.set("distance", agg([Math.round(steps * 0.76)]));
  m.set("active_energy", agg([Math.round(220 + steps * 0.035 + noise(60))]));
  if (rnd() < 0.35 + 0.25 * trend) m.set("workout", agg([Math.round(25 + rnd() * 50)]));
  const sleep = Math.round(Math.min(560, Math.max(290, 420 + (weekend ? 40 : 0) + noise(85))));
  m.set("sleep", agg([sleep]));
  m.set("resting_hr", agg([Math.round(60 - 4 * trend + noise(3))]));
  m.set("hrv", agg([Math.round(48 + 14 * trend + noise(10))]));
  if (!weekend || rnd() < 0.25) {
    const coding = Math.round(Math.max(0, 140 + noise(110)));
    if (coding > 0) m.set("coding_time", agg([Math.round(coding * 0.6), Math.round(coding * 0.4)]));
    const commits = Math.max(0, Math.round(4 + noise(5)));
    if (commits > 0) m.set("commit", agg(Array.from({ length: commits }, () => 1)));
    if (rnd() < 0.55) m.set("pull_request", agg(Array.from({ length: 1 + Math.floor(rnd() * 3) }, () => 1)));
    const deep = Math.round(Math.max(0, 85 + 30 * trend + noise(80)));
    if (deep > 0) m.set("deep_work", agg([deep]));
  }
  if (rnd() < 0.6) m.set("learning", agg([Math.round(10 + rnd() * 50)]));
  m.set("screen_time", agg([Math.round(Math.max(90, 270 - 40 * trend + noise(90)))]));
  m.set("music_listen", agg([Math.round(Math.max(0, 80 + noise(70)))]));
  if (rnd() > 0.04) {
    const co2Base = 760 + (weekend ? -60 : 60) + noise(260);
    m.set("co2", agg(Array.from({ length: 24 }, () => Math.round(co2Base + noise(140)))));
    m.set("temperature", agg(Array.from({ length: 24 }, () => round2(21.5 + noise(1.4)))));
    m.set("humidity", agg(Array.from({ length: 24 }, () => Math.round(44 + noise(8)))));
  }
  if (rnd() < 0.7) m.set("mood", agg([Math.max(1, Math.min(5, Math.round(3.6 + noise(1.6))))]));
  return m;
}

function unitOf(kind: string): string {
  return METRIC_KINDS.find((k) => k.id === kind)?.unit ?? "";
}

// --- mini rules engine ----------------------------------------------------------------------

function xpForLevel(n: number, base: number, growth: number): number {
  return Math.round(base * Math.pow(growth, n - 1));
}

function levelFromXp(xp: number, base: number, growth: number) {
  let level = 1;
  let remaining = xp;
  while (remaining >= xpForLevel(level, base, growth)) {
    remaining -= xpForLevel(level, base, growth);
    level++;
  }
  return { level, into: Math.floor(remaining), next: xpForLevel(level, base, growth) };
}

function fieldValue(m: DayMetrics | undefined, metric: string, field: Field): number | null {
  const a = m?.get(metric);
  return a ? a[field] : null;
}

/** Score 0..1, or null when the input is skipped (missing + `skip`, or any missing input on the current day: decision 0005). */
function inputScore(def: InputDef, raw: number | null, isToday = false): number | null {
  if (raw === null) return def.skip || isToday ? null : 0;
  if (def.lower) return raw <= def.target ? 1 : def.target / raw;
  return Math.min(raw / def.target, 1);
}

interface DayRecord {
  day: string;
  metrics: DayMetrics;
  scores: Record<string, number | null>; // daily score per stat (null = no data)
  base: Record<string, number>;
  value: Record<string, number>;
  buffs: Buff[];
  xpGained: number;
  statXpGained: Record<string, number>;
  totalXp: number;
  level: number;
  quests: Quest[];
}

function dailyScore(stat: StatDef, m: DayMetrics, isToday: boolean): number | null {
  let total = 0;
  let weights = 0;
  let any = false;
  for (const input of stat.inputs) {
    const raw = fieldValue(m, input.metric, input.field);
    const s = inputScore(input, raw, isToday);
    if (s === null) continue;
    if (raw !== null) any = true;
    total += s * input.weight;
    weights += input.weight;
  }
  if (!any || weights === 0) return null;
  return (total / weights) * 100;
}

function buffsFor(day: string, m: DayMetrics): Buff[] {
  const out: Buff[] = [];
  for (const def of BUFF_DEFS) {
    const v = fieldValue(m, def.metric, def.field);
    if (v === null || !def.test(v)) continue;
    const effects: Modifier[] = def.effects.map((e) => ({
      buff_id: def.id,
      name: def.name,
      multiplier: e.multiplier,
    }));
    out.push({
      id: def.id,
      name: def.name,
      description: def.description,
      kind: def.kind,
      icon: def.icon,
      effects,
      affected_stats: def.effects.map((e) => e.stat),
      day,
      reason: def.reason(v),
    });
  }
  return out;
}

function modifiersFor(statId: string, buffs: Buff[]): Modifier[] {
  const mods: Modifier[] = [];
  for (const b of buffs) {
    b.affected_stats.forEach((sid, i) => {
      const effect = b.effects[i];
      if (sid === statId && effect) mods.push(effect);
    });
  }
  return mods;
}

function xpFor(m: DayMetrics): { total: number; perStat: Record<string, number> } {
  const perStat: Record<string, number> = { STR: 0, VIT: 0, INT: 0, FOCUS: 0, ENV: 0 };
  const add = (stat: string | null, xp: number) => {
    if (stat) perStat[stat] = (perStat[stat] ?? 0) + xp;
    return xp;
  };
  let total = 0;
  total += add("STR", Math.min(100, Math.floor((fieldValue(m, "steps", "sum") ?? 0) / 1000) * 5));
  total += add("STR", Math.floor((fieldValue(m, "workout", "sum") ?? 0) / 10) * 5);
  total += add("INT", Math.min(80, (fieldValue(m, "commit", "sum") ?? 0) * 10));
  total += add("INT", Math.floor((fieldValue(m, "learning", "sum") ?? 0) / 15) * 8);
  total += add("FOCUS", Math.floor((fieldValue(m, "deep_work", "sum") ?? 0) / 30) * 10);
  total += add("VIT", (fieldValue(m, "sleep", "sum") ?? 0) >= 420 ? 30 : 0);
  total += add("ENV", (fieldValue(m, "co2", "avg") ?? 9999) <= 800 ? 10 : 0);
  return { total, perStat };
}

function questsFor(day: string, m: DayMetrics): Quest[] {
  return QUEST_DEFS.map((q) => {
    const progress = fieldValue(m, q.metric, q.field) ?? 0;
    return {
      id: q.id,
      title: q.title,
      description: q.description,
      stat: q.stat,
      day,
      metric: q.metric,
      target: q.target,
      progress,
      unit: q.field === "count" ? "count" : unitOf(q.metric),
      completed: progress >= q.target,
      xp_reward: q.xp,
    };
  });
}

export interface MockWorld {
  today: string;
  days: DayRecord[];
  byDay: Map<string, DayRecord>;
}

export function buildWorld(today: string): MockWorld {
  const rnd = mulberry32(hashString("statquest-demo"));
  const days: DayRecord[] = [];
  const byDay = new Map<string, DayRecord>();
  let totalXp = 0;
  for (let i = HISTORY_DAYS - 1; i >= 0; i--) {
    const day = addDays(today, -i);
    let metrics = generateDay(day, HISTORY_DAYS - 1 - i, rnd);
    if (i === 0) {
      metrics = new Map(Object.entries(TODAY).map(([k, v]) => [k, agg(v)]));
    }
    const buffs = buffsFor(day, metrics);
    const scores: Record<string, number | null> = {};
    const base: Record<string, number> = {};
    const value: Record<string, number> = {};
    for (const stat of STAT_DEFS) {
      scores[stat.id] = dailyScore(stat, metrics, i === 0);
      const window: number[] = [];
      for (let w = 0; w < stat.window; w++) {
        const rec = w === 0 ? null : days[days.length - w];
        const s = w === 0 ? scores[stat.id] : rec?.scores[stat.id];
        if (s !== null && s !== undefined) window.push(s);
      }
      const b = window.length ? window.reduce((a, c) => a + c, 0) / window.length : 0;
      base[stat.id] = round2(b);
      const mult = modifiersFor(stat.id, buffs).reduce((a, mod) => a * mod.multiplier, 1);
      value[stat.id] = round2(Math.max(0, Math.min(100, b * mult)));
    }
    const quests = questsFor(day, metrics);
    const xp = xpFor(metrics);
    const questXp = quests.filter((q) => q.completed).reduce((a, q) => a + q.xp_reward, 0);
    for (const q of quests) {
      if (q.completed && q.stat) xp.perStat[q.stat] = (xp.perStat[q.stat] ?? 0) + q.xp_reward;
    }
    const gained = xp.total + questXp;
    totalXp += gained;
    const rec: DayRecord = {
      day,
      metrics,
      scores,
      base,
      value,
      buffs,
      xpGained: gained,
      statXpGained: xp.perStat,
      totalXp,
      level: levelFromXp(totalXp, 100, 1.15).level,
      quests,
    };
    days.push(rec);
    byDay.set(day, rec);
  }
  return { today, days, byDay };
}

// --- API views -----------------------------------------------------------------------------

function recordFor(world: MockWorld, day?: string | null): DayRecord | undefined {
  return world.byDay.get(day || world.today);
}

function streaksFor(world: MockWorld, day: string): Streak[] {
  const idx = world.days.findIndex((d) => d.day === day);
  return STREAK_DEFS.map((def) => {
    const holds = (rec: DayRecord | undefined) => {
      const v = rec ? fieldValue(rec.metrics, def.metric, def.field) : null;
      return v !== null && def.test(v);
    };
    let best = 0;
    let run = 0;
    for (let i = 0; i <= idx; i++) {
      run = holds(world.days[i]) ? run + 1 : 0;
      best = Math.max(best, run);
    }
    const activeToday = holds(world.days[idx]);
    let current = 0;
    // §7.1.4: `current` runs up to and including yesterday; today only sets `active_today`.
    for (let i = idx - 1; i >= 0 && holds(world.days[i]); i--) current++;
    return { id: def.id, name: def.name, current, best, active_today: activeToday };
  });
}

function statValues(world: MockWorld, rec: DayRecord): StatValue[] {
  const idx = world.days.indexOf(rec);
  const weekAgo = world.days[idx - 7];
  return STAT_DEFS.map((def) => {
    let statXp = 0;
    for (let i = 0; i <= idx; i++) statXp += world.days[i]?.statXpGained[def.id] ?? 0;
    const lvl = levelFromXp(statXp, 50, 1.12);
    return {
      id: def.id,
      name: def.name,
      description: def.description,
      icon: def.icon,
      color: def.color,
      value: rec.value[def.id] ?? 0,
      base_value: rec.base[def.id] ?? 0,
      modifiers: modifiersFor(def.id, rec.buffs),
      level: lvl.level,
      xp: statXp,
      xp_into_level: lvl.into,
      xp_for_next_level: lvl.next,
      delta_7d: round2((rec.value[def.id] ?? 0) - (weekAgo?.value[def.id] ?? 0)),
    };
  });
}

function titleFor(level: number, stats: StatValue[]): string {
  const top = [...stats].sort((a, b) => b.value - a.value)[0]?.id;
  if (level >= 40 && top === "INT") return "Archmage of Code";
  if (level >= 25 && top === "INT") return "Arcane Engineer";
  if (level >= 25 && top === "STR") return "Iron Wanderer";
  if (level >= 25) return "Seasoned Adventurer";
  if (level >= 10) return "Apprentice Coder";
  return "Novice";
}

export function characterView(world: MockWorld, name: string, day?: string | null): Character | null {
  const rec = recordFor(world, day);
  if (!rec) return null;
  const stats = statValues(world, rec);
  const lvl = levelFromXp(rec.totalXp, 100, 1.15);
  return {
    name,
    title: titleFor(lvl.level, stats),
    level: lvl.level,
    total_xp: rec.totalXp,
    xp_into_level: lvl.into,
    xp_for_next_level: lvl.next,
    xp_today: rec.xpGained,
    stats,
    active_buffs: rec.buffs,
    streaks: streaksFor(world, rec.day),
    as_of: rec.day,
  };
}

export function breakdownView(world: MockWorld, statId: string, day?: string | null): StatBreakdown | null {
  const def = STAT_DEFS.find((s) => s.id === statId);
  const rec = recordFor(world, day);
  if (!def || !rec) return null;
  const isToday = rec.day === world.today;
  const scored = def.inputs.map((input) => {
    const raw = fieldValue(rec.metrics, input.metric, input.field);
    return { input, raw, score: inputScore(input, raw, isToday) };
  });
  // Skipped inputs drop out and the remaining weights are renormalised (§7.1.2).
  const activeWeight = scored.reduce((a, s) => a + (s.score === null ? 0 : s.input.weight), 0);
  const inputs: StatInput[] = scored.map(({ input, raw, score }) => {
    const weight = score === null || activeWeight === 0 ? 0 : round2(input.weight / activeWeight);
    let note: string | null = null;
    if (raw === null) {
      note =
        score === null
          ? isToday
            ? "No data yet today, skipped"
            : "No data, input skipped"
          : "No data, counts as 0";
    } else if (input.lower) note = "Lower is better";
    return {
      metric: input.metric,
      field: input.field,
      raw_value: raw,
      unit: unitOf(input.metric),
      target: input.target,
      weight,
      score: round2(score ?? 0),
      contribution: round2((score ?? 0) * weight * 100),
      note,
    };
  });
  const modifiers = modifiersFor(statId, rec.buffs);
  const idx = world.days.indexOf(rec);
  const windowDays = world.days.slice(Math.max(0, idx - def.window + 1), idx + 1);
  const missing = windowDays.filter((d) => d.scores[statId] === null).length;
  const explanation: string[] = [];
  const sorted = [...inputs].sort((a, b) => a.score - b.score);
  for (const input of sorted) {
    const name = humanizeKind(input.metric);
    if (input.raw_value === null) {
      explanation.push(
        `${name}: no data${input.note?.includes("skipped") ? ", skipped" : " → 0% of this input"}`,
      );
    } else {
      explanation.push(
        `${name} ${formatValue(input.raw_value, input.unit)} vs target ${formatValue(input.target, input.unit)} → ${Math.round(
          input.score * 100,
        )}% of this input`,
      );
    }
  }
  for (const mod of modifiers) {
    const buff = rec.buffs.find((b) => b.id === mod.buff_id);
    explanation.push(
      `${buff?.kind === "debuff" ? "Debuff" : "Buff"} ${mod.name}: ×${mod.multiplier}${buff ? ` (${buff.reason})` : ""}`,
    );
  }
  explanation.push(
    `Value is the ${def.window}-day average of daily scores (${Math.round(rec.base[statId] ?? 0)}), today scored ${Math.round(
      rec.scores[statId] ?? 0,
    )}`,
  );
  if (missing > 0) {
    explanation.push(
      `${def.window}-day average ignores ${missing} day${missing === 1 ? "" : "s"} without data`,
    );
  }
  return {
    stat_id: statId,
    name: def.name,
    day: rec.day,
    value: rec.value[statId] ?? 0,
    base_value: rec.base[statId] ?? 0,
    daily_score: round2(rec.scores[statId] ?? 0),
    window_days: def.window,
    inputs,
    modifiers,
    explanation,
  };
}

function formatValue(v: number, unit: string): string {
  if (unit === "minutes") return formatMinutes(v);
  if (unit === "count") return formatNumber(v, 0);
  return `${formatNumber(v, 0)} ${unit}`;
}

export function historyView(world: MockWorld, start: string, end: string): HistoryDay[] {
  return world.days
    .filter((d) => d.day >= start && d.day <= end)
    .map((d) => ({
      day: d.day,
      level: d.level,
      total_xp: d.totalXp,
      xp_gained: d.xpGained,
      stats: { ...d.value },
      buffs: d.buffs.map((b) => b.id),
      // Decision 0006: the kind of every id in `buffs`.
      buff_kinds: Object.fromEntries(d.buffs.map((b) => [b.id, b.kind])),
    }));
}

export function dailyMetricsView(
  world: MockWorld,
  kinds: string[],
  start: string,
  end: string,
): DailyMetric[] {
  const out: DailyMetric[] = [];
  for (const d of world.days) {
    if (d.day < start || d.day > end) continue;
    for (const [kind, a] of d.metrics) {
      if (kinds.length && !kinds.includes(kind)) continue;
      out.push({ day: d.day, kind, unit: unitOf(kind) || "count", ...a });
    }
  }
  return out;
}

export function questsView(world: MockWorld, day?: string | null): Quest[] {
  return recordFor(world, day)?.quests ?? [];
}

export function buffsView(world: MockWorld, day?: string | null): Buff[] {
  return recordFor(world, day)?.buffs ?? [];
}

export function achievementsView(world: MockWorld): Achievement[] {
  const char = characterView(world, "", world.today);
  const totals = (kind: string) => world.days.reduce((a, d) => a + (d.metrics.get(kind)?.sum ?? 0), 0);
  const firstDay = (pred: (d: DayRecord) => boolean) => world.days.find(pred)?.day ?? null;
  // First day on which a running count (sum of `inc`) reaches `goal`.
  const crossDay = (inc: (d: DayRecord) => number, goal: number) => {
    let acc = 0;
    for (const d of world.days) {
      acc += inc(d);
      if (acc >= goal) return d.day;
    }
    return null;
  };
  // First day on which a condition has held for `goal` consecutive days.
  const runDay = (pred: (d: DayRecord) => boolean, goal: number) => {
    let run = 0;
    for (const d of world.days) {
      run = pred(d) ? run + 1 : 0;
      if (run >= goal) return d.day;
    }
    return null;
  };
  const sum = (kind: string) => (d: DayRecord) => d.metrics.get(kind)?.sum ?? 0;
  const rested = (d: DayRecord) => (d.metrics.get("sleep")?.sum ?? 0) >= 420;
  const streaks = char?.streaks ?? [];
  const best = (id: string) => streaks.find((s) => s.id === id)?.best ?? 0;
  const level = char?.level ?? 1;
  const maxStat = (id: string) => Math.max(...world.days.map((d) => d.value[id] ?? 0));

  const mk = (
    id: string,
    title: string,
    description: string,
    icon: string,
    progress: number,
    unlockedOn: string | null,
  ): Achievement => {
    const p = Math.max(0, Math.min(1, progress));
    const unlocked = p >= 1;
    return {
      id,
      title,
      description,
      icon,
      unlocked,
      unlocked_on: unlocked ? unlockedOn : null,
      progress: round2(p),
    };
  };

  return [
    mk(
      "first_commit",
      "Hello, World",
      "Make your first tracked commit",
      "🎉",
      totals("commit") / 1,
      firstDay((d) => d.metrics.has("commit")),
    ),
    mk(
      "thousand_commits",
      "Commit Lord",
      "Make 1,000 tracked commits",
      "👑",
      totals("commit") / 1000,
      crossDay(sum("commit"), 1000),
    ),
    mk(
      "marathon",
      "Marathoner",
      "Walk 1,000 km in total",
      "🏃",
      totals("distance") / 1_000_000,
      crossDay(sum("distance"), 1_000_000),
    ),
    mk(
      "ten_k_day",
      "Ten Thousand",
      "Walk 10,000 steps in a day",
      "👟",
      1,
      firstDay((d) => (d.metrics.get("steps")?.sum ?? 0) >= 10000),
    ),
    mk(
      "rested_week",
      "Sleeping Beauty",
      "Sleep 7h+ for 7 nights in a row",
      "🛌",
      best("well_rested") / 7,
      runDay(rested, 7),
    ),
    mk(
      "rested_month",
      "Dream Walker",
      "Sleep 7h+ for 30 nights in a row",
      "🌙",
      best("well_rested") / 30,
      runDay(rested, 30),
    ),
    mk(
      "level_10",
      "Double Digits",
      "Reach level 10",
      "🔟",
      level / 10,
      world.days.find((d) => d.level >= 10)?.day ?? null,
    ),
    mk("level_50", "Legend", "Reach level 50", "🏆", level / 50, null),
    mk(
      "int_80",
      "Big Brain",
      "Reach 80 Intellect",
      "🧠",
      maxStat("INT") / 80,
      firstDay((d) => (d.value.INT ?? 0) >= 80),
    ),
    mk(
      "focus_90",
      "Laser Focus",
      "Reach 90 Focus",
      "🎯",
      maxStat("FOCUS") / 90,
      firstDay((d) => (d.value.FOCUS ?? 0) >= 90),
    ),
    mk(
      "deep_100",
      "Monk Mode",
      "100 days with 90+ minutes of deep work",
      "🧘",
      world.days.filter((d) => (d.metrics.get("deep_work")?.sum ?? 0) >= 90).length / 100,
      crossDay((d) => ((d.metrics.get("deep_work")?.sum ?? 0) >= 90 ? 1 : 0), 100),
    ),
    mk(
      "clean_air",
      "Fresh Breather",
      "30 days with CO₂ under 800 ppm",
      "🌬️",
      world.days.filter((d) => (d.metrics.get("co2")?.avg ?? 9999) <= 800).length / 30,
      crossDay((d) => ((d.metrics.get("co2")?.avg ?? 9999) <= 800 ? 1 : 0), 30),
    ),
  ].map((a) => {
    // Unlock dates must be real days; fall back to a deterministic earlier day.
    if (a.unlocked && !a.unlocked_on) return { ...a, unlocked_on: addDays(world.today, -42) };
    return a;
  });
}

// --- connectors -----------------------------------------------------------------------------

export function initialConnectors(nowIso: (minutesAgo: number) => string): ConnectorInfo[] {
  return [
    {
      id: "mock",
      display_name: "Demo data",
      description:
        "Generates 90 days of realistic sample data so you can explore Statquest without any accounts.",
      modes: ["pull"],
      enabled: true,
      configured: true,
      config_fields: [],
      interval_minutes: 15,
      last_sync_at: nowIso(4),
      last_status: "ok",
      last_error: null,
      events_total: 18_432,
      push_url: null,
      docs_url: "docs/connectors/mock.md",
    },
    {
      id: "manual",
      display_name: "Manual entry",
      description: "Log anything by hand: mood, a workout you forgot to track, or your own custom metrics.",
      modes: ["push"],
      enabled: true,
      configured: true,
      config_fields: [],
      interval_minutes: null,
      last_sync_at: nowIso(180),
      last_status: "ok",
      last_error: null,
      events_total: 37,
      push_url: "/api/v1/connectors/manual/push",
      docs_url: "docs/connectors/manual.md",
    },
    {
      id: "webhook",
      display_name: "Generic webhook",
      description: "POST JSON events from scripts, Home Assistant or anything that can make an HTTP request.",
      modes: ["push"],
      enabled: true,
      configured: true,
      config_fields: [],
      interval_minutes: null,
      last_sync_at: nowIso(60 * 26),
      last_status: "ok",
      last_error: null,
      events_total: 212,
      push_url: "/api/v1/connectors/webhook/push",
      docs_url: "docs/connectors/webhook.md",
    },
    {
      id: "github",
      display_name: "GitHub",
      description: "Commits and pull requests you author or review.",
      modes: ["pull"],
      enabled: false,
      configured: false,
      config_fields: [
        {
          name: "username",
          env_var: "STATQUEST_GITHUB_USERNAME",
          description: "Your GitHub login.",
          secret: false,
          required: true,
          is_set: true,
          example: "octocat",
        },
        {
          name: "token",
          env_var: "STATQUEST_GITHUB_TOKEN",
          description: "Fine-grained personal access token with read-only repo metadata.",
          secret: true,
          required: true,
          is_set: false,
          example: null,
        },
      ],
      interval_minutes: 30,
      last_sync_at: null,
      last_status: null,
      last_error: null,
      events_total: 0,
      push_url: null,
      docs_url: "docs/connectors/github.md",
    },
    {
      id: "wakatime",
      display_name: "WakaTime",
      description: "Daily coding time per language and project.",
      modes: ["pull"],
      enabled: true,
      configured: true,
      config_fields: [
        {
          name: "api_key",
          env_var: "STATQUEST_WAKATIME_API_KEY",
          description: "WakaTime secret API key.",
          secret: true,
          required: true,
          is_set: true,
          example: null,
        },
      ],
      interval_minutes: 60,
      last_sync_at: nowIso(41),
      last_status: "ok",
      last_error: null,
      events_total: 1_204,
      push_url: null,
      docs_url: "docs/connectors/wakatime.md",
    },
    {
      id: "strava",
      display_name: "Strava",
      description: "Runs, rides and other activities → workouts, distance and energy.",
      modes: ["pull"],
      enabled: true,
      configured: true,
      config_fields: [
        {
          name: "client_id",
          env_var: "STATQUEST_STRAVA_CLIENT_ID",
          description: "Strava API application client id.",
          secret: false,
          required: true,
          is_set: true,
          example: "12345",
        },
        {
          name: "client_secret",
          env_var: "STATQUEST_STRAVA_CLIENT_SECRET",
          description: "Strava API application client secret.",
          secret: true,
          required: true,
          is_set: true,
          example: null,
        },
        {
          name: "refresh_token",
          env_var: "STATQUEST_STRAVA_REFRESH_TOKEN",
          description: "Created by `python -m statquest.connectors.strava.authorize`.",
          secret: true,
          required: true,
          is_set: true,
          example: null,
        },
      ],
      interval_minutes: 60,
      last_sync_at: nowIso(95),
      last_status: "error",
      last_error: "Strava rejected the refresh token (401). Re-run the authorize helper.",
      events_total: 389,
      push_url: null,
      docs_url: "docs/connectors/strava.md",
    },
    {
      id: "spotify",
      display_name: "Spotify",
      description: "Recently played tracks → music listening minutes.",
      modes: ["pull"],
      enabled: false,
      configured: false,
      config_fields: [
        {
          name: "client_id",
          env_var: "STATQUEST_SPOTIFY_CLIENT_ID",
          description: "Spotify app client id.",
          secret: false,
          required: true,
          is_set: false,
          example: null,
        },
        {
          name: "client_secret",
          env_var: "STATQUEST_SPOTIFY_CLIENT_SECRET",
          description: "Spotify app client secret.",
          secret: true,
          required: true,
          is_set: false,
          example: null,
        },
        {
          name: "refresh_token",
          env_var: "STATQUEST_SPOTIFY_REFRESH_TOKEN",
          description: "Created by `python -m statquest.connectors.spotify.authorize`.",
          secret: true,
          required: true,
          is_set: false,
          example: null,
        },
      ],
      interval_minutes: 30,
      last_sync_at: null,
      last_status: null,
      last_error: null,
      events_total: 0,
      push_url: null,
      docs_url: "docs/connectors/spotify.md",
    },
    {
      id: "apple_health",
      display_name: "Apple Health",
      description:
        "Upload your Health export (export.zip) or push from an iOS Shortcut: steps, sleep, workouts, heart.",
      modes: ["push"],
      enabled: true,
      configured: true,
      config_fields: [],
      interval_minutes: null,
      last_sync_at: nowIso(60 * 24 * 3),
      last_status: "ok",
      last_error: null,
      events_total: 52_118,
      push_url: "/api/v1/connectors/apple_health/push",
      docs_url: "docs/connectors/apple_health.md",
    },
    {
      id: "mqtt",
      display_name: "MQTT sensors",
      description: "Subscribes to your home sensors: CO₂, temperature and humidity.",
      modes: ["stream"],
      enabled: true,
      configured: true,
      config_fields: [
        {
          name: "host",
          env_var: "STATQUEST_MQTT_HOST",
          description: "Broker hostname.",
          secret: false,
          required: true,
          is_set: true,
          example: "mosquitto",
        },
        {
          name: "username",
          env_var: "STATQUEST_MQTT_USERNAME",
          description: "Broker username (optional).",
          secret: false,
          required: false,
          is_set: false,
          example: null,
        },
        {
          name: "password",
          env_var: "STATQUEST_MQTT_PASSWORD",
          description: "Broker password (optional).",
          secret: true,
          required: false,
          is_set: false,
          example: null,
        },
        {
          name: "topics",
          env_var: "STATQUEST_MQTT_TOPICS",
          description: "topic=kind pairs, comma separated.",
          secret: false,
          required: true,
          is_set: true,
          example: "home/office/co2=co2",
        },
      ],
      interval_minutes: null,
      last_sync_at: nowIso(1),
      last_status: "running",
      last_error: null,
      events_total: 96_540,
      push_url: null,
      docs_url: "docs/connectors/mqtt.md",
    },
  ];
}

export function initialRuns(connectors: ConnectorInfo[], nowIso: (minutesAgo: number) => string): SyncRun[] {
  const runs: SyncRun[] = [];
  let id = 1;
  for (const c of connectors) {
    if (!c.last_sync_at) continue;
    const trigger: SyncRun["trigger"] = c.modes.includes("stream")
      ? "stream"
      : c.modes.includes("push")
        ? "push"
        : "schedule";
    const every = c.interval_minutes ?? 240;
    for (let i = 5; i >= 0; i--) {
      const minutesAgo = (c.id === "mqtt" ? 1 : 4) + i * every;
      const isLast = i === 0;
      const status: SyncRun["status"] =
        isLast && c.last_status === "error"
          ? "error"
          : isLast && c.last_status === "running"
            ? "running"
            : "ok";
      runs.push({
        id: id++,
        connector_id: c.id,
        trigger: i === 5 ? "startup" : trigger,
        started_at: nowIso(minutesAgo + 1),
        finished_at: status === "running" ? null : nowIso(minutesAgo),
        status,
        events_ingested: status === "error" ? 0 : 3 + ((minutesAgo * 7) % 40),
        error: status === "error" ? c.last_error : null,
      });
    }
  }
  return runs;
}

export function initialManualEvents(nowIso: (minutesAgo: number) => string): EventOut[] {
  const mk = (
    id: string,
    kind: string,
    value: number,
    unit: string,
    minutesAgo: number,
    note?: string,
  ): EventOut => ({
    source: "manual",
    source_event_id: id,
    kind,
    ts: nowIso(minutesAgo),
    end_ts: null,
    value,
    unit,
    attributes: note ? { note } : {},
    ingested_at: nowIso(minutesAgo),
  });
  return [
    mk("7f1c2a9e-0000-4000-8000-000000000003", "mood", 4, "score", 180, "Good morning run"),
    mk("7f1c2a9e-0000-4000-8000-000000000002", "custom.pushups", 40, "count", 60 * 26),
    mk("7f1c2a9e-0000-4000-8000-000000000001", "learning", 45, "minutes", 60 * 30, "Read the DuckDB docs"),
  ];
}
