import { expect, test } from "@playwright/test";
import type { ErrorResponse, EventsPage } from "../../frontend/src/api/types.ts";
import { API, getJson } from "./api.ts";

// POST /connectors/{id}/push requires `Authorization: Bearer $STATQUEST_WEBHOOK_TOKEN`.
// In demo mode the token is unset, so push is disabled (503); with a token set, a missing or
// wrong token is 401. Either way nothing may be ingested.
const REJECTED = [401, 503];
const PAYLOAD = { kind: "custom.e2e_push", value: 1, unit: "count", id: "e2e-push-must-not-land" };

test("the push endpoint rejects a request without a token", async ({ request }) => {
  const before = await getJson<EventsPage>(request, "/events?source=webhook&kind=custom.e2e_push");

  const missing = await request.post(`${API}/connectors/webhook/push`, { data: PAYLOAD });
  expect(REJECTED).toContain(missing.status());
  const body = (await missing.json()) as ErrorResponse;
  expect(typeof body.detail).toBe("string");

  const wrong = await request.post(`${API}/connectors/webhook/push`, {
    data: PAYLOAD,
    headers: { Authorization: "Bearer e2e_FAKE_WRONG_TOKEN" },
  });
  expect(REJECTED).toContain(wrong.status());

  const after = await getJson<EventsPage>(request, "/events?source=webhook&kind=custom.e2e_push");
  expect(after.items.length).toBe(before.items.length);
});
