import { Link } from "react-router";
import { useAchievements, useCharacter, useQuests, queryErrorProps } from "../api/hooks";
import type { Character } from "../api/types";
import { AchievementCard } from "../components/AchievementCard";
import { EffectCard, LevelBadge, StatCard, XpBar } from "../components/game";
import { FlameIcon, QuestIcon, StarIcon, SwordIcon } from "../components/Icons";
import { Panel } from "../components/Panel";
import { EmptyState, ErrorPanel, LoadingPanel, Skeleton } from "../components/QueryState";
import { QuestRow } from "../components/QuestRow";
import { formatDay, formatNumber } from "../lib/format";

function Hero({ c }: { c: Character }) {
  return (
    <section className="panel overflow-hidden p-5 sm:p-6" aria-labelledby="character-heading">
      <div
        className="pointer-events-none absolute inset-0 opacity-60"
        aria-hidden="true"
        style={{
          background:
            "radial-gradient(500px 200px at 15% 0%, rgb(232 193 112 / 0.16), transparent 70%), radial-gradient(400px 220px at 100% 100%, rgb(125 211 252 / 0.08), transparent 70%)",
        }}
      />
      <div className="relative flex flex-col gap-5 sm:flex-row sm:items-center">
        <LevelBadge level={c.level} testId="character-level" />
        <div className="min-w-0 flex-1">
          <p className="text-xs tracking-[0.25em] text-muted uppercase">
            Character sheet · {formatDay(c.as_of, { weekday: true })}
          </p>
          <h1 id="character-heading" className="mt-1 text-3xl font-bold text-ink sm:text-4xl">
            <span data-testid="character-name">{c.name}</span>
          </h1>
          <p className="font-display text-lg text-gold">{c.title}</p>
          <div className="mt-4">
            <XpBar into={c.xp_into_level} next={c.xp_for_next_level} />
          </div>
          <dl className="mt-3 flex flex-wrap gap-x-6 gap-y-1 text-sm">
            <div className="flex items-baseline gap-1.5">
              <dt className="text-muted">Today</dt>
              <dd className="font-mono font-semibold text-buff">+{formatNumber(c.xp_today, 0)} XP</dd>
            </div>
            <div className="flex items-baseline gap-1.5">
              <dt className="text-muted">Total</dt>
              <dd className="font-mono text-ink-soft">{formatNumber(c.total_xp, 0)} XP</dd>
            </div>
            {c.xp_for_next_level > 0 ? (
              <div className="flex items-baseline gap-1.5">
                <dt className="text-muted">To level {c.level + 1}</dt>
                <dd className="font-mono text-ink-soft">
                  {formatNumber(Math.max(0, c.xp_for_next_level - c.xp_into_level), 0)} XP
                </dd>
              </div>
            ) : null}
          </dl>
        </div>
      </div>
    </section>
  );
}

function Streaks({ c }: { c: Character }) {
  if (c.streaks.length === 0)
    return <EmptyState title="No streaks defined">Add streaks in the rules.</EmptyState>;
  return (
    <ul className="grid grid-cols-2 gap-2">
      {c.streaks.map((s) => {
        // Decision 0004 / CONTRACTS §7.1: `current` covers completed days; today counts once met.
        const shown = s.current + (s.active_today ? 1 : 0);
        return (
          <li
            key={s.id}
            data-testid={`streak-${s.id}`}
            className={`rounded-lg border p-3 ${shown > 0 ? "border-ember/40 bg-ember/10" : "border-rim bg-night/60"}`}
          >
            <div className="flex items-center gap-1.5">
              <FlameIcon className={shown > 0 ? "text-ember" : "text-muted"} />
              <span className="truncate text-sm font-semibold text-ink">{s.name}</span>
            </div>
            <p className="mt-1 font-display text-2xl text-ink" data-testid={`streak-days-${s.id}`}>
              {shown}
              <span className="ml-1 font-sans text-xs text-muted">day{shown === 1 ? "" : "s"}</span>
            </p>
            <p className="text-xs text-muted">
              best {Math.max(s.best, shown)} ·{" "}
              {s.active_today ? <span className="text-buff">today ✓</span> : "today: not met"}
            </p>
          </li>
        );
      })}
    </ul>
  );
}

export function CharacterSheetPage() {
  const character = useCharacter();
  const quests = useQuests();
  const achievements = useAchievements();

  if (character.isPending) {
    return (
      <div className="space-y-5">
        <div className="panel flex items-center gap-5 p-6" role="status" aria-busy="true">
          <span className="sr-only">Loading character…</span>
          <Skeleton className="h-24 w-24 rounded-2xl" />
          <div className="flex-1 space-y-3">
            <Skeleton className="h-8 w-1/3" />
            <Skeleton className="h-4 w-1/4" />
            <Skeleton className="h-5 w-full" />
          </div>
        </div>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {Array.from({ length: 5 }, (_, i) => (
            <Skeleton key={i} className="h-44" />
          ))}
        </div>
      </div>
    );
  }
  if (character.isError) return <ErrorPanel {...queryErrorProps(character)} />;
  const c = character.data;
  const colorOf = (statId: string | null) => c.stats.find((s) => s.id === statId)?.color ?? null;
  const recent = (achievements.data ?? [])
    .filter((a) => a.unlocked)
    .sort((a, b) => (b.unlocked_on ?? "").localeCompare(a.unlocked_on ?? ""))
    .slice(0, 4);
  const openQuests = (quests.data ?? []).slice().sort((a, b) => Number(a.completed) - Number(b.completed));

  return (
    <div className="space-y-5">
      <Hero c={c} />

      <section aria-labelledby="stats-heading">
        <h2 id="stats-heading" className="panel-title mb-3">
          <SwordIcon aria-hidden="true" /> Attributes
        </h2>
        {c.stats.length === 0 ? (
          <EmptyState title="No stats yet">Define stats in your rules file.</EmptyState>
        ) : (
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {c.stats.map((s, i) => (
              <StatCard key={s.id} stat={s} index={i} />
            ))}
          </div>
        )}
      </section>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        <Panel title="Active effects" icon="✨" id="effects">
          {c.active_buffs.length === 0 ? (
            <EmptyState title="No buffs or debuffs today">A clean slate. Keep it that way!</EmptyState>
          ) : (
            <ul className="space-y-2">
              {c.active_buffs.map((b) => (
                <EffectCard key={b.id} buff={b} />
              ))}
            </ul>
          )}
        </Panel>
        <Panel title="Streaks" icon={<FlameIcon />} id="streaks">
          <Streaks c={c} />
        </Panel>
      </div>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        <Panel
          title="Today's quests"
          icon={<QuestIcon />}
          id="quests-preview"
          action={
            <Link to="/quests" className="text-xs font-semibold text-gold hover:text-gold-bright">
              All quests →
            </Link>
          }
        >
          {quests.isPending ? (
            <LoadingPanel rows={2} />
          ) : quests.isError ? (
            <ErrorPanel {...queryErrorProps(quests)} />
          ) : openQuests.length === 0 ? (
            <EmptyState title="No quests today">Rest day. Or add quests in the rules.</EmptyState>
          ) : (
            <ul className="space-y-2">
              {openQuests.slice(0, 4).map((q) => (
                <QuestRow key={q.id} quest={q} color={colorOf(q.stat)} compact />
              ))}
            </ul>
          )}
        </Panel>
        <Panel
          title="Recent achievements"
          icon={<StarIcon />}
          id="achievements-preview"
          action={
            <Link
              to="/quests#achievements"
              className="text-xs font-semibold text-gold hover:text-gold-bright"
            >
              Trophy room →
            </Link>
          }
        >
          {achievements.isPending ? (
            <LoadingPanel rows={2} />
          ) : achievements.isError ? (
            <ErrorPanel {...queryErrorProps(achievements)} />
          ) : recent.length === 0 ? (
            <EmptyState title="No achievements yet">Your first one is closer than you think.</EmptyState>
          ) : (
            <ul className="grid grid-cols-1 gap-2">
              {recent.map((a) => (
                <AchievementCard key={a.id} achievement={a} />
              ))}
            </ul>
          )}
        </Panel>
      </div>
    </div>
  );
}
