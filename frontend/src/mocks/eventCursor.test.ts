import { describe, expect, it } from "vitest";
import { getResponse } from "msw";
import type { EventOut, EventsPage } from "../api/types";
import { createHandlers, createMockState } from "./handlers";
import { decodeEventCursor, encodeEventCursor, instantMicros } from "./eventCursor";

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
});
