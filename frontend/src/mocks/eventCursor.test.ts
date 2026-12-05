import { describe, expect, it } from "vitest";
import { getResponse } from "msw";
import type { EventOut, EventsPage } from "../api/types";
import { createHandlers, createMockState } from "./handlers";
import {
  compareText,
  decodeEventCursor,
  encodeEventCursor,
  formatInstant,
  instantMicros,
  parseInstant,
} from "./eventCursor";

const ev = (id: string, ts: string, source = "manual"): EventOut => ({
  source,
  source_event_id: id,
  kind: "mood",
  ts,
  end_ts: null,
  value: 3,
  unit: "score",
  attributes: {},
  ingested_at: "2026-12-05T12:00:00Z",
});

/**
 * Traps for a naive implementation: equal instants written with different offsets, ties broken by
 * source then id, microseconds that a millisecond clock would merge, and string order != time order.
 */
const EVENTS: EventOut[] = [
  ev("a", "2026-12-05T09:00:00Z"),
  ev("b", "2026-12-05T10:00:00+01:00"), // same instant as "a"
  ev("c", "2026-12-05T09:00:00Z", "webhook"), // same instant, greater source
  ev("d", "2026-12-05T09:00:00.000002Z"),
  ev("e", "2026-12-05T09:00:00.000001Z"),
  ev("f", "2026-12-05T10:30:00+02:00"), // 08:30Z: sorts after "a" as a string, but is earlier
  ev("g", "2026-12-04T23:59:59.999999-01:00"), // 2026-12-05T00:59:59.999999Z
];
/** (ts, source, source_event_id) descending. */
const EXPECTED = ["d", "e", "c", "b", "a", "f", "g"];

function setup(events: EventOut[] = EVENTS) {
  const state = createMockState({ today: "2026-12-05" });
  state.manualEvents = events.map((e) => ({ ...e }));
  const handlers = createHandlers(state);
  const call = async (qs: string, init?: RequestInit) => {
    const res = (await getResponse(handlers, new Request(`http://x/api/v1/events?${qs}`, init)))!;
    return { status: res.status, body: (await res.json()) as EventsPage };
  };
  return { state, handlers, call };
}

async function pageAll(call: ReturnType<typeof setup>["call"], qs: string, limit: number) {
  const pages: string[][] = [];
  let cursor: string | null = null;
  do {
    const { body }: { body: EventsPage } = await call(
      `${qs}&limit=${limit}${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ""}`,
    );
    pages.push(body.items.map((e) => e.source_event_id));
    cursor = body.next_cursor;
    if (pages.length > 20) throw new Error("paging did not terminate");
  } while (cursor);
  return pages;
}

describe("mock GET /events paging (CONTRACTS §4, decision 0003)", () => {
  it("orders by (instant, source, source_event_id) descending", async () => {
    const { call } = setup();
    const { body } = await call("limit=100");
    expect(body.items.map((e) => e.source_event_id)).toEqual(EXPECTED);
    expect(body.next_cursor).toBeNull();
  });

  it.each([1, 2, 3, 4])("pages with next_cursor without gaps or duplicates (limit %i)", async (limit) => {
    const { call } = setup();
    const pages = await pageAll(call, "", limit);
    expect(pages.flat()).toEqual(EXPECTED);
    expect(pages.slice(0, -1).every((p) => p.length === limit)).toBe(true);
  });

  it("keeps page two stable when a newer event arrives after page one", async () => {
    const { state, call } = setup();
    const first = await call("limit=3");
    expect(first.body.items.map((e) => e.source_event_id)).toEqual(["d", "e", "c"]);
    state.manualEvents.unshift(ev("new", "2026-12-05T11:00:00Z"));
    const second = await call(`limit=3&cursor=${first.body.next_cursor}`);
    expect(second.body.items.map((e) => e.source_event_id)).toEqual(["b", "a", "f"]);
  });

  it("treats `before` as an exclusive instant filter", async () => {
    const { call } = setup();
    // 09:00:00Z exactly: excludes a, b and c (same instant, any offset) and everything later.
    for (const before of [
      "2026-12-05T09:00:00Z",
      "2026-12-05T10:00:00+01:00",
      "2026-12-05T09:00:00.000000+00:00",
    ]) {
      const { body } = await call(`before=${encodeURIComponent(before)}`);
      expect(body.items.map((e) => e.source_event_id)).toEqual(["f", "g"]);
    }
    const { body } = await call(`before=${encodeURIComponent("2026-12-05T09:00:00.000002Z")}`);
    expect(body.items.map((e) => e.source_event_id)).toEqual(["e", "c", "b", "a", "f", "g"]);
  });

  it("combines `before` with the cursor and filters", async () => {
    const { call } = setup();
    const pages = await pageAll(
      call,
      `source=manual&before=${encodeURIComponent("2026-12-05T09:00:00.000002Z")}`,
      2,
    );
    expect(pages).toEqual([["e", "b"], ["a", "f"], ["g"]]);
  });

  it("returns next_before as the last item's ts and a cursor naming its full key", async () => {
    const { call } = setup();
    const { body } = await call("limit=2");
    expect(body.next_before).toBe("2026-12-05T09:00:00.000001Z");
    expect(decodeEventCursor(body.next_cursor!)).toEqual([
      instantMicros("2026-12-05T09:00:00.000001Z"),
      "manual",
      "e",
    ]);
    expect(JSON.parse(atob(body.next_cursor!.replace(/-/g, "+").replace(/_/g, "/")))).toEqual([
      "2026-12-05T09:00:00.000001Z",
      "manual",
      "e",
    ]);
  });

  it("rejects bad cursors, naive `before` values and out-of-range limits", async () => {
    const { call } = setup();
    expect((await call("cursor=not*base64")).status).toBe(400);
    expect((await call(`cursor=${encodeEventCursor(ev("x", "2026-12-05T09:00:00"))}`)).status).toBe(400);
    expect((await call(`cursor=${btoa("[1,2,3]")}`)).status).toBe(400);
    expect((await call("before=2026-12-05T09:00:00")).status).toBe(422);
    expect((await call("limit=0")).status).toBe(422);
    expect((await call("limit=501")).status).toBe(422);
  });

  it("round-trips non-ASCII ids through the cursor", () => {
    const e = ev("zażółć/ü", "2026-12-05T09:00:00+05:30");
    expect(decodeEventCursor(encodeEventCursor(e))).toEqual([instantMicros(e.ts), "manual", "zażółć/ü"]);
  });

  describe("Unicode ids (code point length and DuckDB's UTF-8 byte order)", () => {
    const TS = "2026-12-05T09:00:00Z";
    const LONG_EMOJI = "\u{1F600}".repeat(129); // 129 characters, 258 UTF-16 code units
    // Same instant and source, so the id alone decides the order: descending by code point.
    const IDS_DESC = [
      "\u{F0000}x", // supplementary private use (surrogate pair)
      LONG_EMOJI, // U+1F600 (surrogate pair)
      "\uFFFD",
      "\uE000", // BMP private use: above any surrogate as a UTF-16 unit, below U+1F600 as a code point
      "\u00E9",
      "z",
    ];

    it("compares like UTF-8 bytes, not UTF-16 code units", () => {
      const utf8 = (t: string) => new TextEncoder().encode(t);
      const byteOrder = (a: string, b: string) => {
        const x = utf8(a);
        const y = utf8(b);
        for (let i = 0; i < Math.min(x.length, y.length); i++)
          if (x[i] !== y[i]) return x[i]! < y[i]! ? -1 : 1;
        return Math.sign(x.length - y.length);
      };
      const sample = [...IDS_DESC, "", "a", "ab", "\u{1F600}", "\u{1F600}a", "\uE000\u{1F600}", "\uD7FF"];
      for (const a of sample) for (const b of sample) expect(compareText(a, b)).toBe(byteOrder(a, b));
      expect(compareText("\u{1F600}", "\uE000")).toBe(1);
      expect("\u{1F600}" < "\uE000").toBe(true); // the UTF-16 order the mock must not use
    });

    it.each([1, 2, 4])(
      "pages exact ids across boundaries in the backend's order (limit %i)",
      async (limit) => {
        const { call } = setup(
          [...IDS_DESC].reverse().map((id) => ev(id, TS)), // inserted in the opposite order
        );
        const pages = await pageAll(call, "", limit);
        expect(pages.flat()).toEqual(IDS_DESC);
        expect(pages.slice(0, -1).every((p) => p.length === limit)).toBe(true);
      },
    );

    it("accepts a cursor it emitted for a 129-emoji id (limit 1)", async () => {
      const { call } = setup([ev(LONG_EMOJI, "2026-12-05T10:00:00Z"), ev("\uE000", TS)]);
      const first = await call("limit=1");
      expect(first.body.items.map((e) => e.source_event_id)).toEqual([LONG_EMOJI]);
      expect(decodeEventCursor(first.body.next_cursor!)).toEqual([
        instantMicros("2026-12-05T10:00:00Z"),
        "manual",
        LONG_EMOJI,
      ]);
      const second = await call(`limit=1&cursor=${first.body.next_cursor}`);
      expect(second.status).toBe(200);
      expect(second.body.items.map((e) => e.source_event_id)).toEqual(["\uE000"]);
      expect(second.body.next_cursor).toBeNull();
    });

    it("limits ids to 256 characters counted as code points, and rejects lone surrogates", () => {
      const cursorFor = (id: string) => encodeEventCursor(ev(id, TS));
      expect(decodeEventCursor(cursorFor("\u{1F600}".repeat(256)))?.[2]).toBe("\u{1F600}".repeat(256));
      expect(decodeEventCursor(cursorFor("x".repeat(256)))?.[2]).toBe("x".repeat(256));
      expect(decodeEventCursor(cursorFor("\u{1F600}".repeat(257)))).toBeNull();
      expect(decodeEventCursor(cursorFor(""))).toBeNull();
      // JSON can carry an escaped lone surrogate, which the backend rejects before querying.
      const lone = btoa(`["${TS}","manual","a\\ud800"]`).replace(/\+/g, "-").replace(/\//g, "_");
      expect(decodeEventCursor(lone)).toBeNull();
    });
  });
});

describe("mock POST /manual-entries timestamps", () => {
  function setupEntries() {
    const state = createMockState({ today: "2026-12-05" });
    state.manualEvents = [];
    const handlers = createHandlers(state);
    const post = async (body: Record<string, unknown>) => {
      const res = (await getResponse(
        handlers,
        new Request("http://x/api/v1/manual-entries", {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify(body),
        }),
      ))!;
      return {
        status: res.status,
        body: (await res.json()) as EventOut & { detail?: string; errors?: string[] },
      };
    };
    const list = async () => {
      const res = (await getResponse(handlers, new Request("http://x/api/v1/events?source=manual&limit=1")))!;
      return { status: res.status, body: (await res.json()) as EventsPage };
    };
    return { state, post, list };
  }

  it("stores an offset-free ts as the instant in the mock's timezone, with an offset", async () => {
    const { post, list } = setupEntries();
    const created = await post({ kind: "mood", value: 4, ts: "2026-01-01T10:00:00" });
    expect(created.status).toBe(201);
    const expected = new Date(2026, 0, 1, 10, 0, 0).toISOString().replace(".000Z", "Z");
    expect(created.body.ts).toBe(expected);
    const page = await list();
    expect(page.status).toBe(200);
    expect(page.body.items.map((e) => e.ts)).toEqual([expected]);
  });

  it("normalises offsets to UTC and keeps microseconds", async () => {
    const { post, list } = setupEntries();
    const created = await post({
      kind: "mood",
      value: 4,
      ts: "2026-01-01T10:00:00.123456+02:00",
      end_ts: "2026-01-01T09:30:00.5Z",
    });
    expect(created.status).toBe(201);
    expect(created.body.ts).toBe("2026-01-01T08:00:00.123456Z");
    expect(created.body.end_ts).toBe("2026-01-01T09:30:00.500000Z");
    expect((await list()).body.items.map((e) => e.ts)).toEqual(["2026-01-01T08:00:00.123456Z"]);
  });

  it("accepts the other forms pydantic accepts: a bare date, a space separator and Unix seconds", async () => {
    const { post, list } = setupEntries();
    const local = (...a: [number, number, number, number?, number?]) =>
      new Date(a[0], a[1], a[2], a[3] ?? 0, a[4] ?? 0).toISOString().replace(".000Z", "Z");
    expect((await post({ kind: "mood", value: 4, ts: "2026-01-02" })).body.ts).toBe(local(2026, 0, 2));
    expect((await post({ kind: "mood", value: 4, ts: "2026-01-01 10:30" })).body.ts).toBe(
      local(2026, 0, 1, 10, 30),
    );
    expect((await post({ kind: "mood", value: 4, ts: 1767261600 })).body.ts).toBe("2026-01-01T10:00:00Z");
    expect((await post({ kind: "mood", value: 4, ts: "2026-01-01T10:00:00+0200" })).body.ts).toBe(
      "2026-01-01T08:00:00Z",
    );
    expect((await list()).status).toBe(200);
  });

  it.each([
    ["not a date", "yesterday"],
    ["impossible day", "2026-02-30T10:00:00"],
    ["hour 24", "2026-01-01T24:00:00Z"],
    ["bad offset", "2026-01-01T10:00:00+25:00"],
    ["bad separator", "2026-01-01X10:00:00Z"],
    ["an object", { at: "2026-01-01T10:00:00Z" }],
    ["NaN-like string", "NaN"],
  ])("rejects an invalid ts (%s) with 422 and stores nothing", async (_label, ts) => {
    const { state, post, list } = setupEntries();
    const res = await post({ kind: "mood", value: 4, ts });
    expect(res.status).toBe(422);
    expect(res.body.errors).toEqual(["ts: Input should be a valid datetime"]);
    expect(state.manualEvents).toHaveLength(0);
    const page = await list();
    expect(page.status).toBe(200);
    expect(page.body.items).toEqual([]);
  });

  it("rejects an invalid end_ts and an end_ts before ts", async () => {
    const { state, post } = setupEntries();
    expect((await post({ kind: "mood", value: 4, ts: "2026-01-01T10:00:00Z", end_ts: "soon" })).status).toBe(
      422,
    );
    expect(
      (await post({ kind: "mood", value: 4, ts: "2026-01-01T10:00:00Z", end_ts: "2026-01-01T09:59:59Z" }))
        .status,
    ).toBe(422);
    expect(state.manualEvents).toHaveLength(0);
  });

  it.each([
    { ts: 253402300800000 },
    { ts: -62135596800001 },
    { ts: "0000-01-01T10:00:00Z" },
    { ts: "0001-01-01T00:00:00+01:00" },
    { end_ts: "9999-12-31T23:59:59-01:00" },
    { end_ts: 253402300800000 },
  ])("rejects out-of-range timestamps %j and preserves existing entries", async (fields) => {
    const { state, post, list } = setupEntries();
    const entry = { kind: "mood", value: 4, ts: "2026-01-01T10:00:00Z" };
    const prior = await post(entry);
    expect(prior.status).toBe(201);
    expect((await post({ ...entry, ...fields })).status).toBe(422);
    expect(state.manualEvents).toHaveLength(1);
    const page = await list();
    expect(page.status).toBe(200);
    expect(page.body.items.map((row) => row.source_event_id)).toEqual([prior.body.source_event_id]);
  });

  it("parses and formats instants at microsecond precision", () => {
    expect(parseInstant("2026-01-01T10:00:00")).toBeNull(); // an offset is required by default
    expect(parseInstant("2026-01-01T10:00:00", { localZone: true })).toBe(
      BigInt(new Date(2026, 0, 1, 10).getTime()) * 1000n,
    );
    expect(formatInstant(parseInstant("1969-12-31T23:59:59.999999Z")!)).toBe("1969-12-31T23:59:59.999999Z");
    expect(formatInstant(parseInstant("2026-01-01T10:00+01:00")!)).toBe("2026-01-01T09:00:00Z");
    expect(formatInstant(parseInstant("2024-02-29T00:00:00.000001Z")!)).toBe("2024-02-29T00:00:00.000001Z");
    expect(parseInstant("2025-02-29T00:00:00Z")).toBeNull();
  });
});
