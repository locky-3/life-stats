import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { ProgressBar } from "./ProgressBar";
import { LevelBadge, ModifierChip, Sparkline, StatCard } from "./game";
import { renderRoute } from "../test/utils";
import type { StatValue } from "../api/types";

const stat: StatValue = {
  id: "VIT",
  name: "Vitality",
  description: "Sleep and recovery",
  icon: "❤️",
  color: "#22c55e",
  value: 48,
  base_value: 60,
  modifiers: [{ buff_id: "sleep_deprived", name: "Sleep Deprived", multiplier: 0.8 }],
  level: 7,
  xp: 900,
  xp_into_level: 40,
  xp_for_next_level: 120,
  delta_7d: -6.4,
};

describe("components", () => {
  it("ProgressBar exposes an accessible progressbar and clamps", () => {
    render(<ProgressBar value={150} max={100} label="Health" valueText="150 of 100" />);
    const bar = screen.getByRole("progressbar", { name: "Health" });
    expect(bar).toHaveAttribute("aria-valuenow", "100");
    expect(bar).toHaveAttribute("aria-valuetext", "150 of 100");
  });

  it("StatCard shows value, base, modifiers, delta and links to the breakdown", () => {
    render(
      <MemoryRouter>
        <StatCard stat={stat} />
      </MemoryRouter>,
    );
    const card = screen.getByTestId("stat-card-VIT");
    expect(card).toHaveAttribute("href", "/stats/VIT");
    expect(screen.getByTestId("stat-value-VIT")).toHaveTextContent("48");
    expect(card).toHaveTextContent("base 60");
    expect(card).toHaveTextContent("Sleep Deprived×0.8");
    expect(card).toHaveTextContent("−6.4");
    expect(card).toHaveTextContent("Lv 7");
  });

  it("LevelBadge and ModifierChip render their labels", () => {
    render(
      <>
        <LevelBadge level={12} testId="lvl" />
        <ModifierChip modifier={{ buff_id: "x", name: "Hasted", multiplier: 1.2 }} />
      </>,
    );
    expect(screen.getByRole("img", { name: "Level 12" })).toBeInTheDocument();
    expect(screen.getByTestId("lvl")).toHaveTextContent("12");
    expect(screen.getByTitle("Hasted: +20%")).toHaveClass("chip-buff");
  });

  it("Sparkline handles gaps and empty input", () => {
    const { container, rerender } = render(
      <Sparkline values={[10, null, 30, 40]} label="trend" marks={[{ index: 1, tone: "debuff" }]} />,
    );
    expect(screen.getByRole("img", { name: "trend" })).toBeInTheDocument();
    expect(container.querySelector("path")?.getAttribute("d")).toMatch(/^M.* M.* L/);
    rerender(<Sparkline values={[]} label="empty" />);
    expect(screen.queryByRole("img", { name: "empty" })).not.toBeInTheDocument();
  });

  it("renders a 404 page for unknown routes", async () => {
    renderRoute("/nowhere");
    expect(await screen.findByText("This path leads nowhere")).toBeInTheDocument();
  });
});
