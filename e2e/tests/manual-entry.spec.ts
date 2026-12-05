import { expect, test } from "@playwright/test";
import type { EventsPage } from "../../frontend/src/api/types.ts";
import { API, getJson, marker } from "./api.ts";

// A custom kind that no rule uses, so the entry does not change the character.
const KIND = "custom.e2e_check";

test("a manual entry is submitted and shows up", async ({ page, request }) => {
  const note = marker("e2e-note");

  try {
    await page.goto("/connectors");
    const form = page.getByTestId("manual-entry-form");
    await expect(form).toBeVisible();

    await form.getByLabel("What").selectOption({ label: "Custom metric…" });
    await form.getByLabel("Custom name").fill(KIND.replace("custom.", ""));
    await form.getByLabel("Value").fill("3");
    await form.getByLabel("Unit").fill("count");
    await form.getByLabel(/^Note/).fill(note);
    await page.getByTestId("manual-entry-submit").click();

    await expect(form.getByRole("status")).toContainText("Logged");
    // The recent-entries list refreshes and shows the note.
    await expect(page.getByText(note)).toBeVisible();

    const events = await getJson<EventsPage>(request, `/events?source=manual&kind=${KIND}&limit=50`);
    const created = events.items.find((e) => e.attributes.note === note);
    expect(created, "the API returns the new manual event").toBeDefined();
    expect(created!.value).toBe(3);
    expect(created!.unit).toBe("count");
  } finally {
    // Clean up so the suite can run again against the same data volume.
    const events = await getJson<EventsPage>(request, `/events?source=manual&kind=${KIND}&limit=50`);
    for (const e of events.items.filter((item) => item.attributes.note === note)) {
      const res = await request.delete(`${API}/events/manual/${encodeURIComponent(e.source_event_id)}`);
      expect(res.status()).toBe(204);
    }
  }
});
