"use client";

/**
 * Interactive candlestick chart (TradingView Lightweight Charts, Apache-2.0) with a
 * canvas drawing layer for the prediction path, support/resistance lines and trendlines.
 *
 * Coordinates: every drawing is stored in chart space — prediction vertices as
 * (future slot index → timestamp, price), trendlines as (timestamp, price) pairs and
 * levels as (origin timestamp, price) rays. Pixel positions are recomputed from the chart's own
 * time/price scales every frame, so drawings stay aligned through zoom, pan and resize.
 *
 * Interaction modes are exclusive: in "pan" the chart receives pointer events (scroll,
 * zoom, crosshair) and the overlay is transparent to input; in any drawing tool the
 * overlay captures input and chart scrolling/scaling is disabled.
 */
import { useEffect, useMemo, useRef } from "react";
import {
  CandlestickSeries,
  ColorType,
  CrosshairMode,
  HistogramSeries,
  LineSeries,
  LineStyle,
  createChart,
  type IChartApi,
  type ISeriesApi,
  type Logical,
  type UTCTimestamp,
} from "lightweight-charts";
import type { Candle, Challenge, Level, LevelKind, SeriesPoint, TradePlan } from "@/lib/types";
import { cssVar } from "@/lib/theme";
import { makeTimeFormatters, fmtPrice } from "@/lib/format";
import { simplify, writeSegment, type PredPoint } from "./prediction";

export type Tool = "pan" | "draw" | "edit" | "erase" | "level" | "liquidity" | "trend";
export type Trendline = { t1: number; p1: number; t2: number; p2: number };
export type Annotations = { levels: Level[]; trendlines: Trendline[] };
export type Mark = { time: number; price: number; color: string; label?: string };
export const MAX_LEVELS = 30;

export const LEVEL_STYLE: Record<LevelKind, { label: string; short: string; color: string; dash: number[] }> = {
  support: { label: "Support", short: "S", color: "#22c55e", dash: [] },
  resistance: { label: "Resistance", short: "R", color: "#ef4444", dash: [] },
  bsl: { label: "Buy-side liquidity", short: "BSL", color: "#22d3ee", dash: [6, 4] },
  ssl: { label: "Sell-side liquidity", short: "SSL", color: "#f472b6", dash: [6, 4] },
  poi: { label: "Point of interest", short: "POI", color: "#f5b341", dash: [2, 3] },
};

/** Older drafts stored plain horizontal lines; convert them to typed levels. */
export function normalizeAnnotations(a: any, anchor: number): Annotations {
  const levels: Level[] = Array.isArray(a?.levels) ? a.levels : [];
  const legacy: Level[] = Array.isArray(a?.hlines)
    ? a.hlines.map((price: number) => ({ kind: price >= anchor ? "resistance" : "support", price, time: null }))
    : [];
  return { levels: [...levels, ...legacy], trendlines: Array.isArray(a?.trendlines) ? a.trendlines : [] };
}
export type IndicatorToggles = { ema20: boolean; ema50: boolean; ema200: boolean; rsi: boolean; vwap: boolean; volume: boolean };
export type Overlay = { key: string; label: string; color: string; data: SeriesPoint[] };
export type ChartHandle = { focusPrediction: () => void; fitAll: () => void };

type Props = {
  challenge: Challenge;
  revealed?: Candle[];
  points: PredPoint[];
  onPointsChange?: (points: PredPoint[], commit: boolean) => void;
  tool: Tool;
  locked: boolean;
  annotations: Annotations;
  onAnnotationsChange?: (a: Annotations) => void;
  indicators: IndicatorToggles;
  overlays?: Overlay[];
  trade?: TradePlan | null;
  marks?: Mark[];
  theme: "dark" | "light";
  apiRef?: React.RefObject<ChartHandle | null>;
};

const BAR = 75;
const ts = (t: number) => t as UTCTimestamp;

function palette() {
  return {
    bg: cssVar("--panel"), text: cssVar("--muted"), line: cssVar("--line"), grid: cssVar("--bg-2"),
    up: cssVar("--up"), down: cssVar("--down"), accent: cssVar("--accent"), glow: cssVar("--accent-glow"),
    warn: cssVar("--warn"), violet: cssVar("--violet"), textStrong: cssVar("--text"), faint: cssVar("--faint"),
  };
}

function hexA(hex: string, a: number): string {
  const h = hex.replace("#", "");
  if (h.length !== 6) return hex;
  const n = parseInt(h, 16);
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${a})`;
}

function distToSegment(px: number, py: number, ax: number, ay: number, bx: number, by: number) {
  const dx = bx - ax, dy = by - ay;
  const l2 = dx * dx + dy * dy || 1;
  const t = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / l2));
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy));
}

export default function PredictionChart(props: Props) {
  const { challenge, theme } = props;
  const wrapRef = useRef<HTMLDivElement>(null);
  const chartBox = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const series = useRef<{
    candle?: ISeriesApi<"Candlestick">; volume?: ISeriesApi<"Histogram">; ema20?: ISeriesApi<"Line">;
    ema50?: ISeriesApi<"Line">; ema200?: ISeriesApi<"Line">; vwap?: ISeriesApi<"Line">; rsi?: ISeriesApi<"Line">;
  }>({});
  const overlaySeries = useRef<Map<string, ISeriesApi<"Line">>>(new Map());
  const propsRef = useRef(props);
  propsRef.current = props;
  const dirty = useRef(true);
  const live = useRef<{ points: PredPoint[] | null }>({ points: null });
  const gesture = useRef<any>(null);
  const pointer = useRef<{ x: number; y: number } | null>(null);
  const hover = useRef<number | null>(null);
  const lastTap = useRef<{ t: number; slot: number } | null>(null);

  const nVis = challenge.candles.length;
  const nSlots = challenge.future_slots.length;
  const allTimes = useMemo(() => [...challenge.candles.map((c) => c.time), ...challenge.future_slots], [challenge]);
  const timeIndex = useMemo(() => new Map(allTimes.map((t, i) => [t, i])), [allTimes]);
  const fmt = useMemo(() => makeTimeFormatters(challenge.time_mode, challenge.blind_base), [challenge]);

  // ------------------------------------------------------------ chart lifecycle
  useEffect(() => {
    const el = chartBox.current!;
    const c = palette();
    const chart = createChart(el, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: c.bg }, textColor: c.text, fontSize: 11,
        fontFamily: getComputedStyle(document.body).fontFamily, attributionLogo: true,
        panes: { separatorColor: c.line, separatorHoverColor: hexA(c.accent, 0.3), enableResize: true },
      },
      grid: { vertLines: { color: c.grid }, horzLines: { color: c.grid } },
      rightPriceScale: { borderColor: c.line, scaleMargins: { top: 0.12, bottom: 0.12 } },
      timeScale: {
        borderColor: c.line, timeVisible: true, secondsVisible: false, rightOffset: 6, minBarSpacing: 0.6,
        tickMarkFormatter: (time: unknown, type: number) => fmt.tick(time as number, type < 3),
      },
      localization: { timeFormatter: (t: unknown) => fmt.crosshair(t as number), priceFormatter: (p: number) => fmtPrice(p) },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: { color: c.faint, labelBackgroundColor: c.line },
        horzLine: { color: c.faint, labelBackgroundColor: c.line },
      },
    });
    chartRef.current = chart;
    const s = series.current;
    s.candle = chart.addSeries(CandlestickSeries, {
      upColor: c.up, downColor: c.down, borderUpColor: c.up, borderDownColor: c.down, wickUpColor: c.up, wickDownColor: c.down,
      priceLineVisible: false,
    });
    if (challenge.has_volume) {
      s.volume = chart.addSeries(HistogramSeries, { priceScaleId: "vol", priceFormat: { type: "volume" }, lastValueVisible: false, priceLineVisible: false });
      chart.priceScale("vol").applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
    }
    const lineOpts = { lineWidth: 1 as const, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false };
    s.ema20 = chart.addSeries(LineSeries, { ...lineOpts, color: c.warn, title: "EMA 20" });
    s.ema50 = chart.addSeries(LineSeries, { ...lineOpts, color: c.violet, title: "EMA 50" });
    s.ema200 = chart.addSeries(LineSeries, { ...lineOpts, color: "#ec4899", title: "EMA 200" });
    s.ema20.setData(challenge.indicators.ema20.map((p) => ({ time: ts(p.time), value: p.value })));
    s.ema50.setData(challenge.indicators.ema50.map((p) => ({ time: ts(p.time), value: p.value })));
    s.ema200.setData(challenge.indicators.ema200.map((p) => ({ time: ts(p.time), value: p.value })));
    if (challenge.indicators.vwap.length) {
      s.vwap = chart.addSeries(LineSeries, { ...lineOpts, color: "#22d3ee", lineStyle: LineStyle.Dotted, title: "VWAP" });
      s.vwap.setData(challenge.indicators.vwap.map((p) => ({ time: ts(p.time), value: p.value })));
    }
    s.rsi = chart.addSeries(LineSeries, { lineWidth: 1, color: c.violet, priceLineVisible: false, lastValueVisible: true, title: "RSI 14" }, 1);
    s.rsi.setData(challenge.indicators.rsi14.map((p) => ({ time: ts(p.time), value: p.value })));
    s.rsi.createPriceLine({ price: 70, color: hexA(c.down, 0.6), lineStyle: LineStyle.Dashed, lineWidth: 1, axisLabelVisible: false });
    s.rsi.createPriceLine({ price: 30, color: hexA(c.up, 0.6), lineStyle: LineStyle.Dashed, lineWidth: 1, axisLabelVisible: false });
    const panes = chart.panes();
    panes[0].setStretchFactor(0.78);
    panes[1]?.setStretchFactor(0.22);

    setCandleData();
    // Frame the last ~1.6 visible sessions plus the whole prediction zone once the chart has a size.
    const frameInitial = () => chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, nVis - BAR * 1.6), to: nVis + nSlots + 4 });
    let framed = false;
    const onSize = (w: number) => {
      if (!framed && w > 0) {
        framed = true;
        frameInitial();
      }
    };
    chart.timeScale().subscribeSizeChange(onSize);
    const frameTimer = window.setTimeout(frameInitial, 60);

    const onRange = () => (dirty.current = true);
    chart.timeScale().subscribeVisibleLogicalRangeChange(onRange);
    return () => {
      window.clearTimeout(frameTimer);
      chart.timeScale().unsubscribeSizeChange(onSize);
      chart.timeScale().unsubscribeVisibleLogicalRangeChange(onRange);
      chart.remove();
      chartRef.current = null;
      series.current = {};
      overlaySeries.current.clear();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [challenge.attempt_id]);

  function setCandleData() {
    const s = series.current;
    const chart = chartRef.current;
    if (!s.candle || !chart) return;
    const revealed = propsRef.current.revealed ?? [];
    const candles = [...challenge.candles, ...revealed];
    // Lightweight Charts does not keep trailing whitespace on the time scale, so the
    // still-hidden future slots are reserved as right-offset space instead. Logical
    // index nVis + j still addresses future slot j, revealed or not.
    chart.timeScale().applyOptions({ rightOffset: nSlots - revealed.length + 6 });
    s.candle.setData(candles.map((k) => ({ ...k, time: ts(k.time) })));
    if (s.volume) {
      const c = palette();
      s.volume.setData(candles.map((k) => ({ time: ts(k.time), value: k.volume ?? 0, color: hexA(k.close >= k.open ? c.up : c.down, 0.35) })));
    }
    dirty.current = true;
  }

  // Reveal animation steps
  useEffect(() => {
    setCandleData();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.revealed?.length]);

  // Theme
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    const c = palette();
    chart.applyOptions({
      layout: { background: { type: ColorType.Solid, color: c.bg }, textColor: c.text, panes: { separatorColor: c.line } },
      grid: { vertLines: { color: c.grid }, horzLines: { color: c.grid } },
      rightPriceScale: { borderColor: c.line },
      timeScale: { borderColor: c.line },
    });
    series.current.candle?.applyOptions({ upColor: c.up, downColor: c.down, borderUpColor: c.up, borderDownColor: c.down, wickUpColor: c.up, wickDownColor: c.down });
    series.current.ema20?.applyOptions({ color: c.warn });
    series.current.ema50?.applyOptions({ color: c.violet });
    setCandleData();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [theme]);

  // Indicator visibility
  useEffect(() => {
    const s = series.current;
    const ind = props.indicators;
    s.ema20?.applyOptions({ visible: ind.ema20 });
    s.ema50?.applyOptions({ visible: ind.ema50 });
    s.ema200?.applyOptions({ visible: ind.ema200 });
    s.vwap?.applyOptions({ visible: ind.vwap });
    s.volume?.applyOptions({ visible: ind.volume });
    chartRef.current?.panes()[1]?.setVisible(ind.rsi);
    dirty.current = true;
  }, [props.indicators]);

  // Interaction mode: exclusive between chart navigation and drawing
  useEffect(() => {
    const pan = props.tool === "pan";
    chartRef.current?.applyOptions({ handleScroll: pan, handleScale: pan });
    gesture.current = null;
    dirty.current = true;
  }, [props.tool]);

  // Overlay lines (baselines on the results view)
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    const want = new Map((props.overlays ?? []).map((o) => [o.key, o]));
    for (const [k, srs] of overlaySeries.current) {
      if (!want.has(k)) {
        chart.removeSeries(srs);
        overlaySeries.current.delete(k);
      }
    }
    for (const [k, o] of want) {
      let srs = overlaySeries.current.get(k);
      if (!srs) {
        srs = chart.addSeries(LineSeries, { color: o.color, lineWidth: 1, lineStyle: LineStyle.Dashed, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false, title: o.label });
        overlaySeries.current.set(k, srs);
      }
      srs.setData(o.data.map((p) => ({ time: ts(p.time), value: p.value })));
    }
  }, [props.overlays]);

  useEffect(() => {
    dirty.current = true;
  }, [props.points, props.annotations, props.locked, props.trade, props.marks, theme]);

  // Imperative handle
  useEffect(() => {
    if (!props.apiRef) return;
    props.apiRef.current = {
      focusPrediction: () => chartRef.current?.timeScale().setVisibleLogicalRange({ from: Math.max(0, nVis - BAR * 1.6), to: nVis + nSlots + 4 }),
      fitAll: () => chartRef.current?.timeScale().fitContent(),
    };
  }, [props.apiRef, nVis, nSlots]);

  // ------------------------------------------------------------ geometry
  const geo = () => {
    const chart = chartRef.current, cs = series.current.candle;
    if (!chart || !cs) return null;
    const tsApi = chart.timeScale();
    // The library only maps logicals that hold data, but bars are evenly spaced in
    // logical space, so extrapolate linearly from the anchor (last visible) bar.
    const a = nVis - 1;
    const xa = tsApi.logicalToCoordinate(a as Logical);
    const xb = tsApi.logicalToCoordinate((a - 1) as Logical);
    if (xa === null || xb === null) return null;
    const sp = xa - xb || 1;
    return {
      w: tsApi.width(),
      h: chart.panes()[0].getHeight(),
      x: (logical: number): number | null => xa + (logical - a) * sp,
      logical: (x: number): number | null => a + (x - xa) / sp,
      y: (p: number) => cs.priceToCoordinate(p),
      price: (y: number) => cs.coordinateToPrice(y),
    };
  };

  const clampPrice = (p: number) => Math.min(challenge.price_bounds.max, Math.max(challenge.price_bounds.min, p));

  // ------------------------------------------------------------ rendering
  useEffect(() => {
    const canvas = canvasRef.current!;
    const ctx = canvas.getContext("2d")!;
    let raf = 0;
    let lastSig = "";
    const resize = () => {
      const r = wrapRef.current!.getBoundingClientRect();
      const dpr = window.devicePixelRatio || 1;
      canvas.width = Math.round(r.width * dpr);
      canvas.height = Math.round(r.height * dpr);
      canvas.style.width = `${r.width}px`;
      canvas.style.height = `${r.height}px`;
      dirty.current = true;
    };
    const ro = new ResizeObserver(resize);
    ro.observe(wrapRef.current!);
    resize();

    const frame = () => {
      const g = geo();
      if (g) {
        const a = challenge.anchor.close;
        const range = chartRef.current!.timeScale().getVisibleLogicalRange();
        const sig = `${range?.from}|${range?.to}|${g.w}|${g.h}|${g.y(a)}|${g.y(a * 1.01)}`;
        if (sig !== lastSig || dirty.current) {
          lastSig = sig;
          dirty.current = false;
          draw(ctx, g);
        }
      }
      raf = requestAnimationFrame(frame);
    };
    raf = requestAnimationFrame(frame);
    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [challenge.attempt_id]);

  function draw(ctx: CanvasRenderingContext2D, g: NonNullable<ReturnType<typeof geo>>) {
    const p = propsRef.current;
    const c = palette();
    const dpr = window.devicePixelRatio || 1;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, ctx.canvas.width, ctx.canvas.height);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.save();
    ctx.beginPath();
    ctx.rect(0, 0, g.w, g.h);
    ctx.clip();

    // Prediction zone
    const bx = g.x(nVis - 0.5);
    const revealedAll = (p.revealed?.length ?? 0) >= nSlots;
    if (bx !== null && bx < g.w) {
      const zx = Math.max(0, bx);
      const grad = ctx.createLinearGradient(zx, 0, g.w, 0);
      grad.addColorStop(0, hexA(c.accent, p.locked ? 0.03 : 0.08));
      grad.addColorStop(1, hexA(c.accent, 0.015));
      ctx.fillStyle = grad;
      ctx.fillRect(zx, 0, g.w - zx, g.h);
      if (bx >= 0) {
        ctx.strokeStyle = hexA(c.accent, 0.7);
        ctx.setLineDash([4, 4]);
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(bx, 0);
        ctx.lineTo(bx, g.h);
        ctx.stroke();
        ctx.setLineDash([]);
      }
      ctx.font = "600 10px var(--font-geist-sans), system-ui";
      ctx.fillStyle = hexA(c.accent, 0.9);
      const label = revealedAll ? "ACTUAL vs PREDICTED" : p.locked ? "REVEALING…" : "PREDICTION ZONE · FUTURE HIDDEN";
      ctx.fillText(label, zx + 8, 16);
    }

    // Session separators & labels
    ctx.font = "500 10px var(--font-geist-sans), system-ui";
    for (const s of challenge.sessions) {
      const i = timeIndex.get(s.time);
      if (i === undefined) continue;
      const x = g.x(i - 0.5);
      if (x === null || x < 0 || x > g.w) continue;
      ctx.strokeStyle = hexA(c.text.startsWith("#") ? c.text : "#8c95a8", 0.18);
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(x, 0);
      ctx.lineTo(x, g.h);
      ctx.stroke();
      ctx.fillStyle = c.faint;
      ctx.fillText(s.label, x + 6, g.h - 8);
    }

    // Trade plan: entry / stop / target from the anchor into the future zone
    const ax0 = g.x(nVis - 1);
    if (p.trade && ax0 !== null) {
      const t = p.trade;
      const ye = g.y(t.entry), ys = g.y(t.stop), yt = g.y(t.target);
      if (ye !== null && ys !== null && yt !== null) {
        const x0 = Math.max(0, ax0), x1 = g.w;
        ctx.fillStyle = hexA(c.up, 0.08);
        ctx.fillRect(x0, Math.min(ye, yt), x1 - x0, Math.abs(yt - ye));
        ctx.fillStyle = hexA(c.down, 0.08);
        ctx.fillRect(x0, Math.min(ye, ys), x1 - x0, Math.abs(ys - ye));
        const rr = Math.abs(t.target - t.entry) / Math.max(1e-9, Math.abs(t.entry - t.stop));
        const lines: [number, string, string][] = [
          [yt, c.up, `TP ${fmtPrice(t.target)}`],
          [ye, c.accent, `${t.side === "long" ? "LONG" : "SHORT"} ${fmtPrice(t.entry)} · ${rr.toFixed(1)}R`],
          [ys, c.down, `SL ${fmtPrice(t.stop)}`],
        ];
        ctx.font = "600 10px var(--font-geist-mono), monospace";
        for (const [y, col, label] of lines) {
          ctx.strokeStyle = col;
          ctx.lineWidth = 1;
          ctx.setLineDash(col === c.accent ? [] : [5, 3]);
          ctx.beginPath();
          ctx.moveTo(x0, y);
          ctx.lineTo(x1, y);
          ctx.stroke();
          ctx.setLineDash([]);
          const w = ctx.measureText(label).width + 8;
          ctx.fillStyle = col;
          ctx.fillRect(x1 - w - 4, y - 8, w, 15);
          ctx.fillStyle = "#fff";
          ctx.fillText(label, x1 - w, y + 3);
        }
      }
    }

    // Levels: support / resistance / liquidity rays from the bar they were marked on
    ctx.font = "600 10px var(--font-geist-mono), monospace";
    for (const lv of p.annotations.levels) {
      const y = g.y(lv.price);
      if (y === null || y < 0 || y > g.h) continue;
      const st = LEVEL_STYLE[lv.kind] ?? LEVEL_STYLE.poi;
      const i = lv.time !== null ? timeIndex.get(lv.time) : undefined;
      const xs = i !== undefined ? Math.max(0, g.x(i) ?? 0) : 0;
      if (xs > g.w) continue;
      ctx.strokeStyle = st.color;
      ctx.lineWidth = lv.kind === "poi" ? 6 : 1.25;
      ctx.globalAlpha = lv.kind === "poi" ? 0.35 : 0.9;
      ctx.setLineDash(st.dash);
      ctx.beginPath();
      ctx.moveTo(xs, y);
      ctx.lineTo(g.w, y);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.globalAlpha = 1;
      if (i !== undefined) {
        ctx.fillStyle = st.color;
        ctx.beginPath();
        ctx.arc(xs, y, 3, 0, Math.PI * 2);
        ctx.fill();
      }
      const label = `${st.short} ${fmtPrice(lv.price)}`;
      ctx.fillStyle = st.color;
      ctx.fillText(label, Math.max(xs + 6, 6), y - 4);
    }

    // Trendlines (+ preview)
    const tls = [...p.annotations.trendlines];
    if (gesture.current?.type === "trend" && gesture.current.t2 !== undefined) tls.push(gesture.current);
    ctx.lineWidth = 1.5;
    for (const t of tls) {
      const i1 = timeIndex.get(t.t1), i2 = timeIndex.get(t.t2);
      if (i1 === undefined || i2 === undefined) continue;
      const x1 = g.x(i1), y1 = g.y(t.p1), x2 = g.x(i2), y2 = g.y(t.p2);
      if (x1 === null || x2 === null || y1 === null || y2 === null) continue;
      ctx.strokeStyle = c.warn;
      ctx.beginPath();
      ctx.moveTo(x1, y1);
      ctx.lineTo(x2, y2);
      ctx.stroke();
      ctx.fillStyle = c.warn;
      for (const [x, y] of [[x1, y1], [x2, y2]]) {
        ctx.beginPath();
        ctx.arc(x, y, 3, 0, Math.PI * 2);
        ctx.fill();
      }
    }

    // Prediction path
    const pts = live.current.points ?? p.points;
    const ax = g.x(nVis - 1), ay = g.y(challenge.anchor.close);
    if (ax !== null && ay !== null) {
      const coords: [number, number][] = [[ax, ay]];
      for (const v of pts) {
        const x = g.x(nVis + v.slot), y = g.y(v.price);
        if (x !== null && y !== null) coords.push([x, y]);
      }
      if (coords.length > 1) {
        ctx.save();
        ctx.lineJoin = "round";
        ctx.lineCap = "round";
        ctx.shadowColor = c.accent;
        ctx.shadowBlur = revealedAll ? 6 : 12;
        ctx.strokeStyle = c.accent;
        ctx.lineWidth = 2.5;
        ctx.beginPath();
        coords.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
        ctx.stroke();
        ctx.restore();
        const [ex, ey] = coords[coords.length - 1];
        ctx.fillStyle = c.accent;
        ctx.beginPath();
        ctx.arc(ex, ey, 4, 0, Math.PI * 2);
        ctx.fill();
        // End label
        const last = pts[pts.length - 1];
        if (last) {
          const txt = fmtPrice(last.price);
          ctx.font = "600 11px var(--font-geist-mono), monospace";
          const w = ctx.measureText(txt).width + 10;
          const lx = Math.min(ex + 8, g.w - w - 2);
          ctx.fillStyle = c.accent;
          ctx.fillRect(lx, ey - 9, w, 18);
          ctx.fillStyle = "#fff";
          ctx.fillText(txt, lx + 5, ey + 4);
        }
      }
      // Anchor marker
      ctx.strokeStyle = c.accent;
      ctx.fillStyle = c.bg;
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(ax, ay, 4.5, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
      // Editable handles
      if (p.tool === "edit" && !p.locked) {
        pts.forEach((v, i) => {
          const x = g.x(nVis + v.slot), y = g.y(v.price);
          if (x === null || y === null) return;
          ctx.beginPath();
          ctx.arc(x, y, hover.current === i ? 7 : 5, 0, Math.PI * 2);
          ctx.fillStyle = hover.current === i ? c.accent : c.bg;
          ctx.fill();
          ctx.strokeStyle = c.accent;
          ctx.lineWidth = 2;
          ctx.stroke();
        });
      }
    }

    // Result markers (level touches, trade fill / exit)
    for (const m of p.marks ?? []) {
      const i = timeIndex.get(m.time);
      if (i === undefined) continue;
      const x = g.x(i), y = g.y(m.price);
      if (x === null || y === null) continue;
      ctx.fillStyle = m.color;
      ctx.strokeStyle = c.bg;
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(x, y, 5, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
      if (m.label) {
        ctx.font = "600 10px var(--font-geist-sans), system-ui";
        ctx.fillText(m.label, x + 7, y + 14);
      }
    }

    // Drawing crosshair (chart crosshair is inactive while a drawing tool owns input)
    if (p.tool !== "pan" && pointer.current) {
      const { x, y } = pointer.current;
      ctx.strokeStyle = hexA(c.accent, 0.45);
      ctx.setLineDash([3, 3]);
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(x, 0);
      ctx.lineTo(x, g.h);
      ctx.moveTo(0, y);
      ctx.lineTo(g.w, y);
      ctx.stroke();
      ctx.setLineDash([]);
      const price = g.price(y);
      const logical = g.logical(x);
      if (price !== null && logical !== null) {
        const idx = Math.round(logical);
        const t = allTimes[Math.max(0, Math.min(allTimes.length - 1, idx))];
        const txt = `${fmtPrice(price)}  ·  ${fmt.crosshair(t)}`;
        ctx.font = "500 11px var(--font-geist-mono), monospace";
        const w = ctx.measureText(txt).width + 12;
        const lx = Math.min(x + 10, g.w - w - 4);
        const ly = Math.max(4, y - 26);
        ctx.fillStyle = hexA("#000000", 0.6);
        ctx.fillRect(lx, ly, w, 18);
        ctx.fillStyle = "#fff";
        ctx.fillText(txt, lx + 6, ly + 13);
      }
    }
    ctx.restore();
  }

  // ------------------------------------------------------------ input
  const local = (e: React.PointerEvent | React.MouseEvent) => {
    const r = canvasRef.current!.getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  };

  const slotAt = (g: NonNullable<ReturnType<typeof geo>>, x: number) => {
    const l = g.logical(x);
    if (l === null) return null;
    return Math.max(0, Math.min(nSlots - 1, Math.round(l - nVis)));
  };

  const nearestVertex = (g: NonNullable<ReturnType<typeof geo>>, x: number, y: number, pts: PredPoint[], radius: number) => {
    let best = -1, bestD = radius;
    pts.forEach((v, i) => {
      const vx = g.x(nVis + v.slot), vy = g.y(v.price);
      if (vx === null || vy === null) return;
      const d = Math.hypot(vx - x, vy - y);
      if (d <= bestD) { bestD = d; best = i; }
    });
    return best;
  };

  const timeAt = (g: NonNullable<ReturnType<typeof geo>>, x: number) => {
    const l = g.logical(x);
    if (l === null) return null;
    return allTimes[Math.max(0, Math.min(allTimes.length - 1, Math.round(l)))];
  };

  const eraseAt = (g: NonNullable<ReturnType<typeof geo>>, x: number, y: number) => {
    const p = propsRef.current;
    let changedPts = false;
    if (!p.locked) {
      const pts = live.current.points ?? p.points;
      const kept = pts.filter((v) => {
        const vx = g.x(nVis + v.slot), vy = g.y(v.price);
        return vx === null || vy === null || Math.hypot(vx - x, vy - y) > 14;
      });
      if (kept.length !== pts.length) {
        live.current.points = kept;
        changedPts = true;
        p.onPointsChange?.(kept, false);
      }
    }
    const a = p.annotations;
    const hl = a.levels.filter((lv) => {
      const hy = g.y(lv.price);
      const i = lv.time !== null ? timeIndex.get(lv.time) : undefined;
      const xs = i !== undefined ? g.x(i) ?? 0 : 0;
      return hy === null || Math.abs(hy - y) > 6 || x < xs - 6;
    });
    const tl = a.trendlines.filter((t) => {
      const i1 = timeIndex.get(t.t1), i2 = timeIndex.get(t.t2);
      if (i1 === undefined || i2 === undefined) return true;
      const x1 = g.x(i1), y1 = g.y(t.p1), x2 = g.x(i2), y2 = g.y(t.p2);
      if (x1 === null || x2 === null || y1 === null || y2 === null) return true;
      return distToSegment(x, y, x1, y1, x2, y2) > 8;
    });
    if (hl.length !== a.levels.length || tl.length !== a.trendlines.length) p.onAnnotationsChange?.({ levels: hl, trendlines: tl });
    if (changedPts) gesture.current = { ...(gesture.current ?? {}), type: "erase", changed: true };
  };

  const onPointerDown = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const g = geo();
    const p = propsRef.current;
    if (!g || p.tool === "pan") return;
    const { x, y } = local(e);
    if (x > g.w || y > g.h) return;
    e.preventDefault();
    canvasRef.current!.setPointerCapture(e.pointerId);
    const price = g.price(y);
    if (price === null) return;

    if (p.tool === "draw" && !p.locked) {
      // Prediction vertices live only in the future zone; a stroke started left of it
      // is clamped to the first future slot.
      const slot = slotAt(g, x)!;
      const pr = clampPrice(price);
      live.current.points = writeSegment(p.points, slot, pr, slot, pr);
      gesture.current = { type: "draw", lastSlot: slot, lastPrice: pr, min: slot, max: slot };
      p.onPointsChange?.(live.current.points, false);
    } else if (p.tool === "edit" && !p.locked) {
      const pts = p.points;
      let i = nearestVertex(g, x, y, pts, 12);
      if (i >= 0) {
        const now = performance.now();
        if (lastTap.current && now - lastTap.current.t < 320 && lastTap.current.slot === pts[i].slot) {
          // double-tap / double-click deletes a vertex
          const next = pts.filter((_, k) => k !== i);
          lastTap.current = null;
          p.onPointsChange?.(next, true);
          return;
        }
        lastTap.current = { t: now, slot: pts[i].slot };
      } else {
        // Insert a vertex when pressing on the path
        const slot = slotAt(g, x);
        if (slot === null || pts.some((v) => v.slot === slot)) return;
        const coords = [[g.x(nVis - 1), g.y(challenge.anchor.close)], ...pts.map((v) => [g.x(nVis + v.slot), g.y(v.price)])];
        let onPath = false;
        for (let k = 1; k < coords.length; k++) {
          const [x1, y1] = coords[k - 1], [x2, y2] = coords[k];
          if (x1 !== null && y1 !== null && x2 !== null && y2 !== null && distToSegment(x, y, x1, y1, x2, y2) < 10) onPath = true;
        }
        if (!onPath) return;
        const next = [...pts, { slot, price: clampPrice(price) }].sort((a, b) => a.slot - b.slot);
        i = next.findIndex((v) => v.slot === slot);
        live.current.points = next;
        p.onPointsChange?.(next, false);
      }
      gesture.current = { type: "edit", index: i };
    } else if (p.tool === "erase") {
      gesture.current = { type: "erase", changed: false };
      eraseAt(g, x, y);
    } else if (p.tool === "level" || p.tool === "liquidity") {
      if (p.annotations.levels.length >= MAX_LEVELS) return;
      const above = price >= challenge.anchor.close;
      const kind: LevelKind = p.tool === "level" ? (above ? "resistance" : "support") : above ? "bsl" : "ssl";
      const lv: Level = { kind, price: Number(clampPrice(price).toFixed(2)), time: timeAt(g, x) };
      p.onAnnotationsChange?.({ ...p.annotations, levels: [...p.annotations.levels, lv] });
    } else if (p.tool === "trend") {
      const t = timeAt(g, x);
      if (t !== null) gesture.current = { type: "trend", t1: t, p1: price, sx: x, sy: y };
    }
    dirty.current = true;
  };

  const onPointerMove = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const g = geo();
    const p = propsRef.current;
    if (!g) return;
    const { x, y } = local(e);
    pointer.current = x <= g.w && y <= g.h ? { x, y } : null;
    dirty.current = true;
    const gs = gesture.current;
    const price = g.price(Math.max(0, Math.min(g.h, y)));
    if (price === null) return;
    if (!gs) {
      if (p.tool === "edit") {
        const i = nearestVertex(g, x, y, p.points, 12);
        hover.current = i >= 0 ? i : null;
      }
      return;
    }
    if (gs.type === "draw") {
      const slot = slotAt(g, x);
      if (slot === null) return;
      const pr = clampPrice(price);
      live.current.points = writeSegment(live.current.points ?? p.points, gs.lastSlot, gs.lastPrice, slot, pr);
      gs.lastSlot = slot;
      gs.lastPrice = pr;
      gs.min = Math.min(gs.min, slot);
      gs.max = Math.max(gs.max, slot);
      p.onPointsChange?.(live.current.points, false);
    } else if (gs.type === "edit") {
      const pts = [...(live.current.points ?? p.points)];
      const i = gs.index;
      const lo = i > 0 ? pts[i - 1].slot + 1 : 0;
      const hi = i < pts.length - 1 ? pts[i + 1].slot - 1 : nSlots - 1;
      const slot = Math.max(lo, Math.min(hi, slotAt(g, x) ?? pts[i].slot));
      pts[i] = { slot, price: clampPrice(price) };
      live.current.points = pts;
      hover.current = i;
      p.onPointsChange?.(pts, false);
    } else if (gs.type === "erase") {
      eraseAt(g, x, y);
    } else if (gs.type === "trend") {
      const t = timeAt(g, x);
      if (t !== null) {
        gs.t2 = t;
        gs.p2 = price;
      }
    }
  };

  const onPointerUp = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const g = geo();
    const p = propsRef.current;
    const gs = gesture.current;
    gesture.current = null;
    if (canvasRef.current?.hasPointerCapture(e.pointerId)) canvasRef.current.releasePointerCapture(e.pointerId);
    if (!g || !gs) return;
    if (gs.type === "draw" && live.current.points) {
      const toXY = (v: PredPoint): [number, number] | null => {
        const x = g.x(nVis + v.slot), y = g.y(v.price);
        return x === null || y === null ? null : [x, y];
      };
      const simplified = simplify(live.current.points, toXY, 1.2, [gs.min, gs.max]);
      live.current.points = null;
      p.onPointsChange?.(simplified, true);
    } else if (gs.type === "edit" && live.current.points) {
      const pts = live.current.points;
      live.current.points = null;
      p.onPointsChange?.(pts, true);
    } else if (gs.type === "erase") {
      if (gs.changed && live.current.points) p.onPointsChange?.(live.current.points, true);
      live.current.points = null;
    } else if (gs.type === "trend" && gs.t2 !== undefined) {
      const { x, y } = local(e);
      if (Math.hypot(x - gs.sx, y - gs.sy) > 6) {
        p.onAnnotationsChange?.({ ...p.annotations, trendlines: [...p.annotations.trendlines, { t1: gs.t1, p1: gs.p1, t2: gs.t2, p2: gs.p2 }] });
      }
    }
    dirty.current = true;
  };

  const cursor = props.tool === "erase" ? "cell" : props.tool === "edit" ? "grab" : "crosshair";
  return (
    <div ref={wrapRef} className="relative h-full w-full select-none">
      <div ref={chartBox} className="absolute inset-0 z-0" />
      <canvas
        ref={canvasRef}
        className="absolute left-0 top-0 z-10"
        style={{ pointerEvents: props.tool === "pan" ? "none" : "auto", touchAction: props.tool === "pan" ? "auto" : "none", cursor }}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerCancel={onPointerUp}
        onPointerLeave={() => { pointer.current = null; hover.current = null; dirty.current = true; }}
        onContextMenu={(e) => e.preventDefault()}
      />
    </div>
  );
}
