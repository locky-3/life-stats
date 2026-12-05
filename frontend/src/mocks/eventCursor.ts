/**
 * The `GET /events` cursor of CONTRACTS §4 / decision 0003, mirrored for the mock API: events are
 * ordered by `(ts, source, source_event_id)` descending and `next_cursor` is the urlsafe base64 of
 * the JSON array `[ts, source, source_event_id]` of the last item (core's encoding; opaque to clients).
 * Timestamps compare as instants at microsecond precision (what the database keeps), not as strings.
 */
import type { EventOut } from "../api/types";

/** `[instant in µs since the epoch, source, source_event_id]`. */
export type EventKey = readonly [bigint, string, string];

// Python datetimes and the API's UTC serialization use four-digit years 0001–9999.
const FIRST_INSTANT = -62135596800000000n;
const AFTER_LAST_INSTANT = 253402300800000000n;

function supportedInstant(micros: bigint): bigint | null {
  return micros >= FIRST_INSTANT && micros < AFTER_LAST_INSTANT ? micros : null;
}

const ISO_RE =
  /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.(\d{1,6})\d*)?)?(Z|[+-]\d{2}:?\d{2})?)?$/i;

function lastDayOfMonth(year: number, month: number): number {
  const date = new Date(0);
  date.setUTCFullYear(year, month, 0);
  return date.getUTCDate();
}

/**
 * Microseconds since the epoch for an ISO 8601 date-time, or null if it is not one (bad shape or an
 * out-of-range field such as Feb 30 or 24:00). With `localZone`, a timestamp without an offset
 * (including a bare date, read as midnight) is local wall time (the mock's configured timezone, like
 * the backend's `settings.timezone`); otherwise an offset is required.
 */
export function parseInstant(ts: string, options: { localZone?: boolean } = {}): bigint | null {
  const m = ISO_RE.exec(ts.trim());
  if (!m) return null;
  const [year, month, day, hour, minute, second = 0] = m.slice(1, 7).map((v) => Number(v ?? 0)) as number[];
  const fraction = m[7] ?? "";
  const zone = m[8];
  if (year === 0 || month! < 1 || month! > 12 || hour! > 23 || minute! > 59 || second > 59) return null;
  if (day! < 1 || day! > lastDayOfMonth(year!, month!)) return null;
  let millis: number;
  if (zone === undefined) {
    if (!options.localZone) return null;
    const local = new Date(2000, 0, 1);
    local.setFullYear(year!, month! - 1, day!);
    local.setHours(hour!, minute!, second, 0);
    millis = local.getTime();
  } else {
    let offsetMinutes = 0;
    if (zone.toUpperCase() !== "Z") {
      const digits = zone.replace(":", "");
      const h = Number(digits.slice(1, 3));
      const mm = Number(digits.slice(3, 5));
      if (h > 23 || mm > 59) return null;
      offsetMinutes = (zone.startsWith("-") ? -1 : 1) * (h * 60 + mm);
    }
    const utc = new Date(0);
    utc.setUTCFullYear(year!, month! - 1, day!);
    utc.setUTCHours(hour!, minute!, second, 0);
    millis = utc.getTime() - offsetMinutes * 60_000;
  }
  if (Number.isNaN(millis)) return null;
  return supportedInstant(BigInt(millis) * 1000n + BigInt(fraction.padEnd(6, "0")));
}

/**
 * A manual entry's `ts`/`end_ts` as pydantic reads it: an ISO date-time (offset-free means local
 * time) or a Unix timestamp number (seconds, or milliseconds above 2e10), as an instant in µs.
 */
export function parseEntryInstant(value: unknown): bigint | null {
  if (typeof value === "string") return parseInstant(value, { localZone: true });
  if (typeof value !== "number" || !Number.isFinite(value)) return null;
  const millis = Math.abs(value) > 2e10 ? value : value * 1000;
  if (Math.abs(millis) > 8.64e15) return null;
  const wholeMillis = Math.trunc(millis);
  const sub = Math.round((millis - wholeMillis) * 1000);
  return supportedInstant(BigInt(wholeMillis) * 1000n + BigInt(sub));
}

/** Microseconds since the epoch for an ISO timestamp with an offset; null without one or if invalid. */
export function instantMicros(ts: string): bigint | null {
  return parseInstant(ts);
}

/** `YYYY-MM-DDTHH:MM:SS[.ffffff]Z`: how the backend returns a stored instant (UTC, µs precision). */
export function formatInstant(micros: bigint): string {
  const millis = micros / 1000n - (micros % 1000n < 0n ? 1n : 0n);
  const sub = micros - millis * 1000n; // 0..999 µs beyond the millisecond
  const iso = new Date(Number(millis)).toISOString(); // ...THH:MM:SS.mmmZ
  const fraction = `${iso.slice(20, 23)}${sub.toString().padStart(3, "0")}`;
  return `${iso.slice(0, 19)}${/^0+$/.test(fraction) ? "" : `.${fraction}`}Z`;
}

export function eventKey(e: Pick<EventOut, "ts" | "source" | "source_event_id">): EventKey {
  const at = instantMicros(e.ts);
  if (at === null) throw new Error(`event ${e.source}/${e.source_event_id} has no valid ts: ${e.ts}`);
  return [at, e.source, e.source_event_id];
}

/**
 * Compares strings by Unicode code point, which is the byte order of their UTF-8 encoding: how
 * DuckDB orders VARCHARs. JavaScript's `<` compares UTF-16 code units instead, which puts astral
 * characters (surrogate pairs, e.g. U+1F600) before U+E000–U+FFFF.
 */
export function compareText(a: string, b: string): number {
  let i = 0;
  let j = 0;
  while (i < a.length && j < b.length) {
    const ca = a.codePointAt(i)!;
    const cb = b.codePointAt(j)!;
    if (ca !== cb) return ca < cb ? -1 : 1;
    i += ca > 0xffff ? 2 : 1;
    j += cb > 0xffff ? 2 : 1;
  }
  return i < a.length ? 1 : j < b.length ? -1 : 0;
}

/** Length in code points, like Python's `len(str)` (the contract's 256-character id limit). */
export function codePointLength(text: string): number {
  let n = 0;
  for (const _ of text) n++;
  return n;
}

/** True if the string is not valid Unicode (an unpaired surrogate), which UTF-8 cannot encode. */
export function hasLoneSurrogate(text: string): boolean {
  return /\p{Surrogate}/u.test(text);
}

/** Lexicographic compare: instants numerically, strings in code point (UTF-8 byte) order. */
export function compareKeys(a: EventKey, b: EventKey): number {
  if (a[0] !== b[0]) return a[0] < b[0] ? -1 : 1;
  return compareText(a[1], b[1]) || compareText(a[2], b[2]);
}

function toBase64Url(text: string): string {
  const bytes = new TextEncoder().encode(text);
  let binary = "";
  for (const b of bytes) binary += String.fromCharCode(b);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_");
}

function fromBase64Url(data: string): string | null {
  if (!/^[A-Za-z0-9_-]*={0,2}$/.test(data)) return null;
  try {
    const binary = atob(data.replace(/-/g, "+").replace(/_/g, "/"));
    return new TextDecoder("utf-8", { fatal: true }).decode(Uint8Array.from(binary, (c) => c.charCodeAt(0)));
  } catch {
    return null;
  }
}

export function encodeEventCursor(e: Pick<EventOut, "ts" | "source" | "source_event_id">): string {
  return toBase64Url(JSON.stringify([e.ts, e.source, e.source_event_id]));
}

/** The key a cursor points at, or null if it is not a valid cursor. */
export function decodeEventCursor(cursor: string): EventKey | null {
  const text = fromBase64Url(cursor);
  if (text === null) return null;
  let value: unknown;
  try {
    value = JSON.parse(text);
  } catch {
    return null;
  }
  if (!Array.isArray(value) || value.length !== 3 || !value.every((v) => typeof v === "string")) return null;
  const [ts, source, id] = value as [string, string, string];
  const at = instantMicros(ts);
  if (at === null || !/^[a-z][a-z0-9_]*$/.test(source)) return null;
  const length = codePointLength(id);
  if (length < 1 || length > 256 || hasLoneSurrogate(id)) return null;
  return [at, source, id];
}
