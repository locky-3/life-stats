import { expect, test } from "@playwright/test";
import type { ConnectorInfo, Quest } from "../../frontend/src/api/types.ts";
import { getJson } from "./api.ts";

test("history chart renders", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("nav-history").click();
  await expect(page).toHaveURL(/\/history$/);
  const chart = page.getByTestId("history-chart");
  await expect(chart).toBeVisible();
  // A drawn chart has an SVG surface with at least one series path.
  await expect(chart.locator("svg path").first()).toBeAttached();
});

test("quests page lists today's quests", async ({ page, request }) => {
  const quests = await getJson<Quest[]>(request, "/quests");
  expect(quests.length).toBeGreaterThan(0);

  await page.goto("/");
  await page.getByTestId("nav-quests").click();
  await expect(page).toHaveURL(/\/quests$/);
  for (const quest of quests) {
    await expect(page.getByTestId(`quest-${quest.id}`)).toBeVisible();
  }
});

test("connectors page lists the demo and manual connectors", async ({ page, request }) => {
  const connectors = await getJson<ConnectorInfo[]>(request, "/connectors");
  const mock = connectors.find((c) => c.id === "mock");
  expect(mock?.enabled, "the mock connector is enabled in demo mode").toBe(true);

  await page.goto("/");
  await page.getByTestId("nav-connectors").click();
  await expect(page).toHaveURL(/\/connectors$/);
  await expect(page.getByTestId("connector-mock")).toBeVisible();
  await expect(page.getByTestId("connector-manual")).toBeVisible();
  await expect(page.getByTestId("connector-sync-mock")).toBeEnabled();
  for (const connector of connectors) {
    await expect(page.getByTestId(`connector-${connector.id}`)).toBeVisible();
  }
});

test("client-side routes survive a full page load", async ({ page }) => {
  // The backend serves index.html for unknown non-API paths, so deep links work.
  for (const path of ["/history", "/quests", "/connectors", "/rules"]) {
    const res = await page.goto(path);
    expect(res?.status()).toBe(200);
    await expect(page.getByTestId("nav-sheet")).toBeVisible();
  }
});
