"use client";

import { useState } from "react";
import { Check, Plus, Trash2, Wand2, X } from "lucide-react";
import type { Level, LevelEval, LevelKind, Snapshot, StrategyOptions, ThesisDraft, ThesisResult, TradePlan } from "@/lib/types";
import { fmtPrice } from "@/lib/format";
import { Button, Pill, cx } from "../ui";
import { LEVEL_STYLE } from "../chart/PredictionChart";

export const EMPTY_THESIS: ThesisDraft = { bias: null, setup: null, signals: [], confidence: null, tags: [], notes: "" };

export function thesisFilled(t: ThesisDraft): boolean {
  return Boolean(t.bias || t.setup || t.signals.length || t.confidence || t.tags.length || t.notes.trim());
}

const input = "h-9 w-full rounded-lg border border-line-2 bg-panel-2 px-2.5 text-sm outline-none focus:border-accent disabled:opacity-60";
const fmtNum = (v: number | null | undefined, d = 2) => (v === null || v === undefined ? "—" : v.toFixed(d));

// ------------------------------------------------------------------ snapshot

export function SnapshotGrid({ snap }: { snap: Snapshot }) {
  const items: [string, string][] = [
    ["RSI 14", fmtNum(snap.rsi14, 1)],
    ["EMA stack", snap.ema_stack === 1 ? "Bull" : snap.ema_stack === -1 ? "Bear" : "Mixed"],
    ["vs EMA 200", snap.above_ema200 === null || snap.above_ema200 === undefined ? "—" : snap.above_ema200 ? "Above" : "Below"],
    ["Last gap", `${fmtNum(snap.gap_atr, 1)} ATR`],
    ["Last session", `${fmtNum(snap.last_session_change_atr, 1)} ATR`],
    ["Last hour", `${fmtNum(snap.last_hour_change_atr, 1)} ATR`],
    ["Range ratio", `${fmtNum(snap.session_range_ratio, 2)}×`],
    ["Range pos.", `${Math.round((snap.range_position ?? 0) * 100)}%`],
    ["To visible high", `${fmtNum(snap.dist_high_atr, 1)} ATR`],
    ["To visible low", `${fmtNum(snap.dist_low_atr, 1)} ATR`],
  ];
  if (snap.vwap_dist_atr !== null && snap.vwap_dist_atr !== undefined) items.push(["vs VWAP", `${fmtNum(snap.vwap_dist_atr, 1)} ATR`]);
  return (
    <dl className="grid grid-cols-2 gap-x-3 gap-y-1.5 text-xs">
      {items.map(([k, v]) => (
        <div key={k} className="flex justify-between gap-2">
          <dt className="text-faint">{k}</dt>
          <dd className="num text-text">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

// ------------------------------------------------------------------ thesis checklist

export function ThesisForm({ value, onChange, options, snap, disabled }: {
  value: ThesisDraft; onChange: (t: ThesisDraft) => void; options: StrategyOptions | null; snap: Snapshot; disabled?: boolean;
}) {
  const [tag, setTag] = useState("");
  const [showAll, setShowAll] = useState(false);
  if (!options) return <p className="text-xs text-faint">Loading checklist…</p>;
  const set = (patch: Partial<ThesisDraft>) => onChange({ ...value, ...patch });
  const toggleSignal = (code: string) =>
    set({ signals: value.signals.includes(code) ? value.signals.filter((s) => s !== code) : [...value.signals, code] });
  const addTag = (raw: string) => {
    const t = raw.trim().toLowerCase().replace(/[^\p{L}\p{N}_\- ]/gu, "").slice(0, 24);
    if (t && !value.tags.includes(t) && value.tags.length < 10) set({ tags: [...value.tags, t] });
    setTag("");
  };
  const auto = new Set(snap.auto_signals ?? []);
  const signals = showAll ? options.signals : options.signals.filter((s) => !s.auto || auto.has(s.code) || value.signals.includes(s.code));

  return (
    <div className="space-y-4">
      <div>
        <Label>Bias</Label>
        <div className="grid grid-cols-3 gap-1.5">
          {Object.entries(options.biases).map(([k, v]) => (
            <button key={k} type="button" disabled={disabled} onClick={() => set({ bias: value.bias === k ? null : k })}
              className={cx("h-9 rounded-lg border text-sm transition",
                value.bias === k
                  ? k === "bullish" ? "border-up bg-up/15 text-up" : k === "bearish" ? "border-down bg-down/15 text-down" : "border-warn bg-warn/15 text-warn"
                  : "border-line-2 text-muted hover:text-text")}>
              {v}
            </button>
          ))}
        </div>
      </div>

      <div>
        <Label>Setup</Label>
        <select className={input} value={value.setup ?? ""} disabled={disabled} onChange={(e) => set({ setup: e.target.value || null })}>
          <option value="">Choose a setup…</option>
          {Object.entries(options.setups).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </div>

      <div>
        <div className="flex items-center justify-between">
          <Label>What you see</Label>
          <button type="button" className="text-[11px] text-accent" onClick={() => setShowAll(!showAll)}>{showAll ? "Show fewer" : "Show all"}</button>
        </div>
        <div className="flex flex-wrap gap-1.5">
          {signals.map((s) => {
            const on = value.signals.includes(s.code);
            return (
              <button key={s.code} type="button" disabled={disabled} onClick={() => toggleSignal(s.code)} title={s.auto ? "Detected automatically from the visible data when marked ●" : "Your judgement"}
                className={cx("rounded-full border px-2.5 py-1 text-[11px] transition",
                  on ? "border-accent bg-accent/15 text-accent" : "border-line-2 text-muted hover:text-text")}>
                {auto.has(s.code) && <span className="mr-1 text-up">●</span>}{s.label}
              </button>
            );
          })}
        </div>
        <p className="mt-1.5 text-[11px] text-faint"><span className="text-up">●</span> = present in the visible data. Tick what <i>you</i> are trading on; the lab later checks how reliable each read is.</p>
      </div>

      <div>
        <Label>Confidence</Label>
        <div className="flex gap-1.5">
          {[1, 2, 3, 4, 5].map((n) => (
            <button key={n} type="button" disabled={disabled} onClick={() => set({ confidence: value.confidence === n ? null : n })}
              className={cx("h-9 flex-1 rounded-lg border text-sm num", value.confidence !== null && n <= value.confidence ? "border-accent bg-accent/15 text-accent" : "border-line-2 text-muted")}>
              {n}
            </button>
          ))}
        </div>
      </div>

      <div>
        <Label>Your tags</Label>
        <div className="mb-1.5 flex flex-wrap gap-1.5">
          {value.tags.map((t) => (
            <span key={t} className="inline-flex items-center gap-1 rounded-full bg-violet/15 px-2 py-0.5 text-[11px] text-violet">
              {t}
              {!disabled && <button type="button" aria-label={`Remove ${t}`} onClick={() => set({ tags: value.tags.filter((x) => x !== t) })}><X size={11} /></button>}
            </span>
          ))}
        </div>
        <div className="flex gap-1.5">
          <input className={input} value={tag} disabled={disabled} placeholder="e.g. opening drive, ORB, my-setup-A"
            onChange={(e) => setTag(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" || e.key === ",") { e.preventDefault(); addTag(tag); } }} />
          <Button type="button" size="sm" variant="outline" className="h-9" disabled={disabled || !tag.trim()} onClick={() => addTag(tag)}><Plus size={14} /></Button>
        </div>
        {options.tags.filter((t) => !value.tags.includes(t)).length > 0 && (
          <div className="mt-1.5 flex flex-wrap gap-1">
            {options.tags.filter((t) => !value.tags.includes(t)).slice(0, 8).map((t) => (
              <button key={t} type="button" disabled={disabled} onClick={() => addTag(t)} className="rounded-full border border-dashed border-line-2 px-2 py-0.5 text-[11px] text-faint hover:text-text">+ {t}</button>
            ))}
          </div>
        )}
      </div>

      <div>
        <Label>Notes</Label>
        <textarea className={cx(input, "h-20 resize-none py-2")} maxLength={2000} disabled={disabled} value={value.notes}
          placeholder="Why do you expect this move? What would prove you wrong?" onChange={(e) => set({ notes: e.target.value })} />
      </div>
    </div>
  );
}

function Label({ children }: { children: React.ReactNode }) {
  return <div className="mb-1.5 text-[11px] font-medium uppercase tracking-wider text-faint">{children}</div>;
}

// ------------------------------------------------------------------ trade plan

export function tradeError(t: TradePlan | null, bounds: { min: number; max: number }): string | null {
  if (!t) return null;
  const vals = [t.entry, t.stop, t.target];
  if (vals.some((v) => !Number.isFinite(v))) return "Fill in entry, stop-loss and target.";
  if (vals.some((v) => v < bounds.min || v > bounds.max)) return `Prices must stay within ${fmtPrice(bounds.min)}–${fmtPrice(bounds.max)}.`;
  if (t.side === "long" && !(t.stop < t.entry && t.entry < t.target)) return "Long trade: stop-loss < entry < target.";
  if (t.side === "short" && !(t.target < t.entry && t.entry < t.stop)) return "Short trade: target < entry < stop-loss.";
  return null;
}

export function TradeForm({ trade, onChange, anchor, atr, endPrice, bounds, disabled }: {
  trade: TradePlan | null; onChange: (t: TradePlan | null) => void; anchor: number; atr: number; endPrice: number | null;
  bounds: { min: number; max: number }; disabled?: boolean;
}) {
  const r2 = (v: number) => Number(v.toFixed(2));
  const make = (side: "long" | "short"): TradePlan => {
    const d = Math.max(atr * 6, Math.abs((endPrice ?? anchor) - anchor) / 2);
    const s = side === "long" ? 1 : -1;
    return { side, entry: r2(anchor), stop: r2(anchor - s * d), target: r2(anchor + s * d * 2) };
  };
  const fromDrawing = () => {
    if (endPrice === null) return;
    const side = endPrice >= anchor ? "long" : "short";
    const move = Math.abs(endPrice - anchor);
    const s = side === "long" ? 1 : -1;
    const stopDist = Math.max(atr * 3, move / 2);
    onChange({ side, entry: r2(anchor), target: r2(endPrice === anchor ? anchor + s * atr * 6 : endPrice), stop: r2(anchor - s * stopDist) });
  };
  const err = tradeError(trade, bounds);
  const rr = trade ? Math.abs(trade.target - trade.entry) / Math.max(1e-9, Math.abs(trade.entry - trade.stop)) : null;
  const field = (k: "entry" | "stop" | "target", label: string, color: string) => (
    <label className="block">
      <span className="mb-1 block text-[11px] uppercase tracking-wider" style={{ color }}>{label}</span>
      <input type="number" step="0.05" className={cx(input, "num")} disabled={disabled || !trade} value={trade ? trade[k] : ""}
        onChange={(e) => trade && onChange({ ...trade, [k]: e.target.value === "" ? NaN : Number(e.target.value) })} />
    </label>
  );
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-3 gap-1.5">
        {(["long", "short"] as const).map((side) => (
          <button key={side} type="button" disabled={disabled}
            onClick={() => onChange(trade?.side === side ? trade : make(side))}
            className={cx("h-9 rounded-lg border text-sm capitalize", trade?.side === side
              ? side === "long" ? "border-up bg-up/15 text-up" : "border-down bg-down/15 text-down" : "border-line-2 text-muted")}>
            {side}
          </button>
        ))}
        <button type="button" disabled={disabled} onClick={() => onChange(null)}
          className={cx("h-9 rounded-lg border text-sm", !trade ? "border-line-2 bg-panel-2 text-text" : "border-line-2 text-muted")}>No trade</button>
      </div>
      <div className="grid grid-cols-3 gap-2">
        {field("entry", "Entry", "var(--accent)")}
        {field("stop", "Stop-loss", "var(--down)")}
        {field("target", "Target", "var(--up)")}
      </div>
      <Button type="button" variant="outline" size="sm" className="w-full" disabled={disabled || endPrice === null} onClick={fromDrawing}>
        <Wand2 size={13} /> Build from my drawing
      </Button>
      {trade && !err && rr !== null && (
        <div className="grid grid-cols-3 gap-2 text-center text-xs">
          <div className="rounded-lg bg-panel-2 py-1.5"><div className="text-faint">Reward:Risk</div><div className="num text-text">{rr.toFixed(2)}</div></div>
          <div className="rounded-lg bg-panel-2 py-1.5"><div className="text-faint">Risk</div><div className="num text-down">{(Math.abs(trade.entry - trade.stop) / atr).toFixed(1)} ATR</div></div>
          <div className="rounded-lg bg-panel-2 py-1.5"><div className="text-faint">Reward</div><div className="num text-up">{(Math.abs(trade.target - trade.entry) / atr).toFixed(1)} ATR</div></div>
        </div>
      )}
      {err && <p className="rounded-lg border border-warn/40 bg-warn/10 px-3 py-2 text-xs text-warn">{err}</p>}
      <p className="text-[11px] leading-relaxed text-faint">
        An entry within ¼ ATR of the last close fills at the next open; otherwise it waits for price to trade there. After the reveal it is replayed bar by bar
        (if one bar touches both stop and target, the stop counts first). Practice only — no real orders.
      </p>
    </div>
  );
}

// ------------------------------------------------------------------ levels

const KINDS: LevelKind[] = ["support", "resistance", "bsl", "ssl", "poi"];

export function LevelsList({ levels, onChange, disabled }: { levels: Level[]; onChange: (l: Level[]) => void; disabled?: boolean }) {
  if (!levels.length) {
    return (
      <p className="text-xs leading-relaxed text-faint">
        Use <b className="text-muted">H</b> for support/resistance or <b className="text-muted">Q</b> for liquidity and click the chart — on the candle where the level
        starts (e.g. the equal highs). Above the last price it becomes resistance / buy-side liquidity, below it support / sell-side liquidity; change the type here.
      </p>
    );
  }
  return (
    <ul className="space-y-1.5">
      {levels.map((lv, i) => (
        <li key={i} className="flex items-center gap-2">
          <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: LEVEL_STYLE[lv.kind].color }} />
          <select className="h-8 min-w-0 flex-1 rounded-md border border-line-2 bg-panel-2 px-1.5 text-xs" value={lv.kind} disabled={disabled}
            onChange={(e) => onChange(levels.map((x, k) => (k === i ? { ...x, kind: e.target.value as LevelKind } : x)))}>
            {KINDS.map((k) => <option key={k} value={k}>{LEVEL_STYLE[k].label}</option>)}
          </select>
          <span className="num w-20 text-right text-xs">{fmtPrice(lv.price)}</span>
          {!disabled && (
            <button type="button" aria-label="Remove level" className="text-faint hover:text-down" onClick={() => onChange(levels.filter((_, k) => k !== i))}>
              <Trash2 size={13} />
            </button>
          )}
        </li>
      ))}
    </ul>
  );
}

// ------------------------------------------------------------------ review (after reveal)

const OUTCOME: Record<LevelEval["outcome"], { label: string; cls: string }> = {
  untouched: { label: "Not reached", cls: "text-faint" },
  reversed: { label: "Touched & reversed", cls: "text-up" },
  broke: { label: "Broke through", cls: "text-down" },
  chop: { label: "Touched, no clear reaction", cls: "text-warn" },
};

export function levelVerdict(e: LevelEval): string {
  if (e.kind === "bsl" || e.kind === "ssl") {
    return !e.touched ? "Liquidity not taken" : e.outcome === "reversed" ? "Swept, then reversed (liquidity grab)" : e.outcome === "broke" ? "Swept and price kept going" : "Swept, no clear reaction";
  }
  if (e.kind === "support" || e.kind === "resistance") {
    return !e.touched ? "Not tested" : e.outcome === "reversed" ? "Held (rejected)" : e.outcome === "broke" ? "Failed (broken)" : "Tested, unclear";
  }
  return OUTCOME[e.outcome].label;
}

export function ThesisReview({ thesis, options }: { thesis: ThesisResult; options: StrategyOptions | null }) {
  const ev = thesis.evaluation;
  const tr = ev.trade;
  const auto = new Set(thesis.snapshot?.auto_signals ?? []);
  const sigLabel = (c: string) => options?.signals.find((s) => s.code === c)?.label ?? c.replace(/_/g, " ");
  const autoable = new Set(options?.signals.filter((s) => s.auto).map((s) => s.code) ?? []);
  const empty = !thesis.bias && !thesis.setup && !thesis.signals.length && !thesis.tags.length && !thesis.trade && !thesis.levels.length && !thesis.notes;
  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <div className="space-y-3 text-sm">
        <h4 className="text-xs font-medium uppercase tracking-wider text-faint">Your read</h4>
        {empty && <p className="text-muted">No thesis was recorded for this round. Fill in the Thesis tab before locking to let Strategy Lab learn from it.</p>}
        {thesis.bias && (
          <div className="flex items-center justify-between">
            <span className="text-muted">Bias</span>
            <span className={cx("capitalize", ev.bias_correct ? "text-up" : "text-down")}>
              {thesis.bias} {ev.bias_correct ? <Check size={13} className="inline" /> : <X size={13} className="inline" />} <span className="text-faint">(actual: {ev.actual_bias})</span>
            </span>
          </div>
        )}
        {!thesis.bias && <div className="flex justify-between"><span className="text-muted">Actual direction</span><span className="capitalize">{ev.actual_bias}</span></div>}
        {thesis.setup && <div className="flex justify-between"><span className="text-muted">Setup</span><span>{options?.setups[thesis.setup] ?? thesis.setup}</span></div>}
        {thesis.confidence && <div className="flex justify-between"><span className="text-muted">Confidence</span><span className="num">{thesis.confidence} / 5</span></div>}
        {thesis.signals.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {thesis.signals.map((s) => (
              <Pill key={s} className={autoable.has(s) ? (auto.has(s) ? "border-up/40 text-up" : "border-down/40 text-down") : ""}>
                {autoable.has(s) && (auto.has(s) ? "✓ " : "✗ ")}{sigLabel(s)}
              </Pill>
            ))}
          </div>
        )}
        {thesis.signals.some((s) => autoable.has(s)) && <p className="text-[11px] text-faint">✓/✗ = whether the visible data confirms a signal that can be measured.</p>}
        {thesis.tags.length > 0 && <div className="flex flex-wrap gap-1.5">{thesis.tags.map((t) => <span key={t} className="rounded-full bg-violet/15 px-2 py-0.5 text-[11px] text-violet">{t}</span>)}</div>}
        {thesis.notes && <p className="whitespace-pre-wrap rounded-lg bg-panel-2 p-2.5 text-xs text-muted">{thesis.notes}</p>}
      </div>

      <div className="space-y-3 text-sm">
        <h4 className="text-xs font-medium uppercase tracking-wider text-faint">Trade plan</h4>
        {!thesis.trade || !tr ? <p className="text-muted">No trade plan.</p> : (
          <>
            <div className="flex items-baseline justify-between">
              <span className={cx("text-xs font-semibold uppercase", thesis.trade.side === "long" ? "text-up" : "text-down")}>{thesis.trade.side}</span>
              {tr.filled && tr.r !== undefined
                ? <span className={cx("num text-2xl font-semibold", tr.r > 0 ? "text-up" : tr.r < 0 ? "text-down" : "text-muted")}>{tr.r > 0 ? "+" : ""}{tr.r.toFixed(2)}R</span>
                : <span className="text-muted">Not filled</span>}
            </div>
            <dl className="space-y-1 text-xs">
              <Row k="Entry / stop / target" v={`${fmtPrice(thesis.trade.entry)} / ${fmtPrice(thesis.trade.stop)} / ${fmtPrice(thesis.trade.target)}`} />
              <Row k="Planned reward:risk" v={fmtNum(tr.planned_rr)} />
              {tr.filled && <Row k="Filled at" v={`${fmtPrice(tr.fill_price!)}${tr.market_entry ? " (market, next open)" : ""}`} />}
              {tr.filled && <Row k="Exit" v={`${fmtPrice(tr.exit_price!)} · ${tr.exit_reason === "target" ? "target hit" : tr.exit_reason === "stop" ? "stopped out" : "held to the end"}`} />}
              {tr.filled && <Row k="Best / worst excursion" v={`+${fmtNum(tr.mfe_r)}R / −${fmtNum(tr.mae_r)}R`} />}
            </dl>
          </>
        )}
      </div>

      <div className="space-y-3 text-sm">
        <h4 className="text-xs font-medium uppercase tracking-wider text-faint">Levels & liquidity</h4>
        {ev.levels.length === 0 ? <p className="text-muted">No levels marked.</p> : (
          <ul className="space-y-1.5 text-xs">
            {ev.levels.map((e, i) => (
              <li key={i} className="flex items-center gap-2">
                <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: LEVEL_STYLE[e.kind].color }} />
                <span className="w-9 shrink-0 font-semibold" style={{ color: LEVEL_STYLE[e.kind].color }}>{LEVEL_STYLE[e.kind].short}</span>
                <span className="num w-20">{fmtPrice(e.price)}</span>
                <span className={cx("flex-1 text-right", OUTCOME[e.outcome].cls)}>{levelVerdict(e)}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

function Row({ k, v }: { k: string; v: React.ReactNode }) {
  return <div className="flex justify-between gap-3"><dt className="text-faint">{k}</dt><dd className="num text-right">{v}</dd></div>;
}
