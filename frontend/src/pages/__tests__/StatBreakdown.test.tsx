import { describe, expect, it } from "vitest";
import { screen, within } from "@testing-library/react";
import { renderRoute } from "../../test/utils";

describe("Stat breakdown (/stats/:statId)", () => {
  it("answers 'why is my INT low?' with inputs, modifiers and explanation", async () => {
    renderRoute("/stats/INT");
    expect(await screen.findByRole("heading", { name: "Intellect" })).toBeInTheDocument();
    expect(screen.getByText(/Why is my INT \d+\?/)).toBeInTheDocument();

    const table = screen.getByTestId("breakdown-inputs");
    const rows = within(table).getAllByRole("row");
    // header + 4 inputs + footer
    expect(rows).toHaveLength(6);
    expect(within(table).getByText("Coding time")).toBeInTheDocument();
    expect(within(table).getByText("2h 15m")).toBeInTheDocument(); // raw coding_time today
    expect(within(table).getAllByRole("progressbar")).toHaveLength(4); // contribution bars

    const explanation = screen.getByTestId("breakdown-explanation");
    expect(explanation).toHaveTextContent("Debuff Sleep Deprived: ×0.8");
    expect(explanation).toHaveTextContent(/7-day average/);

    const formula = screen.getByLabelText("How the value is calculated");
    expect(within(formula).getByText("Sleep Deprived")).toBeInTheDocument();
  });

  it("draws a mini history of the stat", async () => {
    renderRoute("/stats/VIT");
    expect(await screen.findByRole("img", { name: /Vitality over the last 30 days/ })).toBeInTheDocument();
  });

  it("shows a friendly 404 for an unknown stat without a retry button", async () => {
    renderRoute("/stats/LUCK");
    const panel = await screen.findByTestId("error-panel");
    expect(panel).toHaveTextContent("There is no stat called “LUCK”");
    expect(within(panel).queryByRole("button")).not.toBeInTheDocument();
  });

  it("skips inputs without data on the incomplete current day", async () => {
    renderRoute("/stats/STR");
    await screen.findByTestId("breakdown-inputs");
    // No workout today in the fixtures; the incomplete current day skips it (decision 0005).
    expect(screen.getByText("No data yet today, skipped")).toBeInTheDocument();
  });
});
