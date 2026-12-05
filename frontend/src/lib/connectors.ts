/**
 * Example JSON bodies for PUSH connectors, in each connector's own payload format
 * (the backend rejects anything else with HTTP 400):
 * - `webhook`: `{"events": [{kind, value, unit?, ts?, end_ts?}]}` (or a bare array of events)
 * - `manual`: one `ManualEntryIn` object
 * - `apple_health`: iOS Shortcuts samples, `{"samples": [{type, value, start, end}]}` with ISO times
 */
export function pushExampleBody(connectorId: string, now: Date = new Date()): string | null {
  switch (connectorId) {
    case "webhook":
      return JSON.stringify({ events: [{ kind: "mood", value: 4 }] });
    case "manual":
      return JSON.stringify({ kind: "mood", value: 4, note: "Logged from a script" });
    case "apple_health": {
      const end = new Date(now);
      end.setMinutes(0, 0, 0);
      const start = new Date(end.getTime() - 60 * 60 * 1000);
      return JSON.stringify({
        samples: [{ type: "steps", value: 1234, start: isoWithOffset(start), end: isoWithOffset(end) }],
      });
    }
    default:
      return null;
  }
}

/** curl example for a PUSH connector. Uses the env var name, never a token value. */
export function curlExample(pushUrl: string, connectorId: string, now?: Date): string {
  const body = pushExampleBody(connectorId, now);
  return [
    `curl -X POST "${pushUrl}" \\`,
    `  -H "Authorization: Bearer $STATQUEST_WEBHOOK_TOKEN" \\`,
    `  -H "Content-Type: application/json" \\`,
    // Unknown connectors: point at a file rather than guess a payload format they would reject.
    body ? `  -d '${body}'` : `  --data-binary @payload.json  # format: see this connector's docs`,
  ].join("\n");
}

/** Local wall time with its UTC offset, e.g. `2026-12-05T08:00:00+01:00`. */
export function isoWithOffset(d: Date): string {
  const pad = (n: number) => String(Math.trunc(Math.abs(n))).padStart(2, "0");
  const offset = -d.getTimezoneOffset();
  const sign = offset >= 0 ? "+" : "-";
  return (
    `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}` +
    `T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}` +
    `${sign}${pad(offset / 60)}:${pad(offset % 60)}`
  );
}

/** Where repo-relative `docs_url`s (CONTRACTS §2, e.g. `docs/connectors/github.md`) are published. */
export const DOCS_BASE_URL: string =
  import.meta.env.VITE_DOCS_BASE_URL || "https://github.com/locky-3/life-stats/blob/main/";

/**
 * A safe, absolute link for a connector's `docs_url`: http(s) URLs as they are, repo-relative paths
 * resolved against `DOCS_BASE_URL`. Anything else (other schemes, `..`, absolute paths) gets no link.
 */
export function docsHref(docsUrl: string | null | undefined, base: string = DOCS_BASE_URL): string | null {
  if (!docsUrl) return null;
  if (/^https?:\/\//i.test(docsUrl)) {
    try {
      return new URL(docsUrl).toString();
    } catch {
      return null;
    }
  }
  const segments = docsUrl.split("/");
  if (!/^[\w.\-/]+$/.test(docsUrl) || docsUrl.startsWith("/") || segments.some((s) => s === ".." || s === ""))
    return null;
  try {
    const baseUrl = new URL(base.endsWith("/") ? base : `${base}/`);
    if (baseUrl.protocol !== "https:" && baseUrl.protocol !== "http:") return null;
    return new URL(docsUrl, baseUrl).toString();
  } catch {
    return null;
  }
}

/** Resolve an API-relative push URL against the current origin. */
export function absoluteUrl(path: string, origin: string = window.location.origin): string {
  try {
    return new URL(path, origin).toString();
  } catch {
    return path;
  }
}
