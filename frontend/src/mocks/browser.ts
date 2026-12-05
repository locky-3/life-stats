/**
 * Browser mock mode: route API calls through the MSW handlers in-process.
 * No service worker and no network, so it also works with `vite preview` and file servers.
 */
import { getResponse } from "msw";
import { setTransport } from "../api/client";
import { createHandlers, createMockState } from "./handlers";

export function enableMockApi(): void {
  const state = createMockState({ latency: 250 });
  const handlers = createHandlers(state);
  setTransport(async (request) => {
    const response = await getResponse(handlers, request);
    if (response) return response;
    return new Response(
      JSON.stringify({
        detail: `Mock API has no route for ${request.method} ${new URL(request.url).pathname}`,
        errors: [],
      }),
      {
        status: 404,
        headers: { "Content-Type": "application/json" },
      },
    );
  });
  console.info("[statquest] Mock API enabled (VITE_MOCK_API=1): serving fixtures, no backend calls.");
}
