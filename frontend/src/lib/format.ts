export function fmtPrice(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "—";
  return v.toLocaleString("en-IN", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function fmtSigned(v: number, digits = 2): string {
  return `${v >= 0 ? "+" : "−"}${fmtPrice(Math.abs(v), digits)}`;
}

export function fmtScore(v: number | null | undefined): string {
  if (v === null || v === undefined) return "—";
  return v.toFixed(1);
}

export function scoreColor(v: number): string {
  if (v >= 80) return "var(--up)";
  if (v >= 60) return "var(--accent)";
  if (v >= 40) return "var(--warn)";
  return "var(--down)";
}

const pad = (n: number) => String(n).padStart(2, "0");
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** Chart times are IST wall-clock encoded as UTC seconds (or fake "Day N" times in blind mode). */
export function makeTimeFormatters(timeMode: "ist" | "blind", blindBase: number) {
  const parts = (t: number) => {
    const d = new Date(t * 1000);
    return { d, day: Math.floor((t - blindBase) / 86400) + 1, hm: `${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}` };
  };
  const crosshair = (t: number) => {
    const { d, day, hm } = parts(t);
    if (timeMode === "blind") return `Day ${day} · ${hm}`;
    return `${pad(d.getUTCDate())} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()} · ${hm} IST`;
  };
  const tick = (t: number, isDayStart: boolean) => {
    const { d, day, hm } = parts(t);
    if (isDayStart) return timeMode === "blind" ? `Day ${day}` : `${pad(d.getUTCDate())} ${MONTHS[d.getUTCMonth()]}`;
    return hm;
  };
  return { crosshair, tick };
}

export function timeAgo(iso: string | null): string {
  if (!iso) return "";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}
