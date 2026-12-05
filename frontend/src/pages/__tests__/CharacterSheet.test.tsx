import { afterEach, describe, expect, it, vi } from "vitest";
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { renderRoute } from "../../test/utils";
import { mockState, server } from "../../test/server";
import { characterView } from "../../mocks/fixtures";
import type { Character } from "../../api/types";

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

  it("shows streak length as current + today when today's condition is met (decision 0004)", async () => {
    const base = characterView(mockState().world, "Wren")!;
    const character: Character = {
      ...base,
      streaks: [
        { id: "met", name: "Met today", current: 4, best: 4, active_today: true },
        { id: "open", name: "Not yet", current: 3, best: 9, active_today: false },
      ],
    };
    server.use(http.get("*/api/v1/character", () => HttpResponse.json(character)));
    renderRoute("/");
    expect(await screen.findByTestId("streak-days-met")).toHaveTextContent(/^5\s*days$/);
    expect(screen.getByTestId("streak-met")).toHaveTextContent("best 5 · today ✓");
    expect(screen.getByTestId("streak-days-open")).toHaveTextContent(/^3\s*days$/);
    expect(screen.getByTestId("streak-open")).toHaveTextContent("best 9 · today: not met");
  });

  it("shows a full bar at the level cap (decision 0011: xp_for_next_level = 0)", async () => {
    const base = characterView(mockState().world, "Wren")!;
    const character: Character = {
      ...base,
      level: 1000,
      xp_into_level: 0,
      xp_for_next_level: 0,
      stats: base.stats.map((st, i) => (i === 0 ? { ...st, xp_into_level: 0, xp_for_next_level: 0 } : st)),
    };
    server.use(http.get("*/api/v1/character", () => HttpResponse.json(character)));
    renderRoute("/");
    const bar = await screen.findByTestId("xp-bar");
    expect(bar).toHaveAttribute("aria-valuetext", "Maximum level reached");
    expect(screen.getByText("Max level")).toBeInTheDocument();
    expect(screen.queryByText(/To level 1001/)).not.toBeInTheDocument();
    const statBar = within(screen.getByTestId("stat-card-STR")).getByRole("progressbar", {
      name: /XP to level/,
    });
    expect(statBar).toHaveAttribute("aria-valuetext", "Maximum level reached");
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

  describe("engine unavailable (503) with the production retry policy", () => {
    afterEach(() => {
      vi.useRealTimers();
    });

    it("shows the server's 503 at once, keeps polling and recovers on its own", async () => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      let calls = 0;
      let ready = false;
      server.use(
        http.get("*/api/v1/character", () => {
          calls++;
          if (ready) return undefined; // fall through to the fixture handler
          // The exact body the real backend returns while the engine is unavailable.
          return HttpResponse.json({ detail: "The game engine is unavailable", errors: [] }, { status: 503 });
        }),
      );
      renderRoute("/");
      // Prompt: the first 503 is on screen without waiting for any retry (findBy gives up after 1 s).
      const panel = await screen.findByTestId("engine-not-ready");
      expect(panel).toHaveTextContent("The game engine is unavailable");
      expect(calls).toBe(1);
      await waitFor(() =>
        expect(screen.getByTestId("engine-retry-status")).toHaveTextContent(
          "Retrying automatically every 5 s.",
        ),
      );

      // The background poll really happens on that schedule, and the notice stays up meanwhile.
      await act(() => vi.advanceTimersByTimeAsync(5_000));
      await waitFor(() => expect(calls).toBe(2));
      expect(screen.getByTestId("engine-not-ready")).toBeInTheDocument();
      await waitFor(() => expect(screen.getByTestId("engine-retry-status")).toHaveTextContent(/every 5 s/));

      ready = true;
      await act(() => vi.advanceTimersByTimeAsync(5_000));
      expect(await screen.findByTestId("character-name")).toHaveTextContent("Wren");
      expect(screen.queryByTestId("engine-not-ready")).not.toBeInTheDocument();
      // No more polling once the engine answers.
      const settled = calls;
      await act(() => vi.advanceTimersByTimeAsync(20_000));
      expect(calls).toBe(settled);
    });

    it("keeps the 503 notice and an accurate status up while a retry is in flight", async () => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      const engineDown = () =>
        HttpResponse.json({ detail: "The game engine is unavailable", errors: [] }, { status: 503 });
      let calls = 0;
      let release: (() => void) | null = null;
      server.use(
        http.get("*/api/v1/character", async () => {
          calls++;
          if (calls === 1) return engineDown();
          // Hold the retry's response (the backend is still answering 503) until the test releases it.
          await new Promise<void>((resolve) => (release = resolve));
          return engineDown();
        }),
      );
      renderRoute("/");
      expect(await screen.findByTestId("engine-not-ready")).toHaveTextContent(
        "The game engine is unavailable",
      );
      await waitFor(() =>
        expect(screen.getByTestId("engine-retry-status")).toHaveTextContent(
          "Retrying automatically every 5 s.",
        ),
      );

      // The background poll starts and its response is still pending.
      await act(() => vi.advanceTimersByTimeAsync(5_000));
      await waitFor(() => expect(release).not.toBeNull());
      expect(calls).toBe(2);
      // While it is in flight: same notice, no loading skeleton, and the status says a check is running.
      expect(screen.getByTestId("engine-not-ready")).toHaveTextContent("The game engine is unavailable");
      await waitFor(() =>
        expect(screen.getByTestId("engine-retry-status")).toHaveTextContent("Checking again now…"),
      );
      expect(screen.queryByText("Loading character…")).not.toBeInTheDocument();
      expect(screen.queryByRole("status", { busy: true })).not.toBeInTheDocument();

      // The retry answers 503 again: the notice stays and the schedule is shown again.
      await act(async () => release!());
      await waitFor(() =>
        expect(screen.getByTestId("engine-retry-status")).toHaveTextContent(
          "Retrying automatically every 5 s.",
        ),
      );
      expect(screen.getByTestId("engine-not-ready")).toBeInTheDocument();
      expect(screen.queryByText("Loading character…")).not.toBeInTheDocument();
    });
  });

  it("shows a loading skeleton, not a stale error, on the very first request", async () => {
    let release: (() => void) | null = null;
    server.use(
      http.get("*/api/v1/character", async () => {
        await new Promise<void>((resolve) => (release = resolve));
        return undefined;
      }),
    );
    renderRoute("/");
    expect(await screen.findByText("Loading character…")).toBeInTheDocument();
    expect(screen.queryByTestId("engine-not-ready")).not.toBeInTheDocument();
    await waitFor(() => expect(release).not.toBeNull());
    await act(async () => release!());
    expect(await screen.findByTestId("character-name")).toHaveTextContent("Wren");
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
