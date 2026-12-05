// Guard the production bundle against mock-only code (fixtures, MSW, simulated upload progress).
// Usage: node scripts/check-bundle.mjs [--mock]   (--mock: assert the markers ARE present, as a control)
import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const assets = path.join(root, "dist", "assets");
const expectMock = process.argv.includes("--mock");

/** Strings that only exist in mock-mode code. Minifiers keep string literals and number arrays. */
const MARKERS = [
  { name: "simulated upload progress", re: /\[\s*0?\.15\s*,\s*0?\.4\s*,\s*0?\.7\s*,\s*0?\.95\s*\]/ },
  { name: "mock API banner", re: /Mock API enabled/ },
  { name: "mock fixtures", re: /Mock API has no route/ },
  { name: "MSW", re: /\[MSW\]/ },
];

const files = (await readdir(assets)).filter((f) => f.endsWith(".js"));
if (files.length === 0) throw new Error(`no JS in ${assets}; run the build first`);
const found = new Map();
for (const file of files) {
  const text = await readFile(path.join(assets, file), "utf8");
  for (const m of MARKERS) if (m.re.test(text)) found.set(m.name, [...(found.get(m.name) ?? []), file]);
}

if (expectMock) {
  const missing = MARKERS.filter((m) => !found.has(m.name)).map((m) => m.name);
  if (missing.length) {
    console.error(`check-bundle: mock build lacks expected mock code: ${missing.join(", ")}`);
    process.exit(1);
  }
  console.log(`check-bundle: mock build contains the mock layer (${files.length} JS files).`);
} else {
  if (found.size) {
    for (const [name, where] of found) console.error(`check-bundle: ${name} in ${where.join(", ")}`);
    console.error("check-bundle: production bundle contains mock-only code.");
    process.exit(1);
  }
  console.log(`check-bundle: production bundle is free of mock code (${files.length} JS files).`);
}
