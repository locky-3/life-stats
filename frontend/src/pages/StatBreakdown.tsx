import { Link, useParams } from "react-router";
import { useBreakdown, useCharacter, useHistory, queryErrorProps } from "../api/hooks";
import { ApiError } from "../api/client";
import type { StatInput } from "../api/types";
import { DeltaBadge, ModifierChip, Sparkline, StatGlyph } from "../components/game";
import { ArrowLeftIcon, BookIcon } from "../components/Icons";
import { Panel } from "../components/Panel";
import { ProgressBar } from "../components/ProgressBar";
import { EmptyState, ErrorPanel, LoadingPanel } from "../components/QueryState";
import {
  addDays,
  formatDay,
  formatMetric,
  formatMultiplier,
  formatNumber,
  formatPercent,
  humanizeKind,
} from "../lib/format";

function InputRow({ input, color }: { input: StatInput; color: string }) {
  const maxContribution = input.weight * 100;
  return (
    <tr className="border-t border-rim/60 align-top">
      <th scope="row" className="py-3 pr-3 text-left font-normal">
        <span className="font-semibold text-ink">{humanizeKind(input.metric)}</span>
        <span className="ml-1 font-mono text-xs text-muted">{input.field}</span>
        {input.note ? <p className="text-xs text-muted">{input.note}</p> : null}
      </th>
      <td className="py-3 pr-3 font-mono text-sm whitespace-nowrap">
        <span className={input.raw_value === null ? "text-muted" : "text-ink"}>
          {formatMetric(input.raw_value, input.unit)}
        </span>
        <span className="text-muted"> / {formatMetric(input.target, input.unit)}</span>
      </td>
      <td className="py-3 pr-3 font-mono text-sm text-ink-soft">{formatPercent(input.score)}</td>
      <td className="py-3 pr-3 font-mono text-sm text-ink-soft">{formatPercent(input.weight)}</td>
      <td className="min-w-32 py-3">
        <div className="flex items-center gap-2">
          <ProgressBar
            value={input.contribution}
            max={maxContribution || 1}
            color={color}
            size="sm"
            label={`${humanizeKind(input.metric)} contribution`}
            valueText={`${formatNumber(input.contribution)} of ${formatNumber(maxContribution)} possible points`}
          />
          <span className="w-12 shrink-0 text-right font-mono text-xs text-ink">
            +{formatNumber(input.contribution)}
          </span>
        </div>
      </td>
    </tr>
  );
}

export function StatBreakdownPage() {
  const { statId = "" } = useParams();
  const breakdown = useBreakdown(statId);
  const character = useCharacter();
  const historyEnd = character.data?.as_of;
  const history = useHistory(historyEnd ? addDays(historyEnd, -29) : undefined, historyEnd);
  const stat = character.data?.stats.find((s) => s.id === statId);
  const color = stat?.color ?? "#e8c170";

  const back = (
    <Link to="/" className="mb-4 inline-flex items-center gap-1.5 text-sm text-ink-soft hover:text-gold">
      <ArrowLeftIcon /> Character sheet
    </Link>
  );

  if (breakdown.isPending) {
    return (
      <div>
        {back}
        <LoadingPanel label="Loading stat breakdown…" rows={5} />
      </div>
    );
  }
  if (breakdown.isError) {
    const notFound = breakdown.error instanceof ApiError && breakdown.error.status === 404;
    return (
      <div>
        {back}
        <ErrorPanel
          {...queryErrorProps(breakdown)}
          title={notFound ? `There is no stat called “${statId}”` : undefined}
          onRetry={notFound ? undefined : () => void breakdown.refetch()}
        />
      </div>
    );
  }
  const b = breakdown.data;
  const multiplier = b.modifiers.reduce((acc, m) => acc * m.multiplier, 1);
  const days = history.data ?? [];
  const series = days.map((d) => d.stats[b.stat_id] ?? null);
  // Shade the days on which any of today's modifiers for this stat was also active.
  // The kind comes from that day's `buff_kinds` (decision 0006), else from the modifier itself.
  const marks = days.flatMap((d, i) => {
    const hit = b.modifiers.find((m) => d.buffs.includes(m.buff_id));
    if (!hit) return [];
    const tone = d.buff_kinds?.[hit.buff_id] ?? (hit.multiplier < 1 ? "debuff" : "buff");
    return [{ index: i, tone }];
  });

  return (
    <div className="space-y-5">
      {back}
      <section
        className="panel p-5 sm:p-6"
        aria-labelledby="breakdown-heading"
        style={{ boxShadow: `inset 0 3px 0 -1px ${color}` }}
      >
        <div className="flex flex-wrap items-center gap-4">
          <StatGlyph stat={{ id: b.stat_id, icon: stat?.icon ?? null, color }} size="lg" />
          <div className="min-w-0 flex-1">
            <p className="text-xs tracking-[0.25em] text-muted uppercase">
              Why is my {b.stat_id} {Math.round(b.value)}? · {formatDay(b.day, { weekday: true })}
            </p>
            <h1 id="breakdown-heading" className="text-3xl font-bold">
              {b.name}
            </h1>
            {stat ? <p className="text-sm text-ink-soft">{stat.description}</p> : null}
          </div>
          <div className="text-right">
            <p
              className="font-display text-5xl leading-none font-bold"
              style={{ color }}
              data-testid={`breakdown-value-${b.stat_id}`}
            >
              {Math.round(b.value)}
            </p>
            {stat ? <DeltaBadge delta={stat.delta_7d} /> : null}
          </div>
        </div>

        {/* The formula, spelled out. */}
        <div
          className="mt-5 flex flex-wrap items-center gap-2 rounded-lg border border-rim bg-night/60 p-3 font-mono text-sm"
          aria-label="How the value is calculated"
        >
          <span
            className="rounded bg-surface-3 px-2 py-1 text-ink"
            title={`Average of daily scores over ${b.window_days} days`}
          >
            {b.window_days}-day avg {formatNumber(b.base_value)}
          </span>
          {b.modifiers.map((m) => (
            <span key={m.buff_id} className="flex items-center gap-2">
              <span className="text-muted">×</span>
              <ModifierChip modifier={m} />
            </span>
          ))}
          <span className="text-muted">=</span>
          <span
            className="rounded px-2 py-1 font-bold"
            style={{ color, background: `color-mix(in srgb, ${color} 15%, transparent)` }}
          >
            {formatNumber(b.value)}
          </span>
          {multiplier !== 1 ? (
            <span className="text-xs text-muted">
              (net {formatMultiplier(Math.round(multiplier * 100) / 100)})
            </span>
          ) : null}
          <span className="ml-auto text-xs text-muted">today's score: {formatNumber(b.daily_score)}</span>
        </div>
      </section>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-5">
        <Panel title="Why?" icon={<BookIcon />} id="explanation" className="lg:col-span-2">
          {b.explanation.length === 0 ? (
            <EmptyState title="Nothing to explain" />
          ) : (
            <ul className="space-y-2" data-testid="breakdown-explanation">
              {b.explanation.map((line, i) => (
                <li key={i} className="flex gap-2 text-sm text-ink-soft">
                  <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rotate-45 bg-gold" aria-hidden="true" />
                  <span>{line}</span>
                </li>
              ))}
            </ul>
          )}
        </Panel>

        <Panel title="Inputs today" icon="⚖️" id="inputs" className="lg:col-span-3">
          {b.inputs.length === 0 ? (
            <EmptyState title="This stat has no inputs" />
          ) : (
            <div className="-mx-1 overflow-x-auto px-1">
              <table className="w-full min-w-[520px] text-sm" data-testid="breakdown-inputs">
                <caption className="sr-only">Inputs that make up today's {b.name} score</caption>
                <thead>
                  <tr className="text-left text-xs tracking-wide text-muted uppercase">
                    <th scope="col" className="pb-2 font-semibold">
                      Metric
                    </th>
                    <th scope="col" className="pb-2 font-semibold">
                      Raw / target
                    </th>
                    <th scope="col" className="pb-2 font-semibold">
                      Score
                    </th>
                    <th scope="col" className="pb-2 font-semibold">
                      Weight
                    </th>
                    <th scope="col" className="pb-2 font-semibold">
                      Contribution
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {b.inputs.map((input) => (
                    <InputRow key={`${input.metric}-${input.field}`} input={input} color={color} />
                  ))}
                </tbody>
                <tfoot>
                  <tr className="border-t border-rim">
                    <td colSpan={4} className="pt-2 text-right text-xs text-muted">
                      Daily score
                    </td>
                    <td className="pt-2 text-right font-mono font-semibold text-ink">
                      {formatNumber(b.daily_score)}
                    </td>
                  </tr>
                </tfoot>
              </table>
            </div>
          )}
        </Panel>
      </div>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-5">
        <Panel title="Modifiers" icon="🧪" id="modifiers" className="lg:col-span-2">
          {b.modifiers.length === 0 ? (
            <EmptyState title="No modifiers today">The value is exactly the window average.</EmptyState>
          ) : (
            <ul className="space-y-2">
              {b.modifiers.map((m) => {
                const buff = character.data?.active_buffs.find((x) => x.id === m.buff_id);
                return (
                  <li
                    key={m.buff_id}
                    className="flex items-center justify-between gap-2 rounded-lg border border-rim bg-night/60 p-2.5"
                  >
                    <div className="min-w-0">
                      <p className="text-sm font-semibold text-ink">
                        {buff?.icon ? <span aria-hidden="true">{buff.icon} </span> : null}
                        {m.name}
                      </p>
                      {buff ? <p className="text-xs text-muted">{buff.reason}</p> : null}
                    </div>
                    <ModifierChip modifier={m} kind={buff?.kind} />
                  </li>
                );
              })}
            </ul>
          )}
        </Panel>
        <Panel title="Last 30 days" icon="📈" id="mini-history" className="lg:col-span-3">
          {history.isPending ? (
            <LoadingPanel rows={2} />
          ) : history.isError ? (
            <ErrorPanel {...queryErrorProps(history)} />
          ) : series.length === 0 ? (
            <EmptyState title="No history yet" />
          ) : (
            <figure>
              <Sparkline
                values={series}
                color={color}
                height={90}
                marks={marks}
                label={`${b.name} over the last ${series.length} days, from ${Math.round(series.find((v) => v !== null) ?? 0)} to ${Math.round(b.value)}`}
              />
              <figcaption className="mt-2 flex justify-between text-xs text-muted">
                <span>{days[0] ? formatDay(days[0].day) : ""}</span>
                <span>shaded days: this stat's buffs/debuffs active</span>
                <span>{days.at(-1) ? formatDay(days.at(-1)!.day) : ""}</span>
              </figcaption>
            </figure>
          )}
        </Panel>
      </div>
    </div>
  );
}
