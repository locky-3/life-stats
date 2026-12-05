import { describe, expect, it } from "vitest";
import {
  addDays,
  clamp,
  formatBytes,
  formatCompact,
  formatDay,
  formatDelta,
  formatDuration,
  formatMetric,
  formatMinutes,
  formatMultiplier,
  formatMultiplierPercent,
  formatNumber,
  formatPercent,
  formatRelative,
  fraction,
  humanizeKind,
  localInputToISO,
  parseDay,
  toLocalInputValue,
} from "./format";

describe("numbers", () => {
  it("formats with grouping and rounding", () => {
    expect(formatNumber(12345)).toBe("12,345");
    expect(formatNumber(12.345)).toBe("12.3");
    expect(formatNumber(12.345, 0)).toBe("12");
    expect(formatNumber(1.23456, 3)).toBe("1.235");
    expect(formatNumber(null)).toBe("—");
    expect(formatNumber(Number.NaN)).toBe("—");
    expect(formatNumber(Infinity)).toBe("—");
  });

  it("formats compact numbers", () => {
    expect(formatCompact(950)).toBe("950");
    expect(formatCompact(1234)).toBe("1.2k");
    expect(formatCompact(2000)).toBe("2k");
    expect(formatCompact(16000)).toBe("16k");
    expect(formatCompact(2_500_000)).toBe("2.5M");
    expect(formatCompact(3.14)).toBe("3.1");
    expect(formatCompact(undefined)).toBe("—");
  });

  it("formats percentages, deltas and multipliers", () => {
    expect(formatPercent(0.4567)).toBe("46%");
    expect(formatPercent(0.4567, 1)).toBe("45.7%");
    expect(formatPercent(Number.NaN)).toBe("—");
    expect(formatDelta(3.24)).toBe("+3.2");
    expect(formatDelta(-5)).toBe("−5");
    expect(formatDelta(-0.04)).toBe("±0");
    expect(formatMultiplier(0.8)).toBe("×0.8");
    expect(formatMultiplier(1.15)).toBe("×1.15");
    expect(formatMultiplier(1)).toBe("×1");
    expect(formatMultiplierPercent(0.8)).toBe("-20%");
    expect(formatMultiplierPercent(1.1)).toBe("+10%");
  });

  it("clamps and computes safe fractions", () => {
    expect(clamp(150, 0, 100)).toBe(100);
    expect(clamp(-1, 0, 100)).toBe(0);
    expect(fraction(5, 10)).toBe(0.5);
    expect(fraction(15, 10)).toBe(1);
    expect(fraction(5, 0)).toBe(0);
    expect(fraction(Number.NaN, 10)).toBe(0);
  });

  it("formats bytes", () => {
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(1536)).toBe("1.5 KB");
    expect(formatBytes(1024 ** 3)).toBe("1 GB");
    expect(formatBytes(-1)).toBe("—");
  });
});

describe("durations", () => {
  it("formats minutes as hours and minutes", () => {
    expect(formatMinutes(310)).toBe("5h 10m");
    expect(formatMinutes(45)).toBe("45m");
    expect(formatMinutes(0)).toBe("0m");
    expect(formatMinutes(120)).toBe("2h");
    expect(formatMinutes(59.6)).toBe("1h");
    expect(formatMinutes(-90)).toBe("-1h 30m");
    expect(formatMinutes(null)).toBe("—");
  });

  it("formats seconds", () => {
    expect(formatDuration(0.25)).toBe("250ms");
    expect(formatDuration(42)).toBe("42s");
    expect(formatDuration(65)).toBe("1m 05s");
    expect(formatDuration(3720)).toBe("1h 02m");
    expect(formatDuration(-1)).toBe("—");
    expect(formatDuration(null)).toBe("—");
  });
});

describe("metric values", () => {
  it.each([
    [310, "minutes", "5h 10m"],
    [6244, "count", "6,244"],
    [4700, "meters", "4.7 km"],
    [800, "meters", "800 m"],
    [310.4, "kcal", "310 kcal"],
    [58, "bpm", "58 bpm"],
    [42, "ms", "42 ms"],
    [1078, "ppm", "1,078 ppm"],
    [22.43, "celsius", "22.4 °C"],
    [41, "percent", "41%"],
    [4, "score", "4 / 5"],
    [40, "reps", "40 reps"],
    [3.5, "", "3.5"],
  ])("%s %s → %s", (value, unit, expected) => {
    expect(formatMetric(value, unit)).toBe(expected);
  });

  it("handles missing values", () => {
    expect(formatMetric(null, "count")).toBe("no data");
  });

  it("humanizes metric kinds", () => {
    expect(humanizeKind("deep_work")).toBe("Deep work");
    expect(humanizeKind("custom.push_ups")).toBe("Push ups (custom)");
    expect(humanizeKind("hrv")).toBe("HRV");
    expect(humanizeKind("co2")).toBe("CO₂");
    expect(humanizeKind("resting_hr")).toBe("Resting HR");
  });
});

describe("dates", () => {
  it("parses and formats calendar days without timezone drift", () => {
    expect(parseDay("2026-12-05")?.toISOString()).toBe("2026-12-05T00:00:00.000Z");
    expect(parseDay("bad")).toBeNull();
    expect(formatDay("2026-12-05")).toBe("Dec 5");
    expect(formatDay("2026-12-05", { weekday: true })).toBe("Sat, Dec 5");
    expect(formatDay("2026-12-05", { year: true })).toBe("Dec 5, 2026");
    expect(formatDay("nope")).toBe("nope");
  });

  it("adds days across month and year boundaries", () => {
    expect(addDays("2026-12-05", -29)).toBe("2026-11-06");
    expect(addDays("2026-12-31", 1)).toBe("2027-01-01");
    expect(addDays("2024-03-01", -1)).toBe("2024-02-29");
  });

  it("formats relative times", () => {
    const now = new Date("2026-12-05T12:00:00Z");
    expect(formatRelative(null, now)).toBe("never");
    expect(formatRelative("garbage", now)).toBe("unknown");
    expect(formatRelative("2026-12-05T11:59:50Z", now)).toBe("just now");
    expect(formatRelative("2026-12-05T11:55:00Z", now)).toBe("5 min ago");
    expect(formatRelative("2026-12-05T09:00:00Z", now)).toBe("3 h ago");
    expect(formatRelative("2026-12-04T12:00:00Z", now)).toBe("1 day ago");
    expect(formatRelative("2026-12-01T12:00:00Z", now)).toBe("4 days ago");
    expect(formatRelative("2026-12-06T12:00:00Z", now)).toBe("in the future");
    expect(formatRelative("2025-01-01T12:00:00Z", now)).toBe("Jan 1, 2025");
  });

  it("converts datetime-local values to ISO with the local offset", () => {
    const iso = localInputToISO("2026-12-05T14:30");
    expect(iso).toMatch(/^2026-12-05T14:30:00[+-]\d{2}:\d{2}$/);
    expect(new Date(iso!).getTime()).toBe(new Date("2026-12-05T14:30").getTime());
    expect(localInputToISO("2026-12-05")).toBeNull();
    expect(localInputToISO("")).toBeNull();
    expect(toLocalInputValue(new Date(2026, 11, 5, 9, 7))).toBe("2026-12-05T09:07");
  });

  it("rejects wall times skipped by a DST change instead of shifting them", () => {
    const tz = process.env.TZ;
    process.env.TZ = "Europe/Warsaw";
    try {
      expect(localInputToISO("2026-03-29T02:30")).toBeNull();
      expect(localInputToISO("2026-03-29T03:30")).toBe("2026-03-29T03:30:00+02:00");
      expect(localInputToISO("2026-03-29T01:59:59")).toBe("2026-03-29T01:59:59+01:00");
      // The repeated autumn hour exists, so it is accepted.
      expect(localInputToISO("2026-10-25T02:30")).toMatch(/^2026-10-25T02:30:00\+0[12]:00$/);
    } finally {
      if (tz === undefined) delete process.env.TZ;
      else process.env.TZ = tz;
    }
  });
});
