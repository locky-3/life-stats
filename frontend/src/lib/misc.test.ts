import { describe, expect, it } from "vitest";
import { EditorState } from "@codemirror/state";
import { absoluteUrl, curlExample, docsHref, isoWithOffset, pushExampleBody } from "./connectors";
import { errorsToDiagnostics } from "./rulesDiagnostics";
import { localToday } from "./today";

describe("connectors helpers", () => {
  it("builds a curl example that uses the env var, never a token", () => {
    const text = curlExample("http://localhost:8000/api/v1/connectors/webhook/push", "webhook");
    expect(text).toContain('curl -X POST "http://localhost:8000/api/v1/connectors/webhook/push"');
    expect(text).toContain("Bearer $STATQUEST_WEBHOOK_TOKEN");
    expect(text).toContain('"kind":"mood"');
  });
  /** The JSON after `-d '` in a curl example. */
  const bodyOf = (curl: string) => JSON.parse(/-d '(.*)'$/m.exec(curl)![1]!) as Record<string, unknown>;
  const NOW = new Date("2026-12-05T10:42:13Z");

  it("uses the webhook's events envelope only for the webhook", () => {
    expect(bodyOf(curlExample("http://x/api/v1/connectors/webhook/push", "webhook", NOW))).toEqual({
      events: [{ kind: "mood", value: 4 }],
    });
  });

  it("sends a single ManualEntryIn object to the manual connector", () => {
    const body = bodyOf(curlExample("http://x/api/v1/connectors/manual/push", "manual", NOW));
    expect(body).not.toHaveProperty("events");
    // Only ManualEntryIn fields (CONTRACTS §4 / api/schemas.py), with a numeric value.
    for (const key of Object.keys(body))
      expect(["kind", "value", "unit", "ts", "end_ts", "note"]).toContain(key);
    expect(body).toMatchObject({ kind: "mood", value: 4 });
  });

  it("sends iOS Shortcuts samples with offset timestamps to Apple Health", () => {
    const body = bodyOf(curlExample("http://x/api/v1/connectors/apple_health/push", "apple_health", NOW));
    expect(Object.keys(body)).toEqual(["samples"]);
    const samples = body.samples as Array<Record<string, unknown>>;
    expect(samples).toHaveLength(1);
    const [sample] = samples;
    expect(Object.keys(sample!).sort()).toEqual(["end", "start", "type", "value"]);
    expect(sample).toMatchObject({ type: "steps", value: 1234 });
    const iso = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$/;
    expect(sample!.start).toMatch(iso);
    expect(sample!.end).toMatch(iso);
    expect(Date.parse(sample!.end as string) - Date.parse(sample!.start as string)).toBe(3_600_000);
  });

  it("does not invent a payload for unknown push connectors", () => {
    expect(pushExampleBody("someday_connector")).toBeNull();
    const text = curlExample("http://x/api/v1/connectors/someday_connector/push", "someday_connector");
    expect(text).toContain("--data-binary @payload.json");
    expect(text).not.toContain("-d '");
  });

  it("formats local times with their UTC offset", () => {
    const d = new Date("2026-06-01T12:00:00Z");
    expect(Date.parse(isoWithOffset(d))).toBe(d.getTime());
  });

  it("turns repo-relative docs paths into links and rejects unsafe ones", () => {
    const base = "https://example.test/repo/blob/main/";
    expect(docsHref("docs/connectors/github.md", base)).toBe(
      "https://example.test/repo/blob/main/docs/connectors/github.md",
    );
    expect(docsHref("docs/connectors/x.md", "https://example.test/tree")).toBe(
      "https://example.test/tree/docs/connectors/x.md",
    );
    expect(docsHref("https://docs.example.test/strava", base)).toBe("https://docs.example.test/strava");
    for (const bad of [
      "javascript:alert(1)",
      "../secrets.md",
      "docs/../../x.md",
      "/etc/passwd",
      "docs//x.md",
      "a b.md",
    ])
      expect(docsHref(bad, base)).toBeNull();
    expect(docsHref("docs/x.md", "javascript:alert(1)//")).toBeNull();
    expect(docsHref(null, base)).toBeNull();
    expect(docsHref("docs/connectors/github.md")).toMatch(/^https:\/\/.+\/docs\/connectors\/github\.md$/);
  });

  it("resolves push URLs against an origin", () => {
    expect(absoluteUrl("/api/v1/x", "http://127.0.0.1:8080")).toBe("http://127.0.0.1:8080/api/v1/x");
    expect(absoluteUrl("/api/v1/x", "not a url")).toBe("/api/v1/x");
  });
});

describe("errorsToDiagnostics", () => {
  it("maps 'line N' errors onto the document and ignores the rest", () => {
    const state = EditorState.create({ doc: "version: 1\nstats:\n  - target: 0\n" });
    const diags = errorsToDiagnostics(state, [
      "line 3: target must be > 0",
      "stats[0].id: required",
      "line 99: out of range",
    ]);
    expect(diags).toHaveLength(1);
    expect(diags[0]).toMatchObject({ severity: "error", message: "line 3: target must be > 0" });
    expect(state.doc.sliceString(diags[0]!.from, diags[0]!.to)).toBe("  - target: 0");
  });
});

describe("localToday", () => {
  it("formats the local calendar date", () => {
    expect(localToday(new Date(2026, 0, 9, 23, 59))).toBe("2026-01-09");
  });
});
