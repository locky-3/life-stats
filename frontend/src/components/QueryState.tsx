import type { ReactNode } from "react";
import { ApiError, errorMessage } from "../api/client";
import { AlertIcon, HourglassIcon, RefreshIcon } from "./Icons";

export function Skeleton({ className = "" }: { className?: string }) {
  return <div className={`skeleton ${className}`} aria-hidden="true" />;
}

export function LoadingPanel({ label = "Loading…", rows = 3 }: { label?: string; rows?: number }) {
  return (
    <div className="panel p-5" role="status" aria-live="polite" aria-busy="true">
      <span className="sr-only">{label}</span>
      <div className="space-y-3">
        <Skeleton className="h-5 w-1/3" />
        {Array.from({ length: rows }, (_, i) => (
          <Skeleton key={i} className="h-4 w-full" />
        ))}
      </div>
    </div>
  );
}

export function ErrorPanel({
  error,
  onRetry,
  title,
}: {
  error: unknown;
  onRetry?: () => void;
  title?: string;
}) {
  const notReady = error instanceof ApiError && error.isNotReady;
  const network = error instanceof ApiError && error.isNetworkError;
  const extra = error instanceof ApiError ? error.errors.filter((e) => e !== error.detail) : [];
  return (
    <div
      className={`panel p-5 ${notReady ? "border-gold-deep/70" : "border-debuff/50"}`}
      role="alert"
      data-testid={notReady ? "engine-not-ready" : "error-panel"}
    >
      <div className="flex items-start gap-3">
        <span className={`mt-0.5 text-2xl ${notReady ? "text-gold" : "text-debuff"}`}>
          {notReady ? <HourglassIcon className="animate-pulse" /> : <AlertIcon />}
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="text-lg font-semibold text-ink">
            {title ??
              (notReady
                ? "The engine is still forging your character"
                : network
                  ? "Can't reach the server"
                  : "Something went wrong")}
          </h2>
          <p className="mt-1 text-sm text-ink-soft">
            {notReady
              ? "Statquest is crunching your data for the first time. This usually takes a few seconds; the page will retry on its own."
              : errorMessage(error)}
          </p>
          {extra.length > 0 ? (
            <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-ink-soft">
              {extra.map((e) => (
                <li key={e}>{e}</li>
              ))}
            </ul>
          ) : null}
          {onRetry ? (
            <button type="button" className="btn btn-ghost btn-sm mt-3" onClick={onRetry}>
              <RefreshIcon /> Try again
            </button>
          ) : null}
        </div>
      </div>
    </div>
  );
}

export function EmptyState({
  icon,
  title,
  children,
}: {
  icon?: ReactNode;
  title: string;
  children?: ReactNode;
}) {
  return (
    <div className="rounded-xl border border-dashed border-rim p-6 text-center">
      {icon ? <div className="mb-2 text-3xl text-muted">{icon}</div> : null}
      <p className="font-display text-ink">{title}</p>
      {children ? <div className="mt-1 text-sm text-muted">{children}</div> : null}
    </div>
  );
}
