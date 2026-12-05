import { describe, expect, it } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { EditorView } from "@codemirror/view";
import { http, HttpResponse } from "msw";
import { renderRoute } from "../../test/utils";
import { mockState, server } from "../../test/server";
import { MOCK_RULES_TEXT } from "../../mocks/rulesText";

async function editor(): Promise<EditorView> {
  const host = await screen.findByTestId("rules-editor");
  const dom = await waitFor(() => {
    const el = host.querySelector(".cm-editor");
    if (!el) throw new Error("editor not mounted");
    return el as HTMLElement;
  });
  const view = EditorView.findFromDOM(dom);
  if (!view) throw new Error("no EditorView");
  return view;
}

function replaceText(view: EditorView, text: string) {
  view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert: text } });
}

describe("Rules (/rules)", () => {
  it("loads the YAML into the editor, with save disabled until something changes", async () => {
    renderRoute("/rules");
    const view = await editor();
    expect(view.state.doc.toString()).toBe(MOCK_RULES_TEXT);
    expect(screen.getByText("/data/rules.yaml")).toBeInTheDocument();
    expect(screen.getByTestId("rules-save")).toBeDisabled();
    expect(screen.getByTestId("rules-reset")).toBeDisabled();
  });

  it("validates through the API and reports success", async () => {
    renderRoute("/rules");
    await editor();
    await userEvent.click(screen.getByTestId("rules-validate"));
    expect(await screen.findByText("Looks good! The rules are valid.")).toBeInTheDocument();
  });

  it("only blocks empty text locally", async () => {
    let calls = 0;
    server.events.on("request:start", ({ request }) => {
      if (request.url.includes("/rules")) calls++;
    });
    renderRoute("/rules");
    const view = await editor();
    const before = calls;
    replaceText(view, "  \n");
    await userEvent.click(screen.getByTestId("rules-validate"));
    expect(await screen.findByTestId("rules-errors")).toHaveTextContent("The rules file is empty.");
    await userEvent.click(screen.getByTestId("rules-save"));
    expect(calls).toBe(before);
    server.events.removeAllListeners();
  });

  it("sends supported YAML syntax to the server: a quoted top-level version key validates and saves", async () => {
    const bodies: Array<{ method: string; text: string }> = [];
    server.events.on("request:start", ({ request }) => {
      if (/\/rules(\/validate)?$/.test(new URL(request.url).pathname) && request.method !== "GET") {
        void request
          .clone()
          .json()
          .then((b: { text: string }) => bodies.push({ method: request.method, text: b.text }));
      }
    });
    renderRoute("/rules");
    const view = await editor();
    const quoted = MOCK_RULES_TEXT.replace(/^version: 1$/m, '"version": 1');
    expect(quoted).not.toBe(MOCK_RULES_TEXT);
    replaceText(view, quoted);

    await userEvent.click(screen.getByTestId("rules-validate"));
    expect(await screen.findByText("Looks good! The rules are valid.")).toBeInTheDocument();
    await userEvent.click(screen.getByTestId("rules-save"));
    expect(await screen.findByText(/Saved\. Your character was recomputed/)).toBeInTheDocument();
    expect(mockState().rulesText).toBe(quoted);
    await waitFor(() =>
      expect(bodies).toEqual([
        { method: "POST", text: quoted },
        { method: "PUT", text: quoted },
      ]),
    );
    server.events.removeAllListeners();
  });

  it("leaves YAML syntax errors to the server and marks the reported line", async () => {
    let calls = 0;
    server.events.on("request:start", ({ request }) => {
      if (request.url.includes("/rules/validate")) calls++;
    });
    renderRoute("/rules");
    const view = await editor();
    replaceText(view, "version: 1\nstats:\n\t- id: STR\n");
    await userEvent.click(screen.getByTestId("rules-validate"));
    const errors = await screen.findByTestId("rules-errors");
    expect(errors).toHaveTextContent(/line 3: /);
    expect(calls).toBe(1);
    server.events.removeAllListeners();
  });

  it("shows server validation errors and does not save invalid rules (422)", async () => {
    renderRoute("/rules");
    const view = await editor();
    const broken = MOCK_RULES_TEXT.replace("target: 8000", "target: 0");
    replaceText(view, broken);
    expect(await screen.findByTestId("rules-dirty")).toBeInTheDocument();
    await userEvent.click(screen.getByTestId("rules-save"));
    const errors = await screen.findByTestId("rules-errors");
    expect(errors).toHaveTextContent("Not saved");
    expect(errors).toHaveTextContent(/line \d+: target must be > 0/);
    expect(mockState().rulesText).toBe(MOCK_RULES_TEXT);
    // The bad line is marked in the editor gutter.
    await waitFor(() => expect(document.querySelector(".cm-lint-marker-error")).not.toBeNull());
  });

  it("saves valid rules and reports the recompute", async () => {
    renderRoute("/rules");
    const view = await editor();
    const next = MOCK_RULES_TEXT.replace("name: Wren", "name: Aria");
    replaceText(view, next);
    await userEvent.click(screen.getByTestId("rules-save"));
    expect(await screen.findByText(/Saved\. Your character was recomputed/)).toBeInTheDocument();
    expect(mockState().rulesText).toBe(next);
    expect(screen.getByTestId("rules-save")).toBeDisabled();
  });

  it("resets the editor to the loaded text", async () => {
    renderRoute("/rules");
    const view = await editor();
    replaceText(view, "version: 1\n");
    await userEvent.click(screen.getByTestId("rules-reset"));
    await waitFor(() => expect(view.state.doc.toString()).toBe(MOCK_RULES_TEXT));
    expect(screen.queryByTestId("rules-dirty")).not.toBeInTheDocument();
  });

  it("shows ErrorResponse details when saving fails for another reason", async () => {
    server.use(
      http.put("*/api/v1/rules", () =>
        HttpResponse.json(
          { detail: "Invalid rules", errors: ["stats[0].inputs[0].target: must be > 0"] },
          { status: 422 },
        ),
      ),
    );
    renderRoute("/rules");
    const view = await editor();
    replaceText(view, MOCK_RULES_TEXT + "\n# tweak\n");
    await userEvent.click(screen.getByTestId("rules-save"));
    expect(
      within(await screen.findByTestId("rules-errors")).getByText("stats[0].inputs[0].target: must be > 0"),
    ).toBeInTheDocument();
  });

  it("shows an error panel when the rules cannot be loaded", async () => {
    server.use(
      http.get("*/api/v1/rules", () =>
        HttpResponse.json({ detail: "rules.yaml missing", errors: [] }, { status: 500 }),
      ),
    );
    renderRoute("/rules");
    expect(await screen.findByTestId("error-panel")).toHaveTextContent("rules.yaml missing");
  });
});
