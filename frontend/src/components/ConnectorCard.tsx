import { useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError, api, errorMessage } from "../api/client";
import { queryKeys, useConnectorRuns, useInvalidateGame, useSyncConnector } from "../api/hooks";
import type { ConnectorInfo, PushAccepted } from "../api/types";
import { absoluteUrl, curlExample, docsHref } from "../lib/connectors";
import { formatBytes, formatDuration, formatNumber, formatRelative } from "../lib/format";
import { CopyButton } from "./CopyButton";
import { BookIcon, CheckIcon, CrossIcon, RefreshIcon, UploadIcon } from "./Icons";
import { ProgressBar } from "./ProgressBar";

const PUSH_HINT: Record<string, string> = {
  webhook: 'Body: {"events": [...]} with kind, value and optional unit, ts, end_ts.',
  manual: "Body: one entry with the same fields as the manual entry form (kind, value, unit, ts, note).",
  apple_health:
    "Body: iOS Shortcuts samples with type (a metric kind), value in its canonical unit, start and end.",
};

const STATUS: Record<string, { label: string; className: string }> = {
  ok: { label: "Healthy", className: "border-buff/40 bg-buff-deep/40 text-buff" },
  error: { label: "Error", className: "border-debuff/40 bg-debuff-deep/40 text-debuff" },
  running: { label: "Running", className: "border-mana/40 bg-mana/10 text-mana" },
  idle: { label: "Never synced", className: "border-rim bg-surface-2 text-muted" },
  disabled: { label: "Not configured", className: "border-rim bg-surface-2 text-muted" },
};

function statusOf(c: ConnectorInfo) {
  if (!c.enabled && !c.configured) return STATUS.disabled!;
  if (!c.enabled) return { label: "Disabled", className: STATUS.disabled!.className };
  return STATUS[c.last_status ?? "idle"] ?? STATUS.idle!;
}

function RecentRuns({ id }: { id: string }) {
  const [open, setOpen] = useState(false);
  const runs = useConnectorRuns(id, open);
  return (
    <details
      className="group rounded-lg border border-rim bg-night/50"
      onToggle={(e) => setOpen(e.currentTarget.open)}
    >
      <summary className="cursor-pointer list-none px-3 py-2 text-xs font-semibold tracking-wide text-ink-soft uppercase select-none hover:text-ink">
        <span className="inline-block transition-transform group-open:rotate-90" aria-hidden="true">
          ▸
        </span>{" "}
        Recent runs
      </summary>
      <div className="border-t border-rim px-3 py-2">
        {runs.isPending ? (
          <p className="text-xs text-muted">Loading…</p>
        ) : runs.isError ? (
          <p className="text-xs text-debuff">{errorMessage(runs.error)}</p>
        ) : runs.data.length === 0 ? (
          <p className="text-xs text-muted">No runs yet.</p>
        ) : (
          <table className="w-full text-xs">
            <caption className="sr-only">Recent sync runs</caption>
            <thead className="text-left text-muted">
              <tr>
                <th scope="col" className="py-1 font-semibold">
                  When
                </th>
                <th scope="col" className="py-1 font-semibold">
                  Trigger
                </th>
                <th scope="col" className="py-1 font-semibold">
                  Status
                </th>
                <th scope="col" className="py-1 text-right font-semibold">
                  Events
                </th>
                <th scope="col" className="py-1 text-right font-semibold">
                  Took
                </th>
              </tr>
            </thead>
            <tbody>
              {runs.data.map((r) => (
                <tr key={r.id} className="border-t border-rim/50 align-top">
                  <td className="py-1 pr-2 whitespace-nowrap text-ink-soft">
                    {formatRelative(r.started_at)}
                  </td>
                  <td className="py-1 pr-2 text-ink-soft">{r.trigger}</td>
                  <td className="py-1 pr-2">
                    <span
                      className={
                        r.status === "ok" ? "text-buff" : r.status === "error" ? "text-debuff" : "text-mana"
                      }
                    >
                      {r.status}
                    </span>
                    {r.error ? <p className="text-debuff/90">{r.error}</p> : null}
                  </td>
                  <td className="py-1 text-right font-mono text-ink-soft">
                    {formatNumber(r.events_ingested, 0)}
                  </td>
                  <td className="py-1 text-right font-mono text-muted">
                    {r.finished_at
                      ? formatDuration((Date.parse(r.finished_at) - Date.parse(r.started_at)) / 1000)
                      : "…"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </details>
  );
}

export function AppleHealthUpload() {
  const inputRef = useRef<HTMLInputElement>(null);
  const qc = useQueryClient();
  const invalidateGame = useInvalidateGame();
  const [file, setFile] = useState<File | null>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const [result, setResult] = useState<PushAccepted | null>(null);
  const [error, setError] = useState<string | null>(null);

  const upload = async () => {
    if (!file) return;
    setError(null);
    setResult(null);
    setProgress(0);
    try {
      const res = await api.importAppleHealth(file, { onProgress: setProgress });
      setResult(res);
      void qc.invalidateQueries({ queryKey: queryKeys.connectors });
      void invalidateGame();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : errorMessage(err));
      setProgress(null);
    }
  };

  const uploading = progress !== null && progress < 1 && !result && !error;
  return (
    <div className="rounded-lg border border-rim bg-night/50 p-3" data-testid="apple-health-upload">
      <p className="text-xs font-semibold tracking-wide text-ink-soft uppercase">Import Health export</p>
      <p className="mt-1 text-xs text-muted">
        On your iPhone: Health → profile → <em>Export All Health Data</em>, then upload{" "}
        <code>export.zip</code> here. Large files (1 GB+) are fine; parsing happens on your machine.
      </p>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <label className="btn btn-ghost btn-sm cursor-pointer">
          <UploadIcon /> Choose file
          <input
            ref={inputRef}
            type="file"
            accept=".zip,.xml,application/zip,text/xml"
            className="sr-only"
            data-testid="apple-health-file"
            onChange={(e) => {
              setFile(e.target.files?.[0] ?? null);
              setResult(null);
              setError(null);
              setProgress(null);
            }}
          />
        </label>
        <span className="min-w-0 flex-1 truncate text-xs text-ink-soft">
          {file ? `${file.name} · ${formatBytes(file.size)}` : "No file chosen"}
        </span>
        <button
          type="button"
          className="btn btn-primary btn-sm"
          disabled={!file || uploading}
          onClick={() => void upload()}
        >
          {uploading ? "Uploading…" : "Upload"}
        </button>
      </div>
      {progress !== null ? (
        <ProgressBar
          className="mt-2"
          value={progress * 100}
          size="sm"
          color="var(--color-mana)"
          label="Upload progress"
          valueText={`${Math.round(progress * 100)}%`}
          testId="apple-health-progress"
        />
      ) : null}
      {result ? (
        <p role="status" className="mt-2 flex items-center gap-1.5 text-xs text-buff">
          <CheckIcon /> Imported {formatNumber(result.accepted, 0)} events. Recomputing your character…
        </p>
      ) : null}
      {error ? (
        <p role="alert" className="mt-2 text-xs text-debuff">
          {error}
        </p>
      ) : null}
    </div>
  );
}

export function ConnectorCard({ connector: c }: { connector: ConnectorInfo }) {
  const sync = useSyncConnector();
  const status = statusOf(c);
  const pushUrl = c.push_url ? absoluteUrl(c.push_url) : null;
  const canSync = c.enabled && c.modes.includes("pull");
  const docsLink = docsHref(c.docs_url);
  const curl = pushUrl ? curlExample(pushUrl, c.id) : null;

  return (
    <article
      data-testid={`connector-${c.id}`}
      className="panel flex min-w-0 flex-col gap-3 p-4"
      aria-labelledby={`connector-${c.id}-title`}
    >
      <header className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 id={`connector-${c.id}-title`} className="font-display text-lg font-semibold text-ink">
            {c.display_name}
          </h3>
          <div className="mt-1 flex flex-wrap gap-1">
            {c.modes.map((m) => (
              <span
                key={m}
                className="chip border-rim bg-surface-2 font-mono text-[0.65rem] text-ink-soft uppercase"
              >
                {m}
              </span>
            ))}
            {c.interval_minutes ? (
              <span className="chip border-rim bg-surface-2 text-[0.65rem] text-muted">
                every {c.interval_minutes} min
              </span>
            ) : null}
          </div>
        </div>
        <span className={`chip shrink-0 ${status.className}`} data-testid={`connector-status-${c.id}`}>
          {status.label}
        </span>
      </header>

      <p className="text-sm text-ink-soft">{c.description}</p>

      <dl className="grid grid-cols-2 gap-2 text-xs">
        <div className="rounded-lg bg-night/60 p-2">
          <dt className="text-muted">Last sync</dt>
          <dd className="text-ink" title={c.last_sync_at ?? undefined}>
            {formatRelative(c.last_sync_at)}
          </dd>
        </div>
        <div className="rounded-lg bg-night/60 p-2">
          <dt className="text-muted">Events</dt>
          <dd className="font-mono text-ink">{formatNumber(c.events_total, 0)}</dd>
        </div>
      </dl>

      {c.last_error ? (
        <p
          role="note"
          className="rounded-lg border border-debuff/40 bg-debuff-deep/30 p-2 text-xs text-debuff"
        >
          <span className="font-semibold">Last error:</span> {c.last_error}
        </p>
      ) : null}

      {c.config_fields.length > 0 ? (
        <div>
          <p className="mb-1 text-xs font-semibold tracking-wide text-ink-soft uppercase">Configuration</p>
          <ul className="space-y-1.5">
            {c.config_fields.map((f) => (
              <li key={f.name} className="flex items-center gap-2 rounded-lg bg-night/60 p-2 text-xs">
                <span
                  className={`grid h-5 w-5 shrink-0 place-items-center rounded-full ${
                    f.is_set
                      ? "bg-buff-deep text-buff"
                      : f.required
                        ? "bg-debuff-deep text-debuff"
                        : "bg-surface-3 text-muted"
                  }`}
                  role="img"
                  aria-label={f.is_set ? "set" : "not set"}
                >
                  {f.is_set ? <CheckIcon /> : <CrossIcon />}
                </span>
                <div className="min-w-0 flex-1">
                  <code className="block truncate font-mono text-ink" title={f.env_var}>
                    {f.env_var}
                  </code>
                  <span className="text-muted">
                    {f.description}
                    {f.secret ? " · secret" : ""}
                    {!f.required ? " · optional" : ""}
                    {f.example && !f.secret ? ` · e.g. ${f.example}` : ""}
                  </span>
                </div>
                <CopyButton text={f.env_var} label={f.env_var} />
              </li>
            ))}
          </ul>
          {!c.configured ? (
            <p className="mt-2 text-xs text-muted">
              Add the missing variables to your <code className="font-mono text-ink-soft">.env</code> file and
              restart Statquest. Keys and tokens never go through this UI.
            </p>
          ) : null}
        </div>
      ) : null}

      {pushUrl && curl ? (
        <div>
          <p className="mb-1 text-xs font-semibold tracking-wide text-ink-soft uppercase">Push endpoint</p>
          <div className="flex items-center gap-2 rounded-lg bg-night/60 p-2">
            <code
              className="min-w-0 flex-1 truncate font-mono text-xs text-mana"
              data-testid={`connector-push-url-${c.id}`}
            >
              {pushUrl}
            </code>
            <CopyButton text={pushUrl} label="push URL" />
          </div>
          <div className="mt-2 flex items-start gap-2 rounded-lg bg-night/60 p-2">
            <pre
              className="min-w-0 flex-1 overflow-x-auto font-mono text-[0.7rem] leading-relaxed text-ink-soft"
              data-testid={`connector-curl-${c.id}`}
            >
              {curl}
            </pre>
            <CopyButton text={curl} label="curl example" />
          </div>
          {PUSH_HINT[c.id] ? <p className="mt-1 text-xs text-muted">{PUSH_HINT[c.id]}</p> : null}
          <p className="mt-1 text-xs text-muted">
            Requires <code className="font-mono">STATQUEST_WEBHOOK_TOKEN</code> in{" "}
            <code className="font-mono">.env</code>; send it as a Bearer token.
          </p>
        </div>
      ) : null}

      {c.id === "apple_health" ? <AppleHealthUpload /> : null}

      <div className="mt-auto space-y-3">
        {c.last_sync_at || c.events_total > 0 ? <RecentRuns id={c.id} /> : null}
        <div className="flex flex-wrap items-center gap-2">
          {c.modes.includes("pull") ? (
            <button
              type="button"
              className="btn btn-primary btn-sm"
              data-testid={`connector-sync-${c.id}`}
              disabled={!canSync || sync.isPending}
              title={canSync ? "Pull new data now" : "Configure this connector to enable syncing"}
              onClick={() => sync.mutate(c.id)}
            >
              <RefreshIcon className={sync.isPending ? "animate-spin" : ""} />
              {sync.isPending ? "Syncing…" : "Sync now"}
            </button>
          ) : null}
          {c.docs_url ? (
            docsLink ? (
              <a
                href={docsLink}
                target="_blank"
                rel="noreferrer noopener"
                className="btn btn-ghost btn-sm"
                data-testid={`connector-docs-${c.id}`}
                aria-label={`${c.display_name} documentation (opens in a new tab)`}
              >
                <BookIcon /> Docs
              </a>
            ) : (
              <span
                className="inline-flex items-center gap-1 text-xs text-muted"
                title="Path in the Statquest repository"
              >
                <BookIcon /> <code className="font-mono">{c.docs_url}</code>
              </span>
            )
          ) : null}
        </div>
        {sync.isSuccess ? (
          <p role="status" className="text-xs text-buff">
            Sync started (run #{sync.data.run_id}).
          </p>
        ) : null}
        {sync.isError ? (
          <p role="alert" className="text-xs text-debuff">
            {errorMessage(sync.error)}
          </p>
        ) : null}
      </div>
    </article>
  );
}
