/**
 * Browser mock mode: route API calls through the MSW handlers in-process.
 * No service worker and no network, so it also works with `vite preview` and file servers.
 * Only `main.tsx` imports this, behind `VITE_MOCK_API === "1"`, so none of it reaches a production build.
 */
import { getResponse } from "msw";
import { request, setTransport, setUploader, type Uploader } from "../api/client";
import { createHandlers, createMockState } from "./handlers";

/** Simulated upload progress steps (a real upload reports progress from XHR events). */
export const MOCK_UPLOAD_TICKS = [0.15, 0.4, 0.7, 0.95];

/** Mock uploads: tick the progress bar, then send the multipart request through the mock transport. */
export const mockUpload: Uploader = async (path, file, options) => {
  const form = new FormData();
  form.append("file", file, file.name);
  for (const fraction of MOCK_UPLOAD_TICKS) {
    options.onProgress?.(fraction);
    await new Promise((resolve) => setTimeout(resolve, 120));
  }
  const result = await request<unknown>("POST", path, { body: form, signal: options.signal });
  options.onProgress?.(1);
  return result;
};

export function enableMockApi(): void {
  const state = createMockState({ latency: 250 });
  const handlers = createHandlers(state);
  setTransport(async (req) => {
    const response = await getResponse(handlers, req);
    if (response) return response;
    return new Response(
      JSON.stringify({
        detail: `Mock API has no route for ${req.method} ${new URL(req.url).pathname}`,
        errors: [],
      }),
      {
        status: 404,
        headers: { "Content-Type": "application/json" },
      },
    );
  });
  setUploader(mockUpload);
  console.info("[statquest] Mock API enabled (VITE_MOCK_API=1): serving fixtures, no backend calls.");
}

export function disableMockApi(): void {
  setTransport(null);
  setUploader(null);
}
