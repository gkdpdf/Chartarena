"""Player thesis: validation at lock time and evaluation against the actual candles.

Everything here works in *display* price units (blind attempts are rebased), because
that is what the player saw and drew. Evaluation runs only inside ``lock_and_score``,
after the prediction is final.
"""
from __future__ import annotations

import math
import re

import numpy as np
from fastapi import HTTPException

from .features import BIASES, LEVEL_KINDS, SETUPS, SIGNALS

MAX_LEVELS = 30
MAX_TAGS = 10
TAG_RE = re.compile(r"^[\w\- ]{1,24}$", re.UNICODE)
REACTION_BARS = 12  # one hour of 5-minute bars after a level is first touched
MARKET_ENTRY_ATR = 0.25  # entries this close to the last close fill at the next open


def _num(v, name: str, lo: float, hi: float) -> float:
    if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):
        raise HTTPException(422, f"{name} must be a number")
    if not (lo <= v <= hi):
        raise HTTPException(422, f"{name} {v} is outside the allowed range {lo:.2f}–{hi:.2f}")
    return round(float(v), 4)


def validate(raw: dict | None, levels: list[dict] | None, trade: dict | None,
             bounds: tuple[float, float], valid_times: set[int]) -> dict:
    raw = raw or {}
    lo, hi = bounds
    bias = raw.get("bias") or None
    if bias is not None and bias not in BIASES:
        raise HTTPException(422, "Unknown bias")
    setup = raw.get("setup") or None
    if setup is not None and setup not in SETUPS:
        raise HTTPException(422, "Unknown setup")
    signals = list(dict.fromkeys(raw.get("signals") or []))
    bad = [s for s in signals if s not in SIGNALS]
    if bad:
        raise HTTPException(422, f"Unknown signal(s): {', '.join(bad[:3])}")
    conf = raw.get("confidence")
    if conf is not None and (not isinstance(conf, int) or isinstance(conf, bool) or not 1 <= conf <= 5):
        raise HTTPException(422, "Confidence must be 1–5")
    tags = []
    for t in raw.get("tags") or []:
        t = str(t).strip().lower()
        if not t:
            continue
        if not TAG_RE.match(t):
            raise HTTPException(422, f"Tag '{t[:30]}' may use letters, numbers, spaces, '-' and '_' (max 24)")
        if t not in tags:
            tags.append(t)
    if len(tags) > MAX_TAGS:
        raise HTTPException(422, f"At most {MAX_TAGS} tags")
    notes = (raw.get("notes") or "").strip() or None
    if notes and len(notes) > 2000:
        raise HTTPException(422, "Notes are limited to 2000 characters")

    out_levels = []
    for lv in levels or []:
        kind = lv.get("kind")
        if kind not in LEVEL_KINDS:
            raise HTTPException(422, "Unknown level kind")
        price = _num(lv.get("price"), "Level price", lo, hi)
        t = lv.get("time")
        if t is not None and t not in valid_times:
            raise HTTPException(422, "Level time is not a chart bar")
        out_levels.append({"kind": kind, "price": price, "time": t})
    if len(out_levels) > MAX_LEVELS:
        raise HTTPException(422, f"At most {MAX_LEVELS} levels")

    out_trade = None
    if trade:
        side = trade.get("side")
        if side not in ("long", "short"):
            raise HTTPException(422, "Trade side must be long or short")
        e = _num(trade.get("entry"), "Entry", lo, hi)
        s = _num(trade.get("stop"), "Stop-loss", lo, hi)
        g = _num(trade.get("target"), "Target", lo, hi)
        if side == "long" and not (s < e < g):
            raise HTTPException(422, "For a long trade: stop-loss < entry < target")
        if side == "short" and not (g < e < s):
            raise HTTPException(422, "For a short trade: target < entry < stop-loss")
        out_trade = {"side": side, "entry": e, "stop": s, "target": g}

    return {"bias": bias, "setup": setup, "signals": signals, "confidence": conf, "tags": tags,
            "notes": notes, "levels": out_levels, "trade": out_trade}


def actual_bias(anchor: float, final: float, atr: float, bars: int, flat_threshold: float) -> str:
    unit = max(atr, 1e-9) * math.sqrt(max(bars, 1))
    z = (final - anchor) / unit
    return "bullish" if z > flat_threshold else "bearish" if z < -flat_threshold else "sideways"


def evaluate_level(level: dict, anchor: float, o, h, l, c, atr: float) -> dict:
    price = level["price"]
    above = price >= anchor
    hits = np.nonzero(h >= price)[0] if above else np.nonzero(l <= price)[0]
    res = {
        "kind": level["kind"], "price": price, "side": "above" if above else "below",
        "distance_atr": round(abs(price - anchor) / atr, 2), "touched": bool(len(hits)),
    }
    if not len(hits):
        res["outcome"] = "untouched"
        return res
    i = int(hits[0])
    j = min(len(c), i + REACTION_BARS + 1)
    if above:
        penetration = float(h[i:j].max() - price)
        reversal = float(price - l[i:j].min())
        end_beyond = float(c[j - 1] - price)
    else:
        penetration = float(price - l[i:j].min())
        reversal = float(h[i:j].max() - price)
        end_beyond = float(price - c[j - 1])
    if end_beyond < 0 and reversal >= 2 * atr:
        outcome = "reversed"
    elif end_beyond >= atr:
        outcome = "broke"
    else:
        outcome = "chop"
    res.update({
        "outcome": outcome, "touch_bar": i, "gapped": bool(i == 0 and (o[0] >= price if above else o[0] <= price)),
        "penetration_atr": round(penetration / atr, 2), "reversal_atr": round(reversal / atr, 2),
    })
    return res


def simulate_trade(side: str, entry: float | None, stop_dist: float | None, stop: float | None,
                   target: float | None, o, h, l, c, anchor: float, atr: float, target_dist: float | None = None) -> dict:
    """Bar-by-bar fill & exit. ``entry=None`` (or within MARKET_ENTRY_ATR of the anchor)
    means a market order at the first open. When a bar touches both stop and target the
    stop is assumed first (conservative). Gaps through a level fill at the open."""
    long = side == "long"
    n = len(c)
    fill_i, fill = None, None
    market = entry is None or abs(entry - anchor) <= MARKET_ENTRY_ATR * atr
    if market:
        fill_i, fill = 0, float(o[0])
    else:
        # A resting order above the market triggers when price trades up to it, one below
        # when price trades down to it. If a bar opens beyond the level it fills at the open.
        above = entry > anchor
        for i in range(n):
            if (above and o[i] >= entry) or (not above and o[i] <= entry):
                fill_i, fill = i, float(o[i])
                break
            if l[i] <= entry <= h[i]:
                fill_i, fill = i, float(entry)
                break
    if fill_i is None:
        return {"filled": False, "exit_reason": "not_filled", "r": 0.0, "ret_atr": 0.0}
    if stop is None and stop_dist is not None:
        stop = fill - stop_dist if long else fill + stop_dist
    if target is None and target_dist is not None:
        target = fill + target_dist if long else fill - target_dist
    risk = abs(fill - stop) if stop is not None else None
    sgn = 1 if long else -1
    exit_i, exit_p, reason = n - 1, float(c[-1]), "time"
    mfe = mae = 0.0
    for i in range(fill_i, n):
        hi_, lo_ = float(h[i]), float(l[i])
        mfe = max(mfe, (hi_ - fill) if long else (fill - lo_))
        mae = max(mae, (fill - lo_) if long else (hi_ - fill))
        if stop is not None and ((long and lo_ <= stop) or (not long and hi_ >= stop)):
            gap_through = i > fill_i and ((long and o[i] < stop) or (not long and o[i] > stop))
            exit_i, exit_p, reason = i, float(o[i]) if gap_through else float(stop), "stop"
            break
        if target is not None and ((long and hi_ >= target) or (not long and lo_ <= target)):
            gap_through = i > fill_i and ((long and o[i] > target) or (not long and o[i] < target))
            exit_i, exit_p, reason = i, float(o[i]) if gap_through else float(target), "target"
            break
    pnl = (exit_p - fill) * sgn
    out = {
        "filled": True, "fill_price": round(fill, 4), "fill_bar": int(fill_i), "market_entry": market,
        "exit_price": round(exit_p, 4), "exit_bar": int(exit_i), "exit_reason": reason,
        "ret_atr": round(pnl / atr, 3), "ret_pct": round(pnl / fill * 100, 4),
        "mfe_atr": round(mfe / atr, 2), "mae_atr": round(mae / atr, 2),
    }
    if risk:
        out["r"] = round(pnl / risk, 3)
        out["mfe_r"] = round(mfe / risk, 2)
        out["mae_r"] = round(mae / risk, 2)
    return out


def evaluate(th: dict, anchor: float, o, h, l, c, atr: float, flat_threshold: float) -> dict:
    atr = max(float(atr), 1e-9)
    act = actual_bias(anchor, float(c[-1]), atr, len(c), flat_threshold)
    ev: dict = {
        "actual_bias": act,
        "bias_correct": (th["bias"] == act) if th.get("bias") else None,
        "levels": [evaluate_level(lv, anchor, o, h, l, c, atr) for lv in th.get("levels", [])],
        "trade": None,
    }
    t = th.get("trade")
    if t:
        planned_rr = abs(t["target"] - t["entry"]) / max(abs(t["entry"] - t["stop"]), 1e-9)
        sim = simulate_trade(t["side"], t["entry"], None, t["stop"], t["target"], o, h, l, c, anchor, atr)
        ev["trade"] = {**sim, "planned_rr": round(planned_rr, 2)}
    return ev
