import { useMutation } from "@tanstack/react-query";
import { api, errorMessage } from "../api/client";
import { useConnectors, useDeleteManualEntry, useInvalidateGame, useManualEvents } from "../api/hooks";
import { ConnectorCard } from "../components/ConnectorCard";
import { PlugIcon, RefreshIcon, TrashIcon } from "../components/Icons";
import { ManualEntryForm } from "../components/ManualEntryForm";
import { Panel } from "../components/Panel";
import { EmptyState, ErrorPanel, LoadingPanel } from "../components/QueryState";
import { formatDuration, formatMetric, formatRelative, humanizeKind } from "../lib/format";

function RecentManualEntries() {
  const events = useManualEvents();
  const del = useDeleteManualEntry();
  if (events.isPending) return <p className="text-sm text-muted">Loading recent entries…</p>;
  if (events.isError) return <ErrorPanel error={events.error} onRetry={() => void events.refetch()} />;
  if (events.data.items.length === 0) return <EmptyState title="No manual entries yet" />;
  return (
    <ul className="space-y-1.5" data-testid="manual-entries">
      {events.data.items.map((e) => (
        <li key={e.source_event_id} className="flex items-center gap-3 rounded-lg bg-night/60 p-2 text-sm">
          <div className="min-w-0 flex-1">
            <p className="truncate text-ink">
              <span className="font-semibold">{humanizeKind(e.kind)}</span>{" "}
              <span className="font-mono text-ink-soft">{formatMetric(e.value, e.unit)}</span>
            </p>
            <p className="truncate text-xs text-muted">
              {formatRelative(e.ts)}
              {typeof e.attributes.note === "string" && e.attributes.note ? ` · ${e.attributes.note}` : ""}
            </p>
          </div>
          <button
            type="button"
            className="btn btn-ghost btn-sm px-2 hover:border-debuff/60 hover:text-debuff"
            aria-label={`Delete ${humanizeKind(e.kind)} entry from ${formatRelative(e.ts)}`}
            disabled={del.isPending}
            onClick={() => del.mutate(e.source_event_id)}
          >
            <TrashIcon />
          </button>
        </li>
      ))}
      {del.isError ? (
        <li role="alert" className="text-xs text-debuff">
          {errorMessage(del.error)}
        </li>
      ) : null}
    </ul>
  );
}

export function ConnectorsPage() {
  const connectors = useConnectors();
  const invalidateGame = useInvalidateGame();
  const recompute = useMutation({ mutationFn: api.recompute, onSuccess: () => void invalidateGame() });

  const list = connectors.data ?? [];
  const sorted = [...list].sort(
    (a, b) => Number(b.enabled) - Number(a.enabled) || a.display_name.localeCompare(b.display_name),
  );

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-3xl font-bold">Connectors</h1>
          <p className="max-w-2xl text-sm text-ink-soft">
            Where your stats come from. API keys and tokens live only in your{" "}
            <code className="font-mono">.env</code> file: this page shows whether each one is set, never its
            value.
          </p>
        </div>
        <div className="flex flex-col items-end gap-1">
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => recompute.mutate()}
            disabled={recompute.isPending}
            data-testid="recompute-button"
          >
            <RefreshIcon className={recompute.isPending ? "animate-spin" : ""} />
            {recompute.isPending ? "Recomputing…" : "Recompute now"}
          </button>
          {recompute.isSuccess ? (
            <p role="status" className="text-xs text-buff">
              {recompute.data.ok
                ? `Recomputed ${recompute.data.days_computed} days in ${formatDuration(
                    (Date.parse(recompute.data.finished_at) - Date.parse(recompute.data.started_at)) / 1000,
                  )}.`
                : `Recompute failed: ${recompute.data.error ?? "unknown error"}`}
            </p>
          ) : null}
          {recompute.isError ? (
            <p role="alert" className="text-xs text-debuff">
              {errorMessage(recompute.error)}
            </p>
          ) : null}
        </div>
      </header>

      <div className="grid gap-5 lg:grid-cols-5">
        <Panel title="Manual entry" icon="✍️" id="manual-entry" className="lg:col-span-3">
          <ManualEntryForm />
        </Panel>
        <Panel title="Recently logged" icon="📜" id="manual-recent" className="lg:col-span-2">
          <RecentManualEntries />
        </Panel>
      </div>

      <section aria-labelledby="connectors-heading">
        <h2 id="connectors-heading" className="panel-title mb-3">
          <PlugIcon aria-hidden="true" /> Data sources
        </h2>
        {connectors.isPending ? (
          <LoadingPanel label="Loading connectors…" rows={4} />
        ) : connectors.isError ? (
          <ErrorPanel error={connectors.error} onRetry={() => void connectors.refetch()} />
        ) : sorted.length === 0 ? (
          <EmptyState icon={<PlugIcon />} title="No connectors installed" />
        ) : (
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {sorted.map((c) => (
              <ConnectorCard key={c.id} connector={c} />
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
