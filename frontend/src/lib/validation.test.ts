import { describe, expect, it } from "vitest";
import { METRIC_KINDS } from "../mocks/fixtures";
import { CUSTOM_OPTION, precheckRules, validateManualEntry, type ManualEntryForm } from "./validation";

const base: ManualEntryForm = { kind: "", customName: "", value: "", unit: "", ts: "", endTs: "", note: "" };
const v = (patch: Partial<ManualEntryForm>) => validateManualEntry({ ...base, ...patch }, METRIC_KINDS);

describe("validateManualEntry", () => {
  it("requires a kind and a value", () => {
    const r = v({});
    expect(r.payload).toBeNull();
    expect(r.errors.kind).toBeDefined();
    expect(r.errors.value).toBe("Enter a value.");
  });

  it("builds a payload with the canonical unit for known kinds", () => {
    const r = v({ kind: "learning", value: "45", note: "  DuckDB docs  " });
    expect(r.errors).toEqual({});
    expect(r.payload).toEqual({
      kind: "learning",
      value: 45,
      unit: "minutes",
      ts: null,
      end_ts: null,
      note: "DuckDB docs",
    });
  });

  it("accepts a decimal comma", () => {
    expect(v({ kind: "temperature", value: "21,5" }).payload?.value).toBe(21.5);
  });

  it("rejects non-numbers, negatives and out-of-range moods", () => {
    expect(v({ kind: "steps", value: "lots" }).errors.value).toBe("Enter a number.");
    expect(v({ kind: "steps", value: "-3" }).errors.value).toBe("Value can't be negative.");
    expect(v({ kind: "temperature", value: "-3" }).errors.value).toBeUndefined();
    expect(v({ kind: "mood", value: "6" }).errors.value).toBe("Mood is a score from 1 to 5.");
    expect(v({ kind: "mood", value: "0" }).errors.value).toBe("Mood is a score from 1 to 5.");
  });

  it("rejects unknown kinds and mismatched units", () => {
    expect(v({ kind: "mana", value: "1" }).errors.kind).toBe("Unknown metric kind.");
    expect(v({ kind: "steps", value: "1", unit: "km" }).errors.unit).toBe("steps is measured in count.");
  });

  it("validates custom metrics", () => {
    expect(v({ kind: CUSTOM_OPTION, value: "1" }).errors).toMatchObject({
      customName: "Name your custom metric.",
      unit: "Custom metrics need a unit.",
    });
    expect(
      v({ kind: CUSTOM_OPTION, customName: "push-ups", unit: "reps", value: "1" }).errors.customName,
    ).toMatch(/lowercase/);
    expect(
      v({ kind: CUSTOM_OPTION, customName: "a".repeat(64), unit: "x", value: "1" }).errors.customName,
    ).toBeDefined();
    const ok = v({ kind: CUSTOM_OPTION, customName: "Pushups", unit: "reps", value: "40" });
    expect(ok.payload).toMatchObject({ kind: "custom.pushups", unit: "reps", value: 40 });
  });

  it("validates times", () => {
    expect(v({ kind: "sleep", value: "400", ts: "nope" }).errors.ts).toBe("Invalid date/time.");
    const tz = process.env.TZ;
    process.env.TZ = "Europe/Warsaw";
    try {
      expect(v({ kind: "sleep", value: "400", ts: "2026-03-29T02:30" }).errors.ts).toMatch(
        /does not exist here/,
      );
    } finally {
      if (tz === undefined) delete process.env.TZ;
      else process.env.TZ = tz;
    }
    expect(v({ kind: "sleep", value: "400", ts: "2999-01-01T00:00" }).errors.ts).toBe(
      "That's in the future.",
    );
    expect(
      v({ kind: "sleep", value: "400", ts: "2026-01-02T08:00", endTs: "2026-01-01T23:00" }).errors.endTs,
    ).toBe("End must be after the start.");
    const ok = v({ kind: "sleep", value: "400", ts: "2026-01-01T23:00", endTs: "2026-01-02T07:00" });
    expect(ok.payload?.ts).toMatch(/^2026-01-01T23:00:00[+-]\d\d:\d\d$/);
    expect(ok.payload?.end_ts).toMatch(/^2026-01-02T07:00:00/);
  });

  it("caps the note length", () => {
    expect(v({ kind: "mood", value: "3", note: "x".repeat(501) }).errors.note).toMatch(/500/);
    expect(v({ kind: "mood", value: "3", note: "x".repeat(500) }).payload).not.toBeNull();
  });
});

describe("precheckRules", () => {
  it("accepts a plausible rules file", () => {
    expect(precheckRules("version: 1\nstats: []\n")).toEqual([]);
  });
  it("rejects empty text", () => {
    expect(precheckRules("   \n")).toEqual(["The rules file is empty."]);
  });
  it("leaves YAML syntax to the server (quoted keys, flow style, tabs in scalars, no version)", () => {
    for (const text of [
      '"version": 1\nstats: []\n',
      "'version': 1\n",
      "{version: 1, stats: []}\n",
      "version: 1\nnote: |\n  a\tb\n",
      "stats: []\n",
      "---\nversion: 1\n...\n",
    ])
      expect(precheckRules(text)).toEqual([]);
  });
  it("enforces the 200k size cap in code points, like the server", () => {
    expect(precheckRules(`version: 1\n#${"x".repeat(200_000)}`)).toEqual([
      "Rules text is 200,012 characters; the limit is 200,000.",
    ]);
    // 100k astral characters are 200k UTF-16 units but only 100k code points.
    expect(precheckRules(`version: 1\n#${"💪".repeat(100_000)}`)).toEqual([]);
  });
});
