import { describe, expect, it } from "vitest";
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { renderRoute } from "../../test/utils";
import { server } from "../../test/server";

describe("Quests (/quests)", () => {
  it("lists today's quests with progress bars and rewards", async () => {
    renderRoute("/quests");
    const walk = await screen.findByTestId("quest-walk_8k");
    expect(walk).toHaveTextContent("+50 XP");
    expect(walk).toHaveTextContent("6,244 / 8,000");
    expect(within(walk).getByRole("progressbar")).toHaveAttribute("aria-valuenow", "78.05");
    expect(screen.getByTestId("quest-deep_work_90")).toHaveTextContent("(completed)");
    expect(screen.getByRole("progressbar", { name: "Quests completed today" })).toBeInTheDocument();
  });

  it("shows the achievements grid with locked and unlocked entries and filters it", async () => {
    renderRoute("/quests");
    const first = await screen.findByTestId("achievement-first_commit");
    expect(first).toHaveTextContent("(unlocked)");
    expect(first).toHaveTextContent(/Unlocked \w{3} \d+, \d{4}/);
    const legend = screen.getByTestId("achievement-level_50");
    expect(legend).toHaveTextContent("(locked)");
    expect(within(legend).getByRole("progressbar")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "locked" }));
    expect(screen.queryByTestId("achievement-first_commit")).not.toBeInTheDocument();
    expect(screen.getByTestId("achievement-level_50")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "unlocked" }));
    expect(screen.getByTestId("achievement-first_commit")).toBeInTheDocument();
    expect(screen.queryByTestId("achievement-level_50")).not.toBeInTheDocument();
  });

  it("handles empty quests and achievement errors", async () => {
    server.use(
      http.get("*/api/v1/quests", () => HttpResponse.json([])),
      http.get("*/api/v1/achievements", () =>
        HttpResponse.json({ detail: "boom", errors: [] }, { status: 500 }),
      ),
    );
    renderRoute("/quests");
    expect(await screen.findByText("No quests today")).toBeInTheDocument();
    expect(await screen.findByText("boom")).toBeInTheDocument();
  });
});
