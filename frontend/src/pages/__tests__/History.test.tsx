import { afterEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { renderRoute } from "../../test/utils";
import { server, TEST_TODAY } from "../../test/server";
import { localToday } from "../../lib/today";

// A browser clock one day ahead of the API's `as_of` (TEST_TODAY), derived rather than hard-coded
// so the tests keep guarding if TEST_TODAY moves.
const [ty = 0, tm = 1, td = 1] = TEST_TODAY.split("-").map(Number);
const LOCAL_NOON = new Date(ty, tm - 1, td + 1, 12, 0, 0);
const LOCAL_DAY = localToday(LOCAL_NOON);

/** Resolves once the test releases it; used to hold the character response open. */
function gate() {
  let open!: () => void;
  const opened = new Promise<void>((resolve) => {
    open = resolve;
  });
  return { opened, open };
}

function trackRanges() {
  const seen: Array<{ path: string; end: string | null }> = [];
  server.events.on("request:start", ({ request }) => {
    const url = new URL(request.url);
    if (url.pathname.endsWith("/history") || url.pathname.endsWith("/metrics/daily")) {
      seen.push({ path: url.pathname.split("/api/v1")[1] ?? url.pathname, end: url.searchParams.get("end") });
    }
  });
  return seen;
}

describe("History (/history)", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it("renders the stats chart, the effects timeline and the XP chart for 30 days by default", async () => {
    renderRoute("/history");
    const chart = await screen.findByTestId("history-chart");
    expect(chart).toHaveAttribute("aria-label", expect.stringMatching(/Strength \d+ → \d+/));
    expect(screen.getByRole("radio", { name: "30 days" })).toBeChecked();
    // One line per stat, drawn in the stat's API colour.
    const lines = chart.querySelectorAll(".recharts-line-curve");
    expect(lines).toHaveLength(5);
    expect([...lines].map((l) => l.getAttribute("stroke"))).toContain("#ef4444");
    const timeline = screen.getByTestId("effects-timeline");
    expect(within(timeline).getByText("Sleep Deprived")).toBeInTheDocument();
    expect(screen.getByTestId("xp-chart")).toHaveAttribute(
      "aria-label",
      expect.stringMatching(/XP gained per day/),
    );
  });

  it("colours effect days from HistoryDay.buff_kinds (decision 0006)", async () => {
    const day = (d: string, buffs: string[], kinds: Record<string, "buff" | "debuff">) => ({
      day: d,
      level: 5,
      total_xp: 1000,
      xp_gained: 50,
      stats: { STR: 50, VIT: 50, INT: 50, FOCUS: 50, ENV: 50 },
      buffs,
      buff_kinds: kinds,
    });
    server.use(
      http.get("*/api/v1/history", () =>
        HttpResponse.json([
          day("2026-12-03", ["old_curse"], { old_curse: "debuff" }),
          day("2026-12-04", ["old_curse", "lucky_streak"], { old_curse: "debuff", lucky_streak: "buff" }),
          day("2026-12-05", [], {}),
        ]),
      ),
    );
    renderRoute("/history");
    const timeline = await screen.findByTestId("effects-timeline");
    // Neither effect is active today, so the kind can only come from buff_kinds.
    const curse = within(timeline).getByTestId("effect-row-old_curse");
    expect(curse).toHaveAttribute("data-kind", "debuff");
    expect(within(curse).getByRole("img")).toHaveAccessibleName("Debuff Old curse: active on 2 of 3 days");
    const cells = within(curse).getByRole("img").querySelectorAll("span");
    expect([...cells].map((c) => c.dataset.kind ?? null)).toEqual(["debuff", "debuff", null]);
    expect((cells[0] as HTMLElement).style.background).toBe("var(--color-debuff)");
    const luck = within(timeline).getByTestId("effect-row-lucky_streak");
    expect(luck).toHaveAttribute("data-kind", "buff");
    const luckCell = within(luck).getByRole("img").querySelector<HTMLElement>("span[data-kind=buff]");
    expect(luckCell?.style.background).toBe("var(--color-buff)");
    // Buffs are listed before debuffs.
    const rows = within(timeline).getAllByTestId(/^effect-row-/);
    expect(rows.map((r) => r.dataset.testid)).toEqual(["effect-row-lucky_streak", "effect-row-old_curse"]);
  });

  it("requests a different range when the range picker changes", async () => {
    const seen: Array<{ start: string | null; end: string | null }> = [];
    server.events.on("request:start", ({ request }) => {
      const url = new URL(request.url);
      if (url.pathname.endsWith("/history")) {
        seen.push({ start: url.searchParams.get("start"), end: url.searchParams.get("end") });
      }
    });
    renderRoute("/history");
    await screen.findByTestId("history-chart");
    await userEvent.click(screen.getByRole("radio", { name: "1 year" }));
    await waitFor(() =>
      expect(seen.some((s) => s.start === "2025-12-06" && s.end === "2026-12-05")).toBe(true),
    );
    expect(screen.getByRole("radio", { name: "1 year" })).toBeChecked();
    server.events.removeAllListeners();
  });

  it("guards: the faked local day differs from the server's as_of day", () => {
    expect(LOCAL_DAY).not.toBe(TEST_TODAY);
  });

  it("anchors every range on the server's as_of day, not the browser's local date", async () => {
    // The page must not fetch a range ending on the local date first and then refetch once the
    // character arrives: one request per range endpoint, ending on the server's day.
    vi.useFakeTimers({ toFake: ["Date"], now: LOCAL_NOON });
    const seen = trackRanges();
    try {
      renderRoute("/history");
      expect(await screen.findByText("Average")).toBeInTheDocument();
      await screen.findByTestId("history-chart");
      expect(seen.map((s) => s.path).sort()).toEqual(["/history", "/metrics/daily"]);
      expect(seen.every((s) => s.end === TEST_TODAY)).toBe(true);
    } finally {
      server.events.removeAllListeners();
    }
  });

  it("falls back to the browser's local date for both ranges when the character request fails", async () => {
    vi.useFakeTimers({ toFake: ["Date"], now: LOCAL_NOON });
    const release = gate();
    server.use(
      http.get("*/api/v1/character", async () => {
        await release.opened;
        return HttpResponse.json({ detail: "boom", errors: [] }, { status: 400 });
      }),
    );
    const seen = trackRanges();
    try {
      renderRoute("/history");
      // While the character request is pending the page waits for the server's day.
      await new Promise((r) => setTimeout(r, 100));
      expect(seen).toEqual([]);
      release.open();
      await waitFor(() => expect(seen.map((s) => s.path).sort()).toEqual(["/history", "/metrics/daily"]));
      expect(seen.every((s) => s.end === LOCAL_DAY)).toBe(true);
      expect(await screen.findByTestId("xp-chart")).toBeInTheDocument();
      expect(await screen.findByText("Average")).toBeInTheDocument();
    } finally {
      server.events.removeAllListeners();
    }
  });

  it("does not wait forever on a stalled character request, then moves to the server's day", async () => {
    vi.useFakeTimers({ toFake: ["Date"], now: LOCAL_NOON });
    const release = gate();
    server.use(
      http.get("*/api/v1/character", async () => {
        await release.opened;
        // Returning nothing falls through to the default handler (the fixture's as_of).
      }),
    );
    const seen = trackRanges();
    try {
      renderRoute("/history");
      await new Promise((r) => setTimeout(r, 100));
      expect(seen).toEqual([]);
      // After the bounded wait both panels render from the local-date fallback.
      expect(await screen.findByTestId("xp-chart", {}, { timeout: 6000 })).toBeInTheDocument();
      expect(await screen.findByText("Average")).toBeInTheDocument();
      expect(seen.map((s) => s.path).sort()).toEqual(["/history", "/metrics/daily"]);
      expect(seen.every((s) => s.end === LOCAL_DAY)).toBe(true);
      // Once the character response arrives, both ranges move to the server's day.
      seen.length = 0;
      release.open();
      await waitFor(() => expect(seen.map((s) => s.path).sort()).toEqual(["/history", "/metrics/daily"]));
      expect(seen.every((s) => s.end === TEST_TODAY)).toBe(true);
      expect(await screen.findByTestId("xp-chart")).toBeInTheDocument();
      expect(await screen.findByText("Average")).toBeInTheDocument();
    } finally {
      server.events.removeAllListeners();
    }
  }, 15000);

  it("moves the range selection with the arrow keys (native radio group)", async () => {
    renderRoute("/history");
    await screen.findByTestId("history-chart");
    const thirty = screen.getByRole("radio", { name: "30 days" });
    thirty.focus();
    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByRole("radio", { name: "90 days" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "90 days" })).toHaveFocus();
    expect(screen.getByRole("group", { name: "Time range" })).toBeInTheDocument();
  });

  it("explores daily metrics for a chosen kind", async () => {
    renderRoute("/history");
    expect(await screen.findByText("Average")).toBeInTheDocument();
    await userEvent.selectOptions(await screen.findByTestId("metric-kind-select"), "sleep");
    expect(await screen.findByRole("img", { name: /^Sleep sum per day/ })).toBeInTheDocument();
  });

  it("shows an empty state when a metric has no data", async () => {
    server.use(http.get("*/api/v1/metrics/daily", () => HttpResponse.json([])));
    renderRoute("/history");
    expect(await screen.findByText("No Steps data in this range")).toBeInTheDocument();
  });

  it("shows the error when history fails", async () => {
    server.use(
      http.get("*/api/v1/history", () =>
        HttpResponse.json({ detail: "History range is limited to 366 days", errors: [] }, { status: 422 }),
      ),
    );
    renderRoute("/history");
    expect((await screen.findAllByText("History range is limited to 366 days")).length).toBeGreaterThan(0);
  });
});
