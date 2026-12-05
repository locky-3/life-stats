// Capture mock-mode screenshots for docs.
// Usage: npm run build:mock && npm run screenshots
// Starts `vite preview` on a free port, drives headless Chromium (Playwright) and writes PNGs to docs/screenshots/.
import { spawn } from "node:child_process";
import { mkdir } from "node:fs/promises";
import { setTimeout as sleep } from "node:timers/promises";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { chromium } from "playwright";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const outDir = path.join(root, "docs", "screenshots");
const port = Number(process.env.SCREENSHOT_PORT ?? 4319);
const base = `http://127.0.0.1:${port}`;

const shots = [
  { name: "character-sheet", path: "/", wait: "[data-testid=stat-card-STR]" },
  { name: "stat-breakdown", path: "/stats/INT", wait: "[data-testid=breakdown-inputs]" },
  { name: "history", path: "/history", wait: "[data-testid=history-chart] svg" },
  { name: "quests", path: "/quests", wait: "[data-testid^=achievement-]" },
  { name: "connectors", path: "/connectors", wait: "[data-testid=connector-mock]" },
  { name: "rules", path: "/rules", wait: "[data-testid=rules-editor] .cm-content" },
];

async function waitForServer(url, tries = 60) {
  for (let i = 0; i < tries; i++) {
    try {
      const res = await fetch(url);
      if (res.ok) return;
    } catch {
      /* not up yet */
    }
    await sleep(250);
  }
  throw new Error(`preview server did not start at ${url}`);
}

const preview = spawn(
  "npx",
  ["vite", "preview", "--host", "127.0.0.1", "--port", String(port), "--strictPort"],
  {
    cwd: root,
    stdio: "ignore",
  },
);

try {
  await waitForServer(base);
  await mkdir(outDir, { recursive: true });
  const browser = await chromium.launch();
  for (const viewport of [
    { label: "desktop", width: 1360, height: 900, scale: 1 },
    { label: "mobile", width: 390, height: 844, scale: 1 },
  ]) {
    const context = await browser.newContext({
      viewport: { width: viewport.width, height: viewport.height },
      deviceScaleFactor: viewport.scale,
      colorScheme: "dark",
      reducedMotion: "reduce",
    });
    const page = await context.newPage();
    for (const shot of shots) {
      if (viewport.label === "mobile" && !["character-sheet", "connectors"].includes(shot.name)) continue;
      await page.goto(`${base}${shot.path}`);
      await page.waitForSelector(shot.wait, { timeout: 15000 });
      await page.evaluate(() => globalThis.document.fonts.ready);
      await sleep(400);
      const file = path.join(outDir, `${shot.name}${viewport.label === "mobile" ? "-mobile" : ""}.png`);
      await page.screenshot({ path: file, fullPage: true });
      console.log(`saved ${path.relative(root, file)}`);
    }
    await context.close();
  }
  await browser.close();
} finally {
  preview.kill();
}
