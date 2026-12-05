/**
 * The `GET /events` cursor of CONTRACTS §4 / decision 0003, mirrored for the mock API: events are
 * ordered by `(ts, source, source_event_id)` descending and `next_cursor` is the urlsafe base64 of
 * the JSON array `[ts, source, source_event_id]` of the last item (core's encoding; opaque to clients).
 * Timestamps compare as instants at microsecond precision (what the database keeps), not as strings.
 */
import type { EventOut } from "../api/types";

/** `[instant in µs since the epoch, source, source_event_id]`. */
export type EventKey = readonly [bigint, string, string];

const ISO_RE = /^(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?)(?:\.(\d+))?(Z|[+-]\d{2}:?\d{2})$/i;

/** Microseconds since the epoch for an ISO timestamp with an offset; null without one or if invalid. */
export function instantMicros(ts: string): bigint | null {
  const m = ISO_RE.exec(ts.trim());
  if (!m) return null;
  const [, wall, fraction = "", zone] = m;
  const millis = Date.parse(
    `${wall!.replace(" ", "T")}${zone!.toUpperCase() === "Z" ? "Z" : normalizeZone(zone!)}`,
  );
  if (Number.isNaN(millis)) return null;
  const micros = BigInt((fraction + "000000").slice(0, 6));
  return BigInt(millis) * 1000n + micros;
}

function normalizeZone(zone: string): string {
  return zone.includes(":") ? zone : `${zone.slice(0, 3)}:${zone.slice(3)}`;
}

export function eventKey(e: Pick<EventOut, "ts" | "source" | "source_event_id">): EventKey {
  const at = instantMicros(e.ts);
  if (at === null) throw new Error(`event ${e.source}/${e.source_event_id} has no valid ts: ${e.ts}`);
  return [at, e.source, e.source_event_id];
}

/** Lexicographic compare, strings by code unit like the database's binary collation. */
export function compareKeys(a: EventKey, b: EventKey): number {
  if (a[0] !== b[0]) return a[0] < b[0] ? -1 : 1;
  if (a[1] !== b[1]) return a[1] < b[1] ? -1 : 1;
  if (a[2] !== b[2]) return a[2] < b[2] ? -1 : 1;
  return 0;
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
  if (at === null || !/^[a-z][a-z0-9_]*$/.test(source) || id.length < 1 || id.length > 256) return null;
  return [at, source, id];
}
