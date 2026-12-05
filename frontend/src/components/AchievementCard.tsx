import type { Achievement } from "../api/types";
import { formatDay, formatPercent } from "../lib/format";
import { LockIcon } from "./Icons";
import { ProgressBar } from "./ProgressBar";

export function AchievementCard({ achievement: a }: { achievement: Achievement }) {
  return (
    <li
      data-testid={`achievement-${a.id}`}
      className={`relative flex gap-3 overflow-hidden rounded-xl border p-3 ${
        a.unlocked
          ? "border-gold-deep/70 bg-linear-to-br from-gold-deep/20 via-surface to-surface"
          : "border-rim bg-night/60"
      }`}
    >
      <span
        className={`grid h-12 w-12 shrink-0 place-items-center rounded-full border text-2xl ${
          a.unlocked
            ? "border-gold bg-surface-3 shadow-[0_0_16px_rgb(232_193_112/0.35)]"
            : "border-rim bg-surface grayscale"
        }`}
        aria-hidden="true"
      >
        {a.unlocked ? (a.icon ?? "🏅") : <LockIcon className="text-lg text-muted" />}
      </span>
      <div className="min-w-0 flex-1">
        <p className={`font-semibold ${a.unlocked ? "text-gold-bright" : "text-ink-soft"}`}>
          {a.title}
          <span className="sr-only">{a.unlocked ? " (unlocked)" : " (locked)"}</span>
        </p>
        <p className="text-sm text-muted">{a.description}</p>
        {a.unlocked ? (
          <p className="mt-1 text-xs text-gold">
            Unlocked {a.unlocked_on ? formatDay(a.unlocked_on, { year: true }) : ""}
          </p>
        ) : (
          <div className="mt-2 flex items-center gap-2">
            <ProgressBar
              value={a.progress * 100}
              size="xs"
              color="var(--color-mana)"
              label={`${a.title} progress`}
              valueText={formatPercent(a.progress)}
            />
            <span className="font-mono text-xs text-ink-soft">{formatPercent(a.progress)}</span>
          </div>
        )}
      </div>
    </li>
  );
}
