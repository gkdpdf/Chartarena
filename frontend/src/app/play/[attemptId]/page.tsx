"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { ChevronRight, EyeOff, FlaskConical, Lock, Sparkles, Timer, Trophy } from "lucide-react";
import dynamic from "next/dynamic";
import { api } from "@/lib/api";
import { useAuth, useRequireAuth } from "@/lib/auth";
import { useTheme } from "@/lib/theme";
import type { Candle, Challenge, Result, ThesisDraft, TradePlan } from "@/lib/types";
import { useStrategyOptions } from "@/lib/options";
import { fmtPrice, fmtSigned, scoreColor } from "@/lib/format";
import { Button, Card, ErrorBox, Pill, ScoreRing, Spinner, SyntheticBadge, cx } from "@/components/ui";
import { Toolbar } from "@/components/chart/Toolbar";
import { coverage, type PredPoint } from "@/components/chart/prediction";
import { normalizeAnnotations, type Annotations, type ChartHandle, type IndicatorToggles, type Mark, type Tool } from "@/components/chart/PredictionChart";
import { EMPTY_THESIS, LevelsList, SnapshotGrid, ThesisForm, TradeForm, thesisFilled, tradeError } from "@/components/thesis/ThesisPanel";

type Tab = "forecast" | "thesis" | "trade" | "levels";

const PredictionChart = dynamic(() => import("@/components/chart/PredictionChart"), { ssr: false, loading: () => <Spinner label="Loading chart…" /> });

type Phase = "loading" | "predict" | "locking" | "revealing" | "done" | "error";
const DEFAULT_IND: IndicatorToggles = { ema20: true, ema50: false, ema200: false, rsi: true, vwap: false, volume: true };

function useLocal<T>(key: string, initial: T): [T, (v: T) => void] {
  const [v, setV] = useState<T>(initial);
  useEffect(() => {
    try {
      const raw = window.localStorage.getItem(key);
      if (raw) setV(JSON.parse(raw));
    } catch {}
  }, [key]);
  const set = useCallback((nv: T) => {
    setV(nv);
    try { window.localStorage.setItem(key, JSON.stringify(nv)); } catch {}
  }, [key]);
  return [v, set];
}

export default function Workspace() {
  const user = useRequireAuth();
  const { refresh } = useAuth();
  const { attemptId } = useParams<{ attemptId: string }>();
  const router = useRouter();
  const { theme } = useTheme();
  const [ch, setCh] = useState<Challenge | null>(null);
  const [phase, setPhase] = useState<Phase>("loading");
  const [error, setError] = useState<string | null>(null);
  const [tool, setTool] = useState<Tool>("draw");
  const [points, setPointsState] = useState<PredPoint[]>([]);
  const undoStack = useRef<PredPoint[][]>([]);
  const redoStack = useRef<PredPoint[][]>([]);
  const [, setHistoryVersion] = useState(0);
  const committed = useRef<PredPoint[]>([]);
  const [annRaw, setAnnotations] = useLocal<Annotations>(`ca.ann.${attemptId}`, { levels: [], trendlines: [] });
  const [thesis, setThesis] = useLocal<ThesisDraft>(`ca.thesis.${attemptId}`, EMPTY_THESIS);
  const [trade, setTrade] = useLocal<TradePlan | null>(`ca.trade.${attemptId}`, null);
  const [tab, setTab] = useState<Tab>("forecast");
  const options = useStrategyOptions();
  const [indicators, setIndicators] = useLocal<IndicatorToggles>("ca.indicators", DEFAULT_IND);
  const [revealed, setRevealed] = useState<Candle[]>([]);
  const [result, setResult] = useState<Result | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [regimeGuess, setRegimeGuess] = useState<string>("");
  const [fullscreen, setFullscreen] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const chartApi = useRef<ChartHandle | null>(null);
  const annotations = useMemo(() => normalizeAnnotations(annRaw, ch?.anchor.close ?? 0), [annRaw, ch]);
  const stage = useRef<HTMLDivElement>(null);
  const draftKey = `ca.draft.${attemptId}`;

  // Load attempt
  useEffect(() => {
    if (!user) return;
    let cancelled = false;
    (async () => {
      try {
        const c = await api<Challenge>(`/game/attempts/${attemptId}`);
        if (cancelled) return;
        setCh(c);
        if (c.status === "scored") {
          const r = await api<Result>(`/game/attempts/${attemptId}/result`);
          if (cancelled) return;
          setResult(r);
          setRevealed(r.future_candles);
          const slotOf = new Map(c.future_slots.map((t, i) => [t, i]));
          setPointsState(r.prediction.map((p) => ({ slot: slotOf.get(p.time) ?? 0, price: p.price })));
          setTool("pan");
          setPhase("done");
        } else if (c.status === "abandoned") {
          setError("This attempt was abandoned when you started another game. Locked predictions are final, and unlocked ones expire when you move on.");
          setPhase("error");
        } else {
          try {
            const draft = JSON.parse(window.localStorage.getItem(draftKey) ?? "[]") as PredPoint[];
            if (Array.isArray(draft) && draft.every((p) => p.slot < c.future_slots.length)) {
              setPointsState(draft);
              committed.current = draft;
            }
          } catch {}
          setPhase("predict");
        }
      } catch (e: any) {
        if (!cancelled) {
          setError(e.message);
          setPhase("error");
        }
      }
    })();
    return () => { cancelled = true; };
  }, [user, attemptId, draftKey]);

  // Timer
  useEffect(() => {
    if (!ch || phase !== "predict") return;
    const start = new Date(ch.started_at).getTime();
    const id = setInterval(() => setElapsed(Math.floor((Date.now() - start) / 1000)), 1000);
    return () => clearInterval(id);
  }, [ch, phase]);

  const persist = useCallback((pts: PredPoint[]) => {
    try { window.localStorage.setItem(draftKey, JSON.stringify(pts)); } catch {}
  }, [draftKey]);

  const onPointsChange = useCallback((pts: PredPoint[], commit: boolean) => {
    setPointsState(pts);
    if (commit) {
      undoStack.current = [...undoStack.current.slice(-99), committed.current];
      redoStack.current = [];
      committed.current = pts;
      setHistoryVersion((v) => v + 1);
      persist(pts);
    }
  }, [persist]);

  const restore = useCallback((from: React.RefObject<PredPoint[][]>, to: React.RefObject<PredPoint[][]>) => {
    const target = from.current.pop();
    if (!target) return;
    to.current.push(committed.current);
    committed.current = target;
    setPointsState(target);
    setHistoryVersion((v) => v + 1);
    persist(target);
  }, [persist]);
  const doUndo = useCallback(() => restore(undoStack, redoStack), [restore]);
  const doRedo = useCallback(() => restore(redoStack, undoStack), [restore]);

  const doReset = useCallback(() => {
    if (!committed.current.length) return;
    onPointsChange([], true);
  }, [onPointsChange]);

  const locked = phase !== "predict";

  // Keyboard shortcuts
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (["SELECT", "INPUT", "TEXTAREA"].includes((e.target as HTMLElement)?.tagName)) return;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
        e.preventDefault();
        if (locked) return;
        if (e.shiftKey) doRedo(); else doUndo();
        return;
      }
      const map: Record<string, Tool> = { v: "pan", d: "draw", e: "edit", x: "erase", h: "level", q: "liquidity", t: "trend" };
      const t = map[e.key.toLowerCase()];
      if (t && !e.ctrlKey && !e.metaKey && !(locked && (t === "draw" || t === "edit"))) setTool(t);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [doUndo, doRedo, locked]);

  // Fullscreen
  useEffect(() => {
    const on = () => setFullscreen(document.fullscreenElement === stage.current);
    document.addEventListener("fullscreenchange", on);
    return () => document.removeEventListener("fullscreenchange", on);
  }, []);
  const toggleFullscreen = () => {
    if (document.fullscreenElement) document.exitFullscreen();
    else stage.current?.requestFullscreen?.();
  };

  const cov = ch ? coverage(points, ch.future_slots.length) : 0;
  const endPrice = points.length ? points[points.length - 1].price : null;

  const tradeErr = ch ? tradeError(trade, ch.price_bounds) : null;

  const marks: Mark[] = useMemo(() => {
    const ev = result?.thesis?.evaluation;
    if (!ev) return [];
    const out: Mark[] = [];
    for (const lv of ev.levels) if (lv.touch_time) out.push({ time: lv.touch_time, price: lv.price, color: lv.outcome === "reversed" ? "#22c55e" : lv.outcome === "broke" ? "#ef4444" : "#f5b341" });
    const tr = ev.trade;
    if (tr?.filled && tr.fill_time) out.push({ time: tr.fill_time, price: tr.fill_price!, color: "#3b82f6", label: "IN" });
    if (tr?.filled && tr.exit_time) out.push({ time: tr.exit_time, price: tr.exit_price!, color: tr.exit_reason === "target" ? "#22c55e" : tr.exit_reason === "stop" ? "#ef4444" : "#8c95a8", label: "OUT" });
    return out;
  }, [result]);

  async function lockPrediction() {
    if (!ch) return;
    if (tradeErr) {
      setConfirm(false);
      setTab("trade");
      setError(`Trade plan: ${tradeErr}`);
      return;
    }
    setConfirm(false);
    setPhase("locking");
    setTool("pan");
    try {
      const body = {
        points: points.map((p) => ({ time: ch.future_slots[p.slot], price: Number(p.price.toFixed(2)) })),
        regime_guess: regimeGuess || null,
        thesis: thesisFilled(thesis) ? { ...thesis, notes: thesis.notes.trim() || null } : null,
        levels: annotations.levels,
        trade,
      };
      const r = await api<Result>(`/game/attempts/${attemptId}/lock`, { method: "POST", json: body });
      for (const k of [draftKey, `ca.thesis.${attemptId}`, `ca.trade.${attemptId}`]) window.localStorage.removeItem(k);
      setResult(r);
      setPhase("revealing");
      refresh();
      // Animated replay of the actual future candles
      const all = r.future_candles;
      const per = Math.max(1, Math.round(all.length / 90));
      let n = 0;
      const id = setInterval(() => {
        n = Math.min(all.length, n + per);
        setRevealed(all.slice(0, n));
        if (n >= all.length) {
          clearInterval(id);
          setPhase("done");
        }
      }, 28);
    } catch (e: any) {
      setError(e.message);
      setPhase(e.status === 409 ? "error" : "predict");
    }
  }

  async function playAgain() {
    if (!ch) return;
    try {
      const mode = ch.mode === "daily" ? "quick" : ch.mode;
      const next = await api<Challenge>("/game/start", { method: "POST", json: { mode, horizon: ch.mode === "quick" || ch.mode === "daily" ? undefined : ch.horizon_sessions, blind: ch.blind } });
      router.push(`/play/${next.attempt_id}`);
    } catch (e: any) {
      setError(e.message);
    }
  }

  const header = useMemo(() => {
    if (!ch) return null;
    const ident = ch.instrument;
    return (
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-semibold">{ch.mode_name}</span>
        <ChevronRight size={14} className="text-faint" />
        {ident ? (
          <span className="num">{ident.symbol} <span className="text-muted">· {ident.name}</span></span>
        ) : (
          <span className="flex items-center gap-1 text-muted"><EyeOff size={14} /> Blind chart{ch.is_daily && result ? ` · revealed after ${ch.daily_day}` : ""}</span>
        )}
        <Pill>{ch.visible_sessions} sessions visible</Pill>
        <Pill>Predict {ch.horizon_sessions} session{ch.horizon_sessions > 1 ? "s" : ""} · 5m</Pill>
        {ch.blind && <Pill>Prices rebased to 10,000</Pill>}
        {ch.is_synthetic && <SyntheticBadge />}
      </div>
    );
  }, [ch, result]);

  if (!user || phase === "loading") return <Spinner label="Loading challenge…" />;
  if (phase === "error" || !ch) {
    return (
      <div className="mx-auto max-w-xl space-y-4 px-4 py-16">
        <ErrorBox message={error ?? "Something went wrong"} />
        <div className="flex gap-2">
          {result ? <Link href={`/results/${attemptId}`} className="text-accent">View results</Link> : null}
          <Link href="/play" className="text-accent">Back to game modes</Link>
        </div>
      </div>
    );
  }

  const changePct = endPrice !== null ? ((endPrice - ch.anchor.close) / ch.anchor.close) * 100 : null;

  return (
    <div className="mx-auto flex max-w-[1600px] flex-col gap-3 px-3 py-3 lg:h-[calc(100vh-3.5rem)]">
      <div className="flex flex-wrap items-center justify-between gap-2">
        {header}
        {phase === "predict" && (
          <span className="num flex items-center gap-1 text-xs text-muted"><Timer size={13} /> {Math.floor(elapsed / 60)}:{String(elapsed % 60).padStart(2, "0")}</span>
        )}
      </div>

      <div className="flex min-h-0 flex-1 flex-col gap-3 lg:flex-row">
        <div className="order-2 lg:order-1">
          <Toolbar
            tool={tool} setTool={setTool} locked={locked}
            canUndo={undoStack.current.length > 0} canRedo={redoStack.current.length > 0} onUndo={doUndo} onRedo={doRedo} onReset={doReset}
            indicators={indicators} setIndicators={setIndicators} hasVolume={ch.has_volume}
            onFocus={() => chartApi.current?.focusPrediction()} fullscreen={fullscreen} onFullscreen={toggleFullscreen}
          />
        </div>

        <div ref={stage} className="relative order-1 h-[58vh] min-h-[340px] flex-none overflow-hidden lg:min-h-0 lg:flex-1 rounded-xl border border-line bg-panel lg:order-2 lg:h-auto">
          <PredictionChart
            challenge={ch} revealed={revealed} points={points} onPointsChange={onPointsChange} tool={tool} locked={locked}
            annotations={result?.thesis ? { levels: result.thesis.levels, trendlines: annotations.trendlines } : annotations}
            onAnnotationsChange={setAnnotations} indicators={indicators} theme={theme} apiRef={chartApi}
            trade={result?.thesis ? result.thesis.trade : trade && !tradeErr ? trade : null} marks={marks}
          />
          {phase === "predict" && points.length === 0 && (
            <div className="pointer-events-none absolute right-[8%] top-1/2 -translate-y-1/2 animate-pulse-line rounded-lg border border-accent/40 bg-bg/70 px-4 py-3 text-sm text-accent backdrop-blur">
              {tool === "draw" ? "Draw your forecast in the shaded zone →" : "Select the pencil (D) to draw your forecast"}
            </div>
          )}
        </div>

        <aside className="order-3 flex w-full shrink-0 flex-col gap-3 lg:w-[300px] lg:overflow-y-auto">
          {phase === "predict" || phase === "locking" ? (
            <>
              <div className="grid grid-cols-4 gap-1 rounded-xl border border-line bg-panel p-1 text-xs">
                {([["forecast", "Forecast", points.length ? "✓" : ""], ["thesis", "Thesis", thesisFilled(thesis) ? "✓" : ""],
                  ["trade", "Trade", trade ? (tradeErr ? "!" : "✓") : ""], ["levels", "Levels", annotations.levels.length ? String(annotations.levels.length) : ""]] as [Tab, string, string][]).map(([k, label, badge]) => (
                  <button key={k} type="button" onClick={() => setTab(k)}
                    className={`relative h-8 rounded-lg transition ${tab === k ? "bg-accent text-white" : "text-muted hover:text-text"}`}>
                    {label}{badge && <span className={`ml-1 ${tab === k ? "text-white/80" : badge === "!" ? "text-warn" : "text-up"}`}>{badge}</span>}
                  </button>
                ))}
              </div>
              {tab === "thesis" && (
                <Card title={<span className="flex items-center gap-2"><FlaskConical size={14} className="text-violet" /> Your thesis</span>}>
                  <ThesisForm value={thesis} onChange={setThesis} options={options} snap={ch.snapshot} disabled={locked} />
                </Card>
              )}
              {tab === "trade" && (
                <Card title="Trade plan (practice)">
                  <TradeForm trade={trade} onChange={setTrade} anchor={ch.anchor.close} atr={ch.atr} endPrice={endPrice} bounds={ch.price_bounds} disabled={locked} />
                </Card>
              )}
              {tab === "levels" && (
                <>
                  <Card title={`Levels & liquidity (${annotations.levels.length})`}>
                    <div className="mb-3 flex gap-2">
                      <Button size="sm" variant={tool === "level" ? "primary" : "outline"} className="flex-1" onClick={() => setTool("level")}>S/R level (H)</Button>
                      <Button size="sm" variant={tool === "liquidity" ? "primary" : "outline"} className="flex-1" onClick={() => setTool("liquidity")}>Liquidity (Q)</Button>
                    </div>
                    <LevelsList levels={annotations.levels} onChange={(levels) => setAnnotations({ ...annotations, levels })} disabled={locked} />
                  </Card>
                  <Card title="Market snapshot (visible data)">
                    <SnapshotGrid snap={ch.snapshot} />
                  </Card>
                </>
              )}
              {tab === "forecast" && <Card title="Your prediction">
                <dl className="space-y-2 text-sm">
                  <Row k="Last close" v={<span className="num">{fmtPrice(ch.anchor.close)}</span>} />
                  <Row k="Predicted end" v={<span className="num text-accent">{endPrice !== null ? fmtPrice(endPrice) : "—"}</span>} />
                  <Row k="Expected move" v={changePct !== null ? (
                    <span className="num" style={{ color: changePct >= 0 ? "var(--up)" : "var(--down)" }}>{fmtSigned(endPrice! - ch.anchor.close)} ({changePct.toFixed(2)}%)</span>
                  ) : "—"} />
                  <Row k="Points" v={<span className="num">{points.length}</span>} />
                  <Row k="Horizon covered" v={<span className="num" style={{ color: cov >= 0.98 ? "var(--up)" : "var(--warn)" }}>{(cov * 100).toFixed(0)}%</span>} />
                  <Row k="Visible ATR (5m)" v={<span className="num">{fmtPrice(ch.atr)}</span>} />
                </dl>
                <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-line"><div className="h-full bg-accent transition-all" style={{ width: `${cov * 100}%` }} /></div>
              </Card>}
              {tab === "forecast" && (ch.mode === "regime" || ch.mode === "blind" || ch.mode === "swing" || ch.mode === "quick") && (
                <Card title={<span className="flex items-center gap-2"><Sparkles size={14} className="text-violet" /> Call the regime <span className="text-xs font-normal text-faint">(+15 XP)</span></span>}>
                  <select value={regimeGuess} onChange={(e) => setRegimeGuess(e.target.value)} disabled={locked}
                    className="h-10 w-full rounded-lg border border-line-2 bg-panel-2 px-3 text-sm outline-none focus:border-accent">
                    <option value="">No guess (optional)</option>
                    {Object.entries(ch.regimes).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </select>
                  <p className="mt-2 text-xs text-faint">The actual regime is classified from the hidden candles and revealed only after you lock.</p>
                </Card>
              )}
              {error && <ErrorBox message={error} />}
              <Button size="lg" className="w-full" disabled={points.length < 2 || phase === "locking"} onClick={() => setConfirm(true)}>
                <Lock size={16} /> {phase === "locking" ? "Locking…" : "Lock Prediction"}
              </Button>
              {tab === "forecast" && <p className="text-xs leading-relaxed text-faint">
                Draw with mouse, touch or stylus. Your path is stored as time/price points; redraw over any part to replace it, or use Edit to
                drag individual points. Future candles stay on the server until you lock. Record your thesis, trade plan and levels in the other tabs —
                Strategy Lab learns from them.
              </p>}
            </>
          ) : (
            <RevealPanel result={result} phase={phase} attemptId={attemptId} onPlayAgain={playAgain} isDaily={ch.is_daily} />
          )}
        </aside>
      </div>

      {confirm && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-black/60 p-4 backdrop-blur-sm" onClick={() => setConfirm(false)}>
          <div className="w-full max-w-md animate-rise rounded-2xl border border-line-2 bg-panel p-6" onClick={(e) => e.stopPropagation()}>
            <h2 className="flex items-center gap-2 text-lg font-semibold"><Lock size={18} className="text-accent" /> Lock your prediction?</h2>
            <p className="mt-2 text-sm text-muted">Once locked, your drawing is final for this round and cannot be edited or resubmitted.</p>
            {cov < 0.98 && (
              <p className="mt-3 rounded-lg border border-warn/40 bg-warn/10 px-3 py-2 text-sm text-warn">
                Your path covers only {(cov * 100).toFixed(0)}% of the prediction window. Incomplete drawings are penalised.
              </p>
            )}
            {!thesisFilled(thesis) && !trade && annotations.levels.length === 0 && (
              <p className="mt-3 rounded-lg border border-line-2 bg-panel-2 px-3 py-2 text-sm text-muted">
                No thesis, trade plan or levels recorded. They are optional, but Strategy Lab can only learn from what you record.{" "}
                <button className="text-accent underline" onClick={() => { setConfirm(false); setTab("thesis"); }}>Add a thesis</button>
              </p>
            )}
            <div className="mt-5 flex justify-end gap-2">
              <Button variant="ghost" onClick={() => setConfirm(false)}>Keep editing</Button>
              <Button onClick={lockPrediction}><Lock size={15} /> Lock &amp; reveal</Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function Row({ k, v }: { k: string; v: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-3">
      <dt className="text-muted">{k}</dt>
      <dd>{v}</dd>
    </div>
  );
}

function RevealPanel({ result, phase, attemptId, onPlayAgain, isDaily }: { result: Result | null; phase: Phase; attemptId: string; onPlayAgain: () => void; isDaily: boolean }) {
  if (!result || phase === "revealing") {
    return (
      <Card title="Revealing the market…">
        <div className="flex flex-col items-center gap-3 py-6 text-sm text-muted">
          <span className="h-8 w-8 animate-spin rounded-full border-2 border-line-2 border-t-accent" />
          Replaying the actual candles
        </div>
      </Card>
    );
  }
  const s = result.score;
  const prog = result.progress;
  return (
    <div className="flex animate-rise flex-col gap-3">
      <Card>
        <div className="flex flex-col items-center gap-2">
          <ScoreRing value={s.total} size={150} />
          <div className="text-center text-sm text-muted">
            Regime: <span className="text-text">{result.regime.name}</span>
            {result.regime_guess && (
              <span className={cx("ml-1", result.regime_guess === result.regime.code ? "text-up" : "text-down")}>
                ({result.regime_guess === result.regime.code ? "called it!" : "missed call"})
              </span>
            )}
          </div>
        </div>
        <div className="mt-4 space-y-2">
          {(["trend", "path", "close", "swing", "volatility"] as const).map((k) => (
            <div key={k} className="flex items-center gap-2 text-xs">
              <span className="w-20 capitalize text-muted">{k === "swing" ? "Turning pts" : k}</span>
              <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-line"><div className="h-full rounded-full" style={{ width: `${s.components[k]}%`, background: scoreColor(s.components[k]) }} /></div>
              <span className="num w-9 text-right">{s.components[k].toFixed(0)}</span>
            </div>
          ))}
        </div>
      </Card>
      {result.thesis?.evaluation.trade?.filled && result.thesis.evaluation.trade.r !== undefined && (
        <div className="flex items-center justify-between rounded-xl border border-line bg-panel p-3 text-sm">
          <span className="text-muted">Trade plan</span>
          <span className={cx("num font-semibold", result.thesis.evaluation.trade.r > 0 ? "text-up" : "text-down")}>
            {result.thesis.evaluation.trade.r > 0 ? "+" : ""}{result.thesis.evaluation.trade.r.toFixed(2)}R · {result.thesis.evaluation.trade.exit_reason}
          </span>
        </div>
      )}
      {result.thesis?.evaluation.bias_correct !== null && result.thesis?.evaluation.bias_correct !== undefined && (
        <div className="flex items-center justify-between rounded-xl border border-line bg-panel p-3 text-sm">
          <span className="text-muted">Bias call</span>
          <span className={result.thesis.evaluation.bias_correct ? "text-up" : "text-down"}>{result.thesis.bias} → {result.thesis.evaluation.actual_bias}</span>
        </div>
      )}
      {prog && (
        <Card>
          <div className="flex items-center justify-between text-sm">
            <span className="text-muted">XP earned</span>
            <span className="num font-semibold text-accent">+{prog.xp}</span>
          </div>
          {prog.personal_best && <div className="mt-2 flex items-center gap-2 text-sm text-up"><Trophy size={14} /> New personal best!</div>}
          {prog.rank_up && <div className="mt-2 text-sm text-violet">Rank up: {prog.rank}</div>}
          {prog.achievements.map((a) => (
            <div key={a.code} className="mt-2 rounded-lg border border-warn/40 bg-warn/10 px-3 py-2 text-xs text-warn">Achievement unlocked: <b>{a.name}</b></div>
          ))}
        </Card>
      )}
      <div className="rounded-xl border border-line bg-panel p-3 text-sm">
        <div className="text-muted">Baselines</div>
        <div className="mt-1 flex justify-between"><span>Flat price</span><span className="num">{s.baselines.flat.total.toFixed(1)}</span></div>
        <div className="flex justify-between"><span>Trend continuation</span><span className="num">{s.baselines.trend_continuation.total.toFixed(1)}</span></div>
      </div>
      <Link href={`/results/${attemptId}`} className="inline-flex h-11 items-center justify-center gap-2 rounded-lg bg-accent text-sm font-medium text-white">
        Full results dashboard <ChevronRight size={16} />
      </Link>
      <Button variant="outline" onClick={onPlayAgain}>{isDaily ? "Play a quick round" : "Next challenge"}</Button>
    </div>
  );
}
