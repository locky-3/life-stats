/** Game-flavoured building blocks: level badge, XP bar, stat cards, buff chips, sparkline. */
import { Link } from "react-router";
import type { Buff, Modifier, StatValue } from "../api/types";
import { formatDelta, formatMultiplier, formatMultiplierPercent, formatNumber } from "../lib/format";
import { ArrowDownIcon, ArrowUpIcon } from "./Icons";
import { ProgressBar } from "./ProgressBar";

export function LevelBadge({
  level,
  size = "lg",
  testId,
}: {
  level: number;
  size?: "sm" | "lg";
  testId?: string;
}) {
  const dims = size === "lg" ? "h-24 w-24 sm:h-28 sm:w-28" : "h-11 w-11";
  return (
    <div
      className={`relative grid shrink-0 place-items-center ${dims} animate-pop`}
      aria-label={`Level ${level}`}
      role="img"
    >
      <svg viewBox="0 0 100 100" className="absolute inset-0 h-full w-full animate-glow" aria-hidden="true">
        <defs>
          <linearGradient id="lvl-rim" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#f6dc9b" />
            <stop offset="0.5" stopColor="#e8c170" />
            <stop offset="1" stopColor="#8a5f1c" />
          </linearGradient>
          <radialGradient id="lvl-core" cx="0.5" cy="0.35" r="0.7">
            <stop offset="0" stopColor="#3b2f55" />
            <stop offset="1" stopColor="#141019" />
          </radialGradient>
        </defs>
        <path
          d="M50 3 92 26v48L50 97 8 74V26z"
          fill="url(#lvl-core)"
          stroke="url(#lvl-rim)"
          strokeWidth="5"
        />
        <path
          d="M50 13 83 31v38L50 87 17 69V31z"
          fill="none"
          stroke="#e8c170"
          strokeOpacity="0.35"
          strokeWidth="1.5"
        />
      </svg>
      <div className="relative text-center leading-none">
        {size === "lg" ? (
          <div
            className="font-display text-[0.6rem] tracking-[0.3em] text-gold/90 uppercase"
            aria-hidden="true"
          >
            Level
          </div>
        ) : null}
        <div
          className={`font-display font-bold text-gold-bright ${size === "lg" ? "text-4xl sm:text-5xl" : "text-base"}`}
          data-testid={testId}
        >
          {level}
        </div>
      </div>
    </div>
  );
}

export function XpBar({ into, next, testId = "xp-bar" }: { into: number; next: number; testId?: string }) {
  // Decision 0011: at the level cap the API reports xp_for_next_level = 0.
  if (next <= 0)
    return (
      <div>
        <div className="mb-1.5 flex items-baseline justify-between text-xs">
          <span className="font-display tracking-[0.18em] text-gold uppercase">Experience</span>
          <span className="font-mono text-gold-bright">Max level</span>
        </div>
        <ProgressBar
          value={1}
          max={1}
          label="Experience to next level"
          valueText="Maximum level reached"
          size="lg"
          testId={testId}
        />
      </div>
    );
  return (
    <div>
      <div className="mb-1.5 flex items-baseline justify-between text-xs">
        <span className="font-display tracking-[0.18em] text-gold uppercase">Experience</span>
        <span className="font-mono text-ink-soft">
          {formatNumber(into, 0)} / {formatNumber(next, 0)} XP
        </span>
      </div>
      <ProgressBar
        value={into}
        max={next}
        label="Experience to next level"
        valueText={`${formatNumber(into, 0)} of ${formatNumber(next, 0)} XP to the next level`}
        size="lg"
        shimmer
        testId={testId}
      />
    </div>
  );
}

export function StatGlyph({
  stat,
  size = "md",
}: {
  stat: Pick<StatValue, "icon" | "color" | "id">;
  size?: "md" | "lg";
}) {
  const dims = size === "lg" ? "h-14 w-14 text-3xl" : "h-10 w-10 text-xl";
  return (
    <span
      className={`grid shrink-0 place-items-center rounded-lg border ${dims}`}
      style={{
        borderColor: `color-mix(in srgb, ${stat.color ?? "#e8c170"} 60%, transparent)`,
        background: `radial-gradient(circle at 30% 25%, color-mix(in srgb, ${stat.color ?? "#e8c170"} 35%, transparent), transparent 70%), #120f19`,
      }}
      aria-hidden="true"
    >
      {stat.icon ?? stat.id.slice(0, 1)}
    </span>
  );
}

export function ModifierChip({ modifier, kind }: { modifier: Modifier; kind?: "buff" | "debuff" }) {
  const isBuff = kind ? kind === "buff" : modifier.multiplier >= 1;
  return (
    <span
      className={`chip ${isBuff ? "chip-buff" : "chip-debuff"}`}
      title={`${modifier.name}: ${formatMultiplierPercent(modifier.multiplier)}`}
    >
      <span>{modifier.name}</span>
      <span className="font-mono">{formatMultiplier(modifier.multiplier)}</span>
    </span>
  );
}

export function DeltaBadge({ delta, label = "7-day change" }: { delta: number; label?: string }) {
  const rounded = Math.round(delta * 10) / 10;
  const tone = rounded > 0 ? "text-buff" : rounded < 0 ? "text-debuff" : "text-muted";
  return (
    <span className={`inline-flex items-center gap-0.5 font-mono text-xs ${tone}`} title={label}>
      {rounded > 0 ? <ArrowUpIcon /> : rounded < 0 ? <ArrowDownIcon /> : null}
      <span className="sr-only">{label}: </span>
      {formatDelta(delta)}
    </span>
  );
}

export function StatCard({ stat, index = 0 }: { stat: StatValue; index?: number }) {
  const color = stat.color ?? "#e8c170";
  const modified = Math.abs(stat.value - stat.base_value) >= 0.05;
  return (
    <Link
      to={`/stats/${encodeURIComponent(stat.id)}`}
      data-testid={`stat-card-${stat.id}`}
      aria-label={`${stat.name}: ${Math.round(stat.value)} of 100. Open breakdown`}
      className="group panel block animate-rise p-4 transition-transform duration-200 hover:-translate-y-0.5 hover:border-rim-strong"
      style={{ animationDelay: `${index * 70}ms`, boxShadow: `inset 0 3px 0 -1px ${color}` }}
    >
      <div className="flex items-start gap-3">
        <StatGlyph stat={stat} />
        <div className="min-w-0 flex-1">
          <div className="flex items-baseline justify-between gap-2">
            <h3 className="truncate text-sm font-semibold text-ink">
              {stat.name} <span className="font-mono text-xs text-muted">{stat.id}</span>
            </h3>
            <span className="shrink-0 rounded border border-rim bg-night px-1.5 py-0.5 font-mono text-[0.65rem] text-ink-soft">
              Lv {stat.level}
            </span>
          </div>
          <p className="truncate text-xs text-muted">{stat.description}</p>
        </div>
      </div>
      <div className="mt-3 flex items-end justify-between gap-2">
        <div className="flex items-baseline gap-2">
          <span
            className="font-display text-4xl leading-none font-bold"
            style={{ color }}
            data-testid={`stat-value-${stat.id}`}
          >
            {Math.round(stat.value)}
          </span>
          {modified ? (
            <span className="text-xs text-muted" title="Base value before buffs and debuffs">
              base {Math.round(stat.base_value)}
            </span>
          ) : null}
        </div>
        <DeltaBadge delta={stat.delta_7d} />
      </div>
      <ProgressBar
        className="mt-2"
        value={stat.value}
        max={100}
        color={color}
        marker={modified ? stat.base_value : null}
        markerLabel={`Base ${Math.round(stat.base_value)}`}
        label={`${stat.name} value`}
        valueText={`${Math.round(stat.value)} of 100${modified ? `, base ${Math.round(stat.base_value)}` : ""}`}
        size="sm"
      />
      {stat.modifiers.length > 0 ? (
        <div className="mt-3 flex flex-wrap gap-1.5">
          {stat.modifiers.map((m) => (
            <ModifierChip key={m.buff_id} modifier={m} />
          ))}
        </div>
      ) : null}
      <div className="mt-3 flex items-center gap-2">
        <span className="shrink-0 text-[0.65rem] tracking-wide whitespace-nowrap text-muted uppercase">
          Stat XP
        </span>
        <ProgressBar
          value={stat.xp_for_next_level > 0 ? stat.xp_into_level : 1}
          max={stat.xp_for_next_level > 0 ? stat.xp_for_next_level : 1}
          color={color}
          size="xs"
          label={`${stat.name} XP to level ${stat.level + 1}`}
          valueText={
            stat.xp_for_next_level > 0
              ? `${stat.xp_into_level} of ${stat.xp_for_next_level} XP`
              : "Maximum level reached"
          }
        />
      </div>
    </Link>
  );
}

export function EffectCard({ buff }: { buff: Buff }) {
  const isBuff = buff.kind === "buff";
  return (
    <li
      data-testid={`buff-${buff.id}`}
      className={`flex items-start gap-3 rounded-lg border p-3 ${
        isBuff ? "border-buff/35 bg-buff-deep/25" : "border-debuff/35 bg-debuff-deep/25"
      }`}
    >
      <span className="text-2xl leading-none" aria-hidden="true">
        {buff.icon ?? (isBuff ? "✨" : "☠️")}
      </span>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className={`font-semibold ${isBuff ? "text-buff" : "text-debuff"}`}>{buff.name}</span>
          <span className="text-[0.65rem] tracking-[0.15em] text-muted uppercase">
            {isBuff ? "Buff" : "Debuff"}
          </span>
        </div>
        <p className="text-sm text-ink-soft">{buff.reason}</p>
        <div className="mt-1.5 flex flex-wrap gap-1.5">
          {buff.effects.map((e, i) => (
            <span key={`${e.buff_id}-${i}`} className={`chip ${isBuff ? "chip-buff" : "chip-debuff"}`}>
              {buff.affected_stats[i] ?? "?"} {formatMultiplier(e.multiplier)}
            </span>
          ))}
        </div>
      </div>
    </li>
  );
}

/** Tiny dependency-free sparkline (used where a full chart library would be overkill). */
export function Sparkline({
  values,
  color = "#e8c170",
  height = 48,
  label,
  marks = [],
  min = 0,
  max = 100,
}: {
  values: Array<number | null>;
  color?: string;
  height?: number;
  label: string;
  /** Indexes to mark (e.g. days with a debuff). */
  marks?: Array<{ index: number; tone: "buff" | "debuff" }>;
  min?: number;
  max?: number;
}) {
  const width = 300;
  const n = values.length;
  if (n === 0) return null;
  const x = (i: number) => (n === 1 ? width / 2 : (i / (n - 1)) * (width - 8) + 4);
  const y = (v: number) => height - 4 - ((v - min) / (max - min || 1)) * (height - 8);
  let d = "";
  values.forEach((v, i) => {
    if (v === null) return;
    d += `${d && values[i - 1] !== null ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)} `;
  });
  const lastIndex = values.length - 1;
  const last = values[lastIndex];
  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      className="h-auto w-full"
      role="img"
      aria-label={label}
      preserveAspectRatio="none"
    >
      {marks.map((m) => (
        <rect
          key={`${m.index}-${m.tone}`}
          x={x(m.index) - 3}
          y={0}
          width={6}
          height={height}
          fill={m.tone === "buff" ? "var(--color-buff)" : "var(--color-debuff)"}
          opacity={0.14}
        />
      ))}
      <path d={d} fill="none" stroke={color} strokeWidth={2} vectorEffect="non-scaling-stroke" />
      {last !== null && last !== undefined ? (
        <circle cx={x(lastIndex)} cy={y(last)} r={3.5} fill={color} />
      ) : null}
    </svg>
  );
}
