import { fileURLToPath } from "node:url";
import { expect, test, type Page } from "@playwright/test";

const OUT = fileURLToPath(new URL("../../docs/images/", import.meta.url));

async function shot(page: Page, name: string, fullPage = false): Promise<void> {
  await page.evaluate(() => document.fonts.ready);
  // "disabled" fast-forwards the cards' entry animations to their final frame.
  await page.screenshot({ path: `${OUT}${name}.png`, fullPage, animations: "disabled" });
}

test("capture README screenshots", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("stat-card-STR")).toBeVisible();
  await shot(page, "character-sheet");

  await page.getByTestId("stat-card-VIT").click();
  await expect(page).toHaveURL(/\/stats\/VIT$/);
  await expect(page.getByRole("heading", { level: 1, name: "Vitality" })).toBeVisible();
  await shot(page, "stat-breakdown");

  await page.getByTestId("nav-history").click();
  await expect(page.getByTestId("history-chart").locator("svg path").first()).toBeAttached();
  await shot(page, "history");

  await page.getByTestId("nav-quests").click();
  await expect(page.locator('[data-testid^="quest-"]').first()).toBeVisible();
  await shot(page, "quests");

  await page.getByTestId("nav-connectors").click();
  await expect(page.getByTestId("connector-mock")).toBeVisible();
  await shot(page, "connectors");

  await page.getByTestId("nav-rules").click();
  await expect(page.getByTestId("rules-editor").locator(".cm-content")).toBeVisible();
  await shot(page, "rules");
});
