"""Market snapshot features for Strategy Lab.

``snapshot`` looks ONLY at the visible candles, so it is safe to show before a
prediction is locked and is what both the player's thesis and the backtester condition
on. Distances are expressed in units of the visible 5-minute ATR(14) so features are
comparable across instruments and price levels (and identical in blind mode, where
prices are rebased).

``outcome`` looks at the hidden candles and is SERVER-ONLY: it powers Strategy Lab
backtests and is never sent to a client for an unplayed window.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .. import indicators

# Numeric features a backtest rule may condition on: code -> (label, help)
NUMERIC_FEATURES: dict[str, tuple[str, str]] = {
    "rsi14": ("RSI 14", "Wilder RSI of the last visible bar (0–100)"),
    "ema_stack": ("EMA stack", "+1 if close > EMA20 > EMA50, −1 if close < EMA20 < EMA50, else 0"),
    "above_ema200": ("Above EMA 200", "1 if the last close is above EMA 200, else 0"),
    "close_vs_ema20_atr": ("Close vs EMA20 (ATR)", "(close − EMA20) ÷ ATR"),
    "close_vs_ema50_atr": ("Close vs EMA50 (ATR)", "(close − EMA50) ÷ ATR"),
    "ema20_slope_atr": ("EMA20 slope, 1h (ATR)", "EMA20 change over the last 12 bars ÷ ATR"),
    "last_hour_change_atr": ("Last hour move (ATR)", "Close change over the last 12 bars ÷ ATR"),
    "last_session_change_atr": ("Last session move (ATR)", "Last session close − its open, ÷ ATR"),
    "last_session_change_pct": ("Last session move (%)", "Last session close vs its open, in %"),
    "visible_change_atr": ("Whole window move (ATR)", "Last close − first visible open, ÷ ATR"),
    "gap_atr": ("Last session gap (ATR)", "Last session open − previous close, ÷ ATR"),
    "session_range_ratio": ("Last session range ratio", "Last session range ÷ average earlier session range"),
    "range_position": ("Position in visible range", "0 = at the visible low, 1 = at the visible high"),
    "session_position": ("Position in last session", "0 = at the session low, 1 = at the session high"),
    "dist_high_atr": ("Distance to visible high (ATR)", "(visible high − close) ÷ ATR"),
    "dist_low_atr": ("Distance to visible low (ATR)", "(close − visible low) ÷ ATR"),
    "dist_pdh_atr": ("Distance to prev-day high (ATR)", "(previous session high − close) ÷ ATR; negative = above it"),
    "dist_pdl_atr": ("Distance to prev-day low (ATR)", "(close − previous session low) ÷ ATR; negative = below it"),
    "session_streak": ("Session streak", "+n consecutive up sessions, −n consecutive down sessions"),
    "atr_pct": ("ATR (%)", "5-minute ATR as a percentage of price"),
    "vwap_dist_atr": ("Close vs VWAP (ATR)", "(close − session VWAP) ÷ ATR; only when volume exists"),
}

# Categorical buckets derived from the numeric features (for grouping & rules)
BUCKETS: dict[str, tuple[str, dict[str, str]]] = {
    "rsi_zone": ("RSI zone", {"oversold": "Oversold (<30)", "weak": "Weak (30–45)", "neutral": "Neutral (45–55)",
                              "strong": "Strong (55–70)", "overbought": "Overbought (>70)"}),
    "trend_state": ("EMA trend", {"bull_stack": "Bull stack", "bear_stack": "Bear stack", "mixed": "Mixed"}),
    "ema200_side": ("EMA 200 side", {"above": "Above EMA 200", "below": "Below EMA 200"}),
    "vol_state": ("Volatility", {"compressed": "Compressed", "normal": "Normal", "expanded": "Expanded"}),
    "gap_state": ("Last gap", {"gap_up": "Gap up", "gap_down": "Gap down", "none": "No gap"}),
    "last_session": ("Last session", {"up": "Up day", "down": "Down day", "flat": "Flat day"}),
    "position": ("Range position", {"near_high": "Near visible high", "middle": "Middle", "near_low": "Near visible low"}),
    "momentum": ("Last-hour momentum", {"up": "Rising", "down": "Falling", "flat": "Flat"}),
}

BIASES = {"bullish": "Bullish", "bearish": "Bearish", "sideways": "Sideways"}

SETUPS = {
    "trend_continuation": "Trend continuation",
    "pullback": "Pullback in trend",
    "breakout": "Breakout",
    "breakdown": "Breakdown",
    "range_reversion": "Range / mean reversion",
    "reversal": "Reversal",
    "liquidity_sweep": "Liquidity sweep & reverse",
    "gap_fill": "Gap fill",
    "gap_and_go": "Gap and go",
    "momentum": "Momentum",
    "other": "Other",
}

# Thesis signals. Those with an auto rule are also detected from the snapshot, so the
# lab can compare what you saw with what the data says was there.
SIGNALS: dict[str, str] = {
    "ema_bull_stack": "EMA bull stack (close > 20 > 50)",
    "ema_bear_stack": "EMA bear stack (close < 20 < 50)",
    "above_ema200": "Above EMA 200",
    "below_ema200": "Below EMA 200",
    "rsi_overbought": "RSI overbought",
    "rsi_oversold": "RSI oversold",
    "rsi_divergence": "RSI divergence",
    "higher_highs": "Higher highs & higher lows",
    "lower_lows": "Lower highs & lower lows",
    "range_compression": "Range compression",
    "vol_expansion": "Volatility expansion",
    "gap_up": "Gap up",
    "gap_down": "Gap down",
    "pdh_break": "Above previous-day high",
    "pdl_break": "Below previous-day low",
    "near_support": "At / near support",
    "near_resistance": "At / near resistance",
    "equal_highs": "Equal highs (buy-side liquidity)",
    "equal_lows": "Equal lows (sell-side liquidity)",
    "liquidity_grab": "Recent liquidity grab / stop hunt",
    "fvg": "Fair value gap / imbalance",
    "order_block": "Order block / supply-demand zone",
    "candle_pattern": "Reversal candle pattern",
    "volume_spike": "Volume spike",
    "above_vwap": "Above VWAP",
    "below_vwap": "Below VWAP",
}

LEVEL_KINDS = {
    "support": "Support",
    "resistance": "Resistance",
    "bsl": "Buy-side liquidity (stops above highs)",
    "ssl": "Sell-side liquidity (stops below lows)",
    "poi": "Point of interest / zone",
}


def _f(x: float) -> float | None:
    return round(float(x), 4) if x is not None and math.isfinite(float(x)) else None


def snapshot(vis: pd.DataFrame, has_volume: bool = False) -> dict:
    """Visible-only features. ``vis`` needs timestamp/open/high/low/close[/volume]."""
    o = vis["open"].to_numpy(float)
    h = vis["high"].to_numpy(float)
    l = vis["low"].to_numpy(float)
    c = vis["close"].to_numpy(float)
    n = len(c)
    atr = max(indicators.atr(h, l, c, 14), 1e-9)
    close = c[-1]
    e20, e50, e200 = (indicators.ema(c, p) for p in (20, 50, 200))
    r = indicators.rsi(c, 14)
    days = vis["timestamp"].dt.date.to_numpy()
    sess_dates = list(dict.fromkeys(days))
    by_day = [np.nonzero(days == d)[0] for d in sess_dates]
    last = by_day[-1]
    prev = by_day[-2] if len(by_day) > 1 else None

    def rng(ix):
        return h[ix].max() - l[ix].min()

    earlier = [rng(ix) for ix in by_day[:-1]] or [rng(last)]
    s_hi, s_lo = h[last].max(), l[last].min()
    v_hi, v_lo = h.max(), l.min()
    k = min(12, n - 1)

    streak = 0
    closes = [c[ix[-1]] for ix in by_day]
    opens0 = o[by_day[0][0]]
    for i in range(len(closes) - 1, -1, -1):
        ref = closes[i - 1] if i > 0 else opens0
        d = 1 if closes[i] > ref else -1 if closes[i] < ref else 0
        if d == 0 or (streak and np.sign(streak) != d):
            break
        streak += d

    f: dict = {
        "atr": _f(atr),
        "close": _f(close),
        "rsi14": _f(r[-1]),
        "ema_stack": 1 if close > e20[-1] > e50[-1] else -1 if close < e20[-1] < e50[-1] else 0,
        "above_ema200": (1 if close > e200[-1] else 0) if math.isfinite(e200[-1]) else None,
        "close_vs_ema20_atr": _f((close - e20[-1]) / atr),
        "close_vs_ema50_atr": _f((close - e50[-1]) / atr),
        "ema20_slope_atr": _f((e20[-1] - e20[-1 - k]) / atr) if n > 20 + k else None,
        "last_hour_change_atr": _f((close - c[-1 - k]) / atr),
        "last_session_change_atr": _f((close - o[last[0]]) / atr),
        "last_session_change_pct": _f((close / o[last[0]] - 1) * 100),
        "visible_change_atr": _f((close - o[0]) / atr),
        "gap_atr": _f((o[last[0]] - c[prev[-1]]) / atr) if prev is not None else None,
        "session_range_ratio": _f(rng(last) / max(np.mean(earlier), 1e-9)),
        "range_position": _f((close - v_lo) / max(v_hi - v_lo, 1e-9)),
        "session_position": _f((close - s_lo) / max(s_hi - s_lo, 1e-9)),
        "dist_high_atr": _f((v_hi - close) / atr),
        "dist_low_atr": _f((close - v_lo) / atr),
        "dist_pdh_atr": _f((h[prev].max() - close) / atr) if prev is not None else None,
        "dist_pdl_atr": _f((close - l[prev].min()) / atr) if prev is not None else None,
        "session_streak": int(streak),
        "atr_pct": _f(atr / close * 100),
        "vwap_dist_atr": None,
        "higher_highs": bool(prev is not None and s_hi > h[prev].max() and s_lo > l[prev].min()),
        "lower_lows": bool(prev is not None and s_hi < h[prev].max() and s_lo < l[prev].min()),
        "volume_spike": None,
    }
    if has_volume and vis["volume"].notna().all():
        vw = indicators.vwap(vis)
        f["vwap_dist_atr"] = _f((close - vw[-1]) / atr)
        v = vis["volume"].to_numpy(float)
        base = v[:-k].mean() if n > k else v.mean()
        f["volume_spike"] = bool(base > 0 and v[-k:].mean() > 1.5 * base)
    f["buckets"] = buckets(f)
    f["auto_signals"] = auto_signals(f)
    return f


def buckets(f: dict) -> dict[str, str]:
    rsi = f.get("rsi14")
    out = {
        "rsi_zone": (
            "neutral" if rsi is None else "oversold" if rsi < 30 else "weak" if rsi < 45 else
            "neutral" if rsi <= 55 else "strong" if rsi <= 70 else "overbought"
        ),
        "trend_state": {1: "bull_stack", -1: "bear_stack"}.get(f.get("ema_stack"), "mixed"),
        "vol_state": (
            "compressed" if (f.get("session_range_ratio") or 1) < 0.75 else
            "expanded" if (f.get("session_range_ratio") or 1) > 1.3 else "normal"
        ),
        "gap_state": (
            "gap_up" if (f.get("gap_atr") or 0) > 2 else "gap_down" if (f.get("gap_atr") or 0) < -2 else "none"
        ),
        "last_session": (
            "up" if (f.get("last_session_change_atr") or 0) > 3 else
            "down" if (f.get("last_session_change_atr") or 0) < -3 else "flat"
        ),
        "position": (
            "near_high" if (f.get("range_position") or 0.5) > 0.8 else
            "near_low" if (f.get("range_position") or 0.5) < 0.2 else "middle"
        ),
        "momentum": (
            "up" if (f.get("last_hour_change_atr") or 0) > 1.5 else
            "down" if (f.get("last_hour_change_atr") or 0) < -1.5 else "flat"
        ),
    }
    if f.get("above_ema200") is not None:
        out["ema200_side"] = "above" if f["above_ema200"] else "below"
    return out


def auto_signals(f: dict) -> list[str]:
    s = []
    if f.get("ema_stack") == 1:
        s.append("ema_bull_stack")
    if f.get("ema_stack") == -1:
        s.append("ema_bear_stack")
    if f.get("above_ema200") == 1:
        s.append("above_ema200")
    if f.get("above_ema200") == 0:
        s.append("below_ema200")
    rsi = f.get("rsi14")
    if rsi is not None and rsi > 70:
        s.append("rsi_overbought")
    if rsi is not None and rsi < 30:
        s.append("rsi_oversold")
    if f.get("higher_highs"):
        s.append("higher_highs")
    if f.get("lower_lows"):
        s.append("lower_lows")
    ratio = f.get("session_range_ratio") or 1
    if ratio < 0.75:
        s.append("range_compression")
    if ratio > 1.3:
        s.append("vol_expansion")
    gap = f.get("gap_atr") or 0
    if gap > 2:
        s.append("gap_up")
    if gap < -2:
        s.append("gap_down")
    if (f.get("dist_pdh_atr") or 0) < 0:
        s.append("pdh_break")
    if (f.get("dist_pdl_atr") or 0) < 0:
        s.append("pdl_break")
    if f.get("volume_spike"):
        s.append("volume_spike")
    vd = f.get("vwap_dist_atr")
    if vd is not None:
        s.append("above_vwap" if vd > 0 else "below_vwap")
    return s


def public_snapshot(f: dict) -> dict:
    """Snapshot for the client: drop absolute price-level fields (they would reveal the
    real price in blind mode); everything else is scale-free."""
    return {k: v for k, v in f.items() if k not in ("atr", "close")}


def outcome(vis: pd.DataFrame, hid: pd.DataFrame, atr: float) -> dict:
    """SERVER-ONLY forward outcome of holding from the last visible close."""
    last = float(vis["close"].iloc[-1])
    atr = max(float(atr), 1e-9)
    final = float(hid["close"].iloc[-1])
    return {
        "ret_atr": round((final - last) / atr, 4),
        "ret_pct": round((final / last - 1) * 100, 4),
        "max_up_atr": round((float(hid["high"].max()) - last) / atr, 4),
        "max_dn_atr": round((last - float(hid["low"].min())) / atr, 4),
        "open_gap_atr": round((float(hid["open"].iloc[0]) - last) / atr, 4),
    }
