/**
 * MSW request handlers implementing CONTRACTS.md §4 over in-memory fixtures.
 * Used by the browser mock transport (`VITE_MOCK_API=1`) and by the vitest server.
 */
import { http, HttpResponse, delay } from "msw";
import type {
  ConnectorInfo,
  ErrorResponse,
  EventOut,
  EventsPage,
  Health,
  ManualEntryIn,
  PushAccepted,
  RecomputeResult,
  RulesDoc,
  RulesIn,
  SyncAccepted,
  SyncRun,
} from "../api/types";
import { addDays } from "../lib/format";
import { localToday } from "../lib/today";
import { CUSTOM_KIND_RE } from "../lib/validation";
import {
  METRIC_KINDS,
  achievementsView,
  breakdownView,
  buffsView,
  buildWorld,
  characterView,
  dailyMetricsView,
  historyView,
  initialConnectors,
  initialManualEvents,
  initialRuns,
  questsView,
  type MockWorld,
} from "./fixtures";
import { MOCK_RULES_TEXT } from "./rulesText";
import { validateRulesText } from "./rulesValidation";
import {
  compareKeys,
  decodeEventCursor,
  encodeEventCursor,
  eventKey,
  formatInstant,
  instantMicros,
  parseEntryInstant,
  type EventKey,
} from "./eventCursor";

export interface MockState {
  world: MockWorld;
  characterName: string;
  connectors: ConnectorInfo[];
  runs: SyncRun[];
  manualEvents: EventOut[];
  rulesText: string;
  lastRecomputeAt: string;
  nextRunId: number;
  /** Artificial latency in ms (0 in tests, small in the browser so loading states are visible). */
  latency: number;
}

function isoMinutesAgo(minutes: number): string {
  return new Date(Date.now() - minutes * 60_000).toISOString();
}

export function createMockState(options: { today?: string; latency?: number } = {}): MockState {
  const today = options.today ?? localToday();
  const connectors = initialConnectors(isoMinutesAgo);
  const runs = initialRuns(connectors, isoMinutesAgo);
  return {
    world: buildWorld(today),
    characterName: "Wren",
    connectors,
    runs,
    manualEvents: initialManualEvents(isoMinutesAgo),
    rulesText: MOCK_RULES_TEXT,
    lastRecomputeAt: isoMinutesAgo(3),
    nextRunId: runs.length + 1,
    latency: options.latency ?? 0,
  };
}

const DAY_RE = /^\d{4}-\d{2}-\d{2}$/;

function error(status: number, detail: string, errors: string[] = []) {
  const body: ErrorResponse = { detail, errors };
  return HttpResponse.json(body, { status });
}

export function createHandlers(state: MockState) {
  const wait = () => (state.latency > 0 ? delay(state.latency) : Promise.resolve());
  const base = "*/api/v1";

  return [
    http.get(`${base}/health`, async () => {
      await wait();
      const body: Health = {
        status: "ok",
        version: "0.1.0-mock",
        demo_mode: true,
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
        last_recompute_at: state.lastRecomputeAt,
      };
      return HttpResponse.json(body);
    }),

    http.get(`${base}/metric-kinds`, async () => {
      await wait();
      return HttpResponse.json(METRIC_KINDS);
    }),

    http.get(`${base}/character`, async ({ request }) => {
      await wait();
      const day = new URL(request.url).searchParams.get("day");
      if (day && !DAY_RE.test(day)) return error(422, "day: invalid date");
      const character = characterView(state.world, state.characterName, day);
      if (!character) return error(404, `No data for ${day}`);
      return HttpResponse.json(character);
    }),

    http.get(`${base}/stats/:statId/breakdown`, async ({ request, params }) => {
      await wait();
      const day = new URL(request.url).searchParams.get("day");
      const statId = String(params.statId);
      const breakdown = breakdownView(state.world, statId, day);
      if (!breakdown) return error(404, `Unknown stat: ${statId}`);
      return HttpResponse.json(breakdown);
    }),

    http.get(`${base}/history`, async ({ request }) => {
      await wait();
      const params = new URL(request.url).searchParams;
      const end = params.get("end") || state.world.today;
      const start = params.get("start") || addDays(end, -29);
      if (!DAY_RE.test(start) || !DAY_RE.test(end)) return error(422, "start/end: invalid date");
      const span = (Date.parse(end) - Date.parse(start)) / 86_400_000 + 1;
      if (span > 366) return error(422, "History range is limited to 366 days", ["end: range too large"]);
      if (span < 1) return error(422, "start must be before end");
      return HttpResponse.json(historyView(state.world, start, end));
    }),

    http.get(`${base}/metrics/daily`, async ({ request }) => {
      await wait();
      const params = new URL(request.url).searchParams;
      const end = params.get("end") || state.world.today;
      const start = params.get("start") || addDays(end, -29);
      const kinds = (params.get("kinds") ?? "").split(",").filter(Boolean);
      return HttpResponse.json(dailyMetricsView(state.world, kinds, start, end));
    }),

    http.get(`${base}/quests`, async ({ request }) => {
      await wait();
      const day = new URL(request.url).searchParams.get("day");
      return HttpResponse.json(questsView(state.world, day));
    }),

    http.get(`${base}/achievements`, async () => {
      await wait();
      return HttpResponse.json(achievementsView(state.world));
    }),

    http.get(`${base}/buffs`, async ({ request }) => {
      await wait();
      const day = new URL(request.url).searchParams.get("day");
      return HttpResponse.json(buffsView(state.world, day));
    }),

    http.get(`${base}/events`, async ({ request }) => {
      await wait();
      const params = new URL(request.url).searchParams;
      const source = params.get("source");
      const kind = params.get("kind");
      const limit = Number(params.get("limit") ?? 100);
      if (!Number.isInteger(limit) || limit < 1 || limit > 500)
        return error(422, "limit must be between 1 and 500", ["limit: between 1 and 500"]);
      let before: bigint | null = null;
      const beforeParam = params.get("before");
      if (beforeParam !== null) {
        before = instantMicros(beforeParam);
        if (before === null) return error(422, "The before cursor requires a timezone offset");
      }
      let position: EventKey | null = null;
      const cursor = params.get("cursor");
      if (cursor !== null) {
        position = decodeEventCursor(cursor);
        if (!position) return error(400, "Invalid event cursor");
      }
      const rows = state.manualEvents
        .filter((e) => (!source || e.source === source) && (!kind || e.kind === kind))
        .map((e) => ({ event: e, key: eventKey(e) }))
        // `before` is an exclusive timestamp filter; the cursor is exclusive on the whole key.
        .filter(
          ({ key }) => (before === null || key[0] < before) && (!position || compareKeys(key, position) < 0),
        )
        .sort((a, b) => compareKeys(b.key, a.key));
      const items = rows.slice(0, limit).map((r) => r.event);
      const last = items.at(-1);
      const body: EventsPage =
        rows.length > limit && last
          ? { items, next_before: last.ts, next_cursor: encodeEventCursor(last) }
          : { items, next_before: null, next_cursor: null };
      return HttpResponse.json(body);
    }),

    http.delete(`${base}/events/:source/:id`, async ({ params }) => {
      await wait();
      if (params.source !== "manual") return error(403, "Only manual entries can be deleted");
      const before = state.manualEvents.length;
      state.manualEvents = state.manualEvents.filter((e) => e.source_event_id !== params.id);
      if (state.manualEvents.length === before) return error(404, "Event not found");
      return new HttpResponse(null, { status: 204 });
    }),

    http.post(`${base}/manual-entries`, async ({ request }) => {
      await wait();
      const body = (await request.json()) as ManualEntryIn;
      const info = METRIC_KINDS.find((k) => k.id === body.kind);
      const isCustom = CUSTOM_KIND_RE.test(body.kind);
      if (!info && !isCustom)
        return error(422, `Unknown metric kind: ${body.kind}`, ["kind: unknown metric kind"]);
      if (isCustom && !body.unit)
        return error(422, "unit is required for custom metrics", ["unit: required"]);
      if (info && body.unit && body.unit !== info.unit)
        return error(422, `Unit for ${info.id} must be ${info.unit}`, [`unit: expected ${info.unit}`]);
      if (typeof body.value !== "number" || !Number.isFinite(body.value))
        return error(422, "value must be a number", ["value: not a number"]);
      // Like the backend: a timestamp without an offset is wall time in the configured timezone,
      // and what is stored (and returned) is the instant in UTC.
      const at = (raw: unknown): bigint | null | "invalid" =>
        raw === undefined || raw === null ? null : (parseEntryInstant(raw) ?? "invalid");
      const ts = at(body.ts);
      const endTs = at(body.end_ts);
      if (ts === "invalid")
        return error(422, "ts must be an ISO 8601 date-time", ["ts: Input should be a valid datetime"]);
      if (endTs === "invalid")
        return error(422, "end_ts must be an ISO 8601 date-time", [
          "end_ts: Input should be a valid datetime",
        ]);
      const now = new Date().toISOString();
      const start = ts === null ? now : formatInstant(ts);
      if (endTs !== null && endTs < instantMicros(start)!) return error(422, "end_ts must be >= ts");
      const event: EventOut = {
        source: "manual",
        source_event_id: crypto.randomUUID(),
        kind: body.kind,
        ts: start,
        end_ts: endTs === null ? null : formatInstant(endTs),
        value: body.value,
        unit: body.unit ?? info?.unit ?? "",
        attributes: body.note ? { note: body.note } : {},
        ingested_at: now,
      };
      state.manualEvents.unshift(event);
      const manual = state.connectors.find((c) => c.id === "manual");
      if (manual) {
        manual.events_total += 1;
        manual.last_sync_at = now;
        manual.last_status = "ok";
      }
      return HttpResponse.json(event, { status: 201 });
    }),

    http.get(`${base}/connectors`, async () => {
      await wait();
      return HttpResponse.json(state.connectors);
    }),

    http.post(`${base}/connectors/:id/sync`, async ({ params }) => {
      await wait();
      const connector = state.connectors.find((c) => c.id === params.id);
      if (!connector) return error(404, `Unknown connector: ${String(params.id)}`);
      if (!connector.enabled) return error(409, `${connector.display_name} is not enabled`);
      if (!connector.modes.includes("pull"))
        return error(409, `${connector.display_name} does not support pulling`);
      const now = new Date().toISOString();
      const run: SyncRun = {
        id: state.nextRunId++,
        connector_id: connector.id,
        trigger: "manual",
        started_at: now,
        finished_at: now,
        status: "ok",
        events_ingested: 12,
        error: null,
      };
      state.runs.push(run);
      connector.last_sync_at = now;
      connector.last_status = "ok";
      connector.last_error = null;
      connector.events_total += run.events_ingested;
      const body: SyncAccepted = { run_id: run.id };
      return HttpResponse.json(body, { status: 202 });
    }),

    http.get(`${base}/connectors/:id/runs`, async ({ params, request }) => {
      await wait();
      const limit = Math.min(100, Number(new URL(request.url).searchParams.get("limit") || 20));
      const runs = state.runs
        .filter((r) => r.connector_id === params.id)
        .sort((a, b) => b.started_at.localeCompare(a.started_at))
        .slice(0, limit);
      return HttpResponse.json(runs);
    }),

    http.post(`${base}/connectors/:id/import`, async ({ params, request }) => {
      await wait();
      if (params.id !== "apple_health") return error(404, "This connector does not accept file imports");
      const form = await request.formData();
      const file = form.get("file");
      if (!file || typeof file === "string") return error(400, "Missing file", ["file: required"]);
      if (!/\.(zip|xml)$/i.test(file.name)) return error(400, "Expected export.zip or export.xml");
      const accepted = 1000 + (file.size % 5000);
      const connector = state.connectors.find((c) => c.id === "apple_health");
      if (connector) {
        connector.events_total += accepted;
        connector.last_sync_at = new Date().toISOString();
      }
      const body: PushAccepted = { accepted };
      return HttpResponse.json(body);
    }),

    http.post(`${base}/recompute`, async () => {
      await wait();
      const started = new Date();
      state.lastRecomputeAt = started.toISOString();
      const body: RecomputeResult = {
        started_at: started.toISOString(),
        finished_at: new Date(started.getTime() + 840).toISOString(),
        days_computed: state.world.days.length,
        ok: true,
        error: null,
      };
      return HttpResponse.json(body);
    }),

    http.get(`${base}/rules`, async () => {
      await wait();
      const body: RulesDoc = { text: state.rulesText, path: "/data/rules.yaml" };
      return HttpResponse.json(body);
    }),

    http.post(`${base}/rules/validate`, async ({ request }) => {
      await wait();
      const body = (await request.json()) as RulesIn;
      return HttpResponse.json(validateRulesText(body.text));
    }),

    http.put(`${base}/rules`, async ({ request }) => {
      await wait();
      const body = (await request.json()) as RulesIn;
      const result = validateRulesText(body.text);
      if (!result.valid) return HttpResponse.json(result, { status: 422 });
      state.rulesText = body.text;
      state.lastRecomputeAt = new Date().toISOString();
      return HttpResponse.json(result);
    }),
  ];
}

/** Today's date in the mock world (exported for tests). */
export function mockToday(state: MockState): string {
  return state.world.today;
}
