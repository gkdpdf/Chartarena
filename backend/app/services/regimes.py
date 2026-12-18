"""Market-regime classification of a challenge window.

Labels depend on the hidden future candles, so they are stored server-side and only
revealed after an attempt is locked. Thresholds are expressed relative to the average
session range of the visible window so they adapt to each instrument's volatility.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

REGIMES: dict[str, str] = {
    "bullish_trend": "Bullish trend",
    "bearish_trend": "Bearish trend",
    "sideways": "Sideways market",
    "high_volatility": "High-volatility session",
    "breakout": "Breakout",
    "false_breakout": "False breakout",
    "trend_reversal": "Trend reversal",
    "gap_up": "Gap-up session",
    "gap_down": "Gap-down session",
}

# Thresholds in units of the visible window's average session range
GAP_UNITS = 0.5
BREAK_MARGIN = 0.4
FALSE_BREAK_POKE = 0.35
HIGH_VOL_RATIO = 1.2
TREND_UNITS = 0.35

# Coarse buckets used by analytics ("bullish, bearish and sideways markets")
MARKET_BIAS = {1: "bullish", -1: "bearish", 0: "sideways"}


def classify(visible: pd.DataFrame, hidden: pd.DataFrame) -> tuple[str, dict]:
    vdays = visible.groupby(visible["timestamp"].dt.date)
    hdays = hidden.groupby(hidden["timestamp"].dt.date)
    v_range = float((vdays["high"].max() - vdays["low"].min()).mean())
    h_range = float((hdays["high"].max() - hdays["low"].min()).mean())
    unit = max(v_range, 1e-9)
    last_close = float(visible["close"].iloc[-1])
    first_open = float(hidden["open"].iloc[0])
    final_close = float(hidden["close"].iloc[-1])
    v_high, v_low = float(visible["high"].max()), float(visible["low"].min())
    h_high, h_low = float(hidden["high"].max()), float(hidden["low"].min())
    n_h = hidden["timestamp"].dt.date.nunique()

    gap = (first_open - last_close) / unit
    h_change = (final_close - last_close) / unit
    v_change = (last_close - float(visible["open"].iloc[0])) / unit
    last_session = visible[visible["timestamp"].dt.date == visible["timestamp"].dt.date.iloc[-1]]
    v_recent = (last_close - float(last_session["open"].iloc[0])) / unit
    vol_ratio = h_range / unit
    margin = BREAK_MARGIN

    up_break = (h_high - v_high) / unit
    dn_break = (v_low - h_low) / unit
    false_up = up_break > FALSE_BREAK_POKE and final_close < v_high
    false_dn = dn_break > FALSE_BREAK_POKE and final_close > v_low
    true_up = (final_close - v_high) / unit > margin
    true_dn = (v_low - final_close) / unit > margin
    trend_thr = TREND_UNITS * np.sqrt(n_h)
    v_trend = v_change if abs(v_change) > abs(v_recent) else v_recent
    reversal = abs(v_trend) > 0.8 and abs(h_change) > 0.6 * np.sqrt(n_h) and np.sign(v_trend) != np.sign(h_change)

    if gap >= GAP_UNITS:
        label = "gap_up"
    elif gap <= -GAP_UNITS:
        label = "gap_down"
    elif false_up or false_dn:
        label = "false_breakout"
    elif reversal:
        label = "trend_reversal"
    elif true_up or true_dn:
        label = "breakout"
    elif vol_ratio >= HIGH_VOL_RATIO:
        label = "high_volatility"
    elif h_change >= trend_thr:
        label = "bullish_trend"
    elif h_change <= -trend_thr:
        label = "bearish_trend"
    else:
        label = "sideways"

    bias = 1 if h_change >= trend_thr else -1 if h_change <= -trend_thr else 0
    metrics = {
        "gap_units": round(gap, 4),
        "hidden_change_units": round(h_change, 4),
        "visible_change_units": round(v_change, 4),
        "visible_recent_units": round(v_recent, 4),
        "volatility_ratio": round(vol_ratio, 4),
        "up_break_units": round(up_break, 4),
        "down_break_units": round(dn_break, 4),
        "bias": MARKET_BIAS[bias],
    }
    return label, metrics
