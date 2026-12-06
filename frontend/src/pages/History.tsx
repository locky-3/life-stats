import { useEffect, useMemo, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { useCharacter, useDailyMetrics, useHistory, useMetricKinds, queryErrorProps } from "../api/hooks";
import type { DailyMetric, HistoryDay, StatValue } from "../api/types";
import { HistoryIcon } from "../components/Icons";
import { Panel } from "../components/Panel";
import { EmptyState, ErrorPanel, LoadingPanel } from "../components/QueryState";
import { addDays, formatCompact, formatDay, formatMetric, formatNumber, humanizeKind } from "../lib/format";
import { effectRows } from "../lib/effects";
import { localToday } from "../lib/today";
import { useReducedMotion } from "../lib/useReducedMotion";

const RANGES = [7, 30, 90, 365] as const;
type Range = (typeof RANGES)[number];
type Field = "sum" | "avg" | "min" | "max";

const AXIS = { stroke: "#a99fbd", fontSize: 11 };
const GRID = "#3d3354";
// First-render size before ResizeObserver measures (also lets charts render in jsdom).
const CHART_SIZE = { width: 640, height: 240 };
const tooltipStyle = {
  contentStyle: { background: "#1a1624", border: "1px solid #5a4b7a", borderRadius: 8, color: "#efe9f7" },
  labelStyle: { color: "#e8c170", fontFamily: "Cinzel, serif" },
  itemStyle: { color: "#efe9f7" },
};

/** Native radios: arrow keys move the selection and the group is a single Tab stop. */
function RangePicker({ value, onChange }: { value: Range; onChange: (r: Range) => void }) {
  return (
    <fieldset className="flex rounded-lg border border-rim bg-night p-0.5">
      <legend className="sr-only">Time range</legend>
      {RANGES.map((r) => (
        <label
          key={r}
          className={`cursor-pointer rounded-md px-3 py-1.5 text-xs font-semibold has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-gold ${
            value === r ? "bg-surface-3 text-gold-bright" : "text-muted hover:text-ink"
          }`}
        >
          <input
            type="radio"
            name="history-range"
            value={r}
            checked={value === r}
            onChange={() => onChange(r)}
            data-testid={`range-${r}`}
            className="sr-only"
          />
          {r === 365 ? "1 year" : `${r} days`}
        </label>
      ))}
    </fieldset>
  );
}

function StatsChart({ days, stats }: { days: HistoryDay[]; stats: StatValue[] }) {
  const animate = !useReducedMotion() && days.length <= 120;
  const data = days.map((d) => ({ day: d.day, ...d.stats }));
  const summary = stats
    .map((s) => {
      const first = days.find((d) => d.stats[s.id] !== undefined)?.stats[s.id];
      const last = days.at(-1)?.stats[s.id];
      return `${s.name} ${Math.round(first ?? 0)} → ${Math.round(last ?? 0)}`;
    })
    .join(", ");
  return (
    <figure
      data-testid="history-chart"
      role="img"
      aria-label={`Stat values from ${formatDay(days[0]?.day ?? "")} to ${formatDay(days.at(-1)?.day ?? "")}: ${summary}`}
    >
      <div className="h-72 w-full">
        <ResponsiveContainer width="100%" height="100%" initialDimension={CHART_SIZE}>
          <LineChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: -18 }}>
            <CartesianGrid stroke={GRID} strokeDasharray="3 6" vertical={false} />
            <XAxis dataKey="day" tickFormatter={(d: string) => formatDay(d)} {...AXIS} minTickGap={24} />
            <YAxis domain={[0, 100]} {...AXIS} />
            <Tooltip
              {...tooltipStyle}
              labelFormatter={(d) => formatDay(String(d), { weekday: true, year: true })}
              formatter={(v) => formatNumber(Number(v))}
            />
            <Legend wrapperStyle={{ fontSize: 12 }} />
            {stats.map((s) => (
              <Line
                key={s.id}
                type="monotone"
                dataKey={s.id}
                name={s.name}
                stroke={s.color ?? "#e8c170"}
                strokeWidth={2}
                dot={false}
                activeDot={{ r: 4 }}
                isAnimationActive={animate}
              />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </figure>
  );
}

const EFFECT_TONE = { buff: "var(--color-buff)", debuff: "var(--color-debuff)" } as const;

function EffectsTimeline({ days, names }: { days: HistoryDay[]; names: Map<string, string> }) {
  const rows = useMemo(() => effectRows(days), [days]);
  if (rows.length === 0) return <EmptyState title="No buffs or debuffs in this range" />;
  return (
    <div className="space-y-1.5" data-testid="effects-timeline">
      {rows.map(({ id, count, kind }) => {
        const name = names.get(id) ?? humanizeKind(id);
        const label = kind === "debuff" ? "Debuff" : kind === "buff" ? "Buff" : "Effect";
        return (
          <div key={id} className="flex items-center gap-3" data-testid={`effect-row-${id}`} data-kind={kind}>
            <span
              className="w-32 shrink-0 truncate text-xs text-ink-soft sm:w-40"
              title={`${label}: ${name}`}
            >
              <span
                aria-hidden="true"
                className={kind === "debuff" ? "text-debuff" : kind === "buff" ? "text-buff" : "text-muted"}
              >
                {kind === "debuff" ? "▼ " : kind === "buff" ? "▲ " : "• "}
              </span>
              {name}
            </span>
            <div
              className="flex h-4 min-w-0 flex-1 gap-px overflow-hidden rounded bg-night"
              role="img"
              aria-label={`${label} ${name}: active on ${count} of ${days.length} days`}
            >
              {days.map((d) => {
                const on = d.buffs.includes(id);
                const dayKind = on ? (d.buff_kinds?.[id] ?? kind) : null;
                return (
                  <span
                    key={d.day}
                    className="h-full flex-1"
                    data-kind={dayKind ?? undefined}
                    style={{
                      background: dayKind ? EFFECT_TONE[dayKind] : on ? "var(--color-muted)" : "transparent",
                      opacity: 0.85,
                    }}
                    title={on ? `${formatDay(d.day)}: ${name}` : undefined}
                  />
                );
              })}
            </div>
            <span className="w-10 shrink-0 text-right font-mono text-xs text-muted">{count}d</span>
          </div>
        );
      })}
    </div>
  );
}

function XpChart({ days }: { days: HistoryDay[] }) {
  const animate = !useReducedMotion() && days.length <= 120;
  const gained = days.reduce((a, d) => a + d.xp_gained, 0);
  const first = days[0];
  const last = days.at(-1);
  return (
    <figure
      role="img"
      data-testid="xp-chart"
      aria-label={`XP gained per day: ${formatNumber(gained, 0)} XP in total; level ${first?.level ?? "?"} → ${last?.level ?? "?"}`}
    >
      <div className="h-60 w-full">
        <ResponsiveContainer width="100%" height="100%" initialDimension={CHART_SIZE}>
          <ComposedChart data={days} margin={{ top: 8, right: -10, bottom: 0, left: -18 }}>
            <CartesianGrid stroke={GRID} strokeDasharray="3 6" vertical={false} />
            <XAxis dataKey="day" tickFormatter={(d: string) => formatDay(d)} {...AXIS} minTickGap={24} />
            <YAxis yAxisId="xp" {...AXIS} tickFormatter={(v: number) => formatCompact(v)} />
            <YAxis
              yAxisId="lvl"
              orientation="right"
              {...AXIS}
              allowDecimals={false}
              domain={["dataMin", "dataMax"]}
            />
            <Tooltip
              {...tooltipStyle}
              labelFormatter={(d) => formatDay(String(d), { weekday: true, year: true })}
            />
            <Legend wrapperStyle={{ fontSize: 12 }} />
            <Bar
              yAxisId="xp"
              dataKey="xp_gained"
              name="XP gained"
              fill="#b8862f"
              radius={[3, 3, 0, 0]}
              isAnimationActive={animate}
            />
            <Line
              yAxisId="lvl"
              type="stepAfter"
              dataKey="level"
              name="Level"
              stroke="#7dd3fc"
              strokeWidth={2}
              dot={false}
              isAnimationActive={animate}
            />
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </figure>
  );
}

function MetricsExplorer({ start, end }: { start?: string; end?: string }) {
  const kinds = useMetricKinds();
  const [kind, setKind] = useState("steps");
  const [field, setField] = useState<Field>("sum");
  const metrics = useDailyMetrics([kind], start, end, end !== undefined);
  const reduced = useReducedMotion();
  const unit = kinds.data?.find((k) => k.id === kind)?.unit ?? metrics.data?.[0]?.unit ?? "";
  const rows: DailyMetric[] = metrics.data ?? [];
  const values = rows.map((r) => r[field]);
  const avg = values.length ? values.reduce((a, b) => a + b, 0) / values.length : null;
  const max = values.length ? Math.max(...values) : null;
  const min = values.length ? Math.min(...values) : null;
  const animate = !reduced && rows.length <= 120;

  return (
    <Panel
      title="Metrics explorer"
      icon="🔍"
      id="metrics-explorer"
      action={
        <div className="flex flex-wrap gap-2">
          <label className="sr-only" htmlFor="metric-kind">
            Metric
          </label>
          <select
            id="metric-kind"
            className="field-input w-auto py-1 text-xs"
            value={kind}
            onChange={(e) => setKind(e.target.value)}
            data-testid="metric-kind-select"
          >
            {(
              kinds.data ?? [{ id: "steps", unit: "count", description: "", day_anchor: "start" as const }]
            ).map((k) => (
              <option key={k.id} value={k.id}>
                {humanizeKind(k.id)}
              </option>
            ))}
          </select>
          <label className="sr-only" htmlFor="metric-field">
            Aggregate
          </label>
          <select
            id="metric-field"
            className="field-input w-auto py-1 text-xs"
            value={field}
            onChange={(e) => setField(e.target.value as Field)}
          >
            <option value="sum">daily total</option>
            <option value="avg">daily average</option>
            <option value="min">daily min</option>
            <option value="max">daily max</option>
          </select>
        </div>
      }
    >
      {metrics.isPending ? (
        <LoadingPanel rows={2} />
      ) : metrics.isError ? (
        <ErrorPanel {...queryErrorProps(metrics)} />
      ) : rows.length === 0 ? (
        <EmptyState title={`No ${humanizeKind(kind)} data in this range`}>
          Connect a source or log it manually on the Connectors page.
        </EmptyState>
      ) : (
        <>
          <dl className="mb-3 grid grid-cols-3 gap-2 text-center">
            {[
              ["Average", avg],
              ["Best", max],
              ["Lowest", min],
            ].map(([label, v]) => (
              <div key={label as string} className="rounded-lg border border-rim bg-night/60 p-2">
                <dt className="text-[0.65rem] tracking-wider text-muted uppercase">{label}</dt>
                <dd className="font-mono text-sm text-ink">{formatMetric(v as number | null, unit)}</dd>
              </div>
            ))}
          </dl>
          <figure
            role="img"
            aria-label={`${humanizeKind(kind)} ${field} per day over ${rows.length} days with data; average ${formatMetric(avg, unit)}`}
          >
            <div className="h-52 w-full">
              <ResponsiveContainer width="100%" height="100%" initialDimension={CHART_SIZE}>
                <BarChart data={rows} margin={{ top: 8, right: 8, bottom: 0, left: -10 }}>
                  <CartesianGrid stroke={GRID} strokeDasharray="3 6" vertical={false} />
                  <XAxis
                    dataKey="day"
                    tickFormatter={(d: string) => formatDay(d)}
                    {...AXIS}
                    minTickGap={24}
                  />
                  <YAxis {...AXIS} tickFormatter={(v: number) => formatCompact(v)} />
                  <Tooltip
                    {...tooltipStyle}
                    labelFormatter={(d) => formatDay(String(d), { weekday: true, year: true })}
                    formatter={(v) => [formatMetric(Number(v), unit), `${humanizeKind(kind)} (${field})`]}
                  />
                  <Bar dataKey={field} fill="#7dd3fc" radius={[3, 3, 0, 0]} isAnimationActive={animate} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </figure>
        </>
      )}
    </Panel>
  );
}

/** How long the page waits for the character's `as_of` before anchoring on the local date. */
const CHARACTER_WAIT_MS = 3000;

export default function HistoryPage() {
  const [range, setRange] = useState<Range>(30);
  const character = useCharacter();
  // The range is anchored on the server's `as_of` day, which can differ from the browser's local
  // date. Wait for it rather than fetching a range ending on the local date and then refetching
  // (a wasted request, and a flash of loading state). The wait is bounded: if the character
  // request fails or stalls, fall back to the local date so history and metrics still render, and
  // move to the server day as soon as a later response supplies it.
  const [waitedForCharacter, setWaitedForCharacter] = useState(false);
  const characterLoaded = character.data !== undefined;
  useEffect(() => {
    if (characterLoaded) return;
    const timer = setTimeout(() => setWaitedForCharacter(true), CHARACTER_WAIT_MS);
    return () => clearTimeout(timer);
  }, [characterLoaded]);
  const end = character.data?.as_of ?? (character.isError || waitedForCharacter ? localToday() : undefined);
  const start = end ? addDays(end, -(range - 1)) : undefined;
  const history = useHistory(start, end, end !== undefined);
  const names = useMemo(
    () => new Map((character.data?.active_buffs ?? []).map((b) => [b.id, b.name])),
    [character.data],
  );
  const days = history.data ?? [];
  const stats = character.data?.stats ?? [];

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-3xl font-bold">Chronicle</h1>
          <p className="text-sm text-ink-soft">
            {start && end
              ? `${formatDay(start, { year: true })} – ${formatDay(end, { year: true })}`
              : "\u00a0"}
          </p>
        </div>
        <RangePicker value={range} onChange={setRange} />
      </header>

      <Panel title="Attributes over time" icon={<HistoryIcon />} id="stats-history">
        {history.isPending || character.isPending ? (
          <LoadingPanel label="Loading history…" />
        ) : history.isError ? (
          <ErrorPanel {...queryErrorProps(history)} />
        ) : character.isError ? (
          <ErrorPanel {...queryErrorProps(character)} />
        ) : days.length === 0 ? (
          <EmptyState title="No history in this range" />
        ) : (
          <>
            <StatsChart days={days} stats={stats} />
            <h3 className="mt-5 mb-2 text-xs font-semibold tracking-[0.14em] text-gold uppercase">
              Buff & debuff days
            </h3>
            <EffectsTimeline days={days} names={names} />
          </>
        )}
      </Panel>

      <Panel title="Experience & level" icon="⭐" id="xp-history">
        {history.isPending ? (
          <LoadingPanel rows={2} />
        ) : history.isError ? (
          <ErrorPanel {...queryErrorProps(history)} />
        ) : days.length === 0 ? (
          <EmptyState title="No XP in this range" />
        ) : (
          <XpChart days={days} />
        )}
      </Panel>

      <MetricsExplorer start={start} end={end} />
    </div>
  );
}
