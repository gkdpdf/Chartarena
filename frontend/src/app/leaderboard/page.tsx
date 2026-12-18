"use client";

import { useEffect, useState } from "react";
import { Crown, Medal } from "lucide-react";
import { api } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import { scoreColor } from "@/lib/format";
import { Card, ErrorBox, Spinner, cx } from "@/components/ui";

type Entry = { position: number | null; user_id: string; username: string; rank: string; score: number; games: number; best: number; average: number; qualified?: boolean };
type Board = { period: string; label: string; min_games: number; entries: Entry[]; me: Entry | null; total_players: number };

const TABS = [
  { id: "daily", label: "Daily" },
  { id: "weekly", label: "Weekly" },
  { id: "monthly", label: "Monthly" },
  { id: "all", label: "All-time" },
];

export default function LeaderboardPage() {
  const user = useRequireAuth();
  const [period, setPeriod] = useState("weekly");
  const [board, setBoard] = useState<Board | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!user) return;
    setBoard(null);
    api<Board>(`/leaderboard?period=${period}`).then(setBoard).catch((e) => setError(e.message));
  }, [user, period]);

  if (!user) return <Spinner />;
  return (
    <div className="mx-auto max-w-4xl space-y-5 px-4 py-8">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">Leaderboard</h1>
          <p className="mt-1 text-sm text-muted">
            {period === "daily" ? "Today's shared blind chart. One attempt per player; ties go to the earlier lock." :
              `Ranked by average score. You need at least ${board?.min_games ?? "…"} games in the period to qualify. Each chart counts once per player.`}
          </p>
        </div>
        <div className="flex rounded-lg border border-line-2 bg-panel p-0.5">
          {TABS.map((t) => (
            <button key={t.id} onClick={() => setPeriod(t.id)} className={cx("rounded-md px-3 py-1.5 text-sm", period === t.id ? "bg-accent text-white" : "text-muted hover:text-text")}>{t.label}</button>
          ))}
        </div>
      </div>
      {error && <ErrorBox message={error} />}
      {board?.me && (
        <div className="flex items-center justify-between rounded-xl border border-accent/40 bg-accent/5 px-4 py-3 text-sm">
          <span>Your position: <b className="num">{board.me.position ? `#${board.me.position}` : "not yet qualified"}</b></span>
          <span className="num text-muted">{board.me.games} games · avg {board.me.average.toFixed(1)} · best {board.me.best.toFixed(1)}</span>
        </div>
      )}
      <Card title={`${TABS.find((t) => t.id === period)?.label} · ${board?.label ?? ""}`} action={<span className="text-xs text-muted">{board?.total_players ?? 0} players</span>}>
        {!board ? <Spinner /> : board.entries.length === 0 ? (
          <p className="py-10 text-center text-sm text-muted">No scores yet for this period. Be the first!</p>
        ) : (
          <table className="w-full text-sm">
            <thead className="text-xs uppercase tracking-wider text-faint">
              <tr><th className="pb-2 text-left">#</th><th className="pb-2 text-left">Player</th><th className="hidden pb-2 text-left sm:table-cell">Rank</th><th className="pb-2 text-right">Games</th><th className="pb-2 text-right">Best</th><th className="pb-2 text-right">{period === "daily" ? "Score" : "Average"}</th></tr>
            </thead>
            <tbody>
              {board.entries.map((e, i) => (
                <tr key={e.user_id} className={cx("border-t border-line", e.user_id === user.id && "bg-accent/5", e.qualified === false && "opacity-50")}>
                  <td className="num py-2.5">
                    {e.position === 1 ? <Crown size={16} className="text-warn" /> : e.position === 2 || e.position === 3 ? <Medal size={16} className={e.position === 2 ? "text-muted" : "text-[#cd7f32]"} /> : e.position ?? "–"}
                  </td>
                  <td className="py-2.5 font-medium">{e.username}{e.user_id === user.id && <span className="ml-1 text-xs text-accent">(you)</span>}</td>
                  <td className="hidden py-2.5 text-muted sm:table-cell">{e.rank}</td>
                  <td className="num py-2.5 text-right">{e.games}</td>
                  <td className="num py-2.5 text-right">{e.best.toFixed(1)}</td>
                  <td className="num py-2.5 text-right font-semibold" style={{ color: scoreColor(e.score) }}>{e.score.toFixed(1)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}
