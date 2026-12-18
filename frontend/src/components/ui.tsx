"use client";

import Link from "next/link";
import { Info } from "lucide-react";
import { scoreColor } from "@/lib/format";

export function cx(...c: (string | false | null | undefined)[]) {
  return c.filter(Boolean).join(" ");
}

export function Card({ className, children, title, action }: { className?: string; children: React.ReactNode; title?: React.ReactNode; action?: React.ReactNode }) {
  return (
    <section className={cx("rounded-xl border border-line bg-panel", className)}>
      {title && (
        <header className="flex items-center justify-between gap-3 border-b border-line px-4 py-3">
          <h3 className="text-sm font-semibold tracking-wide text-text">{title}</h3>
          {action}
        </header>
      )}
      <div className="p-4">{children}</div>
    </section>
  );
}

type BtnProps = React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "ghost" | "outline" | "danger"; size?: "sm" | "md" | "lg" };

export function Button({ variant = "primary", size = "md", className, ...rest }: BtnProps) {
  return (
    <button
      {...rest}
      className={cx(
        "inline-flex items-center justify-center gap-2 rounded-lg font-medium transition disabled:cursor-not-allowed disabled:opacity-50",
        size === "sm" && "h-8 px-3 text-xs",
        size === "md" && "h-10 px-4 text-sm",
        size === "lg" && "h-12 px-6 text-base",
        variant === "primary" && "bg-accent text-white hover:brightness-110 shadow-[0_0_20px_var(--accent-glow)]",
        variant === "ghost" && "text-muted hover:bg-panel-2 hover:text-text",
        variant === "outline" && "border border-line-2 text-text hover:border-accent hover:text-accent",
        variant === "danger" && "border border-down/50 text-down hover:bg-down/10",
        className,
      )}
    />
  );
}

export function LinkButton({ href, children, variant = "primary", className }: { href: string; children: React.ReactNode; variant?: "primary" | "outline"; className?: string }) {
  return (
    <Link
      href={href}
      className={cx(
        "inline-flex h-11 items-center justify-center gap-2 rounded-lg px-5 text-sm font-medium transition",
        variant === "primary" ? "bg-accent text-white shadow-[0_0_24px_var(--accent-glow)] hover:brightness-110" : "border border-line-2 text-text hover:border-accent hover:text-accent",
        className,
      )}
    >
      {children}
    </Link>
  );
}

export function SyntheticBadge({ className }: { className?: string }) {
  return (
    <span
      title="This chart uses synthetic, computer-generated demo data. It is NOT real NSE/BSE market history."
      className={cx("inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-md border border-warn/40 bg-warn/10 px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wider text-warn", className)}
    >
      <Info size={12} /> Synthetic demo data
    </span>
  );
}

export function Pill({ children, className }: { children: React.ReactNode; className?: string }) {
  return <span className={cx("inline-flex items-center gap-1 rounded-full border border-line-2 bg-panel-2 px-2.5 py-0.5 text-xs text-muted", className)}>{children}</span>;
}

export function ScoreRing({ value, size = 140, label = "Score" }: { value: number; size?: number; label?: string }) {
  const r = size / 2 - 10;
  const c = 2 * Math.PI * r;
  const pct = Math.max(0, Math.min(100, value)) / 100;
  return (
    <div className="relative" style={{ width: size, height: size }}>
      <svg width={size} height={size} className="-rotate-90">
        <circle cx={size / 2} cy={size / 2} r={r} stroke="var(--line)" strokeWidth={9} fill="none" />
        <circle
          cx={size / 2} cy={size / 2} r={r} stroke={scoreColor(value)} strokeWidth={9} fill="none" strokeLinecap="round"
          strokeDasharray={c} strokeDashoffset={c * (1 - pct)} style={{ transition: "stroke-dashoffset 1.2s ease-out", filter: `drop-shadow(0 0 6px ${scoreColor(value)})` }}
        />
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center">
        <span className="num text-4xl font-bold" style={{ color: scoreColor(value) }}>{value.toFixed(1)}</span>
        <span className="text-[11px] uppercase tracking-widest text-muted">{label} / 100</span>
      </div>
    </div>
  );
}

export function Bar({ value, max = 100, color }: { value: number; max?: number; color?: string }) {
  const pct = Math.max(0, Math.min(1, value / max)) * 100;
  return (
    <div className="h-2 w-full overflow-hidden rounded-full bg-line">
      <div className="h-full rounded-full transition-[width] duration-700" style={{ width: `${pct}%`, background: color ?? scoreColor(value) }} />
    </div>
  );
}

export function Stat({ label, value, sub, accent }: { label: string; value: React.ReactNode; sub?: React.ReactNode; accent?: string }) {
  return (
    <div className="rounded-xl border border-line bg-panel p-4">
      <div className="text-xs uppercase tracking-wider text-muted">{label}</div>
      <div className="num mt-1 text-2xl font-semibold" style={accent ? { color: accent } : undefined}>{value}</div>
      {sub && <div className="mt-1 text-xs text-faint">{sub}</div>}
    </div>
  );
}

export function Spinner({ label }: { label?: string }) {
  return (
    <div className="flex items-center justify-center gap-3 py-16 text-muted">
      <span className="h-5 w-5 animate-spin rounded-full border-2 border-line-2 border-t-accent" />
      {label && <span className="text-sm">{label}</span>}
    </div>
  );
}

export function ErrorBox({ message }: { message: string }) {
  return <div className="rounded-lg border border-down/40 bg-down/10 px-4 py-3 text-sm text-down">{message}</div>;
}

export function Disclaimer({ className }: { className?: string }) {
  return (
    <p className={cx("text-xs leading-relaxed text-faint", className)}>
      ChartArena is an educational, skill-based game. Scores measure how closely a drawing matched historical price
      action; they are not a verified probability of profitable trading and are not investment advice. No real money is
      involved.
    </p>
  );
}

/** Minimal responsive SVG line chart for analytics. */
export function MiniLineChart({ series, height = 180 }: { series: { name: string; color: string; values: number[] }[]; height?: number }) {
  const n = Math.max(...series.map((s) => s.values.length), 0);
  if (n === 0) return <div className="py-10 text-center text-sm text-muted">No games yet</div>;
  const W = 600, H = height, pad = 28;
  const x = (i: number) => pad + (n === 1 ? (W - 2 * pad) / 2 : (i * (W - 2 * pad)) / (n - 1));
  const y = (v: number) => H - pad - (v / 100) * (H - 2 * pad);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" style={{ height }} preserveAspectRatio="none">
      {[0, 25, 50, 75, 100].map((g) => (
        <g key={g}>
          <line x1={pad} x2={W - pad} y1={y(g)} y2={y(g)} stroke="var(--line)" strokeDasharray="3 4" />
          <text x={4} y={y(g) + 4} fontSize="10" fill="var(--faint)">{g}</text>
        </g>
      ))}
      {series.map((s) => (
        <g key={s.name}>
          <polyline fill="none" stroke={s.color} strokeWidth={2} points={s.values.map((v, i) => `${x(i)},${y(v)}`).join(" ")} vectorEffect="non-scaling-stroke" />
          {s.values.length <= 40 && s.values.map((v, i) => <circle key={i} cx={x(i)} cy={y(v)} r={2.5} fill={s.color} />)}
        </g>
      ))}
    </svg>
  );
}
