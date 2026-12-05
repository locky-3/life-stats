import { describe, expect, it } from "vitest";
import { EditorState } from "@codemirror/state";
import { absoluteUrl, curlExample } from "./connectors";
import { errorsToDiagnostics } from "./rulesDiagnostics";
import { localToday } from "./today";

describe("connectors helpers", () => {
  it("builds a curl example that uses the env var, never a token", () => {
    const text = curlExample("http://localhost:8000/api/v1/connectors/webhook/push");
    expect(text).toContain('curl -X POST "http://localhost:8000/api/v1/connectors/webhook/push"');
    expect(text).toContain("Bearer $STATQUEST_WEBHOOK_TOKEN");
    expect(text).toContain('"kind":"mood"');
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
