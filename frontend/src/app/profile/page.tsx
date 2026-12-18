"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { Award, Calendar, Check, Compass, Cpu, Crown, Eye, EyeOff, Flag, Flame, Globe, Layers, Sparkles, Star, TrendingUp, X, Zap } from "lucide-react";
import { api } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import { scoreColor, timeAgo } from "@/lib/format";
import { Bar, Card, ErrorBox, MiniLineChart, Pill, Spinner, Stat, cx } from "@/components/ui";

type Bucket = { games: number; average: number; direction_accuracy: number; name?: string };
type Profile = {
  user: { username: string; email: string; xp: number; current_streak: number; longest_streak: number; best_score: number | null; created_at: string };
  rank: { rank: string; rank_index: number; ranks: { name: string; min_games: number; min_rating: number }[]; next: { name: string; games_needed: number; rating_needed: number } | null; rating: number; games: number };
  stats: { games: number; average: number | null; best: number | null; worst: number | null; direction_accuracy: number | null; improvement: number | null; beat_flat_rate: number | null };
  timeline: { index: number; date: string; score: number; rolling_avg: number }[];
  by_market: Record<string, Bucket>; by_regime: Record<string, Bucket>; by_horizon: Record<string, Bucket>; by_mode: Record<string, Bucket>;
  components: Record<string, number | null>;
  mistakes: { code: string; label: string; count: number }[];
  insights: string[];
  achievements: { code: string; name: string; description: string; icon: string; xp_reward: number; earned: boolean; earned_at: string | null }[];
  recent: { attempt_id: string; mode_name: string; blind: boolean; horizon_sessions: number; symbol: string | null; regime_name: string; score: number; direction_correct: boolean; xp: number; locked_at: string }[];
};

const ICONS: Record<string, React.ComponentType<{ size?: number; className?: string }>> = {
  flag: Flag, eye: Eye, zap: Zap, crown: Crown, cpu: Cpu, flame: Flame, layers: Layers, award: Award,
  calendar: Calendar, compass: Compass, globe: Globe, "trending-up": TrendingUp, "eye-off": EyeOff,
};

function BucketList({ data, labels }: { data: Record<string, Bucket>; labels?: Record<string, string> }) {
  const entries = Object.entries(data).sort((a, b) => b[1].average - a[1].average);
  if (!entries.length) return <p className="py-6 text-center text-sm text-muted">Play more games to see this breakdown.</p>;
  return (
    <div className="space-y-3">
      {entries.map(([k, v]) => (
        <div key={k}>
          <div className="mb-1 flex justify-between text-sm">
            <span className="capitalize">{labels?.[k] ?? v.name ?? k}</span>
            <span className="num text-muted">{v.games} games · dir {v.direction_accuracy.toFixed(0)}% · <span style={{ color: scoreColor(v.average) }}>{v.average.toFixed(1)}</span></span>
          </div>
          <Bar value={v.average} />
        </div>
      ))}
    </div>
  );
}

export default function ProfilePage() {
  const user = useRequireAuth();
  const [p, setP] = useState<Profile | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (user) api<Profile>("/profile").then(setP).catch((e) => setError(e.message));
  }, [user]);

  if (error) return <div className="mx-auto max-w-xl px-4 py-16"><ErrorBox message={error} /></div>;
  if (!user || !p) return <Spinner label="Crunching your analytics…" />;
  const s = p.stats;
  const nxt = p.rank.next;
  const compLabels: Record<string, string> = { trend: "Trend", path: "Path", close: "Final price", swing: "Turning points", volatility: "Volatility" };

  return (
    <div className="mx-auto max-w-6xl space-y-5 px-4 py-8">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-4">
          <div className="grid h-14 w-14 place-items-center rounded-2xl bg-accent/15 text-xl font-semibold text-accent ring-1 ring-accent/40">{p.user.username.slice(0, 2).toUpperCase()}</div>
          <div>
            <h1 className="text-2xl font-semibold">{p.user.username}</h1>
            <div className="mt-1 flex flex-wrap gap-2"><Pill className="border-accent/40 text-accent">{p.rank.rank}</Pill><Pill>{p.user.xp.toLocaleString()} XP</Pill><Pill><Flame size={12} className="text-warn" /> {p.user.current_streak}-day streak (best {p.user.longest_streak})</Pill></div>
          </div>
        </div>
        <Link href="/play" className="inline-flex h-10 items-center rounded-lg bg-accent px-4 text-sm font-medium text-white">Play now</Link>
      </div>

      <Card title="Rank progression">
        <div className="flex flex-wrap items-center gap-2">
          {p.rank.ranks.map((r, i) => (
            <div key={r.name} className={cx("flex items-center gap-2 rounded-lg border px-3 py-1.5 text-xs", i <= p.rank.rank_index ? "border-accent/50 bg-accent/10 text-accent" : "border-line text-faint")}>
              {r.name}<span className="num text-[10px] opacity-70">{r.min_games}g · {r.min_rating}</span>
            </div>
          ))}
        </div>
        <p className="mt-3 text-sm text-muted">
          Skill rating <b className="num text-text">{p.rank.rating}</b>: a shrunk average of your last 25 scores, so ranks reflect sustained performance across many challenges, not one lucky round.
          {nxt ? ` Next: ${nxt.name}. Needs ${nxt.games_needed} more game${nxt.games_needed === 1 ? "" : "s"} and +${nxt.rating_needed} rating.` : " You've reached the top rank."}
        </p>
      </Card>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4 lg:grid-cols-7">
        <Stat label="Games" value={s.games} />
        <Stat label="Average" value={s.average?.toFixed(1) ?? "—"} accent={s.average ? scoreColor(s.average) : undefined} />
        <Stat label="Best" value={s.best?.toFixed(1) ?? "—"} accent="var(--up)" />
        <Stat label="Worst" value={s.worst?.toFixed(1) ?? "—"} accent="var(--down)" />
        <Stat label="Direction acc." value={s.direction_accuracy !== null ? `${s.direction_accuracy.toFixed(0)}%` : "—"} />
        <Stat label="Beat flat" value={s.beat_flat_rate !== null ? `${s.beat_flat_rate.toFixed(0)}%` : "—"} sub="of games" />
        <Stat label="Improvement" value={s.improvement !== null ? `${s.improvement >= 0 ? "+" : ""}${s.improvement}` : "—"} sub="recent vs first games" accent={s.improvement !== null ? (s.improvement >= 0 ? "var(--up)" : "var(--down)") : undefined} />
      </div>

      {p.insights.length > 0 && (
        <Card title="Insights">
          <ul className="grid gap-2 md:grid-cols-2">
            {p.insights.map((t, i) => <li key={i} className="flex gap-2 text-sm"><Sparkles size={15} className="mt-0.5 shrink-0 text-accent" />{t}</li>)}
          </ul>
        </Card>
      )}

      <Card title="Accuracy over time" action={<div className="flex gap-3 text-xs text-muted"><span className="flex items-center gap-1"><span className="h-0.5 w-4 bg-faint" /> Score</span><span className="flex items-center gap-1"><span className="h-0.5 w-4 bg-accent" /> 5-game average</span></div>}>
        <MiniLineChart series={[
          { name: "score", color: "var(--faint)", values: p.timeline.map((t) => t.score) },
          { name: "avg", color: "var(--accent)", values: p.timeline.map((t) => t.rolling_avg) },
        ]} />
      </Card>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="By market condition"><BucketList data={p.by_market} /></Card>
        <Card title="By prediction horizon"><BucketList data={p.by_horizon} labels={{ "1": "1 session", "2": "2 sessions", "3": "3 sessions" }} /></Card>
        <Card title="Skill components">
          <div className="space-y-3">
            {Object.entries(p.components).map(([k, v]) => (
              <div key={k}>
                <div className="mb-1 flex justify-between text-sm"><span>{compLabels[k]}</span><span className="num" style={{ color: v !== null ? scoreColor(v) : undefined }}>{v?.toFixed(1) ?? "—"}</span></div>
                <Bar value={v ?? 0} />
              </div>
            ))}
          </div>
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="By market regime"><BucketList data={p.by_regime} /></Card>
        <Card title="Most common mistakes">
          {p.mistakes.length === 0 ? <p className="py-6 text-center text-sm text-muted">No mistakes recorded yet.</p> : (
            <div className="space-y-2">
              {p.mistakes.map((m) => (
                <div key={m.code} className="flex items-center gap-3 text-sm">
                  <span className="flex-1">{m.label}</span>
                  <div className="h-1.5 w-32 overflow-hidden rounded-full bg-line"><div className="h-full bg-down" style={{ width: `${(m.count / p.mistakes[0].count) * 100}%` }} /></div>
                  <span className="num w-6 text-right text-muted">{m.count}</span>
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>

      <Card title="Achievements">
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
          {p.achievements.map((a) => {
            const Ico = ICONS[a.icon] ?? Star;
            return (
              <div key={a.code} title={a.description} className={cx("rounded-xl border p-3", a.earned ? "border-warn/40 bg-warn/5" : "border-line opacity-50")}>
                <Ico size={18} className={a.earned ? "text-warn" : "text-faint"} />
                <div className="mt-2 text-sm font-medium">{a.name}</div>
                <div className="mt-0.5 text-xs text-muted">{a.description}</div>
                <div className="num mt-1 text-[10px] text-faint">+{a.xp_reward} XP{a.earned_at ? ` · ${timeAgo(a.earned_at)}` : ""}</div>
              </div>
            );
          })}
        </div>
      </Card>

      <Card title="Recent challenges">
        {p.recent.length === 0 ? <p className="py-6 text-center text-sm text-muted">No completed challenges yet.</p> : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-xs uppercase tracking-wider text-faint">
                <tr><th className="pb-2 text-left">When</th><th className="pb-2 text-left">Mode</th><th className="pb-2 text-left">Chart</th><th className="pb-2 text-left">Regime</th><th className="pb-2 text-right">Dir.</th><th className="pb-2 text-right">XP</th><th className="pb-2 text-right">Score</th></tr>
              </thead>
              <tbody>
                {p.recent.map((r) => (
                  <tr key={r.attempt_id} className="border-t border-line hover:bg-panel-2">
                    <td className="py-2 text-muted">{timeAgo(r.locked_at)}</td>
                    <td className="py-2">{r.mode_name} <span className="text-faint">· {r.horizon_sessions}s</span></td>
                    <td className="num py-2">{r.symbol ?? <span className="text-faint">hidden</span>}</td>
                    <td className="py-2 text-muted">{r.regime_name}</td>
                    <td className="py-2 text-right">{r.direction_correct ? <Check size={14} className="ml-auto text-up" /> : <X size={14} className="ml-auto text-down" />}</td>
                    <td className="num py-2 text-right text-muted">+{r.xp}</td>
                    <td className="num py-2 text-right"><Link href={`/results/${r.attempt_id}`} style={{ color: scoreColor(r.score) }} className="font-semibold hover:underline">{r.score.toFixed(1)}</Link></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
