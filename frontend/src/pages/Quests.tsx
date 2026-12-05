import { useEffect, useState } from "react";
import { useLocation } from "react-router";
import { useAchievements, useCharacter, useQuests } from "../api/hooks";
import { AchievementCard } from "../components/AchievementCard";
import { QuestIcon, StarIcon } from "../components/Icons";
import { Panel } from "../components/Panel";
import { ProgressBar } from "../components/ProgressBar";
import { EmptyState, ErrorPanel, LoadingPanel } from "../components/QueryState";
import { QuestRow } from "../components/QuestRow";
import { formatDay } from "../lib/format";

type Filter = "all" | "unlocked" | "locked";

export function QuestsPage() {
  const quests = useQuests();
  const achievements = useAchievements();
  const character = useCharacter();
  const [filter, setFilter] = useState<Filter>("all");
  const location = useLocation();

  useEffect(() => {
    if (location.hash === "#achievements" && achievements.isSuccess) {
      document.getElementById("achievements")?.scrollIntoView({ block: "start" });
    }
  }, [location.hash, achievements.isSuccess]);

  const colorOf = (statId: string | null) =>
    character.data?.stats.find((s) => s.id === statId)?.color ?? null;
  const list = quests.data ?? [];
  const done = list.filter((q) => q.completed);
  const xpEarned = done.reduce((a, q) => a + q.xp_reward, 0);
  const xpTotal = list.reduce((a, q) => a + q.xp_reward, 0);

  const all = achievements.data ?? [];
  const unlockedCount = all.filter((a) => a.unlocked).length;
  const shown = all
    .filter((a) => (filter === "all" ? true : filter === "unlocked" ? a.unlocked : !a.unlocked))
    .sort((a, b) => Number(b.unlocked) - Number(a.unlocked) || b.progress - a.progress);

  return (
    <div className="space-y-5">
      <header>
        <h1 className="text-3xl font-bold">Quest board</h1>
        <p className="text-sm text-ink-soft">
          Daily quests reset at midnight. Finish them for bonus XP, and chase achievements for glory.
        </p>
      </header>

      <Panel
        title={`Today's quests${list[0] ? ` · ${formatDay(list[0].day, { weekday: true })}` : ""}`}
        icon={<QuestIcon />}
        id="daily-quests"
      >
        {quests.isPending ? (
          <LoadingPanel label="Loading quests…" />
        ) : quests.isError ? (
          <ErrorPanel error={quests.error} onRetry={() => void quests.refetch()} />
        ) : list.length === 0 ? (
          <EmptyState icon={<QuestIcon />} title="No quests today">
            Add daily quests to <code className="font-mono">rules.yaml</code>.
          </EmptyState>
        ) : (
          <>
            <div className="mb-4 flex flex-wrap items-center gap-4 rounded-lg border border-rim bg-night/60 p-3">
              <div className="min-w-40 flex-1">
                <p className="text-sm text-ink">
                  <span className="font-display text-xl text-gold-bright">{done.length}</span>
                  <span className="text-muted"> / {list.length} completed</span>
                </p>
                <ProgressBar
                  className="mt-1"
                  value={done.length}
                  max={list.length}
                  size="sm"
                  label="Quests completed today"
                  valueText={`${done.length} of ${list.length}`}
                />
              </div>
              <p
                className="font-mono text-sm text-gold"
                aria-label={`${xpEarned} of ${xpTotal} quest XP earned`}
              >
                {xpEarned} / {xpTotal} XP
              </p>
            </div>
            <ul className="grid gap-2 md:grid-cols-2">
              {list.map((q) => (
                <QuestRow key={q.id} quest={q} color={colorOf(q.stat)} />
              ))}
            </ul>
          </>
        )}
      </Panel>

      <Panel
        title={`Achievements${all.length ? ` · ${unlockedCount}/${all.length}` : ""}`}
        icon={<StarIcon />}
        id="achievements"
        action={
          <div
            role="group"
            aria-label="Filter achievements"
            className="flex rounded-lg border border-rim bg-night p-0.5"
          >
            {(["all", "unlocked", "locked"] as const).map((f) => (
              <button
                key={f}
                type="button"
                aria-pressed={filter === f}
                onClick={() => setFilter(f)}
                className={`rounded-md px-2.5 py-1 text-xs font-semibold capitalize ${
                  filter === f ? "bg-surface-3 text-gold-bright" : "text-muted hover:text-ink"
                }`}
              >
                {f}
              </button>
            ))}
          </div>
        }
      >
        {achievements.isPending ? (
          <LoadingPanel label="Loading achievements…" />
        ) : achievements.isError ? (
          <ErrorPanel error={achievements.error} onRetry={() => void achievements.refetch()} />
        ) : shown.length === 0 ? (
          <EmptyState
            icon={<StarIcon />}
            title={all.length ? "Nothing here yet" : "No achievements defined"}
          />
        ) : (
          <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {shown.map((a) => (
              <AchievementCard key={a.id} achievement={a} />
            ))}
          </ul>
        )}
      </Panel>
    </div>
  );
}
