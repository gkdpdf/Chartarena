"use client";

import { useCallback, useEffect, useState } from "react";
import { Database, RefreshCw, Trash, Upload } from "lucide-react";
import { api } from "@/lib/api";
import { useRequireAuth } from "@/lib/auth";
import { Button, Card, ErrorBox, Pill, Spinner, Stat, SyntheticBadge, cx } from "@/components/ui";

type Report = {
  ok: boolean; rows_in: number; rows_out: number; duplicate_timestamps: number; invalid_ohlc_rows: number; off_grid_rows: number;
  non_trading_day_rows: number; missing_candles: number; sessions: number; complete_sessions: number; incomplete_sessions: string[];
  missing_sessions: string[]; symbols: string[]; has_volume: boolean; errors: string[]; warnings: string[];
};
type DS = {
  id: string; name: string; symbol: string; instrument: string; kind: string; source: string; is_synthetic: boolean; enabled: boolean;
  rows: number; sessions: number; complete_sessions: number; has_volume: boolean; start: string; end: string; challenges: number;
  regimes: Record<string, number>; validation: Report; created_at: string;
};
type Config = {
  visible_sessions_min: number; visible_sessions_max: number; horizons: number[]; anchor_step: number; daily_horizon: number;
  daily_blind: boolean; regime_mode_horizons: number[]; exclusion_sessions: number;
};
type Stats = { users: number; attempts: number; scored: number; average_score: number | null; challenges: number; regimes: Record<string, number>; regime_names: Record<string, string> };
type Daily = { day: string; challenge_id: string; symbol: string; anchor_date: string; horizon_sessions: number; regime: string; blind: boolean; plays: number };

function ReportView({ r }: { r: Report }) {
  return (
    <div className="space-y-2 text-sm">
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {[["Rows in", r.rows_in], ["Rows kept", r.rows_out], ["Duplicates", r.duplicate_timestamps], ["Invalid OHLC", r.invalid_ohlc_rows],
          ["Off-grid", r.off_grid_rows], ["Holiday/weekend", r.non_trading_day_rows], ["Missing candles", r.missing_candles], ["Complete sessions", `${r.complete_sessions}/${r.sessions}`]]
          .map(([k, v]) => <div key={k as string} className="rounded-lg border border-line bg-panel-2 px-3 py-2"><div className="text-xs text-muted">{k}</div><div className="num font-medium">{v}</div></div>)}
      </div>
      {r.errors.map((e, i) => <div key={i} className="rounded-md border border-down/40 bg-down/10 px-3 py-1.5 text-down">✗ {e}</div>)}
      {r.warnings.map((w, i) => <div key={i} className="rounded-md border border-warn/40 bg-warn/10 px-3 py-1.5 text-warn">! {w}</div>)}
      {r.incomplete_sessions.length > 0 && <details className="text-xs text-muted"><summary className="cursor-pointer">Incomplete sessions ({r.incomplete_sessions.length})</summary><div className="num mt-1">{r.incomplete_sessions.join(", ")}</div></details>}
      {r.missing_sessions.length > 0 && <details className="text-xs text-muted"><summary className="cursor-pointer">Missing sessions ({r.missing_sessions.length})</summary><div className="num mt-1">{r.missing_sessions.join(", ")}</div></details>}
    </div>
  );
}

export default function AdminPage() {
  const user = useRequireAuth(true);
  const [datasets, setDatasets] = useState<DS[] | null>(null);
  const [cfg, setCfg] = useState<Config | null>(null);
  const [stats, setStats] = useState<Stats | null>(null);
  const [daily, setDaily] = useState<Daily[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [form, setForm] = useState({ name: "", symbol: "", instrument_name: "", kind: "index", is_synthetic: false, drop_invalid: true });
  const [report, setReport] = useState<Report | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    api<{ items: DS[] }>("/admin/datasets").then((r) => setDatasets(r.items)).catch((e) => setError(e.message));
    api<Config>("/admin/config").then(setCfg).catch(() => {});
    api<Stats>("/admin/stats").then(setStats).catch(() => {});
    api<{ items: Daily[] }>("/admin/daily").then((r) => setDaily(r.items)).catch(() => {});
  }, []);
  useEffect(() => { if (user) load(); }, [user, load]);

  async function upload(dryRun: boolean) {
    if (!file) return;
    setBusy(true); setError(null); setMsg(null);
    const fd = new FormData();
    fd.append("file", file);
    Object.entries(form).forEach(([k, v]) => fd.append(k, String(v)));
    fd.append("dry_run", String(dryRun));
    try {
      const r = await api<{ stored: boolean; report: Report; challenges_created?: number }>("/admin/datasets/upload", { method: "POST", body: fd });
      setReport(r.report);
      if (r.stored) { setMsg(`Dataset stored. ${r.challenges_created} challenge windows generated.`); load(); }
      else if (dryRun) setMsg(r.report.ok ? "Validation passed. You can import this file." : "Validation failed. Fix the errors below.");
    } catch (e: any) { setError(e.message); } finally { setBusy(false); }
  }

  async function act(fn: () => Promise<any>, ok: string) {
    setError(null); setMsg(null);
    try { await fn(); setMsg(ok); load(); } catch (e: any) { setError(e.message); }
  }

  async function saveCfg() {
    if (!cfg) return;
    await act(() => api("/admin/config", { method: "PUT", json: cfg }), "Configuration saved. Regenerate datasets to apply window changes to new challenges.");
  }

  if (!user) return <Spinner />;
  const input = "h-9 w-full rounded-lg border border-line-2 bg-panel-2 px-3 text-sm outline-none focus:border-accent";
  return (
    <div className="mx-auto max-w-6xl space-y-5 px-4 py-8">
      <div><h1 className="text-2xl font-semibold">Admin · Data management</h1><p className="mt-1 text-sm text-muted">Import historical 5-minute OHLCV data, review validation, and configure challenge generation.</p></div>
      {error && <ErrorBox message={error} />}
      {msg && <div className="rounded-lg border border-up/40 bg-up/10 px-4 py-2 text-sm text-up">{msg}</div>}

      {stats && (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
          <Stat label="Users" value={stats.users} /><Stat label="Attempts" value={stats.attempts} /><Stat label="Scored" value={stats.scored} />
          <Stat label="Avg score" value={stats.average_score?.toFixed(1) ?? "—"} /><Stat label="Challenges" value={stats.challenges.toLocaleString()} />
        </div>
      )}

      <Card title={<span className="flex items-center gap-2"><Upload size={15} /> Upload dataset (CSV or Parquet)</span>}>
        <div className="grid gap-3 md:grid-cols-3">
          <label className="space-y-1 text-sm md:col-span-3"><span className="text-muted">File. Required columns: <code className="num text-text">timestamp, symbol, open, high, low, close, volume</code> (volume may be empty). Naive timestamps are read as Asia/Kolkata candle open times.</span>
            <input type="file" accept=".csv,.parquet,.pq" onChange={(e) => { setFile(e.target.files?.[0] ?? null); setReport(null); }} className="block w-full text-sm file:mr-3 file:rounded-md file:border-0 file:bg-accent file:px-3 file:py-1.5 file:text-white" /></label>
          <label className="space-y-1 text-sm"><span className="text-muted">Dataset name</span><input className={input} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="NIFTY 50 5m 2023–2024" /></label>
          <label className="space-y-1 text-sm"><span className="text-muted">Symbol override</span><input className={input} value={form.symbol} onChange={(e) => setForm({ ...form, symbol: e.target.value })} placeholder="from file" /></label>
          <label className="space-y-1 text-sm"><span className="text-muted">Instrument name</span><input className={input} value={form.instrument_name} onChange={(e) => setForm({ ...form, instrument_name: e.target.value })} placeholder="NIFTY 50" /></label>
          <label className="space-y-1 text-sm"><span className="text-muted">Kind</span>
            <select className={input} value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}><option value="index">Index</option><option value="stock">Stock</option></select></label>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.drop_invalid} onChange={(e) => setForm({ ...form, drop_invalid: e.target.checked })} /> Drop invalid rows (otherwise reject the file)</label>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.is_synthetic} onChange={(e) => setForm({ ...form, is_synthetic: e.target.checked })} /> This is synthetic data (shown with a warning label)</label>
        </div>
        <div className="mt-4 flex gap-2">
          <Button variant="outline" disabled={!file || busy} onClick={() => upload(true)}>Validate only</Button>
          <Button disabled={!file || busy} onClick={() => upload(false)}><Upload size={15} /> {busy ? "Processing…" : "Validate & import"}</Button>
        </div>
        {report && <div className="mt-4"><ReportView r={report} /></div>}
      </Card>

      <Card title={<span className="flex items-center gap-2"><Database size={15} /> Datasets</span>}>
        {!datasets ? <Spinner /> : (
          <div className="space-y-3">
            {datasets.map((d) => (
              <div key={d.id} className={cx("rounded-xl border p-4", d.enabled ? "border-line" : "border-line opacity-60")}>
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="flex flex-wrap items-center gap-2"><span className="num font-semibold">{d.symbol}</span><span className="text-sm text-muted">{d.name}</span>{d.is_synthetic && <SyntheticBadge />}</div>
                    <div className="mt-1 flex flex-wrap gap-2 text-xs">
                      <Pill>{d.rows.toLocaleString()} rows</Pill><Pill>{d.complete_sessions}/{d.sessions} complete sessions</Pill>
                      <Pill>{d.start?.slice(0, 10)} → {d.end?.slice(0, 10)}</Pill><Pill>{d.has_volume ? "volume ✓" : "no volume"}</Pill><Pill>{d.challenges} challenges</Pill>
                    </div>
                    <div className="mt-1 text-xs text-faint">{d.source}</div>
                  </div>
                  <div className="flex gap-2">
                    <Button size="sm" variant="outline" onClick={() => act(() => api(`/admin/datasets/${d.id}`, { method: "PATCH", json: { enabled: !d.enabled } }), d.enabled ? "Dataset disabled" : "Dataset enabled")}>{d.enabled ? "Disable" : "Enable"}</Button>
                    <Button size="sm" variant="outline" onClick={() => act(() => api(`/admin/datasets/${d.id}/generate`, { method: "POST" }), "Challenge generation complete")}><RefreshCw size={13} /> Generate</Button>
                    <Button size="sm" variant="danger" onClick={() => confirm(`Delete dataset ${d.symbol}? This cannot be undone.`) && act(() => api(`/admin/datasets/${d.id}`, { method: "DELETE" }), "Dataset deleted")}><Trash size={13} /></Button>
                  </div>
                </div>
                <details className="mt-2 text-sm"><summary className="cursor-pointer text-xs text-muted">Validation report & regime mix</summary>
                  <div className="mt-2 flex flex-wrap gap-1">{Object.entries(d.regimes).map(([k, v]) => <Pill key={k}>{stats?.regime_names[k] ?? k}: {v}</Pill>)}</div>
                  <div className="mt-2"><ReportView r={d.validation} /></div>
                </details>
              </div>
            ))}
          </div>
        )}
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Challenge generation">
          {cfg && (
            <div className="space-y-3 text-sm">
              <div className="grid grid-cols-2 gap-3">
                <label className="space-y-1"><span className="text-muted">Visible sessions min</span><input type="number" min={3} max={5} className={input} value={cfg.visible_sessions_min} onChange={(e) => setCfg({ ...cfg, visible_sessions_min: +e.target.value })} /></label>
                <label className="space-y-1"><span className="text-muted">Visible sessions max</span><input type="number" min={3} max={5} className={input} value={cfg.visible_sessions_max} onChange={(e) => setCfg({ ...cfg, visible_sessions_max: +e.target.value })} /></label>
                <label className="space-y-1"><span className="text-muted">Anchor step (sessions)</span><input type="number" min={1} className={input} value={cfg.anchor_step} onChange={(e) => setCfg({ ...cfg, anchor_step: +e.target.value })} /></label>
                <label className="space-y-1"><span className="text-muted">Anti-repeat window (sessions)</span><input type="number" min={0} className={input} value={cfg.exclusion_sessions} onChange={(e) => setCfg({ ...cfg, exclusion_sessions: +e.target.value })} /></label>
                <label className="space-y-1"><span className="text-muted">Daily horizon</span>
                  <select className={input} value={cfg.daily_horizon} onChange={(e) => setCfg({ ...cfg, daily_horizon: +e.target.value })}>{cfg.horizons.map((h) => <option key={h} value={h}>{h} session(s)</option>)}</select></label>
                <label className="flex items-end gap-2 pb-2"><input type="checkbox" checked={cfg.daily_blind} onChange={(e) => setCfg({ ...cfg, daily_blind: e.target.checked })} /> Daily challenge is blind</label>
              </div>
              <div className="flex flex-wrap items-center gap-3">
                <span className="text-muted">Horizons:</span>
                {[1, 2, 3].map((h) => (
                  <label key={h} className="flex items-center gap-1"><input type="checkbox" checked={cfg.horizons.includes(h)} onChange={(e) => setCfg({ ...cfg, horizons: e.target.checked ? [...cfg.horizons, h].sort() : cfg.horizons.filter((x) => x !== h) })} /> {h}</label>
                ))}
                <span className="ml-3 text-muted">Regime mode:</span>
                {[1, 2, 3].map((h) => (
                  <label key={h} className="flex items-center gap-1"><input type="checkbox" checked={cfg.regime_mode_horizons.includes(h)} onChange={(e) => setCfg({ ...cfg, regime_mode_horizons: e.target.checked ? [...cfg.regime_mode_horizons, h].sort() : cfg.regime_mode_horizons.filter((x) => x !== h) })} /> {h}</label>
                ))}
              </div>
              <Button onClick={saveCfg}>Save configuration</Button>
            </div>
          )}
        </Card>
        <Card title="Daily challenges (admin view: identities visible)">
          <div className="max-h-80 overflow-y-auto">
            <table className="w-full text-sm">
              <thead className="text-xs uppercase text-faint"><tr><th className="pb-2 text-left">Day</th><th className="pb-2 text-left">Chart</th><th className="pb-2 text-left">Regime</th><th className="pb-2 text-right">Plays</th></tr></thead>
              <tbody>
                {daily.map((d) => (
                  <tr key={d.day} className="border-t border-line"><td className="num py-1.5">{d.day}</td><td className="num py-1.5">{d.symbol} · {d.anchor_date} · {d.horizon_sessions}s</td><td className="py-1.5 text-muted">{stats?.regime_names[d.regime] ?? d.regime}</td><td className="num py-1.5 text-right">{d.plays}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      </div>
    </div>
  );
}
