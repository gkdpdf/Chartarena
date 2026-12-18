"""Technical indicators. Always called with *visible* candles only."""
from __future__ import annotations

import numpy as np
import pandas as pd


def ema(close: np.ndarray, period: int) -> np.ndarray:
    """Standard EMA seeded with the SMA of the first `period` values; NaN before that."""
    close = np.asarray(close, dtype=float)
    out = np.full(close.shape, np.nan)
    if len(close) < period:
        return out
    alpha = 2.0 / (period + 1)
    out[period - 1] = close[:period].mean()
    for i in range(period, len(close)):
        out[i] = alpha * close[i] + (1 - alpha) * out[i - 1]
    return out


def rsi(close: np.ndarray, period: int = 14) -> np.ndarray:
    """Wilder's RSI."""
    close = np.asarray(close, dtype=float)
    out = np.full(close.shape, np.nan)
    if len(close) <= period:
        return out
    delta = np.diff(close)
    gain = np.where(delta > 0, delta, 0.0)
    loss = np.where(delta < 0, -delta, 0.0)
    avg_g = gain[:period].mean()
    avg_l = loss[:period].mean()

    def _val(g: float, l: float) -> float:
        if l == 0:
            return 100.0 if g > 0 else 50.0
        return 100.0 - 100.0 / (1 + g / l)

    out[period] = _val(avg_g, avg_l)
    for i in range(period + 1, len(close)):
        avg_g = (avg_g * (period - 1) + gain[i - 1]) / period
        avg_l = (avg_l * (period - 1) + loss[i - 1]) / period
        out[i] = _val(avg_g, avg_l)
    return out


def true_range(high: np.ndarray, low: np.ndarray, close: np.ndarray) -> np.ndarray:
    high, low, close = (np.asarray(a, dtype=float) for a in (high, low, close))
    prev = np.concatenate([[close[0]], close[:-1]])
    return np.maximum.reduce([high - low, np.abs(high - prev), np.abs(low - prev)])


def atr(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 14) -> float:
    """Final Wilder ATR value over the supplied candles."""
    tr = true_range(high, low, close)
    if len(tr) == 0:
        return float("nan")
    if len(tr) < period:
        return float(tr.mean())
    a = tr[:period].mean()
    for v in tr[period:]:
        a = (a * (period - 1) + v) / period
    return float(a)


def vwap(df: pd.DataFrame) -> np.ndarray:
    """Session-anchored VWAP (resets each trading day). Requires valid volume."""
    if df["volume"].isna().any():
        return np.full(len(df), np.nan)
    tp = (df["high"] + df["low"] + df["close"]) / 3.0
    day = df["timestamp"].dt.date
    pv = (tp * df["volume"]).groupby(day).cumsum()
    vv = df["volume"].groupby(day).cumsum()
    return (pv / vv.replace(0, np.nan)).to_numpy(dtype=float)
