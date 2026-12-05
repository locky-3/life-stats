import { expect, type APIRequestContext } from "@playwright/test";

export const API = "/api/v1";

/** GET a JSON endpoint and fail the test with the response body if it is not 2xx. */
export async function getJson<T>(request: APIRequestContext, path: string): Promise<T> {
  const res = await request.get(`${API}${path}`);
  expect(res.ok(), `GET ${path} -> ${res.status()} ${await res.text()}`).toBeTruthy();
  return (await res.json()) as T;
}

/** A value unique to this run, so tests can find what they created and clean it up. */
export function marker(prefix: string): string {
  return `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
}
