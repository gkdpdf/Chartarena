"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { AlertTriangle, Check, FlaskConical, Minus, Play, Plus, Save, Trash2, TrendingUp, X } from "lucide-react";
import { api } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import { useStrategyOptions } from "@/lib/options";
import type { BacktestResult, BtSummary, Condition, Explanation, Lab, Meta, Rule, SavedStrategy, StrategyOptions } from "@/lib/types";
import { scoreColor } from "@/lib/format";
import { Button, Card, Disclaimer, ErrorBox, Pill, Spinner, Stat, cx } from "@/components/ui";

const DEFAULT_RULE: Rule = { conditions: [], side: "long", horizon: 1, exit: "hold", stop_atr: 8, target_atr: 16, symbols: [] };
const sel = "h-9 rounded-lg border border-line-2 bg-panel-2 px-2 text-sm outline-none focus:border-accent";
const pct = (v: number | null | undefined) => (v === null || v === undefined ? "—" : `${v.toFixed(0)}%`);
const num = (v: number | null | undefined, d = 2) => (v === null || v === undefined ? "—" : v.toFixed(d));
const signed = (v: number | null | undefined, d = 2, suffix = "") => (v === null || v === undefined ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(d)}${suffix}`);

export default function StrategyLabPage() {
  const user = useRequireAuth();
  const options = useStrategyOptions(true);
  const [lab, setLab] = useState<Lab | null>(null);
  const [meta, setMeta] = useState<Meta | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [section, setSection] = useState("setup");
  const [rule, setRule] = useState<Rule>(DEFAULT_RULE);
  const [bt, setBt] = useState<BacktestResult | null>(null);
  const [running, setRunning] = useState(false);
  const [saved, setSaved] = useState<SavedStrategy[]>([]);
  const [name, setName] = useState("");
  const [editing, setEditing] = useState<string | null>(null);

  const loadSaved = useCallback(() => api<SavedStrategy[]>("/strategy/strategies").then(setSaved).catch(() => {}), []);
  useEffect(() => {
    if (!user) return;
    api<Lab>("/strategy/lab").then(setLab).catch((e) => setError(e.message));
    api<Meta>("/meta").then(setMeta).catch(() => {});
    loadSaved();
  }, [user, loadSaved]);

  const run = async (r: Rule = rule) => {
    setRunning(true);
    setError(null);
    try {
      setBt(await api<BacktestResult>("/strategy/backtest", { method: "POST", json: r }));
    } catch (e: any) {
      setError(e.message);
    } finally {
      setRunning(false);
    }
  };

  const save = async () => {
    if (!name.trim()) return;
    try {
      const body = { name: name.trim(), rule };
      const s = editing
        ? await api<SavedStrategy>(`/strategy/strategies/${editing}`, { method: "PUT", json: body })
        : await api<SavedStrategy>("/strategy/strategies", { method: "POST", json: body });
      setEditing(s.id);
      if (bt && !bt.too_few) await api(`/strategy/backtest/strategies/${s.id}`, { method: "POST" });
      loadSaved();
    } catch (e: any) {
      setError(e.message);
    }
  };

  const backtestBucket = (bucket: string, value: string) => {
    const r: Rule = { ...rule, conditions: [{ feature: `bucket.${bucket}`, op: "is", value }] };
    setRule(r);
    setEditing(null);
    setName("");
    run(r);
    document.getElementById("rule-builder")?.scrollIntoView({ behavior: "smooth" });
  };

  if (!user) return <Spinner label="Loading Strategy Lab…" />;
  const sec = lab?.sections.find((s) => s.key === section);

  return (
    <div className="mx-auto max-w-[1400px] space-y-5 px-4 py-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-semibold"><FlaskConical className="text-violet" /> Strategy Lab</h1>
          <p className="mt-1 max-w-3xl text-sm text-muted">
            Every locked round stores what you were thinking — bias, setup, signals, confidence, tags, levels and trade plan — plus an automatic snapshot of the
            visible chart. Here you see which of your reads actually work, then turn them into rules and backtest them over the whole challenge pool.
          </p>
        </div>
        <Link href="/play" className="inline-flex h-10 items-center rounded-lg bg-accent px-4 text-sm font-medium text-white">Play & record a thesis</Link>
      </div>
      {error && <ErrorBox message={error} />}

      {!lab ? <Spinner label="Crunching your games…" /> : (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-6">
            <Stat label="Games analysed" value={lab.games} sub={`${lab.with_thesis} with a recorded thesis`} />
            <Stat label="Average score" value={num(lab.overall.avg_score, 1)} accent={lab.overall.avg_score !== null ? scoreColor(lab.overall.avg_score) : undefined} />
            <Stat label="Direction accuracy" value={pct(lab.overall.dir_acc)} sub="from your drawn path" />
            <Stat label="Bias call accuracy" value={pct(lab.overall.bias_acc)} sub={`${lab.overall.bias_n} calls · chance ≈ 33%`} />
            <Stat label="Trade plans" value={`${lab.trades.filled}/${lab.trades.plans}`} sub={`filled · win rate ${pct(lab.trades.win_rate)}`} />
            <Stat label="Expectancy" value={signed(lab.trades.avg_r, 2, "R")} sub={`total ${signed(lab.trades.total_r, 1, "R")}`}
              accent={lab.trades.avg_r !== null ? (lab.trades.avg_r > 0 ? "var(--up)" : "var(--down)") : undefined} />
          </div>

          <Card title="What the data says about you">
            <Insights items={lab.insights} />
          </Card>

          <Card title="Your parameters" action={<span className="text-xs text-faint">Groups with fewer than {lab.min_group} games are dimmed</span>}>
            <div className="mb-3 flex flex-wrap gap-1.5">
              {lab.sections.map((s) => (
                <button key={s.key} onClick={() => setSection(s.key)}
                  className={cx("rounded-full border px-3 py-1 text-xs transition", section === s.key ? "border-accent bg-accent/15 text-accent" : "border-line-2 text-muted hover:text-text")}>
                  {s.title}{s.groups.length ? <span className="ml-1 text-faint">{s.groups.length}</span> : null}
                </button>
              ))}
            </div>
            {sec && <GroupTable section={sec} minGroup={lab.min_group} onBacktest={sec.bucket ? (v) => backtestBucket(sec.bucket!, v) : undefined} />}
          </Card>

          <div className="grid gap-4 lg:grid-cols-2">
            <Card title="Levels & liquidity you marked">
              {lab.levels.length === 0 ? <p className="text-sm text-muted">Mark support/resistance (H) and liquidity (Q) levels on the chart before locking.</p> : (
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead className="text-xs uppercase tracking-wider text-faint">
                      <tr><th className="pb-2 text-left">Type</th><th className="pb-2 text-right">Marked</th><th className="pb-2 text-right">Reached</th><th className="pb-2 text-right">Reversed*</th><th className="pb-2 text-right">Broke*</th><th className="pb-2 text-right">Avg dist.</th></tr>
                    </thead>
                    <tbody className="num">
                      {lab.levels.map((l) => (
                        <tr key={l.kind} className="border-t border-line">
                          <td className="py-2 font-sans">{l.label}</td><td className="py-2 text-right">{l.n}</td><td className="py-2 text-right">{pct(l.touched_pct)}</td>
                          <td className="py-2 text-right text-up">{pct(l.reversed_pct)}</td><td className="py-2 text-right text-down">{pct(l.broke_pct)}</td>
                          <td className="py-2 text-right">{l.avg_distance_atr} ATR</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  <p className="mt-2 text-xs text-faint">* of the levels price reached. “Reversed” = moved ≥2 ATR back within the next hour and closed on the original side; “broke” = closed ≥1 ATR beyond.</p>
                </div>
              )}
            </Card>
            <Card title="Your trade plans">
              {lab.trades.filled === 0 ? <p className="text-sm text-muted">Add a trade plan (Trade tab) before locking to track R-multiples.</p> : (
                <>
                  <div className="grid grid-cols-3 gap-2 text-center text-xs">
                    {(["target", "stop", "time"] as const).map((k) => (
                      <div key={k} className="rounded-lg bg-panel-2 py-2"><div className="text-faint capitalize">{k === "time" ? "Held to end" : `${k} hit`}</div><div className="num text-base">{lab.trades.by_exit[k] ?? 0}</div></div>
                    ))}
                  </div>
                  <div className="mt-3 text-xs text-muted">Cumulative R by trade · best {signed(lab.trades.best_r, 2, "R")} · worst {signed(lab.trades.worst_r, 2, "R")} · avg planned R:R {num(lab.trades.avg_planned_rr)}</div>
                  <EquityChart values={lab.trades.equity} unit="R" />
                </>
              )}
            </Card>
          </div>
        </>
      )}

      <div id="rule-builder" className="grid gap-4 lg:grid-cols-[400px_1fr]">
        <Card title="Rule builder">
          {options ? <RuleBuilder rule={rule} setRule={setRule} options={options} meta={meta} /> : <Spinner />}
          <div className="mt-4 flex gap-2">
            <Button className="flex-1" onClick={() => run()} disabled={running}><Play size={15} /> {running ? "Running…" : "Run backtest"}</Button>
          </div>
          <div className="mt-3 flex gap-2">
            <input className={cx(sel, "min-w-0 flex-1")} placeholder="Strategy name" maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />
            <Button variant="outline" onClick={save} disabled={!name.trim()}><Save size={14} /> {editing ? "Update" : "Save"}</Button>
          </div>
          {saved.length > 0 && (
            <div className="mt-4 border-t border-line pt-3">
              <div className="mb-2 text-[11px] uppercase tracking-wider text-faint">Saved strategies</div>
              <ul className="space-y-1.5">
                {saved.map((s) => (
                  <li key={s.id} className={cx("flex items-center gap-2 rounded-lg px-2 py-1.5 text-sm", editing === s.id && "bg-panel-2")}>
                    <button className="min-w-0 flex-1 truncate text-left hover:text-accent" onClick={() => { setRule({ ...DEFAULT_RULE, ...s.rule }); setName(s.name); setEditing(s.id); run({ ...DEFAULT_RULE, ...s.rule }); }}>
                      {s.name}
                    </button>
                    {s.last_result?.summary && <span className="num text-xs text-muted">{signed(s.last_result.summary.avg_ret_atr, 2)} ATR · n={s.last_result.summary.n}</span>}
                    <button aria-label={`Delete ${s.name}`} className="text-faint hover:text-down" onClick={async () => {
                      await api(`/strategy/strategies/${s.id}`, { method: "DELETE" });
                      if (editing === s.id) setEditing(null);
                      loadSaved();
                    }}><Trash2 size={13} /></button>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </Card>
        <Card title="Backtest result">
          {!bt ? (
            <p className="text-sm text-muted">
              Build a rule from snapshot features (all computed from visible candles only), choose long/short, horizon and exits, then run it over every challenge
              window — one per instrument per day. Tip: in “Your parameters”, open a <i>Snapshot</i> group and press “Backtest” to start from what you already trade.
            </p>
          ) : <BacktestView bt={bt} />}
        </Card>
      </div>
      <Disclaimer />
    </div>
  );
}

function Insights({ items }: { items: Explanation[] }) {
  return (
    <ul className="space-y-2">
      {items.map((e, i) => (
        <li key={i} className="flex items-start gap-2 text-sm">
          <span className={cx("mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-full",
            e.kind === "positive" ? "bg-up/15 text-up" : e.kind === "negative" ? "bg-down/15 text-down" : e.kind === "mixed" ? "bg-warn/15 text-warn" : "bg-line text-muted")}>
            {e.kind === "positive" ? <Check size={12} /> : e.kind === "negative" ? <X size={12} /> : e.kind === "mixed" ? <TrendingUp size={12} /> : <Minus size={12} />}
          </span>
          {e.text}
        </li>
      ))}
    </ul>
  );
}

function GroupTable({ section, minGroup, onBacktest }: { section: Lab["sections"][number]; minGroup: number; onBacktest?: (value: string) => void }) {
  if (!section.groups.length) return <p className="py-4 text-sm text-muted">Nothing recorded yet for “{section.title}”.</p>;
  const showAuto = section.key === "signal";
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="text-xs uppercase tracking-wider text-faint">
          <tr>
            <th className="pb-2 text-left">Value</th><th className="pb-2 text-right">Games</th><th className="w-40 pb-2 text-right">Avg score</th>
            <th className="pb-2 text-right">Direction</th><th className="pb-2 text-right">Bias call</th><th className="pb-2 text-right">Trades</th>
            <th className="pb-2 text-right">Win</th><th className="pb-2 text-right">Avg R</th>
            {showAuto && <th className="pb-2 text-right" title="How often the data confirmed the signal you ticked">Data agrees</th>}
            {onBacktest && <th />}
          </tr>
        </thead>
        <tbody className="num">
          {section.groups.map((g) => (
            <tr key={g.key} className={cx("border-t border-line", g.n < minGroup && "opacity-50")}>
              <td className="py-2 font-sans">{g.label}</td>
              <td className="py-2 text-right">{g.n}</td>
              <td className="py-2">
                <div className="flex items-center justify-end gap-2">
                  <div className="h-1.5 w-20 overflow-hidden rounded-full bg-line"><div className="h-full rounded-full" style={{ width: `${g.avg_score ?? 0}%`, background: scoreColor(g.avg_score ?? 0) }} /></div>
                  <span className="w-9 text-right">{num(g.avg_score, 1)}</span>
                </div>
              </td>
              <td className="py-2 text-right">{pct(g.dir_acc)}</td>
              <td className="py-2 text-right">{g.bias_n ? pct(g.bias_acc) : "—"}</td>
              <td className="py-2 text-right">{g.trades || "—"}</td>
              <td className="py-2 text-right">{pct(g.win_rate)}</td>
              <td className={cx("py-2 text-right", (g.avg_r ?? 0) > 0 ? "text-up" : (g.avg_r ?? 0) < 0 ? "text-down" : "")}>{signed(g.avg_r)}</td>
              {showAuto && <td className="py-2 text-right">{g.auto_agree === undefined ? <span className="text-faint">judgement</span> : pct(g.auto_agree)}</td>}
              {onBacktest && <td className="py-2 pl-2 text-right"><button className="font-sans text-xs text-accent hover:underline" onClick={() => onBacktest(g.key)}>Backtest</button></td>}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function RuleBuilder({ rule, setRule, options, meta }: { rule: Rule; setRule: (r: Rule) => void; options: StrategyOptions; meta: Meta | null }) {
  const set = (patch: Partial<Rule>) => setRule({ ...rule, ...patch });
  const setCond = (i: number, c: Condition) => set({ conditions: rule.conditions.map((x, k) => (k === i ? c : x)) });
  const bucketOf = (f: string) => options.buckets.find((b) => `bucket.${b.code}` === f);
  const changeFeature = (i: number, f: string) => {
    const b = bucketOf(f);
    setCond(i, b ? { feature: f, op: "is", value: Object.keys(b.values)[0] } : { feature: f, op: ">", value: 0 });
  };
  const help = (f: string) => options.features.find((x) => x.code === f)?.help;
  return (
    <div className="space-y-4 text-sm">
      <div>
        <div className="mb-1.5 text-[11px] uppercase tracking-wider text-faint">When (all must be true)</div>
        <div className="space-y-2">
          {rule.conditions.map((c, i) => {
            const b = bucketOf(c.feature);
            return (
              <div key={i} className="rounded-lg border border-line p-2">
                <div className="flex gap-1.5">
                  <select className={cx(sel, "min-w-0 flex-1")} value={c.feature} onChange={(e) => changeFeature(i, e.target.value)}>
                    <optgroup label="Snapshot groups">
                      {options.buckets.map((x) => <option key={x.code} value={`bucket.${x.code}`}>{x.label}</option>)}
                    </optgroup>
                    <optgroup label="Numeric features">
                      {options.features.map((x) => <option key={x.code} value={x.code}>{x.label}</option>)}
                    </optgroup>
                  </select>
                  <button aria-label="Remove condition" className="px-1 text-faint hover:text-down" onClick={() => set({ conditions: rule.conditions.filter((_, k) => k !== i) })}><X size={15} /></button>
                </div>
                <div className="mt-1.5 flex gap-1.5">
                  <select className={cx(sel, "w-20")} value={c.op} onChange={(e) => setCond(i, { ...c, op: e.target.value })}>
                    {(b ? options.cat_ops : options.num_ops).map((o) => <option key={o} value={o}>{o === "is_not" ? "is not" : o}</option>)}
                  </select>
                  {b ? (
                    <select className={cx(sel, "min-w-0 flex-1")} value={String(c.value)} onChange={(e) => setCond(i, { ...c, value: e.target.value })}>
                      {Object.entries(b.values).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                    </select>
                  ) : (
                    <input type="number" step="any" className={cx(sel, "num min-w-0 flex-1")} value={Number.isFinite(c.value as number) ? c.value : ""}
                      onChange={(e) => setCond(i, { ...c, value: e.target.value === "" ? NaN : Number(e.target.value) })} />
                  )}
                </div>
                {!b && help(c.feature) && <p className="mt-1 text-[11px] text-faint">{help(c.feature)}</p>}
              </div>
            );
          })}
          <Button size="sm" variant="outline" className="w-full" onClick={() => set({ conditions: [...rule.conditions, { feature: "bucket.trend_state", op: "is", value: "bull_stack" }] })} disabled={rule.conditions.length >= 12}>
            <Plus size={13} /> Add condition
          </Button>
          {rule.conditions.length === 0 && <p className="text-[11px] text-faint">No conditions = every window (the baseline).</p>}
        </div>
      </div>

      <div className="grid grid-cols-2 gap-2">
        <label><span className="mb-1 block text-[11px] uppercase tracking-wider text-faint">Then</span>
          <select className={cx(sel, "w-full")} value={rule.side} onChange={(e) => set({ side: e.target.value as Rule["side"] })}>
            <option value="long">Go long</option><option value="short">Go short</option>
          </select>
        </label>
        <label><span className="mb-1 block text-[11px] uppercase tracking-wider text-faint">Horizon</span>
          <select className={cx(sel, "w-full")} value={rule.horizon} onChange={(e) => set({ horizon: Number(e.target.value) })}>
            {[1, 2, 3].map((h) => <option key={h} value={h}>{h} session{h > 1 ? "s" : ""}</option>)}
          </select>
        </label>
      </div>
      <div>
        <span className="mb-1 block text-[11px] uppercase tracking-wider text-faint">Exit</span>
        <div className="grid grid-cols-2 gap-1.5">
          {(["hold", "bracket"] as const).map((x) => (
            <button key={x} onClick={() => set({ exit: x })} className={cx("h-9 rounded-lg border text-sm", rule.exit === x ? "border-accent bg-accent/15 text-accent" : "border-line-2 text-muted")}>
              {x === "hold" ? "Hold to horizon end" : "Stop & target"}
            </button>
          ))}
        </div>
        {rule.exit === "bracket" && (
          <div className="mt-2 grid grid-cols-2 gap-2">
            <label><span className="mb-1 block text-[11px] text-down">Stop (× 5m ATR)</span>
              <input type="number" min={0.5} step={0.5} className={cx(sel, "num w-full")} value={rule.stop_atr} onChange={(e) => set({ stop_atr: Number(e.target.value) })} /></label>
            <label><span className="mb-1 block text-[11px] text-up">Target (× 5m ATR)</span>
              <input type="number" min={0.5} step={0.5} className={cx(sel, "num w-full")} value={rule.target_atr} onChange={(e) => set({ target_atr: Number(e.target.value) })} /></label>
          </div>
        )}
        <p className="mt-1.5 text-[11px] text-faint">Entry at the next session’s open. With stop & target, a bar touching both counts as a stop.</p>
      </div>
      {meta && (
        <div>
          <span className="mb-1 block text-[11px] uppercase tracking-wider text-faint">Instruments</span>
          <div className="flex flex-wrap gap-1.5">
            {meta.instruments.map((i) => {
              const on = rule.symbols.includes(i.symbol);
              return (
                <button key={i.symbol} onClick={() => set({ symbols: on ? rule.symbols.filter((s) => s !== i.symbol) : [...rule.symbols, i.symbol] })}
                  className={cx("rounded-full border px-2.5 py-1 text-[11px]", on ? "border-accent bg-accent/15 text-accent" : "border-line-2 text-muted")}>
                  {i.symbol}
                </button>
              );
            })}
          </div>
          <p className="mt-1 text-[11px] text-faint">{rule.symbols.length ? `${rule.symbols.length} selected` : "All instruments"}</p>
        </div>
      )}
    </div>
  );
}

function BacktestView({ bt }: { bt: BacktestResult }) {
  const s = bt.summary;
  return (
    <div className="space-y-4">
      {bt.warnings.map((w, i) => (
        <div key={i} className="flex items-start gap-2 rounded-lg border border-warn/40 bg-warn/10 px-3 py-2 text-sm text-warn"><AlertTriangle size={15} className="mt-0.5 shrink-0" /> {w}</div>
      ))}
      <div className="flex flex-wrap gap-2 text-xs">
        <Pill>{bt.matches} of {bt.universe} windows match ({bt.coverage_pct}%)</Pill>
        <Pill>{bt.rule.side} · {bt.rule.horizon} session{bt.rule.horizon > 1 ? "s" : ""} · {bt.rule.exit === "hold" ? "hold" : `stop ${bt.rule.stop_atr} / target ${bt.rule.target_atr} ATR`}</Pill>
      </div>
      {s && (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Stat label="Trades" value={s.n} sub={`win rate ${pct(s.win_rate)}`} />
            <Stat label="Avg return" value={signed(s.avg_ret_atr, 2, " ATR")} sub={`${signed(s.avg_ret_pct, 3, "%")} · median ${signed(s.median_ret_atr, 2)}`}
              accent={(s.avg_ret_atr ?? 0) > 0 ? "var(--up)" : "var(--down)"} />
            <Stat label="vs. no-filter baseline" value={signed(bt.edge_vs_baseline_atr, 2, " ATR")} sub={`baseline ${signed(bt.baseline?.avg_ret_atr, 2)} ATR · ${pct(bt.baseline?.win_rate)} wins`}
              accent={(bt.edge_vs_baseline_atr ?? 0) > 0 ? "var(--up)" : "var(--down)"} />
            <Stat label="t-statistic" value={num(s.t_stat)} sub={Math.abs(s.t_stat ?? 0) >= 2 ? "|t| ≥ 2: unlikely to be pure noise" : "|t| < 2: could easily be noise"} />
            <Stat label="Profit factor" value={num(s.profit_factor)} />
            <Stat label="Max drawdown" value={`${num(s.max_drawdown_atr, 1)} ATR`} />
            {s.avg_r !== undefined && <Stat label="Expectancy" value={signed(s.avg_r, 3, "R")} sub={`total ${signed(s.total_r, 1, "R")}`} />}
            {bt.exits && <Stat label="Exits" value={`${bt.exits.target}/${bt.exits.stop}/${bt.exits.time}`} sub="target / stop / time" />}
          </div>
          <div>
            <div className="mb-1 text-xs text-muted">Equity curve (cumulative return in ATR, chronological)</div>
            <EquityChart values={bt.equity ?? []} unit="ATR" />
          </div>
          <div className="grid gap-4 md:grid-cols-2">
            <BreakdownTable title="By instrument" rows={bt.by_symbol ?? []} />
            <BreakdownTable title="By actual regime (known only in hindsight)" rows={bt.by_regime ?? []} />
          </div>
          {bt.played && bt.played.length > 0 && (
            <div>
              <div className="mb-1.5 text-xs text-muted">Windows you have already played that match this rule</div>
              <div className="flex flex-wrap gap-1.5">
                {bt.played.map((p) => (
                  <Link key={p.attempt_id} href={`/results/${p.attempt_id}`} className="rounded-full border border-line-2 px-2.5 py-1 text-xs hover:border-accent">
                    {p.ret_atr === null ? "view" : signed(p.ret_atr, 1, " ATR")}
                  </Link>
                ))}
              </div>
            </div>
          )}
          <p className="text-xs text-faint">
            Returns are measured from the last visible close (hold) or the next open (stop & target), in units of the visible 5-minute ATR. No costs, slippage or
            position sizing. A backtest on historical windows is not a prediction of future results.
          </p>
        </>
      )}
    </div>
  );
}

function BreakdownTable({ title, rows }: { title: string; rows: (BtSummary & { key: string; label: string })[] }) {
  return (
    <div>
      <div className="mb-1 text-xs uppercase tracking-wider text-faint">{title}</div>
      <table className="w-full text-sm">
        <tbody className="num">
          {rows.map((r) => (
            <tr key={r.key} className="border-t border-line">
              <td className="py-1.5 font-sans">{r.label}</td>
              <td className="py-1.5 text-right text-muted">{r.n}</td>
              <td className="py-1.5 text-right">{pct(r.win_rate)}</td>
              <td className={cx("py-1.5 text-right", (r.avg_ret_atr ?? 0) > 0 ? "text-up" : "text-down")}>{signed(r.avg_ret_atr)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function EquityChart({ values, unit }: { values: number[]; unit: string }) {
  const W = 600, H = 160, pad = 30;
  const pts = useMemo(() => [0, ...values], [values]);
  if (values.length < 2) return <div className="py-6 text-center text-sm text-muted">Not enough trades to chart</div>;
  const lo = Math.min(0, ...pts), hi = Math.max(0, ...pts);
  const span = hi - lo || 1;
  const x = (i: number) => pad + (i * (W - 2 * pad)) / (pts.length - 1);
  const y = (v: number) => H - pad + 10 - ((v - lo) / span) * (H - 2 * pad);
  const last = pts[pts.length - 1];
  const color = last >= 0 ? "var(--up)" : "var(--down)";
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" style={{ height: H }} preserveAspectRatio="none">
      <line x1={pad} x2={W - pad} y1={y(0)} y2={y(0)} stroke="var(--line-2)" strokeDasharray="3 4" />
      <text x={2} y={y(hi) + 4} fontSize="10" fill="var(--faint)">{hi.toFixed(1)}</text>
      <text x={2} y={y(lo) + 4} fontSize="10" fill="var(--faint)">{lo.toFixed(1)}</text>
      <polyline fill="none" stroke={color} strokeWidth={2} vectorEffect="non-scaling-stroke" points={pts.map((v, i) => `${x(i)},${y(v)}`).join(" ")} />
      <text x={W - pad} y={14} fontSize="11" textAnchor="end" fill={color}>{last > 0 ? "+" : ""}{last.toFixed(1)} {unit}</text>
    </svg>
  );
}
