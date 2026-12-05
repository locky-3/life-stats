import { describe, expect, it } from "vitest";
import { ApiError } from "./client";
import {
  ENGINE_RETRY_FAST_MS,
  ENGINE_RETRY_SLOW_MS,
  createQueryClient,
  engineRefetchInterval,
  engineRetryInterval,
  shouldRetry,
} from "./hooks";

const notReady = new ApiError(503, { detail: "The game engine is unavailable", errors: [] });
const network = new ApiError(0, { detail: "offline", errors: [] });
const serverError = new ApiError(500, { detail: "boom", errors: [] });

describe("production query policy", () => {
  it("never retries a 503 inside the query, so the first one is shown at once", () => {
    expect(shouldRetry(0, notReady)).toBe(false);
  });

  it("retries network errors once and other API errors never", () => {
    expect(shouldRetry(0, network)).toBe(true);
    expect(shouldRetry(1, network)).toBe(false);
    expect(shouldRetry(0, serverError)).toBe(false);
  });

  it("polls a 503 every 5 s for the first minute, then every 30 s", () => {
    expect(engineRetryInterval(notReady, 1)).toBe(ENGINE_RETRY_FAST_MS);
    expect(engineRetryInterval(notReady, 12)).toBe(ENGINE_RETRY_FAST_MS);
    expect(engineRetryInterval(notReady, 13)).toBe(ENGINE_RETRY_SLOW_MS);
    expect(engineRetryInterval(serverError, 1)).toBe(false);
    expect(engineRetryInterval(null, 0)).toBe(false);
  });

  it("only polls while the query is in the 503 error state", () => {
    const q = (status: string, error: unknown) => ({ state: { status, error, errorUpdateCount: 1 } });
    expect(engineRefetchInterval(q("error", notReady))).toBe(ENGINE_RETRY_FAST_MS);
    expect(engineRefetchInterval(q("success", null))).toBe(false);
    expect(engineRefetchInterval(q("error", serverError))).toBe(false);
  });

  it("is what createQueryClient installs", () => {
    const options = createQueryClient().getDefaultOptions().queries!;
    expect(options.retry).toBe(shouldRetry);
    expect(options.refetchInterval).toBe(engineRefetchInterval);
  });
});
