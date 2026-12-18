"use client";

import { useState } from "react";
import {
  Activity, Droplets, Eraser, Hand, Maximize, Minimize, Minus, Move, Pencil, Redo2, RotateCcw, Spline, Target, Undo2,
} from "lucide-react";
import { cx } from "../ui";
import type { IndicatorToggles, Tool } from "./PredictionChart";

type Props = {
  tool: Tool;
  setTool: (t: Tool) => void;
  locked: boolean;
  canUndo: boolean;
  canRedo: boolean;
  onUndo: () => void;
  onRedo: () => void;
  onReset: () => void;
  indicators: IndicatorToggles;
  setIndicators: (i: IndicatorToggles) => void;
  hasVolume: boolean;
  onFocus: () => void;
  fullscreen: boolean;
  onFullscreen: () => void;
};

const TOOLS: { id: Tool; icon: any; label: string; key: string; prediction?: boolean }[] = [
  { id: "pan", icon: Hand, label: "Pan & zoom", key: "V" },
  { id: "draw", icon: Pencil, label: "Draw prediction", key: "D", prediction: true },
  { id: "edit", icon: Move, label: "Edit points (drag; double-tap deletes; press on path to add)", key: "E", prediction: true },
  { id: "erase", icon: Eraser, label: "Erase points & drawings", key: "X" },
  { id: "level", icon: Minus, label: "Support / resistance level (above price = resistance)", key: "H" },
  { id: "liquidity", icon: Droplets, label: "Liquidity point (above price = buy-side, below = sell-side)", key: "Q" },
  { id: "trend", icon: Spline, label: "Trendline", key: "T" },
];

function Btn({ active, disabled, onClick, title, children }: { active?: boolean; disabled?: boolean; onClick: () => void; title: string; children: React.ReactNode }) {
  return (
    <button
      type="button" title={title} aria-label={title} disabled={disabled} onClick={onClick}
      className={cx(
        "grid h-9 w-9 shrink-0 place-items-center rounded-lg transition disabled:opacity-30",
        active ? "bg-accent text-white shadow-[0_0_14px_var(--accent-glow)]" : "text-muted hover:bg-panel-2 hover:text-text",
      )}
    >
      {children}
    </button>
  );
}

export function Toolbar(p: Props) {
  const [menu, setMenu] = useState(false);
  const toggle = (k: keyof IndicatorToggles) => p.setIndicators({ ...p.indicators, [k]: !p.indicators[k] });
  const items: { k: keyof IndicatorToggles; label: string; color: string; disabled?: boolean }[] = [
    { k: "ema20", label: "EMA 20", color: "var(--warn)" },
    { k: "ema50", label: "EMA 50", color: "var(--violet)" },
    { k: "ema200", label: "EMA 200", color: "#ec4899" },
    { k: "rsi", label: "RSI 14", color: "var(--violet)" },
    { k: "vwap", label: p.hasVolume ? "VWAP" : "VWAP (no volume data)", color: "#22d3ee", disabled: !p.hasVolume },
    { k: "volume", label: p.hasVolume ? "Volume" : "Volume (unavailable)", color: "var(--muted)", disabled: !p.hasVolume },
  ];
  return (
    <div className="flex items-center gap-1 overflow-x-auto rounded-xl border border-line bg-panel p-1 lg:flex-col lg:overflow-visible">
      {TOOLS.map((t) => (
        <Btn key={t.id} active={p.tool === t.id} disabled={p.locked && t.prediction} onClick={() => p.setTool(t.id)} title={`${t.label} (${t.key})`}>
          <t.icon size={17} />
        </Btn>
      ))}
      <div className="mx-1 h-6 w-px bg-line lg:mx-0 lg:my-1 lg:h-px lg:w-6" />
      <Btn disabled={p.locked || !p.canUndo} onClick={p.onUndo} title="Undo (Ctrl+Z)"><Undo2 size={17} /></Btn>
      <Btn disabled={p.locked || !p.canRedo} onClick={p.onRedo} title="Redo (Ctrl+Shift+Z)"><Redo2 size={17} /></Btn>
      <Btn disabled={p.locked} onClick={p.onReset} title="Reset prediction"><RotateCcw size={17} /></Btn>
      <div className="mx-1 h-6 w-px bg-line lg:mx-0 lg:my-1 lg:h-px lg:w-6" />
      <div className="relative">
        <Btn active={menu} onClick={() => setMenu(!menu)} title="Indicators"><Activity size={17} /></Btn>
        {menu && (
          <div className="fixed bottom-20 left-4 z-50 w-56 rounded-xl border border-line-2 bg-panel p-2 shadow-2xl lg:absolute lg:bottom-auto lg:left-11 lg:top-0">
            <div className="px-2 pb-1 pt-1 text-[11px] uppercase tracking-wider text-faint">Indicators (visible data only)</div>
            {items.map((it) => (
              <label key={it.k} className={cx("flex cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-sm hover:bg-panel-2", it.disabled && "cursor-not-allowed opacity-40")}>
                <input type="checkbox" className="accent-[var(--accent)]" checked={p.indicators[it.k]} disabled={it.disabled} onChange={() => toggle(it.k)} />
                <span className="h-0.5 w-4 rounded" style={{ background: it.color }} />
                {it.label}
              </label>
            ))}
          </div>
        )}
      </div>
      <Btn onClick={p.onFocus} title="Focus prediction zone"><Target size={17} /></Btn>
      <Btn onClick={p.onFullscreen} title="Fullscreen">{p.fullscreen ? <Minimize size={17} /> : <Maximize size={17} />}</Btn>
    </div>
  );
}
