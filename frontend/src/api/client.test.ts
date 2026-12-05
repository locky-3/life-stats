import { afterEach, describe, expect, it, vi } from "vitest";
import { http, HttpResponse } from "msw";
import { server } from "../test/server";
import {
  ApiError,
  api,
  apiUrl,
  errorMessage,
  request,
  setTransport,
  toErrorResponse,
  uploadFile,
} from "./client";
import { shouldRetry } from "./hooks";

afterEach(() => setTransport(null));

describe("apiUrl", () => {
  it("prefixes /api/v1 and drops empty query params", () => {
    const url = new URL(apiUrl("/history", { start: "2026-01-01", end: undefined, kinds: "", limit: 5 }));
    expect(url.pathname).toBe("/api/v1/history");
    expect([...url.searchParams.entries()]).toEqual([
      ["start", "2026-01-01"],
      ["limit", "5"],
    ]);
  });
});

describe("toErrorResponse", () => {
  it("keeps our ErrorResponse shape", () => {
    expect(toErrorResponse(422, "Unprocessable", { detail: "bad", errors: ["a", "b"] })).toEqual({
      detail: "bad",
      errors: ["a", "b"],
    });
  });
  it("flattens FastAPI validation errors", () => {
    const body = { detail: [{ loc: ["body", "value"], msg: "Input should be a valid number", type: "x" }] };
    expect(toErrorResponse(422, "", body)).toEqual({
      detail: "value: Input should be a valid number",
      errors: ["value: Input should be a valid number"],
    });
  });
  it("uses RulesValidation-style errors with the status text", () => {
    expect(toErrorResponse(422, "Unprocessable Entity", { valid: false, errors: ["x"] })).toEqual({
      detail: "Unprocessable Entity",
      errors: ["x"],
    });
  });
  it("falls back for text and empty bodies", () => {
    expect(toErrorResponse(502, "Bad Gateway", "<html>proxy</html>")).toEqual({
      detail: "<html>proxy</html>",
      errors: [],
    });
    expect(toErrorResponse(500, "", null)).toEqual({ detail: "HTTP 500", errors: [] });
    expect(toErrorResponse(400, "", { errors: [1, 2] })).toEqual({ detail: "HTTP 400", errors: [] });
  });
});

describe("request", () => {
  it("returns parsed JSON on success", async () => {
    const health = await api.health();
    expect(health.status).toBe("ok");
    expect(health.demo_mode).toBe(true);
  });

  it("sends JSON bodies and query strings", async () => {
    let seen: { url: string; body: unknown; type: string | null } | null = null;
    server.use(
      http.post("*/api/v1/rules/validate", async ({ request: req }) => {
        seen = { url: req.url, body: await req.json(), type: req.headers.get("content-type") };
        return HttpResponse.json({ valid: true, errors: [] });
      }),
    );
    await api.validateRules("version: 1");
    expect(seen).toMatchObject({ body: { text: "version: 1" }, type: "application/json" });
  });

  it("maps error responses to ApiError with ErrorResponse fields", async () => {
    server.use(
      http.get("*/api/v1/stats/:id/breakdown", () =>
        HttpResponse.json({ detail: "Unknown stat: LUCK", errors: [] }, { status: 404 }),
      ),
    );
    const err = await api.statBreakdown("LUCK").catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({
      status: 404,
      detail: "Unknown stat: LUCK",
      errors: [],
      message: "Unknown stat: LUCK",
    });
    expect((err as ApiError).isNotReady).toBe(false);
  });

  it("flags 503 as engine-not-ready", async () => {
    server.use(
      http.get("*/api/v1/character", () =>
        HttpResponse.json({ detail: "warming up", errors: [] }, { status: 503 }),
      ),
    );
    const err = (await api.character().catch((e: unknown) => e)) as ApiError;
    expect(err.isNotReady).toBe(true);
  });

  it("turns network failures into ApiError(0)", async () => {
    server.use(http.get("*/api/v1/health", () => HttpResponse.error()));
    const err = (await api.health().catch((e: unknown) => e)) as ApiError;
    expect(err).toBeInstanceOf(ApiError);
    expect(err.isNetworkError).toBe(true);
    expect(err.detail).toMatch(/Cannot reach/);
  });

  it("handles 204 No Content", async () => {
    await expect(api.deleteEvent("manual", "7f1c2a9e-0000-4000-8000-000000000001")).resolves.toBeNull();
  });

  it("returns 403 for non-manual deletes", async () => {
    await expect(api.deleteEvent("github", "x")).rejects.toMatchObject({ status: 403 });
  });

  it("encodes path segments", async () => {
    let path = "";
    server.use(
      http.get("*/api/v1/connectors/:id/runs", ({ request: req }) => {
        path = new URL(req.url).pathname;
        return HttpResponse.json([]);
      }),
    );
    await api.connectorRuns("a/b");
    expect(path).toBe("/api/v1/connectors/a%2Fb/runs");
  });

  it("can use a custom transport", async () => {
    const transport = vi.fn(async () => Response.json({ text: "x", path: "/p" }));
    setTransport(transport);
    await expect(request("GET", "/rules")).resolves.toEqual({ text: "x", path: "/p" });
    expect(transport).toHaveBeenCalledOnce();
  });

  it("errorMessage works for any thrown value", () => {
    expect(errorMessage(new ApiError(400, { detail: "nope", errors: [] }))).toBe("nope");
    expect(errorMessage(new Error("boom"))).toBe("boom");
    expect(errorMessage("weird")).toBe("Something went wrong.");
  });
});

describe("shouldRetry", () => {
  it("retries 503 patiently, network once, never other errors", () => {
    expect(shouldRetry(5, new ApiError(503, { detail: "", errors: [] }))).toBe(true);
    expect(shouldRetry(20, new ApiError(503, { detail: "", errors: [] }))).toBe(false);
    expect(shouldRetry(0, new ApiError(0, { detail: "", errors: [] }))).toBe(true);
    expect(shouldRetry(1, new ApiError(0, { detail: "", errors: [] }))).toBe(false);
    expect(shouldRetry(0, new ApiError(404, { detail: "", errors: [] }))).toBe(false);
    expect(shouldRetry(0, new Error("x"))).toBe(true);
  });
});

/** Minimal XHR double: lets us drive upload progress and the response deterministically. */
class FakeXHR {
  static last: FakeXHR | null = null;
  method = "";
  url = "";
  status = 0;
  statusText = "";
  responseText = "";
  headers: Record<string, string> = {};
  body: unknown = null;
  upload: { onprogress: ((e: { lengthComputable: boolean; loaded: number; total: number }) => void) | null } =
    {
      onprogress: null,
    };
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onabort: (() => void) | null = null;
  constructor() {
    FakeXHR.last = this;
  }
  open(method: string, url: string) {
    this.method = method;
    this.url = url;
  }
  setRequestHeader(k: string, v: string) {
    this.headers[k] = v;
  }
  send(body: unknown) {
    this.body = body;
  }
  abort() {
    this.onabort?.();
  }
  respond(status: number, body: unknown, statusText = "") {
    this.status = status;
    this.statusText = statusText;
    this.responseText = typeof body === "string" ? body : JSON.stringify(body);
    this.onload?.();
  }
}

describe("uploadFile (XHR)", () => {
  it("posts multipart form data, reports progress and resolves with JSON", async () => {
    vi.stubGlobal("XMLHttpRequest", FakeXHR);
    const file = new File(["<HealthData/>"], "export.xml");
    const progress: number[] = [];
    const promise = api.importAppleHealth(file, { onProgress: (f) => progress.push(f) });
    const xhr = FakeXHR.last!;
    expect(xhr.method).toBe("POST");
    expect(new URL(xhr.url).pathname).toBe("/api/v1/connectors/apple_health/import");
    expect(xhr.body).toBeInstanceOf(FormData);
    expect((xhr.body as FormData).get("file")).toBeInstanceOf(File);
    xhr.upload.onprogress?.({ lengthComputable: true, loaded: 50, total: 100 });
    xhr.respond(200, { accepted: 42 });
    await expect(promise).resolves.toEqual({ accepted: 42 });
    expect(progress).toEqual([0.5, 1]);
    vi.unstubAllGlobals();
  });

  it("rejects with ApiError on HTTP errors and network failures", async () => {
    vi.stubGlobal("XMLHttpRequest", FakeXHR);
    const file = new File(["x"], "export.zip");
    const p1 = uploadFile("/connectors/apple_health/import", file);
    FakeXHR.last!.respond(413, { detail: "File too large", errors: [] }, "Payload Too Large");
    await expect(p1).rejects.toMatchObject({ status: 413, detail: "File too large" });

    const p2 = uploadFile("/connectors/apple_health/import", file);
    FakeXHR.last!.onerror?.();
    await expect(p2).rejects.toMatchObject({ status: 0 });

    const controller = new AbortController();
    const p3 = uploadFile("/connectors/apple_health/import", file, { signal: controller.signal });
    controller.abort();
    await expect(p3).rejects.toMatchObject({ name: "AbortError" });
    vi.unstubAllGlobals();
  });

  it("simulates progress through a custom (mock) transport", async () => {
    vi.useFakeTimers();
    const transport = vi.fn(async () => Response.json({ accepted: 7 }));
    setTransport(transport);
    const progress: number[] = [];
    const p = uploadFile("/connectors/apple_health/import", new File(["x"], "export.zip"), {
      onProgress: (f) => progress.push(f),
    });
    await vi.runAllTimersAsync();
    await expect(p).resolves.toEqual({ accepted: 7 });
    expect(progress.at(-1)).toBe(1);
    expect(progress.length).toBeGreaterThan(2);
    vi.useRealTimers();
  });
});
