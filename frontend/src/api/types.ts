// THIS FILE IS A CONTRACT (owned by the orchestrator). See CONTRACTS.md §4.
// 1:1 mirror of backend/statquest/api/schemas.py. Change both together, never one alone.
// Dates: "YYYY-MM-DD". Datetimes: ISO 8601 strings with offset.

export type ISODate = string;
export type ISODateTime = string;
export type StatId = string;
export type AttributeValue = string | number | boolean | null;

export interface ErrorResponse {
  detail: string;
  errors: string[];
}

// --- system ---------------------------------------------------------------
export interface Health {
  status: "ok";
  version: string;
  demo_mode: boolean;
  timezone: string;
  last_recompute_at: ISODateTime | null;
}

export interface MetricKindInfo {
  id: string;
  unit: string;
  description: string;
  day_anchor: "start" | "end";
}

// --- connectors -----------------------------------------------------------
export type ConnectorMode = "pull" | "push" | "stream";

export interface ConfigFieldInfo {
  name: string;
  env_var: string;
  description: string;
  secret: boolean;
  required: boolean;
  is_set: boolean;
  example: string | null;
}

export interface ConnectorInfo {
  id: string;
  display_name: string;
  description: string;
  modes: ConnectorMode[];
  enabled: boolean;
  configured: boolean;
  config_fields: ConfigFieldInfo[];
  interval_minutes: number | null;
  last_sync_at: ISODateTime | null;
  last_status: "ok" | "error" | "running" | null;
  last_error: string | null;
  events_total: number;
  push_url: string | null;
  docs_url: string | null;
}

export interface SyncRun {
  id: number;
  connector_id: string;
  trigger: "schedule" | "manual" | "push" | "stream" | "startup";
  started_at: ISODateTime;
  finished_at: ISODateTime | null;
  status: "running" | "ok" | "error";
  events_ingested: number;
  error: string | null;
}

export interface SyncAccepted {
  run_id: number;
}

export interface PushAccepted {
  accepted: number;
}

// --- events / manual entry ------------------------------------------------
export interface EventOut {
  source: string;
  source_event_id: string;
  kind: string;
  ts: ISODateTime;
  end_ts: ISODateTime | null;
  value: number;
  unit: string;
  attributes: Record<string, AttributeValue>;
  ingested_at: ISODateTime;
}

export interface EventsPage {
  items: EventOut[];
  next_before: ISODateTime | null;
  /** Opaque lossless cursor; pass as `cursor` for the next (older) page. null = no more pages. */
  next_cursor: string | null;
}

export interface ManualEntryIn {
  kind: string;
  value: number;
  unit?: string | null;
  ts?: ISODateTime | null;
  end_ts?: ISODateTime | null;
  note?: string | null;
}

// --- game -----------------------------------------------------------------
export interface Modifier {
  buff_id: string;
  name: string;
  multiplier: number;
}

export interface StatValue {
  id: StatId;
  name: string;
  description: string;
  icon: string | null;
  color: string | null;
  value: number;
  base_value: number;
  modifiers: Modifier[];
  level: number;
  xp: number;
  xp_into_level: number;
  xp_for_next_level: number;
  delta_7d: number;
}

export interface Buff {
  id: string;
  name: string;
  description: string;
  kind: "buff" | "debuff";
  icon: string | null;
  effects: Modifier[];
  affected_stats: StatId[];
  day: ISODate;
  reason: string;
}

export interface Streak {
  id: string;
  name: string;
  current: number;
  best: number;
  active_today: boolean;
}

export interface Character {
  name: string;
  title: string;
  level: number;
  total_xp: number;
  xp_into_level: number;
  xp_for_next_level: number;
  xp_today: number;
  stats: StatValue[];
  active_buffs: Buff[];
  streaks: Streak[];
  as_of: ISODate;
}

export interface StatInput {
  metric: string;
  field: "sum" | "avg" | "min" | "max" | "count";
  raw_value: number | null;
  unit: string;
  target: number;
  weight: number;
  score: number;
  contribution: number;
  note: string | null;
}

export interface StatBreakdown {
  stat_id: StatId;
  name: string;
  day: ISODate;
  value: number;
  base_value: number;
  daily_score: number;
  window_days: number;
  inputs: StatInput[];
  modifiers: Modifier[];
  explanation: string[];
}

export interface HistoryDay {
  day: ISODate;
  level: number;
  total_xp: number;
  xp_gained: number;
  stats: Record<StatId, number>;
  buffs: string[];
  /** id -> kind for every id in `buffs` (decision 0006). */
  buff_kinds: Record<string, "buff" | "debuff">;
}

export interface DailyMetric {
  day: ISODate;
  kind: string;
  unit: string;
  sum: number;
  avg: number;
  min: number;
  max: number;
  count: number;
}

export interface Quest {
  id: string;
  title: string;
  description: string;
  stat: StatId | null;
  day: ISODate;
  metric: string;
  target: number;
  progress: number;
  unit: string;
  completed: boolean;
  xp_reward: number;
}

export interface Achievement {
  id: string;
  title: string;
  description: string;
  icon: string | null;
  unlocked: boolean;
  unlocked_on: ISODate | null;
  progress: number;
}

export interface RecomputeResult {
  started_at: ISODateTime;
  finished_at: ISODateTime;
  days_computed: number;
  ok: boolean;
  error: string | null;
}

export interface RulesDoc {
  text: string;
  path: string;
}

export interface RulesIn {
  text: string;
}

export interface RulesValidation {
  valid: boolean;
  errors: string[];
}
