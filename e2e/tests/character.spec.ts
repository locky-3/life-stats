import { expect, test } from "@playwright/test";
import type { Character } from "../../frontend/src/api/types.ts";
import { getJson } from "./api.ts";

// Structure, not exact numbers: demo data depends on the current date.

test.describe("character sheet", () => {
  test("shows name, level, XP bar, every stat card and the demo badge", async ({ page, request }) => {
    const character = await getJson<Character>(request, "/character");
    expect(character.stats.length).toBe(5);

    await page.goto("/");
    await expect(page.getByTestId("demo-badge")).toBeVisible();
    await expect(page.getByTestId("character-name")).toHaveText(character.name);
    await expect(page.getByTestId("character-level")).toContainText(/\d+/);
    await expect(page.getByTestId("xp-bar")).toBeVisible();

    await expect(page.locator('[data-testid^="stat-card-"]')).toHaveCount(character.stats.length);
    for (const stat of character.stats) {
      await expect(page.getByTestId(`stat-card-${stat.id}`)).toBeVisible();
      const value = page.getByTestId(`stat-value-${stat.id}`);
      await expect(value).toHaveText(/^\d{1,3}$/);
      const n = Number(await value.textContent());
      expect(n).toBeGreaterThanOrEqual(0);
      expect(n).toBeLessThanOrEqual(100);
    }
  });

  test("shows today's active debuff", async ({ page, request }) => {
    // The demo guarantees a short night ending today, so the shipped rules give a sleep debuff.
    const character = await getJson<Character>(request, "/character");
    const debuffs = character.active_buffs.filter((b) => b.kind === "debuff");
    expect(debuffs.length, "demo mode should produce at least one debuff today").toBeGreaterThan(0);

    await page.goto("/");
    for (const debuff of debuffs) {
      const card = page.getByTestId(`buff-${debuff.id}`);
      await expect(card).toBeVisible();
      await expect(card).toContainText(debuff.name);
    }
  });

  test("navigates from a stat card to its breakdown and back", async ({ page, request }) => {
    const character = await getJson<Character>(request, "/character");
    const stat = character.stats[0]!;

    await page.goto("/");
    await page.getByTestId(`stat-card-${stat.id}`).click();
    await expect(page).toHaveURL(new RegExp(`/stats/${stat.id}$`));
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(stat.name);
    // The breakdown explains the value in plain language (one list item per bullet).
    await expect(page.getByRole("listitem").first()).toBeVisible();

    await page.getByTestId("nav-sheet").click();
    await expect(page).toHaveURL(/\/$/);
    await expect(page.getByTestId("character-name")).toBeVisible();
  });
});
