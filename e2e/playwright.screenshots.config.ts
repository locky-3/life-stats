import { defineConfig, devices } from "@playwright/test";

/**
 * Captures the README screenshots (docs/images/*.png) from a running instance in demo mode:
 *   docker compose up -d --wait && (cd e2e && npm run screenshots)
 * Not part of the test run.
 */
export default defineConfig({
  testDir: "./screenshots",
  globalSetup: "./tests/global-setup.ts",
  workers: 1,
  reporter: [["list"]],
  use: {
    baseURL: process.env.BASE_URL ?? "http://localhost:8080",
    ...devices["Desktop Chrome"],
    viewport: { width: 1280, height: 860 },
    deviceScaleFactor: 1,
    colorScheme: "dark",
    reducedMotion: "reduce",
  },
});
