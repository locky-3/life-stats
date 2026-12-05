import type { FullConfig } from "@playwright/test";
import type { Character, Health } from "../../frontend/src/api/types.ts";

/**
 * Wait until the app is up AND the first recompute has produced a character.
 * The container reports healthy as soon as the API answers; demo data and dbt take a few seconds more.
 * Polls (no fixed sleeps) until E2E_READY_TIMEOUT seconds have passed.
 */
export default async function globalSetup(config: FullConfig): Promise<void> {
  const baseURL = config.projects[0]?.use.baseURL ?? "http://localhost:8080";
  const deadline = Date.now() + Number(process.env.E2E_READY_TIMEOUT ?? 180) * 1000;
  let last = "no response yet";

  while (Date.now() < deadline) {
    try {
      const health = await fetch(new URL("/api/v1/health", baseURL));
      if (health.ok) {
        const h = (await health.json()) as Health;
        if (!h.demo_mode) {
          throw new Error(
            "The app is not in demo mode. The e2e suite expects demo data: start it without a .env " +
              "(or with STATQUEST_DEMO=true).",
          );
        }
        if (h.last_recompute_at) {
          const res = await fetch(new URL("/api/v1/character", baseURL));
          if (res.ok) {
            const c = (await res.json()) as Character;
            if (c.stats.length > 0 && c.total_xp > 0) return;
            last = `character has ${c.stats.length} stats and ${c.total_xp} XP`;
          } else {
            last = `GET /character -> ${res.status}`;
          }
        } else {
          last = "waiting for the first recompute";
        }
      } else {
        last = `GET /health -> ${health.status}`;
      }
    } catch (err) {
      if (err instanceof Error && err.message.startsWith("The app is not in demo mode")) throw err;
      last = err instanceof Error ? err.message : String(err);
    }
    await new Promise((resolve) => setTimeout(resolve, 1000));
  }
  throw new Error(`Statquest at ${baseURL} was not ready in time (${last}).`);
}
