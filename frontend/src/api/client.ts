import type {
  Achievement,
  Buff,
  Character,
  ConnectorInfo,
  DailyMetric,
  ErrorResponse,
  EventOut,
  EventsPage,
  Health,
  HistoryDay,
  ISODate,
  ManualEntryIn,
  MetricKindInfo,
  PushAccepted,
  Quest,
  RecomputeResult,
  RulesDoc,
  RulesValidation,
  StatBreakdown,
  SyncAccepted,
  SyncRun,
} from "./types";

export const API_BASE = "/api/v1";

/** Any non-2xx response or transport failure, normalised to the contract's `ErrorResponse`. */
export class ApiError extends Error implements ErrorResponse {
  readonly status: number;
  readonly detail: string;
  readonly errors: string[];

  constructor(status: number, body: ErrorResponse) {
    super(body.detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = body.detail;
    this.errors = body.errors;
  }

  /** 503 means the engine has not finished its first recompute yet. */
  get isNotReady(): boolean {
    return this.status === 503;
  }

  get isNetworkError(): boolean {
    return this.status === 0;
  }
}

export type Transport = (request: Request) => Promise<Response>;

const defaultTransport: Transport = (request) => fetch(request);
let transport: Transport = defaultTransport;

/** Swap the transport (used by mock mode so no service worker or network is needed). */
export function setTransport(next: Transport | null): void {
  transport = next ?? defaultTransport;
}

export function hasCustomTransport(): boolean {
  return transport !== defaultTransport;
}

function origin(): string {
  return typeof window !== "undefined" && window.location?.origin && window.location.origin !== "null"
    ? window.location.origin
    : "http://localhost";
}

type Query = Record<string, string | number | null | undefined>;

export function apiUrl(path: string, query?: Query): string {
  const url = new URL(`${API_BASE}${path}`, origin());
  if (query) {
    for (const [key, value] of Object.entries(query)) {
      if (value !== undefined && value !== null && value !== "") url.searchParams.set(key, String(value));
    }
  }
  return url.toString();
}

function isStringArray(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((v) => typeof v === "string");
}

/** FastAPI validation errors look like `{detail: [{loc, msg}]}`; ours look like `{detail, errors}`. */
export function toErrorResponse(status: number, statusText: string, body: unknown): ErrorResponse {
  const fallback = statusText || `HTTP ${status}`;
  if (body && typeof body === "object") {
    const record = body as Record<string, unknown>;
    const errors = isStringArray(record.errors) ? record.errors : [];
    if (typeof record.detail === "string") return { detail: record.detail, errors };
    if (Array.isArray(record.detail)) {
      const msgs = record.detail.map((d) => {
        if (d && typeof d === "object") {
          const item = d as Record<string, unknown>;
          const loc = Array.isArray(item.loc) ? item.loc.filter((p) => p !== "body").join(".") : "";
          const msg = typeof item.msg === "string" ? item.msg : JSON.stringify(item);
          return loc ? `${loc}: ${msg}` : msg;
        }
        return String(d);
      });
      return { detail: msgs[0] ?? fallback, errors: [...msgs, ...errors] };
    }
    return { detail: fallback, errors };
  }
  if (typeof body === "string" && body.trim()) return { detail: body.trim().slice(0, 300), errors: [] };
  return { detail: fallback, errors: [] };
}

async function parseBody(response: Response): Promise<unknown> {
  const text = await response.text();
  if (!text) return null;
  const type = response.headers.get("content-type") ?? "";
  if (type.includes("json") || /^[[{]/.test(text.trim())) {
    try {
      return JSON.parse(text) as unknown;
    } catch {
      return text;
    }
  }
  return text;
}

export async function request<T>(
  method: string,
  path: string,
  options: { query?: Query; json?: unknown; body?: BodyInit; signal?: AbortSignal } = {},
): Promise<T> {
  const headers = new Headers({ Accept: "application/json" });
  let body: BodyInit | undefined = options.body;
  if (options.json !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(options.json);
  }
  const req = new Request(apiUrl(path, options.query), {
    method,
    headers,
    body,
    signal: options.signal,
  });
  let response: Response;
  try {
    response = await transport(req);
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new ApiError(0, {
      detail: "Cannot reach the Statquest server. Is the backend running?",
      errors: [],
    });
  }
  const parsed = await parseBody(response);
  if (!response.ok) {
    throw new ApiError(response.status, toErrorResponse(response.status, response.statusText, parsed));
  }
  return parsed as T;
}

export interface UploadOptions {
  onProgress?: (fraction: number) => void;
  signal?: AbortSignal;
}

/** Multipart upload with progress (fetch cannot report upload progress, so this uses XHR). */
export function uploadFile<T>(path: string, file: File, options: UploadOptions = {}): Promise<T> {
  const form = new FormData();
  form.append("file", file, file.name);
  const url = apiUrl(path);

  if (hasCustomTransport()) {
    // Mock mode: simulate a few progress ticks, then hand the request to the transport.
    return (async () => {
      for (const f of [0.15, 0.4, 0.7, 0.95]) {
        options.onProgress?.(f);
        await new Promise((r) => setTimeout(r, 120));
      }
      const res = await request<T>("POST", path, { body: form, signal: options.signal });
      options.onProgress?.(1);
      return res;
    })();
  }

  return new Promise<T>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", url);
    xhr.setRequestHeader("Accept", "application/json");
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) options.onProgress?.(event.loaded / event.total);
    };
    xhr.onload = () => {
      let body: unknown = xhr.responseText;
      try {
        body = xhr.responseText ? (JSON.parse(xhr.responseText) as unknown) : null;
      } catch {
        /* keep text */
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        options.onProgress?.(1);
        resolve(body as T);
      } else {
        reject(new ApiError(xhr.status, toErrorResponse(xhr.status, xhr.statusText, body)));
      }
    };
    xhr.onerror = () =>
      reject(new ApiError(0, { detail: "Upload failed: the server could not be reached.", errors: [] }));
    xhr.onabort = () => reject(new DOMException("Upload aborted", "AbortError"));
    options.signal?.addEventListener("abort", () => xhr.abort(), { once: true });
    xhr.send(form);
  });
}

// --- endpoints (CONTRACTS.md §4) -----------------------------------------------------------

export const api = {
  health: () => request<Health>("GET", "/health"),
  metricKinds: () => request<MetricKindInfo[]>("GET", "/metric-kinds"),
  character: (day?: ISODate) => request<Character>("GET", "/character", { query: { day } }),
  statBreakdown: (statId: string, day?: ISODate) =>
    request<StatBreakdown>("GET", `/stats/${encodeURIComponent(statId)}/breakdown`, { query: { day } }),
  history: (start?: ISODate, end?: ISODate) =>
    request<HistoryDay[]>("GET", "/history", { query: { start, end } }),
  dailyMetrics: (kinds: string[], start?: ISODate, end?: ISODate) =>
    request<DailyMetric[]>("GET", "/metrics/daily", { query: { start, end, kinds: kinds.join(",") } }),
  quests: (day?: ISODate) => request<Quest[]>("GET", "/quests", { query: { day } }),
  achievements: () => request<Achievement[]>("GET", "/achievements"),
  buffs: (day?: ISODate) => request<Buff[]>("GET", "/buffs", { query: { day } }),
  events: (
    params: { source?: string; kind?: string; before?: string; cursor?: string; limit?: number } = {},
  ) => request<EventsPage>("GET", "/events", { query: params }),
  deleteEvent: (source: string, sourceEventId: string) =>
    request<null>("DELETE", `/events/${encodeURIComponent(source)}/${encodeURIComponent(sourceEventId)}`),
  createManualEntry: (entry: ManualEntryIn) => request<EventOut>("POST", "/manual-entries", { json: entry }),
  connectors: () => request<ConnectorInfo[]>("GET", "/connectors"),
  syncConnector: (id: string) => request<SyncAccepted>("POST", `/connectors/${encodeURIComponent(id)}/sync`),
  connectorRuns: (id: string, limit = 20) =>
    request<SyncRun[]>("GET", `/connectors/${encodeURIComponent(id)}/runs`, { query: { limit } }),
  importAppleHealth: (file: File, options?: UploadOptions) =>
    uploadFile<PushAccepted>("/connectors/apple_health/import", file, options),
  recompute: () => request<RecomputeResult>("POST", "/recompute"),
  rules: () => request<RulesDoc>("GET", "/rules"),
  validateRules: (text: string) => request<RulesValidation>("POST", "/rules/validate", { json: { text } }),
  saveRules: (text: string) => request<RulesValidation>("PUT", "/rules", { json: { text } }),
};

/** Human-friendly message for any thrown value. */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.detail;
  if (error instanceof Error) return error.message;
  return "Something went wrong.";
}
