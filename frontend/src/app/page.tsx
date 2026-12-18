"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Brain, Calendar, Compass, EyeOff, Lock, Shield, Target, TrendingUp, Zap } from "lucide-react";
import { useAuth } from "@/lib/auth";
import { api } from "@/lib/api";
import type { Meta } from "@/lib/types";
import { Disclaimer, LinkButton, SyntheticBadge } from "@/components/ui";

function HeroChart() {
  // Decorative SVG illustration (not market data).
  const candles = [
    [40, 52, 36, 48], [48, 50, 41, 44], [44, 58, 43, 56], [56, 60, 50, 52], [52, 54, 45, 47], [47, 53, 44, 51],
    [51, 64, 50, 62], [62, 66, 57, 59], [59, 61, 52, 55], [55, 70, 54, 68], [68, 72, 63, 65], [65, 67, 58, 60],
  ];
  const y = (v: number) => 200 - v * 2.4;
  return (
    <svg viewBox="0 0 520 220" className="w-full">
      <defs>
        <linearGradient id="zone" x1="0" x2="1"><stop offset="0" stopColor="var(--accent)" stopOpacity="0.14" /><stop offset="1" stopColor="var(--accent)" stopOpacity="0" /></linearGradient>
        <filter id="glow"><feGaussianBlur stdDeviation="3" result="b" /><feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge></filter>
      </defs>
      <rect x="300" y="0" width="220" height="220" fill="url(#zone)" />
      <line x1="300" x2="300" y1="0" y2="220" stroke="var(--accent)" strokeDasharray="4 4" opacity="0.7" />
      <text x="310" y="18" fontSize="10" fill="var(--accent)" fontWeight="600">PREDICTION ZONE</text>
      {candles.map(([o, h, l, c], i) => {
        const x = 20 + i * 23;
        const up = c >= o;
        return (
          <g key={i}>
            <line x1={x} x2={x} y1={y(h)} y2={y(l)} stroke={up ? "var(--up)" : "var(--down)"} />
            <rect x={x - 6} width="12" y={y(Math.max(o, c))} height={Math.max(2, Math.abs(y(o) - y(c)))} fill={up ? "var(--up)" : "var(--down)"} rx="1.5" />
          </g>
        );
      })}
      <path d={`M ${20 + 11 * 23} ${y(60)} C 330 ${y(56)}, 350 ${y(50)}, 380 ${y(54)} S 440 ${y(72)}, 505 ${y(78)}`} fill="none" stroke="var(--accent)" strokeWidth="3" filter="url(#glow)" className="animate-pulse-line" />
      <circle cx={20 + 11 * 23} cy={y(60)} r="4.5" fill="var(--panel)" stroke="var(--accent)" strokeWidth="2" />
    </svg>
  );
}

const MODES = [
  { icon: Zap, title: "Quick Prediction", text: "Read 3–5 sessions of 5-minute candles and forecast the next session." },
  { icon: TrendingUp, title: "Swing Predictor", text: "Stretch your view across the next 2–3 trading sessions." },
  { icon: EyeOff, title: "Blind Chart", text: "Dates, symbol and price level hidden. Pure price action." },
  { icon: Calendar, title: "Daily Challenge", text: "Everyone gets the same chart each day. One shot. Fair leaderboard." },
  { icon: Compass, title: "Market Regimes", text: "Trends, ranges, breakouts, fakeouts, reversals and gaps. Call the regime for bonus XP." },
];

export default function Landing() {
  const { user } = useAuth();
  const [meta, setMeta] = useState<Meta | null>(null);
  useEffect(() => { api<Meta>("/meta").then(setMeta).catch(() => {}); }, []);
  const cta = user ? "/play" : "/signup";
  return (
    <div className="relative overflow-hidden">
      <div className="grid-bg pointer-events-none absolute inset-0 opacity-60" />
      <section className="relative mx-auto grid max-w-6xl items-center gap-10 px-4 pb-16 pt-16 md:grid-cols-[1.05fr_1fr] md:pt-24">
        <div className="animate-rise">
          <div className="mb-4 inline-flex items-center gap-2 rounded-full border border-line-2 bg-panel/70 px-3 py-1 text-xs text-muted">
            <Brain size={13} className="text-accent" /> Skill-based chart reading game · Indian markets
          </div>
          <h1 className="text-4xl font-semibold leading-[1.1] tracking-tight md:text-6xl">
            Master the market <span className="text-accent">before it moves.</span>
          </h1>
          <p className="mt-5 max-w-xl text-lg text-muted">
            ChartArena hides the future. Study historical NIFTY 50, BANK NIFTY, SENSEX and stock candles, draw where you think price goes
            next, lock it in, and watch the real candles replay over your forecast.
          </p>
          <div className="mt-8 flex flex-wrap gap-3">
            <LinkButton href={cta}>{user ? "Enter the arena" : "Start predicting free"}</LinkButton>
            {!user && <LinkButton href="/login" variant="outline">I have an account</LinkButton>}
          </div>
          {meta?.any_synthetic && (
            <div className="mt-6 flex items-center gap-2 text-xs text-muted"><SyntheticBadge /> This instance runs on generated demo candles until an admin imports licensed historical data.</div>
          )}
        </div>
        <div className="animate-rise rounded-2xl border border-line bg-panel/80 p-4 shadow-2xl backdrop-blur [animation-delay:120ms]">
          <HeroChart />
          <div className="mt-3 grid grid-cols-3 gap-2 text-center text-xs">
            {[["Trend", "30%"], ["Path", "30%"], ["Close", "15%"]].map(([k, v]) => (
              <div key={k} className="rounded-lg border border-line bg-panel-2 py-2"><div className="text-muted">{k}</div><div className="num font-semibold">{v}</div></div>
            ))}
          </div>
        </div>
      </section>

      <section className="relative mx-auto max-w-6xl px-4 pb-16">
        <div className="grid gap-3 md:grid-cols-5">
          {MODES.map((m) => (
            <div key={m.title} className="rounded-xl border border-line bg-panel p-4 transition hover:border-accent/60">
              <m.icon size={20} className="text-accent" />
              <h3 className="mt-3 font-semibold">{m.title}</h3>
              <p className="mt-1 text-sm text-muted">{m.text}</p>
            </div>
          ))}
        </div>
      </section>

      <section className="relative mx-auto grid max-w-6xl gap-4 px-4 pb-20 md:grid-cols-3">
        {[
          { icon: Target, title: "Scored on more than the close", text: "Trend, bar-by-bar path, final price, swing points and volatility. Errors are normalised by the visible ATR, and the score is compared against flat and trend-following baselines." },
          { icon: Lock, title: "Zero data leakage", text: "Future candles never leave the server until you lock. Indicators use only visible data, and scoring happens server-side." },
          { icon: Shield, title: "Built for learning", text: "Rule-based explanations, mistake tracking and per-regime analytics show which market conditions you actually understand." },
        ].map((f) => (
          <div key={f.title} className="rounded-xl border border-line bg-panel p-5">
            <f.icon size={20} className="text-accent" />
            <h3 className="mt-3 font-semibold">{f.title}</h3>
            <p className="mt-2 text-sm leading-relaxed text-muted">{f.text}</p>
          </div>
        ))}
      </section>
      <footer className="border-t border-line">
        <div className="mx-auto flex max-w-6xl flex-col gap-3 px-4 py-6 md:flex-row md:items-center md:justify-between">
          <Disclaimer className="max-w-3xl" />
          <span className="text-xs text-faint">Charts by <a className="underline" href="https://www.tradingview.com/lightweight-charts/" target="_blank" rel="noreferrer">TradingView Lightweight Charts™</a></span>
        </div>
      </footer>
    </div>
  );
}
