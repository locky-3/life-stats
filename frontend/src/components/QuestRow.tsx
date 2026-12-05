import type { Quest } from "../api/types";
import { formatMetric, fraction } from "../lib/format";
import { CheckIcon } from "./Icons";
import { ProgressBar } from "./ProgressBar";

export function QuestRow({
  quest,
  color,
  compact = false,
}: {
  quest: Quest;
  color?: string | null;
  compact?: boolean;
}) {
  const f = quest.completed ? 1 : fraction(quest.progress, quest.target);
  return (
    <li
      data-testid={`quest-${quest.id}`}
      className={`rounded-lg border p-3 transition-colors ${
        quest.completed ? "border-gold-deep/60 bg-gold-deep/10" : "border-rim bg-night/60"
      }`}
    >
      <div className="flex items-start gap-3">
        <span
          className={`mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-md border ${
            quest.completed ? "border-gold bg-gold text-void" : "border-rim-strong text-transparent"
          }`}
          aria-hidden="true"
        >
          <CheckIcon />
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex items-start justify-between gap-2">
            <p className={`font-semibold ${quest.completed ? "text-gold-bright" : "text-ink"}`}>
              {quest.title}
              <span className="sr-only">{quest.completed ? " (completed)" : " (in progress)"}</span>
            </p>
            <span className="shrink-0 font-mono text-xs text-gold">+{quest.xp_reward} XP</span>
          </div>
          {!compact ? <p className="text-sm text-muted">{quest.description}</p> : null}
          <div className="mt-2 flex items-center gap-3">
            <ProgressBar
              value={f * 100}
              color={quest.completed ? "var(--color-gold)" : (color ?? "var(--color-mana)")}
              size="sm"
              label={`${quest.title} progress`}
              valueText={`${formatMetric(quest.progress, quest.unit)} of ${formatMetric(quest.target, quest.unit)}`}
            />
            <span className="shrink-0 font-mono text-xs text-ink-soft">
              {formatMetric(quest.progress, quest.unit)} / {formatMetric(quest.target, quest.unit)}
            </span>
          </div>
        </div>
      </div>
    </li>
  );
}
