import { describe, expect, it } from "vitest";
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { renderRoute } from "../../test/utils";
import { server } from "../../test/server";

const STATS = ["STR", "VIT", "INT", "FOCUS", "ENV"];

describe("Character sheet (/)", () => {
  it("renders the character, XP bar and all stat cards from the mock API", async () => {
    renderRoute("/");
    expect(await screen.findByTestId("character-name")).toHaveTextContent("Wren");
    expect(screen.getByTestId("character-level").textContent).toMatch(/^\d+$/);
    const xp = screen.getByTestId("xp-bar");
    expect(xp).toHaveAttribute("role", "progressbar");
    expect(xp).toHaveAttribute("aria-valuetext", expect.stringMatching(/XP to the next level/));
    for (const id of STATS) {
      expect(screen.getByTestId(`stat-card-${id}`)).toBeInTheDocument();
      expect(screen.getByTestId(`stat-value-${id}`).textContent).toMatch(/^\d{1,3}$/);
    }
    expect(screen.getByText(/^\+\d[\d,]* XP$/, { selector: "dd" })).toBeInTheDocument(); // today's XP
  });

  it("shows active buffs and debuffs with reasons and multipliers", async () => {
    renderRoute("/");
    const debuff = await screen.findByTestId("buff-sleep_deprived");
    expect(debuff).toHaveTextContent("Sleep Deprived");
    expect(debuff).toHaveTextContent("Slept 5h 10m (< 6h)");
    expect(debuff).toHaveTextContent("INT ×0.8");
    expect(screen.getByTestId("buff-in_the_zone")).toHaveTextContent("Buff");
    // Modifier chips on the affected stat card.
    expect(within(screen.getByTestId("stat-card-INT")).getByText("Sleep Deprived")).toBeInTheDocument();
  });

  it("shows streaks, quest preview, recent achievements and the demo badge", async () => {
    renderRoute("/");
    expect(await screen.findByTestId("streak-well_rested")).toBeInTheDocument();
    expect(await screen.findByTestId("quest-walk_8k")).toHaveTextContent("Walk 8,000 steps");
    expect((await screen.findAllByTestId(/^achievement-/)).length).toBeGreaterThan(0);
    expect(await screen.findByTestId("demo-badge")).toHaveTextContent("Demo mode");
  });

  it("navigates to the stat breakdown when a stat card is clicked", async () => {
    renderRoute("/");
    await userEvent.click(await screen.findByTestId("stat-card-VIT"));
    expect(await screen.findByRole("heading", { name: "Vitality" })).toBeInTheDocument();
  });

  it("has all navigation test ids", async () => {
    renderRoute("/");
    for (const id of ["sheet", "history", "quests", "connectors", "rules"]) {
      expect(screen.getByTestId(`nav-${id}`)).toBeInTheDocument();
    }
    await screen.findByTestId("character-name");
  });

  it("hides the demo badge outside demo mode", async () => {
    server.use(
      http.get("*/api/v1/health", () =>
        HttpResponse.json({
          status: "ok",
          version: "1",
          demo_mode: false,
          timezone: "UTC",
          last_recompute_at: null,
        }),
      ),
    );
    renderRoute("/");
    await screen.findByTestId("character-name");
    expect(screen.queryByTestId("demo-badge")).not.toBeInTheDocument();
  });

  it("explains a 503 while the engine is not ready", async () => {
    server.use(
      http.get("*/api/v1/character", () =>
        HttpResponse.json({ detail: "Engine not ready", errors: [] }, { status: 503 }),
      ),
    );
    renderRoute("/");
    expect(await screen.findByTestId("engine-not-ready")).toHaveTextContent(/still forging your character/i);
  });

  it("shows a generic error with retry for other failures", async () => {
    let calls = 0;
    server.use(
      http.get("*/api/v1/character", () => {
        calls++;
        return HttpResponse.json({ detail: "Database is locked", errors: [] }, { status: 500 });
      }),
    );
    renderRoute("/");
    const panel = await screen.findByTestId("error-panel");
    expect(panel).toHaveTextContent("Database is locked");
    await userEvent.click(within(panel).getByRole("button", { name: /try again/i }));
    await screen.findByTestId("error-panel");
    expect(calls).toBeGreaterThanOrEqual(2);
  });

  it("renders empty states when there are no buffs or quests", async () => {
    server.use(http.get("*/api/v1/quests", () => HttpResponse.json([])));
    renderRoute("/");
    expect(await screen.findByText("No quests today")).toBeInTheDocument();
  });
});
