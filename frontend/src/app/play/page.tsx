"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Calendar, CheckCircle2, ChevronRight, Compass, EyeOff, Play, TrendingUp, Zap } from "lucide-react";
import { api } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import type { Challenge, Meta } from "@/lib/types";
import { Button, ErrorBox, Pill, Spinner, SyntheticBadge, cx } from "@/components/ui";

type Daily = { day: string; available: boolean; horizon_sessions: number | null; attempt_id: string | null; status: string | null; score: number | null };

const MODE_UI: Record<string, { icon: any; blurb: string; horizons: number[]; blindToggle: boolean; symbol: boolean }> = {
  quick: { icon: Zap, blurb: "Predict the next trading session from the last 3–5 sessions of 5-minute candles.", horizons: [1], blindToggle: true, symbol: true },
  swing: { icon: TrendingUp, blurb: "Forecast the next 2–3 sessions: overnight gaps, multi-day swings and trend persistence.", horizons: [2, 3], blindToggle: true, symbol: true },
  blind: { icon: EyeOff, blurb: "No dates, no symbol, prices rebased to 10,000. You can't remember what you can't identify.", horizons: [1, 2, 3], blindToggle: false, symbol: false },
  regime: { icon: Compass, blurb: "A balanced mix of trends, ranges, breakouts, fakeouts, reversals and gaps. Call the regime for bonus XP.", horizons: [], blindToggle: true, symbol: false },
};

export default function PlayPage() {
  const user = useRequireAuth();
  const router = useRouter();
  const [meta, setMeta] = useState<Meta | null>(null);
  const [daily, setDaily] = useState<Daily | null>(null);
  const [active, setActive] = useState<{ attempt_id: string | null; mode: string | null } | null>(null);
  const [opts, setOpts] = useState<Record<string, { horizon?: number; symbol?: string; blind?: boolean }>>({ swing: { horizon: 2 }, blind: { horizon: 1 } });
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!user) return;
    api<Meta>("/meta").then(setMeta).catch((e) => setError(e.message));
    api<Daily>("/game/daily").then(setDaily).catch(() => {});
    api("/game/active").then(setActive).catch(() => {});
  }, [user]);

  async function start(mode: string) {
    setBusy(mode);
    setError(null);
    try {
      const o = opts[mode] ?? {};
      const ch = await api<Challenge>("/game/start", { method: "POST", json: { mode, horizon: o.horizon, symbol: o.symbol || undefined, blind: o.blind } });
      router.push(`/play/${ch.attempt_id}`);
    } catch (e: any) {
      setError(e.message);
      setBusy(null);
    }
  }

  const set = (mode: string, patch: object) => setOpts((p) => ({ ...p, [mode]: { ...p[mode], ...patch } }));

  if (!user || !meta) return <Spinner label="Loading game modes…" />;

  return (
    <div className="mx-auto max-w-6xl space-y-6 px-4 py-8">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">Choose your challenge</h1>
          <p className="mt-1 text-sm text-muted">{meta.challenge_count.toLocaleString()} historical windows across {meta.instruments.length} instruments · scoring engine v{meta.scoring_version}</p>
        </div>
        {meta.any_synthetic && <SyntheticBadge />}
      </div>

      {active?.attempt_id && active.mode !== "daily" && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-accent/40 bg-accent/5 px-4 py-3 text-sm">
          <span>You have an unlocked prediction in progress. Starting a new game will abandon it.</span>
          <Link href={`/play/${active.attempt_id}`} className="flex items-center gap-1 font-medium text-accent">Resume <ChevronRight size={15} /></Link>
        </div>
      )}
      {error && <ErrorBox message={error} />}

      {/* Daily challenge */}
      <div className="relative overflow-hidden rounded-2xl border border-accent/40 bg-gradient-to-br from-accent/10 via-panel to-panel p-6 glow">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <div className="flex items-center gap-2 text-xs uppercase tracking-widest text-accent"><Calendar size={14} /> Daily challenge · {daily?.day ?? "—"}</div>
            <h2 className="mt-2 text-2xl font-semibold">Same chart for everyone. One attempt.</h2>
            <p className="mt-1 max-w-xl text-sm text-muted">A blind chart predicting {daily?.horizon_sessions ?? 1} session{(daily?.horizon_sessions ?? 1) > 1 ? "s" : ""} ahead. Its identity stays hidden until the day closes, so results remain fair. Ranked on the daily leaderboard.</p>
          </div>
          {daily?.status === "scored" ? (
            <div className="flex items-center gap-3">
              <div className="text-right"><div className="text-xs text-muted">Your score</div><div className="num text-3xl font-semibold text-accent">{daily.score?.toFixed(1)}</div></div>
              <Link href={`/results/${daily.attempt_id}`} className="inline-flex h-11 items-center gap-2 rounded-lg border border-line-2 px-4 text-sm"><CheckCircle2 size={16} className="text-up" /> View result</Link>
            </div>
          ) : (
            <Button size="lg" disabled={!daily?.available || busy !== null} onClick={() => start("daily")}>
              <Play size={16} /> {daily?.status === "active" ? "Resume daily" : busy === "daily" ? "Loading…" : "Play today's chart"}
            </Button>
          )}
        </div>
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        {meta.modes.filter((m) => m.code !== "daily").map((m) => {
          const ui = MODE_UI[m.code];
          const o = opts[m.code] ?? {};
          const Icon = ui.icon;
          return (
            <div key={m.code} className="flex flex-col rounded-2xl border border-line bg-panel p-5 transition hover:border-line-2">
              <div className="flex items-center gap-3">
                <span className="grid h-10 w-10 place-items-center rounded-xl bg-accent/10 text-accent"><Icon size={19} /></span>
                <h3 className="text-lg font-semibold">{m.name}</h3>
              </div>
              <p className="mt-3 flex-1 text-sm text-muted">{ui.blurb}</p>
              <div className="mt-4 flex flex-wrap items-center gap-2">
                {ui.horizons.length > 1 && (
                  <div className="flex rounded-lg border border-line-2 p-0.5">
                    {ui.horizons.map((h) => (
                      <button key={h} onClick={() => set(m.code, { horizon: h })}
                        className={cx("rounded-md px-3 py-1 text-xs", o.horizon === h ? "bg-accent text-white" : "text-muted hover:text-text")}>{h} session{h > 1 ? "s" : ""}</button>
                    ))}
                  </div>
                )}
                {ui.horizons.length === 1 && <Pill>1 session</Pill>}
                {m.code === "regime" && <Pill>1–2 sessions</Pill>}
                {ui.symbol && (
                  <select value={o.symbol ?? ""} onChange={(e) => set(m.code, { symbol: e.target.value })}
                    className="h-8 rounded-lg border border-line-2 bg-panel-2 px-2 text-xs outline-none">
                    <option value="">Any instrument</option>
                    {meta.instruments.map((i) => <option key={i.symbol} value={i.symbol}>{i.symbol}{i.is_synthetic ? " (demo)" : ""}</option>)}
                  </select>
                )}
                {ui.blindToggle && (
                  <label className="flex cursor-pointer items-center gap-1.5 text-xs text-muted">
                    <input type="checkbox" checked={!!o.blind} onChange={(e) => set(m.code, { blind: e.target.checked })} /> Hide identity
                  </label>
                )}
              </div>
              <Button className="mt-4" variant={m.code === "quick" ? "primary" : "outline"} disabled={busy !== null} onClick={() => start(m.code)}>
                <Play size={15} /> {busy === m.code ? "Preparing chart…" : "Start"}
              </Button>
            </div>
          );
        })}
      </div>
    </div>
  );
}
