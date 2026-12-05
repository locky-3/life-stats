import { QueryClient, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "./client";
import type { ISODate, ManualEntryIn } from "./types";

export const queryKeys = {
  health: ["health"] as const,
  metricKinds: ["metric-kinds"] as const,
  character: (day?: ISODate) => ["character", day ?? "today"] as const,
  breakdown: (statId: string, day?: ISODate) => ["breakdown", statId, day ?? "today"] as const,
  history: (start?: ISODate, end?: ISODate) => ["history", start ?? "", end ?? ""] as const,
  dailyMetrics: (kinds: string[], start?: ISODate, end?: ISODate) =>
    ["metrics-daily", kinds.join(","), start ?? "", end ?? ""] as const,
  quests: (day?: ISODate) => ["quests", day ?? "today"] as const,
  achievements: ["achievements"] as const,
  connectors: ["connectors"] as const,
  runs: (id: string) => ["connector-runs", id] as const,
  events: (source?: string) => ["events", source ?? ""] as const,
  rules: ["rules"] as const,
};

/** Retry 503 "engine not ready" patiently, network errors once, never other 4xx/5xx. */
export function shouldRetry(failureCount: number, error: unknown): boolean {
  if (error instanceof ApiError) {
    if (error.isNotReady) return failureCount < 20;
    if (error.isNetworkError) return failureCount < 1;
    return false;
  }
  return failureCount < 1;
}

export function retryDelay(attempt: number, error: unknown): number {
  if (error instanceof ApiError && error.isNotReady) return 3000;
  return Math.min(1000 * 2 ** attempt, 8000);
}

export function createQueryClient(options: { retry?: boolean } = {}): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: options.retry === false ? false : shouldRetry,
        retryDelay,
        staleTime: 30_000,
        refetchOnWindowFocus: true,
      },
      mutations: { retry: false },
    },
  });
}

export const useHealth = () =>
  useQuery({ queryKey: queryKeys.health, queryFn: api.health, staleTime: 60_000, refetchInterval: 60_000 });
export const useMetricKinds = () =>
  useQuery({ queryKey: queryKeys.metricKinds, queryFn: api.metricKinds, staleTime: Infinity });
export const useCharacter = (day?: ISODate) =>
  useQuery({ queryKey: queryKeys.character(day), queryFn: () => api.character(day) });
export const useBreakdown = (statId: string, day?: ISODate) =>
  useQuery({ queryKey: queryKeys.breakdown(statId, day), queryFn: () => api.statBreakdown(statId, day) });
export const useHistory = (start?: ISODate, end?: ISODate) =>
  useQuery({ queryKey: queryKeys.history(start, end), queryFn: () => api.history(start, end) });
export const useDailyMetrics = (kinds: string[], start?: ISODate, end?: ISODate, enabled = true) =>
  useQuery({
    queryKey: queryKeys.dailyMetrics(kinds, start, end),
    queryFn: () => api.dailyMetrics(kinds, start, end),
    enabled: enabled && kinds.length > 0,
  });
export const useQuests = (day?: ISODate) =>
  useQuery({ queryKey: queryKeys.quests(day), queryFn: () => api.quests(day) });
export const useAchievements = () =>
  useQuery({ queryKey: queryKeys.achievements, queryFn: api.achievements });
export const useConnectors = () =>
  useQuery({ queryKey: queryKeys.connectors, queryFn: api.connectors, refetchInterval: 30_000 });
export const useConnectorRuns = (id: string, enabled: boolean) =>
  useQuery({ queryKey: queryKeys.runs(id), queryFn: () => api.connectorRuns(id, 10), enabled });
export const useManualEvents = () =>
  useQuery({
    queryKey: queryKeys.events("manual"),
    queryFn: () => api.events({ source: "manual", limit: 10 }),
  });
export const useRules = () =>
  useQuery({
    queryKey: queryKeys.rules,
    queryFn: api.rules,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
  });

/** Game data that depends on ingested events; invalidate after anything that changes data or rules. */
const GAME_KEYS = ["character", "breakdown", "history", "metrics-daily", "quests", "achievements", "health"];

export function useInvalidateGame() {
  const qc = useQueryClient();
  return () => qc.invalidateQueries({ predicate: (q) => GAME_KEYS.includes(String(q.queryKey[0])) });
}

export function useSyncConnector() {
  const qc = useQueryClient();
  const invalidateGame = useInvalidateGame();
  return useMutation({
    mutationFn: (id: string) => api.syncConnector(id),
    onSuccess: (_data, id) => {
      void qc.invalidateQueries({ queryKey: queryKeys.connectors });
      void qc.invalidateQueries({ queryKey: queryKeys.runs(id) });
      void invalidateGame();
    },
  });
}

export function useCreateManualEntry() {
  const qc = useQueryClient();
  const invalidateGame = useInvalidateGame();
  return useMutation({
    mutationFn: (entry: ManualEntryIn) => api.createManualEntry(entry),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: queryKeys.events("manual") });
      void qc.invalidateQueries({ queryKey: queryKeys.connectors });
      void invalidateGame();
    },
  });
}

export function useDeleteManualEntry() {
  const qc = useQueryClient();
  const invalidateGame = useInvalidateGame();
  return useMutation({
    mutationFn: (id: string) => api.deleteEvent("manual", id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: queryKeys.events("manual") });
      void invalidateGame();
    },
  });
}
