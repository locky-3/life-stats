// Phone-width layout check in a real browser (Playwright, headless Chromium) against the mock build.
// Usage: npm run build:mock && npm run test:layout
// For every route at 360 px it asserts the document does not scroll horizontally, and it uploads a
// file in the Apple Health card to prove mock-preview uploads still work.
import { spawn } from "node:child_process";
import { setTimeout as sleep } from "node:timers/promises";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { chromium } from "playwright";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const port = Number(process.env.LAYOUT_PORT ?? 4327);
const base = `http://127.0.0.1:${port}`;
const WIDTHS = [360, 390, 768, 1024, 1360];

const routes = [
  { path: "/", wait: "[data-testid=stat-card-STR]" },
  { path: "/stats/STR", wait: "[data-testid=breakdown-inputs]" },
  { path: "/stats/INT", wait: "[data-testid=breakdown-inputs]" },
  { path: "/history", wait: "[data-testid=history-chart] svg" },
  { path: "/quests", wait: "[data-testid^=achievement-]" },
  {
    path: "/connectors",
    wait: "[data-testid=connector-mock]",
    // Expand every "Recent runs" table too.
    prepare: async (page) => {
      for (const d of await page.locator("details").all()) await d.evaluate((el) => (el.open = true));
      await page.waitForSelector("table", { timeout: 10000 });
    },
  },
  { path: "/rules", wait: "[data-testid=rules-editor] .cm-content" },
  { path: "/nope", wait: "main" },
];

async function waitForServer(url, tries = 80) {
  for (let i = 0; i < tries; i++) {
    try {
      if ((await fetch(url)).ok) return;
    } catch {
      /* not up yet */
    }
    await sleep(250);
  }
  throw new Error(`preview server did not start at ${url}`);
}

/* global document, getComputedStyle -- measure() runs in the page, not in Node */
/** Document width plus the widest offenders, for a useful failure message. */
function measure() {
  const vw = document.documentElement.clientWidth;
  const offenders = [];
  for (const el of document.querySelectorAll("body *")) {
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.right <= vw + 0.5) continue;
    // Skip content clipped by a scrolling/hidden ancestor: it cannot widen the page.
    let clipped = false;
    for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
      const o = getComputedStyle(p).overflowX;
      if (o !== "visible" && p.getBoundingClientRect().right <= vw + 0.5) {
        clipped = true;
        break;
      }
    }
    if (clipped) continue;
    const id = el.getAttribute("data-testid") || el.id || [...el.classList].slice(0, 3).join(".");
    offenders.push(`${el.tagName.toLowerCase()}${id ? `[${id}]` : ""} right=${Math.round(r.right)}`);
  }
  return {
    vw,
    docWidth: Math.max(document.documentElement.scrollWidth, document.body.scrollWidth),
    offenders: offenders.slice(0, 8),
  };
}

const preview = spawn(
  "npx",
  ["vite", "preview", "--host", "127.0.0.1", "--port", String(port), "--strictPort"],
  {
    cwd: root,
    stdio: "ignore",
  },
);

const failures = [];
try {
  await waitForServer(base);
  const browser = await chromium.launch();
  for (const width of WIDTHS) {
    const context = await browser.newContext({
      viewport: { width, height: 800 },
      colorScheme: "dark",
      reducedMotion: "reduce",
    });
    const page = await context.newPage();
    page.on("pageerror", (err) => failures.push(`${width}px: page error: ${err.message}`));
    for (const route of routes) {
      await page.goto(`${base}${route.path}`);
      await page.waitForSelector(route.wait, { timeout: 15000 });
      await page.evaluate(() => globalThis.document.fonts.ready);
      if (route.prepare) await route.prepare(page);
      await sleep(150);
      const m = await page.evaluate(measure);
      const ok = m.docWidth <= m.vw;
      console.log(
        `${ok ? "ok  " : "FAIL"} ${String(width).padStart(4)}px ${route.path.padEnd(12)} document ${m.docWidth}px`,
      );
      if (!ok)
        failures.push(
          `${width}px ${route.path}: document is ${m.docWidth}px wide\n    ${m.offenders.join("\n    ")}`,
        );
    }

    if (width === 360) {
      // Mock-preview upload: progress bar, then the mock import result.
      await page.goto(`${base}/connectors`);
      const box = page.locator("[data-testid=apple-health-upload]");
      await box.waitFor({ timeout: 15000 });
      await box.locator("[data-testid=apple-health-file]").setInputFiles({
        name: "export.xml",
        mimeType: "text/xml",
        buffer: Buffer.from("<HealthData/>"),
      });
      await box.getByRole("button", { name: "Upload" }).click();
      await box.locator("[data-testid=apple-health-progress]").waitFor({ timeout: 5000 });
      await box.getByText(/Imported [\d,]+ events/).waitFor({ timeout: 10000 });
      const now = await box.locator("[data-testid=apple-health-progress]").getAttribute("aria-valuenow");
      if (now !== "100") failures.push(`mock upload finished with progress ${now}`);
      else console.log("ok        mock preview Apple Health upload");
    }
    await context.close();
  }
  await browser.close();
} finally {
  preview.kill();
}

if (failures.length) {
  console.error(`\n${failures.length} layout problem(s):\n${failures.join("\n")}`);
  process.exit(1);
}
console.log("\nlayout: no horizontal overflow on any route; mock upload works.");
