import { expect, test, type Page } from "@playwright/test";
import type { RulesDoc } from "../../frontend/src/api/types.ts";
import { API, getJson, marker } from "./api.ts";

/** Replace the whole document in the CodeMirror editor. */
async function setEditorText(page: Page, text: string): Promise<void> {
  const content = page.getByTestId("rules-editor").locator(".cm-content");
  await expect(content).toBeVisible();
  await content.click();
  await page.keyboard.press("ControlOrMeta+a");
  await page.keyboard.insertText(text);
}

/** The first `target: <number>` in the file, made invalid. Asserts that the edit applies. */
function breakFirstTarget(text: string): string {
  const broken = text.replace(/target: \d+(\.\d+)?/, "target: -5");
  expect(broken, "the rules file has a numeric target to break").not.toBe(text);
  return broken;
}

test.describe("rules editor", () => {
  let original: RulesDoc;

  test.beforeEach(async ({ request }) => {
    original = await getJson<RulesDoc>(request, "/rules");
  });

  test.afterEach(async ({ request }) => {
    // Always restore the shipped rules, so a failed run does not leave edited rules behind.
    const current = await getJson<RulesDoc>(request, "/rules");
    if (current.text !== original.text) {
      const res = await request.put(`${API}/rules`, { data: { text: original.text } });
      expect(res.ok(), `restoring rules -> ${res.status()}`).toBeTruthy();
    }
  });

  test("an invalid edit shows errors and is not saved", async ({ page, request }) => {
    await page.goto("/");
    await page.getByTestId("nav-rules").click();
    await expect(page).toHaveURL(/\/rules$/);
    await setEditorText(page, breakFirstTarget(original.text));

    await page.getByRole("button", { name: "Validate" }).click();
    const alert = page.getByRole("alert");
    await expect(alert).toBeVisible();
    await expect(alert).toContainText("target");

    // Saving is refused too, and the file on the server is unchanged.
    await page.getByTestId("rules-save").click();
    await expect(page.getByRole("alert")).toContainText("target");
    const after = await getJson<RulesDoc>(request, "/rules");
    expect(after.text).toBe(original.text);
  });

  test("a valid edit is saved", async ({ page, request }) => {
    const note = marker("e2e-rules");
    const edited = `${original.text.trimEnd()}\n# ${note}\n`;

    await page.goto("/rules");
    await setEditorText(page, edited);
    await page.getByTestId("rules-save").click();

    // Saving recomputes the whole history, so allow it more time than a plain request.
    await expect(page.getByRole("status").filter({ hasText: "Saved" })).toBeVisible({ timeout: 30_000 });
    const after = await getJson<RulesDoc>(request, "/rules");
    expect(after.text).toContain(note);
  });
});
