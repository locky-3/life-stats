import { useEffect, useState } from "react";
import { clamp } from "../lib/format";

export interface ProgressBarProps {
  /** Current value. */
  value: number;
  max?: number;
  /** Accessible name, e.g. "Experience". */
  label: string;
  /** Human text for screen readers, e.g. "340 of 520 XP". */
  valueText?: string;
  color?: string | null;
  /** Optional ghost marker (e.g. the base value before modifiers). */
  marker?: number | null;
  markerLabel?: string;
  size?: "xs" | "sm" | "md" | "lg";
  shimmer?: boolean;
  className?: string;
  testId?: string;
}

const HEIGHTS = { xs: "h-1.5", sm: "h-2", md: "h-3", lg: "h-5" } as const;

/** Accessible animated bar: the fill grows from 0 on mount (disabled by prefers-reduced-motion). */
export function ProgressBar({
  value,
  max = 100,
  label,
  valueText,
  color,
  marker,
  markerLabel,
  size = "md",
  shimmer = false,
  className = "",
  testId,
}: ProgressBarProps) {
  const pct = max > 0 ? clamp((value / max) * 100, 0, 100) : 0;
  const [shown, setShown] = useState(0);
  useEffect(() => {
    const id = requestAnimationFrame(() => setShown(pct));
    return () => cancelAnimationFrame(id);
  }, [pct]);
  const markerPct =
    marker !== null && marker !== undefined && max > 0 ? clamp((marker / max) * 100, 0, 100) : null;
  const fill = color ?? "var(--color-gold)";
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={max}
      aria-valuenow={Math.round(clamp(value, 0, max) * 100) / 100}
      aria-valuetext={valueText}
      data-testid={testId}
      className={`relative w-full overflow-hidden rounded-full border border-black/40 bg-night shadow-[inset_0_1px_3px_rgb(0_0_0/0.6)] ${HEIGHTS[size]} ${className}`}
    >
      <div
        className="bar-fill absolute inset-y-0 left-0 rounded-full"
        style={{
          width: `${shown}%`,
          background: `linear-gradient(90deg, color-mix(in srgb, ${fill} 70%, black), ${fill})`,
          boxShadow: `0 0 10px color-mix(in srgb, ${fill} 55%, transparent)`,
        }}
      >
        {shimmer ? (
          <span className="absolute inset-0 overflow-hidden rounded-full" aria-hidden="true">
            <span className="absolute inset-y-0 w-1/3 animate-shimmer bg-linear-to-r from-transparent via-white/35 to-transparent" />
          </span>
        ) : null}
      </div>
      {markerPct !== null ? (
        <div
          className="absolute inset-y-0 w-0.5 bg-ink/80"
          style={{ left: `calc(${markerPct}% - 1px)` }}
          title={markerLabel}
          aria-hidden="true"
        />
      ) : null}
    </div>
  );
}
