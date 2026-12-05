import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end tests against a running Statquest in demo mode (`docker compose up`).
 *
 *   BASE_URL           app URL (default http://localhost:8080)
 *   E2E_READY_TIMEOUT  seconds to wait for the first recompute (default 180)
 *
 * The suite is serial on purpose: two tests change shared state (a manual entry, the rules file)
 * and every test cleans up after itself, so it can be re-run against the same volume.
 */
const baseURL = process.env.BASE_URL ?? "http://localhost:8080";
const ci = !!process.env.CI;

export default defineConfig({
  testDir: "./tests",
  globalSetup: "./tests/global-setup.ts",
  fullyParallel: false,
  workers: 1,
  forbidOnly: ci,
  retries: ci ? 1 : 0,
  timeout: 45_000,
  expect: { timeout: 15_000 },
  reporter: ci
    ? [["list"], ["html", { open: "never" }], ["github"]]
    : [["list"], ["html", { open: "never" }]],
  use: {
    baseURL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "retain-on-failure",
    // The app has no external requests; keep it that way during tests too.
    serviceWorkers: "block",
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 900 } },
    },
  ],
});
