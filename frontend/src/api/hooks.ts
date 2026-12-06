import {
  QueryCache,
  QueryClient,
  useMutation,
  useQuery,
  useQueryClient,
  type QueryKey,
  type UseQueryOptions,
  type UseQueryResult,
} from "@tanstack/react-query";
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

/**
 * Never retry 503 "engine unavailable" inside the query: the first one is shown at once and the
 * query keeps polling in the background (see `engineRetryInterval`). Network errors retry once,
 * other 4xx/5xx never.
 */
export function shouldRetry(failureCount: number, error: unknown): boolean {
  if (error instanceof ApiError) {
    if (error.isNetworkError) return failureCount < 1;
    return false;
  }
  return failureCount < 1;
}

export function retryDelay(attempt: number): number {
  return Math.min(1000 * 2 ** attempt, 8000);
}

/** Background polling while the engine answers 503: every 5 s for the first minute, then every 30 s. */
export const ENGINE_RETRY_FAST_MS = 5_000;
export const ENGINE_RETRY_SLOW_MS = 30_000;
const FAST_POLLS = 12;

export function engineRetryInterval(error: unknown, errorCount: number): number | false {
  if (!(error instanceof ApiError) || !error.isNotReady) return false;
  return errorCount <= FAST_POLLS ? ENGINE_RETRY_FAST_MS : ENGINE_RETRY_SLOW_MS;
}

type PollableQuery = { state: { status: string; error: unknown; errorUpdateCount: number } };

/** `refetchInterval` for every query: poll only while the last result is a 503. */
export function engineRefetchInterval(query: PollableQuery): number | false {
  if (query.state.status !== "error") return false;
  return engineRetryInterval(query.state.error, query.state.errorUpdateCount);
}

/** Props for `ErrorPanel` from a failed query, including its background retry state. */
export function queryErrorProps(query: UseQueryResult<unknown>) {
  return {
    error: query.error,
    onRetry: () => void query.refetch(),
    checking: query.isFetching,
    retryInMs: engineRetryInterval(query.error, query.errorUpdateCount),
  };
}

/**
 * The error of each query's latest failed fetch, until a fetch succeeds. TanStack resets a query
 * without data to `pending` (and clears `error`) whenever it refetches, so a background retry of a
 * 503 would otherwise replace the engine notice with a loading skeleton while the request is in flight.
 */
const lastErrors = new WeakMap<object, unknown>();

export function createQueryClient(): QueryClient {
  return new QueryClient({
    queryCache: new QueryCache({
      onError: (error, query) => void lastErrors.set(query, error),
      onSuccess: (_data, query) => void lastErrors.delete(query),
    }),
    defaultOptions: {
      queries: {
        retry: shouldRetry,
        retryDelay,
        refetchInterval: engineRefetchInterval,
        staleTime: 30_000,
        refetchOnWindowFocus: true,
      },
      mutations: { retry: false },
    },
  });
}

/**
 * `useQuery` that keeps reporting the last error while a retry of a data-less query is in flight:
 * the result stays `isError` (with `isFetching` true, so the panel shows "Checking again now…")
 * instead of flipping back to `isPending`, until the retry succeeds or fails again.
 */
export function useApiQuery<TData, TKey extends QueryKey>(
  options: UseQueryOptions<TData, Error, TData, TKey>,
): UseQueryResult<TData, Error> {
  const client = useQueryClient();
  const result = useQuery(options);
  if (result.status !== "pending" || result.errorUpdateCount === 0) return result;
  const query = client.getQueryCache().find({ queryKey: options.queryKey, exact: true });
  const error = query ? lastErrors.get(query) : undefined;
  if (error === undefined) return result;
  return {
    ...result,
    status: "error",
    isError: true,
    isLoadingError: true,
    isRefetchError: false,
    isPending: false,
    isLoading: false,
    isSuccess: false,
    data: undefined,
    error,
  } as UseQueryResult<TData, Error>;
}

export const useHealth = () =>
  useApiQuery({
    queryKey: queryKeys.health,
    queryFn: api.health,
    staleTime: 60_000,
    refetchInterval: (q) => engineRefetchInterval(q) || 60_000,
  });
export const useMetricKinds = () =>
  useApiQuery({ queryKey: queryKeys.metricKinds, queryFn: api.metricKinds, staleTime: Infinity });
export const useCharacter = (day?: ISODate) =>
  useApiQuery({ queryKey: queryKeys.character(day), queryFn: () => api.character(day) });
export const useBreakdown = (statId: string, day?: ISODate) =>
  useApiQuery({ queryKey: queryKeys.breakdown(statId, day), queryFn: () => api.statBreakdown(statId, day) });
export const useHistory = (start?: ISODate, end?: ISODate, enabled = true) =>
  useApiQuery({
    queryKey: queryKeys.history(start, end),
    queryFn: () => api.history(start, end),
    enabled,
  });
export const useDailyMetrics = (kinds: string[], start?: ISODate, end?: ISODate, enabled = true) =>
  useApiQuery({
    queryKey: queryKeys.dailyMetrics(kinds, start, end),
    queryFn: () => api.dailyMetrics(kinds, start, end),
    enabled: enabled && kinds.length > 0,
  });
export const useQuests = (day?: ISODate) =>
  useApiQuery({ queryKey: queryKeys.quests(day), queryFn: () => api.quests(day) });
export const useAchievements = () =>
  useApiQuery({ queryKey: queryKeys.achievements, queryFn: api.achievements });
export const useConnectors = () =>
  useApiQuery({
    queryKey: queryKeys.connectors,
    queryFn: api.connectors,
    refetchInterval: (q) => engineRefetchInterval(q) || 30_000,
  });
export const useConnectorRuns = (id: string, enabled: boolean) =>
  useApiQuery({ queryKey: queryKeys.runs(id), queryFn: () => api.connectorRuns(id, 10), enabled });
export const useManualEvents = () =>
  useApiQuery({
    queryKey: queryKeys.events("manual"),
    queryFn: () => api.events({ source: "manual", limit: 10 }),
  });
export const useRules = () =>
  useApiQuery({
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
