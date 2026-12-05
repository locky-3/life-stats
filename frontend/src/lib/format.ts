/** Formatting helpers. Pure functions, unit-tested in format.test.ts. */

const nf0 = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
const nf1 = new Intl.NumberFormat("en-US", { maximumFractionDigits: 1 });

/** 12345 → "12,345"; 12.34 → "12.3". Non-finite values render as an em dash. */
export function formatNumber(value: number | null | undefined, maxFractionDigits = 1): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  if (maxFractionDigits === 0) return nf0.format(value);
  if (maxFractionDigits === 1) return nf1.format(value);
  return new Intl.NumberFormat("en-US", { maximumFractionDigits: maxFractionDigits }).format(value);
}

/** 1234 → "1.2k", 2_500_000 → "2.5M". */
export function formatCompact(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  const abs = Math.abs(value);
  if (abs >= 1_000_000) return `${trimZero((value / 1_000_000).toFixed(1))}M`;
  if (abs >= 10_000) return `${Math.round(value / 1000)}k`;
  if (abs >= 1_000) return `${trimZero((value / 1000).toFixed(1))}k`;
  return formatNumber(value, abs < 10 ? 1 : 0);
}

function trimZero(s: string): string {
  return s.endsWith(".0") ? s.slice(0, -2) : s;
}

/** Minutes → "5h 10m", "45m", "0m". Negative values get a leading minus. */
export function formatMinutes(minutes: number | null | undefined): string {
  if (minutes === null || minutes === undefined || !Number.isFinite(minutes)) return "—";
  const sign = minutes < 0 ? "-" : "";
  const total = Math.round(Math.abs(minutes));
  const h = Math.floor(total / 60);
  const m = total % 60;
  if (h === 0) return `${sign}${m}m`;
  if (m === 0) return `${sign}${h}h`;
  return `${sign}${h}h ${m}m`;
}

/** Seconds → "1m 05s" / "42s" / "1h 02m". Used for sync run durations. */
export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds) || seconds < 0) return "—";
  if (seconds < 1) return `${Math.round(seconds * 1000)}ms`;
  const total = Math.round(seconds);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) return `${h}h ${String(m).padStart(2, "0")}m`;
  if (m > 0) return `${m}m ${String(s).padStart(2, "0")}s`;
  return `${s}s`;
}

/** A metric value with its unit, in the most readable form for that unit. */
export function formatMetric(value: number | null | undefined, unit: string): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "no data";
  switch (unit) {
    case "minutes":
      return formatMinutes(value);
    case "count":
      return formatNumber(value, 0);
    case "meters":
      return value >= 1000 ? `${formatNumber(value / 1000, 1)} km` : `${formatNumber(value, 0)} m`;
    case "kcal":
      return `${formatNumber(value, 0)} kcal`;
    case "bpm":
      return `${formatNumber(value, 0)} bpm`;
    case "ms":
      return `${formatNumber(value, 0)} ms`;
    case "ppm":
      return `${formatNumber(value, 0)} ppm`;
    case "celsius":
      return `${formatNumber(value, 1)} °C`;
    case "percent":
      return `${formatNumber(value, 0)}%`;
    case "score":
      return `${formatNumber(value, 1)} / 5`;
    default:
      return unit ? `${formatNumber(value, 1)} ${unit}` : formatNumber(value, 1);
  }
}

/** 0.8 → "×0.8", 1.15 → "×1.15". */
export function formatMultiplier(multiplier: number): string {
  return `×${trimZero(multiplier.toFixed(2).replace(/0$/, ""))}`;
}

/** 0.8 → "-20%", 1.1 → "+10%". */
export function formatMultiplierPercent(multiplier: number): string {
  const pct = Math.round((multiplier - 1) * 100);
  return `${pct > 0 ? "+" : ""}${pct}%`;
}

/** Stat delta with sign: 3.24 → "+3.2", -0.04 → "0", -5 → "−5". */
export function formatDelta(delta: number): string {
  const rounded = Math.round(delta * 10) / 10;
  if (rounded === 0) return "±0";
  return rounded > 0 ? `+${formatNumber(rounded)}` : `−${formatNumber(Math.abs(rounded))}`;
}

/** 0.4567 → "46%". */
export function formatPercent(fraction: number, digits = 0): string {
  if (!Number.isFinite(fraction)) return "—";
  return `${(fraction * 100).toFixed(digits)}%`;
}

export function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value));
}

/** A safe 0..1 fraction (handles zero / negative denominators). */
export function fraction(part: number, whole: number): number {
  if (!Number.isFinite(part) || !Number.isFinite(whole) || whole <= 0) return 0;
  return clamp(part / whole, 0, 1);
}

/** "2026-12-05" → "Dec 5" (or "Sat, Dec 5" with weekday). Parsed as a calendar date (no tz shift). */
export function formatDay(day: string, options: { weekday?: boolean; year?: boolean } = {}): string {
  const date = parseDay(day);
  if (!date) return day;
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    weekday: options.weekday ? "short" : undefined,
    year: options.year ? "numeric" : undefined,
    timeZone: "UTC",
  }).format(date);
}

export function parseDay(day: string): Date | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(day);
  if (!m) return null;
  return new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])));
}

/** Date → "YYYY-MM-DD" in UTC. */
export function toISODate(date: Date): string {
  return date.toISOString().slice(0, 10);
}

/** Add `days` (may be negative) to a "YYYY-MM-DD" calendar date. */
export function addDays(day: string, days: number): string {
  const date = parseDay(day);
  if (!date) return day;
  date.setUTCDate(date.getUTCDate() + days);
  return toISODate(date);
}

/** Relative time: "just now", "5 min ago", "3 h ago", "2 days ago", or a date for older values. */
export function formatRelative(iso: string | null | undefined, now: Date = new Date()): string {
  if (!iso) return "never";
  const then = new Date(iso);
  if (Number.isNaN(then.getTime())) return "unknown";
  const diff = (now.getTime() - then.getTime()) / 1000;
  if (diff < 0) return "in the future";
  if (diff < 45) return "just now";
  if (diff < 3600) return `${Math.round(diff / 60)} min ago`;
  if (diff < 86400) return `${Math.round(diff / 3600)} h ago`;
  const days = Math.round(diff / 86400);
  if (days < 30) return `${days} day${days === 1 ? "" : "s"} ago`;
  return then.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
}

/**
 * Local datetime-local input value ("2026-12-05T14:30") → ISO string with the local offset.
 * Wall times that do not exist locally (skipped by a DST change, e.g. 02:30 on the spring-forward
 * night) return null instead of being silently shifted by an hour.
 */
export function localInputToISO(value: string): string | null {
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?$/.test(value)) return null;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return null;
  const wall = value.length === 16 ? `${value}:00` : value;
  const offsetMin = -date.getTimezoneOffset();
  const sign = offsetMin >= 0 ? "+" : "-";
  const abs = Math.abs(offsetMin);
  const pad = (n: number) => String(n).padStart(2, "0");
  const base = `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
  if (base !== wall) return null;
  return `${base}${sign}${pad(Math.floor(abs / 60))}:${pad(abs % 60)}`;
}

/** Date → value for an <input type="datetime-local"> in local time. */
export function toLocalInputValue(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

/** "deep_work" → "Deep work", "custom.pushups" → "Pushups (custom)". */
export function humanizeKind(kind: string): string {
  if (kind.startsWith("custom.")) return `${capitalize(kind.slice(7).replace(/_/g, " "))} (custom)`;
  if (kind === "hrv") return "HRV";
  if (kind === "co2") return "CO₂";
  if (kind === "resting_hr") return "Resting HR";
  return capitalize(kind.replace(/_/g, " "));
}

export function capitalize(s: string): string {
  return s ? s[0]!.toUpperCase() + s.slice(1) : s;
}

/** Bytes → "1.5 MB". */
export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return "—";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let v = bytes;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i++;
  }
  return `${i === 0 ? v : trimZero(v.toFixed(1))} ${units[i]}`;
}
