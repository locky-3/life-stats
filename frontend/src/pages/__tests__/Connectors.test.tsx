import { describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { ApiError, api } from "../../api/client";
import { renderRoute } from "../../test/utils";
import { mockState, server } from "../../test/server";

describe("Connectors (/connectors)", () => {
  it("renders a card per connector with status, events and config fields (never values)", async () => {
    renderRoute("/connectors");
    const github = await screen.findByTestId("connector-github");
    expect(within(github).getByText("Not configured")).toBeInTheDocument();
    expect(within(github).getByText("STATQUEST_GITHUB_TOKEN")).toBeInTheDocument();
    expect(within(github).getByRole("img", { name: "not set" })).toBeInTheDocument();
    expect(within(github).getByRole("img", { name: "set" })).toBeInTheDocument();
    expect(within(github).getByText(/Add the missing variables to your/)).toBeInTheDocument();
    expect(within(github).getByRole("button", { name: "Copy STATQUEST_GITHUB_TOKEN" })).toBeInTheDocument();
    // No secret inputs anywhere on the page.
    expect(document.querySelector("input[type=password]")).toBeNull();

    const strava = screen.getByTestId("connector-strava");
    expect(strava).toHaveTextContent("Last error: Strava rejected the refresh token");
    expect(screen.getByTestId("connector-mock")).toHaveTextContent("18,432");
  });

  it("syncs a PULL connector and disables sync for unconfigured ones", async () => {
    renderRoute("/connectors");
    const button = await screen.findByTestId("connector-sync-mock");
    await userEvent.click(button);
    expect(
      await within(screen.getByTestId("connector-mock")).findByText(/Sync started \(run #\d+\)/),
    ).toBeInTheDocument();
    expect(mockState().runs.some((r) => r.connector_id === "mock" && r.trigger === "manual")).toBe(true);
    expect(screen.getByTestId("connector-sync-github")).toBeDisabled();
    expect(screen.queryByTestId("connector-sync-webhook")).not.toBeInTheDocument();
  });

  it("shows a sync conflict error from the API", async () => {
    server.use(
      http.post("*/api/v1/connectors/:id/sync", () =>
        HttpResponse.json({ detail: "Connector is not enabled", errors: [] }, { status: 409 }),
      ),
    );
    renderRoute("/connectors");
    await userEvent.click(await screen.findByTestId("connector-sync-wakatime"));
    expect(await screen.findByText("Connector is not enabled")).toBeInTheDocument();
  });

  it("shows the push URL and a curl example that references the token env var only", async () => {
    renderRoute("/connectors");
    const webhook = await screen.findByTestId("connector-webhook");
    expect(within(webhook).getByTestId("connector-push-url-webhook")).toHaveTextContent(
      /^http:\/\/localhost(:\d+)?\/api\/v1\/connectors\/webhook\/push$/,
    );
    expect(webhook).toHaveTextContent("Authorization: Bearer $STATQUEST_WEBHOOK_TOKEN");
  });

  it("shows a connector-specific push example for webhook, manual and Apple Health", async () => {
    renderRoute("/connectors");
    await screen.findByTestId("connector-webhook");
    const body = (id: string) => {
      const text = screen.getByTestId("connector-curl-" + id).textContent ?? "";
      return JSON.parse(/-d '(.*)'$/m.exec(text)![1]!) as Record<string, unknown>;
    };
    expect(body("webhook")).toHaveProperty("events");
    expect(body("manual")).toMatchObject({ kind: "mood", value: 4 });
    expect(body("manual")).not.toHaveProperty("events");
    expect(body("apple_health")).toHaveProperty("samples");
    expect(body("apple_health")).not.toHaveProperty("events");
    expect(screen.getByTestId("connector-curl-manual")).toHaveTextContent("/api/v1/connectors/manual/push");
  });

  it("links every connector's docs (repo-relative paths become real URLs)", async () => {
    renderRoute("/connectors");
    await screen.findByTestId("connector-webhook");
    const cards = screen.getAllByTestId(/^connector-[a-z_]+$/);
    expect(cards.length).toBeGreaterThanOrEqual(9);
    for (const card of cards) {
      const id = card.dataset.testid!.replace(/^connector-/, "");
      const link = within(card).getByTestId("connector-docs-" + id);
      const href = link.getAttribute("href") ?? "";
      expect(href.startsWith("https://")).toBe(true);
      expect(href.endsWith("/docs/connectors/" + id + ".md")).toBe(true);
      expect(link).toHaveAttribute("target", "_blank");
      expect(link).toHaveAttribute("rel", expect.stringContaining("noopener"));
    }
  });

  it("loads recent runs when expanded", async () => {
    renderRoute("/connectors");
    const card = await screen.findByTestId("connector-strava");
    const details = card.querySelector("details")!;
    details.open = true;
    fireEvent(details, new Event("toggle"));
    expect(await within(card).findByRole("table", { name: "Recent sync runs" })).toBeInTheDocument();
    expect(within(card).getAllByText("error").length).toBeGreaterThan(0);
  });

  // jsdom's FormData/XHR and Node's fetch live in different realms, so the transport is stubbed here;
  // the XHR upload itself is covered in api/client.test.ts.
  it("uploads an Apple Health export with a progress bar", async () => {
    const spy = vi.spyOn(api, "importAppleHealth").mockImplementation(async (_file, options) => {
      options?.onProgress?.(0.5);
      options?.onProgress?.(1);
      return { accepted: 1234 };
    });
    renderRoute("/connectors");
    const box = await screen.findByTestId("apple-health-upload");
    const file = new File(["<HealthData/>"], "export.xml", { type: "text/xml" });
    await userEvent.upload(within(box).getByTestId("apple-health-file"), file);
    expect(box).toHaveTextContent("export.xml");
    await userEvent.click(within(box).getByRole("button", { name: "Upload" }));
    expect(await within(box).findByText(/Imported [\d,]+ events/)).toBeInTheDocument();
    expect(within(box).getByTestId("apple-health-progress")).toHaveAttribute("aria-valuenow", "100");
    expect(spy).toHaveBeenCalledWith(file, expect.objectContaining({ onProgress: expect.any(Function) }));
  });

  it("reports a rejected upload", async () => {
    vi.spyOn(api, "importAppleHealth").mockRejectedValue(
      new ApiError(400, { detail: "Expected export.zip or export.xml", errors: [] }),
    );
    renderRoute("/connectors");
    const box = await screen.findByTestId("apple-health-upload");
    const file = new File(["nope"], "notes.txt", { type: "text/plain" });
    await userEvent.upload(within(box).getByTestId("apple-health-file"), file, { applyAccept: false });
    await userEvent.click(within(box).getByRole("button", { name: "Upload" }));
    expect(await within(box).findByRole("alert")).toHaveTextContent("Expected export.zip or export.xml");
  });

  describe("manual entry form", () => {
    it("validates on the client before sending", async () => {
      renderRoute("/connectors");
      const form = await screen.findByTestId("manual-entry-form");
      await userEvent.click(within(form).getByTestId("manual-entry-submit"));
      expect(within(form).getByText("Choose what you are logging.")).toBeInTheDocument();
      expect(within(form).getByText("Enter a value.")).toBeInTheDocument();
      expect(within(form).getByLabelText("What")).toHaveAttribute("aria-invalid", "true");
    });

    it("logs an entry with the kind's canonical unit and lists it", async () => {
      renderRoute("/connectors");
      const form = await screen.findByTestId("manual-entry-form");
      await waitFor(() => expect(within(form).getByLabelText("What")).toBeEnabled());
      await userEvent.selectOptions(within(form).getByLabelText("What"), "mood");
      expect(within(form).getByLabelText("Unit")).toHaveValue("score");
      await userEvent.type(within(form).getByLabelText("Value"), "7");
      await userEvent.click(within(form).getByTestId("manual-entry-submit"));
      expect(within(form).getByText("Mood is a score from 1 to 5.")).toBeInTheDocument();

      await userEvent.clear(within(form).getByLabelText("Value"));
      await userEvent.type(within(form).getByLabelText("Value"), "4");
      await userEvent.type(within(form).getByLabelText(/Note/), "Felt great");
      await userEvent.click(within(form).getByTestId("manual-entry-submit"));
      expect(await within(form).findByRole("status")).toHaveTextContent("Logged 4 / 5 of Mood.");
      const created = mockState().manualEvents[0]!;
      expect(created).toMatchObject({
        kind: "mood",
        value: 4,
        unit: "score",
        attributes: { note: "Felt great" },
      });
      await waitFor(() => expect(screen.getByTestId("manual-entries")).toHaveTextContent("Felt great"));
    });

    it("supports custom metrics and shows server-side 422 errors", async () => {
      server.use(
        http.post("*/api/v1/manual-entries", () =>
          HttpResponse.json(
            { detail: [{ loc: ["body", "unit"], msg: "unit not allowed", type: "value_error" }] },
            { status: 422 },
          ),
        ),
      );
      renderRoute("/connectors");
      const form = await screen.findByTestId("manual-entry-form");
      await waitFor(() => expect(within(form).getByLabelText("What")).toBeEnabled());
      await userEvent.selectOptions(within(form).getByLabelText("What"), "__custom__");
      await userEvent.type(within(form).getByLabelText("Custom name"), "Push-ups!");
      await userEvent.type(within(form).getByLabelText("Value"), "40");
      await userEvent.click(within(form).getByTestId("manual-entry-submit"));
      expect(within(form).getByText(/Use lowercase letters/)).toBeInTheDocument();
      expect(within(form).getByText("Custom metrics need a unit.")).toBeInTheDocument();

      await userEvent.clear(within(form).getByLabelText("Custom name"));
      await userEvent.type(within(form).getByLabelText("Custom name"), "pushups");
      await userEvent.type(within(form).getByLabelText("Unit"), "reps");
      await userEvent.click(within(form).getByTestId("manual-entry-submit"));
      expect(await within(form).findByRole("alert")).toHaveTextContent("unit: unit not allowed");
    });

    it("deletes a manual entry", async () => {
      renderRoute("/connectors");
      const list = await screen.findByTestId("manual-entries");
      const before = within(list).getAllByRole("listitem").length;
      await userEvent.click(within(list).getAllByRole("button", { name: /^Delete/ })[0]!);
      await waitFor(() =>
        expect(within(screen.getByTestId("manual-entries")).getAllByRole("listitem")).toHaveLength(
          before - 1,
        ),
      );
    });
  });

  it("recomputes on demand", async () => {
    renderRoute("/connectors");
    await userEvent.click(await screen.findByTestId("recompute-button"));
    expect(await screen.findByText(/Recomputed \d+ days in/)).toBeInTheDocument();
  });
});
