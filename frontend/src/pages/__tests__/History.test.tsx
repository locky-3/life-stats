import { describe, expect, it } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { renderRoute } from "../../test/utils";
import { server } from "../../test/server";

describe("History (/history)", () => {
  it("renders the stats chart, the effects timeline and the XP chart for 30 days by default", async () => {
    renderRoute("/history");
    const chart = await screen.findByTestId("history-chart");
    expect(chart).toHaveAttribute("aria-label", expect.stringMatching(/Strength \d+ → \d+/));
    expect(screen.getByRole("radio", { name: "30 days" })).toHaveAttribute("aria-checked", "true");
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
    expect(screen.getByRole("radio", { name: "1 year" })).toHaveAttribute("aria-checked", "true");
    server.events.removeAllListeners();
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
