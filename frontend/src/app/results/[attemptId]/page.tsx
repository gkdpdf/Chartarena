"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import dynamic from "next/dynamic";
import { useParams } from "next/navigation";
import { Check, ChevronRight, EyeOff, FlaskConical, Info, Minus, Target, TrendingUp, X } from "lucide-react";
import { API_BASE, api } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import { useTheme } from "@/lib/theme";
import type { Challenge, Result } from "@/lib/types";
import { fmtPrice, fmtSigned, scoreColor } from "@/lib/format";
import { Bar, Card, Disclaimer, ErrorBox, Pill, ScoreRing, Spinner, Stat, SyntheticBadge, cx } from "@/components/ui";
import type { ChartHandle, Mark, Overlay } from "@/components/chart/PredictionChart";
import { ThesisReview } from "@/components/thesis/ThesisPanel";
import { useStrategyOptions } from "@/lib/options";
import type { PredPoint } from "@/components/chart/prediction";

const PredictionChart = dynamic(() => import("@/components/chart/PredictionChart"), { ssr: false, loading: () => <Spinner label="Loading chart…" /> });

const COMPONENT_INFO: { key: "trend" | "path" | "close" | "swing" | "volatility"; label: string; desc: string }[] = [
  { key: "trend", label: "Trend accuracy", desc: "Overall direction plus direction over 1-hour, 2-hour and session sub-intervals, weighted by move size." },
  { key: "path", label: "Price path accuracy", desc: "Bar-by-bar distance to actual closes, normalised by visible ATR × √bars ahead, plus shape correlation." },
  { key: "close", label: "Final price accuracy", desc: "Distance between your final price and the actual close of the window." },
  { key: "swing", label: "Turning point accuracy", desc: "Level and timing of the swing high/low, and matching of significant reversals (zig-zag pivots)." },
  { key: "volatility", label: "Volatility accuracy", desc: "Predicted trading range and 30-minute realised volatility versus actual (log-ratio)." },
];

const DIR = (d: number) => (d > 0 ? "Up" : d < 0 ? "Down" : "Flat");

export default function ResultsPage() {
  const user = useRequireAuth();
  const { attemptId } = useParams<{ attemptId: string }>();
  const { theme } = useTheme();
  const [ch, setCh] = useState<Challenge | null>(null);
  const [res, setRes] = useState<Result | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showFlat, setShowFlat] = useState(false);
  const [showTrend, setShowTrend] = useState(false);
  const chartApi = useRef<ChartHandle | null>(null);
  const options = useStrategyOptions();

  useEffect(() => {
    if (!user) return;
    Promise.all([api<Challenge>(`/game/attempts/${attemptId}`), api<Result>(`/game/attempts/${attemptId}/result`)])
      .then(([c, r]) => { setCh(c); setRes(r); })
      .catch((e) => setError(e.message));
  }, [user, attemptId]);

  const points: PredPoint[] = useMemo(() => {
    if (!ch || !res) return [];
    const slotOf = new Map(ch.future_slots.map((t, i) => [t, i]));
    return res.prediction.map((p) => ({ slot: slotOf.get(p.time) ?? 0, price: p.price }));
  }, [ch, res]);

  const overlays: Overlay[] = useMemo(() => {
    if (!res) return [];
    const o: Overlay[] = [];
    if (showFlat) o.push({ key: "flat", label: "Flat", color: "#8c95a8", data: res.baseline_series.flat });
    if (showTrend) o.push({ key: "trend", label: "Trend cont.", color: "#f5b341", data: res.baseline_series.trend_continuation });
    return o;
  }, [res, showFlat, showTrend]);

  const marks: Mark[] = useMemo(() => {
    const ev = res?.thesis?.evaluation;
    if (!ev) return [];
    const out: Mark[] = [];
    for (const lv of ev.levels) if (lv.touch_time) out.push({ time: lv.touch_time, price: lv.price, color: lv.outcome === "reversed" ? "#22c55e" : lv.outcome === "broke" ? "#ef4444" : "#f5b341" });
    const tr = ev.trade;
    if (tr?.filled && tr.fill_time) out.push({ time: tr.fill_time, price: tr.fill_price!, color: "#3b82f6", label: "IN" });
    if (tr?.filled && tr.exit_time) out.push({ time: tr.exit_time, price: tr.exit_price!, color: tr.exit_reason === "target" ? "#22c55e" : tr.exit_reason === "stop" ? "#ef4444" : "#8c95a8", label: "OUT" });
    return out;
  }, [res]);

  if (error) return <div className="mx-auto max-w-xl px-4 py-16"><ErrorBox message={error} /><Link className="mt-4 block text-accent" href={`/play/${attemptId}`}>Back to the challenge</Link></div>;
  if (!user || !ch || !res) return <Spinner label="Loading results…" />;

  const s = res.score;
  const m = s.metrics;
  const atr = m.atr as number;

  return (
    <div className="mx-auto max-w-[1400px] space-y-4 px-4 py-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2 text-sm text-muted">
            <span>{res.mode_name}</span><ChevronRight size={14} />
            {res.instrument ? <span className="num text-text">{res.instrument.symbol} · {res.instrument.anchor_date} → {res.instrument.future_dates.join(", ")}</span>
              : <span className="flex items-center gap-1"><EyeOff size={14} /> Identity hidden{res.identity_hidden_until ? ` until the ${res.identity_hidden_until} daily challenge closes` : ""}</span>}
            {res.is_synthetic && <SyntheticBadge />}
          </div>
          <h1 className="mt-1 text-2xl font-semibold">Prediction results</h1>
        </div>
        <div className="flex gap-2">
          <Link href="/play" className="inline-flex h-10 items-center rounded-lg bg-accent px-4 text-sm font-medium text-white">Play again</Link>
          <Link href="/profile" className="inline-flex h-10 items-center rounded-lg border border-line-2 px-4 text-sm">My analytics</Link>
        </div>
      </div>

      <div className="grid gap-4 lg:grid-cols-[320px_1fr]">
        <Card>
          <div className="flex flex-col items-center gap-3">
            <ScoreRing value={s.total} size={170} />
            <div className="flex flex-wrap justify-center gap-2">
              <Pill>{res.regime.name}</Pill>
              <Pill>{res.horizon_sessions} session{res.horizon_sessions > 1 ? "s" : ""}</Pill>
              <Pill>Engine v{s.version}</Pill>
            </div>
            {res.regime_guess && (
              <div className={cx("text-sm", res.regime_guess === res.regime.code ? "text-up" : "text-down")}>
                Your regime call: {res.regime_guess.replace(/_/g, " ")} {res.regime_guess === res.regime.code ? "✓" : "✗"}
              </div>
            )}
          </div>
          <div className="mt-5 space-y-3">
            {COMPONENT_INFO.map((c) => (
              <div key={c.key} title={c.desc}>
                <div className="mb-1 flex justify-between text-xs">
                  <span className="text-muted">{c.label} <span className="text-faint">· {s.weights[c.key]}%</span></span>
                  <span className="num" style={{ color: scoreColor(s.components[c.key]) }}>{s.components[c.key].toFixed(1)}</span>
                </div>
                <Bar value={s.components[c.key]} />
              </div>
            ))}
          </div>
          <div className="mt-4 space-y-1 border-t border-line pt-3 text-xs text-muted">
            <div className="flex justify-between"><span>Weighted raw score</span><span className="num">{s.raw_total.toFixed(1)}</span></div>
            <div className="flex justify-between"><span>Coverage multiplier</span><span className="num">×{s.multipliers.coverage.toFixed(3)}</span></div>
            <div className="flex justify-between"><span>Erratic-path multiplier</span><span className="num">×{s.multipliers.erratic.toFixed(3)}</span></div>
          </div>
        </Card>

        <div className="flex flex-col gap-3">
          <div className="relative h-[460px] overflow-hidden rounded-xl border border-line bg-panel">
            <PredictionChart challenge={ch} revealed={res.future_candles} points={points} tool="pan" locked annotations={{ levels: res.thesis?.levels ?? [], trendlines: [] }} trade={res.thesis?.trade ?? null} marks={marks}
              indicators={{ ema20: false, ema50: false, ema200: false, rsi: false, vwap: false, volume: ch.has_volume }} overlays={overlays} theme={theme} apiRef={chartApi} />
          </div>
          <div className="flex flex-wrap items-center gap-4 text-xs text-muted">
            <span className="flex items-center gap-1"><span className="h-0.5 w-5 rounded bg-accent" /> Your prediction</span>
            <label className="flex cursor-pointer items-center gap-1"><input type="checkbox" checked={showFlat} onChange={(e) => setShowFlat(e.target.checked)} /> Flat baseline</label>
            <label className="flex cursor-pointer items-center gap-1"><input type="checkbox" checked={showTrend} onChange={(e) => setShowTrend(e.target.checked)} /> Trend-continuation baseline</label>
            <button className="ml-auto flex items-center gap-1 hover:text-text" onClick={() => chartApi.current?.focusPrediction()}><Target size={13} /> Focus</button>
          </div>
        </div>
      </div>

      {res.thesis && (
        <Card title={<span className="flex items-center gap-2"><FlaskConical size={14} className="text-violet" /> Thesis review</span>}
          action={<Link href="/lab" className="text-xs text-accent">Open Strategy Lab →</Link>}>
          <ThesisReview thesis={res.thesis} options={options} />
        </Card>
      )}

      <Card title="Performance explanation">
        <ul className="space-y-2">
          {res.explanations.map((e, i) => (
            <li key={i} className="flex items-start gap-2 text-sm">
              <span className={cx("mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-full",
                e.kind === "positive" ? "bg-up/15 text-up" : e.kind === "negative" ? "bg-down/15 text-down" : e.kind === "mixed" ? "bg-warn/15 text-warn" : "bg-line text-muted")}>
                {e.kind === "positive" ? <Check size={12} /> : e.kind === "negative" ? <X size={12} /> : e.kind === "mixed" ? <TrendingUp size={12} /> : <Minus size={12} />}
              </span>
              {e.text}
            </li>
          ))}
        </ul>
        <p className="mt-3 flex items-center gap-1 text-xs text-faint"><Info size={12} /> Every statement above is generated by fixed rules from the calculated metrics, not by AI commentary.</p>
      </Card>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Predicted close" value={fmtPrice(m.predicted_close)} sub={`Actual ${fmtPrice(m.actual_close)} · error ${fmtPrice(m.close_error)} (${m.close_error_atr.toFixed(1)} ATR)`} accent="var(--accent)" />
        <Stat label="Max deviation" value={fmtPrice(m.max_deviation)} sub={`${m.max_deviation_atr.toFixed(1)} × ATR · mean abs error ${fmtPrice(m.mean_abs_error)}`} />
        <Stat label="Predicted high" value={fmtPrice(m.predicted_high)} sub={`Actual high ${fmtPrice(m.actual_high)} (close high ${fmtPrice(m.actual_close_high)})`} />
        <Stat label="Predicted low" value={fmtPrice(m.predicted_low)} sub={`Actual low ${fmtPrice(m.actual_low)} (close low ${fmtPrice(m.actual_close_low)})`} />
        <Stat label="Move" value={fmtSigned(m.predicted_change)} sub={`Actual ${fmtSigned(m.actual_change)} · ${DIR(m.predicted_direction)} vs ${DIR(m.actual_direction)}`}
          accent={m.direction_correct ? "var(--up)" : "var(--down)"} />
        <Stat label="Range" value={fmtPrice(m.predicted_range)} sub={`Actual ${fmtPrice(m.actual_range)} · ratio ${m.range_ratio.toFixed(2)}×`} />
        <Stat label="Turning points" value={`${m.predicted_pivots.length} / ${m.actual_pivots.length}`} sub="Your pivots vs actual pivots" />
        <Stat label="Coverage" value={`${(m.coverage * 100).toFixed(0)}%`} sub={`ATR scale ${fmtPrice(atr)} (visible data only)`} />
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Performance versus baselines">
          <div className="space-y-3">
            {[{ k: "you", label: "Your prediction", v: s.total, color: "var(--accent)" },
              { k: "flat", label: "Flat price (no change)", v: s.baselines.flat.total, color: "#8c95a8" },
              { k: "trend", label: "Historical trend continuation", v: s.baselines.trend_continuation.total, color: "#f5b341" }].map((b) => (
              <div key={b.k}>
                <div className="mb-1 flex justify-between text-sm"><span className="text-muted">{b.label}</span><span className="num">{b.v.toFixed(1)}</span></div>
                <Bar value={b.v} color={b.color} />
              </div>
            ))}
          </div>
          <p className="mt-3 text-sm text-muted">
            {s.beats.flat && s.beats.trend_continuation ? "You outperformed both naive strategies." :
              s.beats.flat ? "You beat the flat baseline but not trend continuation." :
                s.beats.trend_continuation ? "You beat trend continuation but not the flat baseline." : "Both naive baselines scored higher this round."}
          </p>
        </Card>

        <Card title="Session-by-session accuracy">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-xs uppercase tracking-wider text-faint">
                <tr><th className="pb-2 text-left">Session</th><th className="pb-2 text-right">Score</th><th className="pb-2 text-right">Direction</th><th className="pb-2 text-right">Pred. Δ</th><th className="pb-2 text-right">Actual Δ</th><th className="pb-2 text-right">Pred./Actual close</th></tr>
              </thead>
              <tbody className="num">
                {s.sessions.map((x) => (
                  <tr key={x.session} className="border-t border-line">
                    <td className="py-2">#{x.session}</td>
                    <td className="py-2 text-right" style={{ color: scoreColor(x.score) }}>{x.score.toFixed(1)}</td>
                    <td className="py-2 text-right">{DIR(x.predicted_direction)} / {DIR(x.actual_direction)}</td>
                    <td className="py-2 text-right">{fmtSigned(x.predicted_change)}</td>
                    <td className="py-2 text-right">{fmtSigned(x.actual_change)}</td>
                    <td className="py-2 text-right">{fmtPrice(x.predicted_close)} / {fmtPrice(x.actual_close)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      </div>

      {res.mistakes.length > 0 && (
        <Card title="Tagged mistakes (feeds your analytics)">
          <div className="flex flex-wrap gap-2">{res.mistakes.map((x) => <Pill key={x.code} className="border-down/30 text-down">{x.label}</Pill>)}</div>
        </Card>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-faint">
        <span className="num">Scoring engine v{s.version} · config {s.config_hash.slice(0, 12)}… · <a className="underline" href={`${API_BASE}/scoring/config`} target="_blank">view parameters</a></span>
      </div>
      <Disclaimer />
    </div>
  );
}
