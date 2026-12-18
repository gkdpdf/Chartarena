"""Synthetic demo-data generator.

THIS IS NOT REAL MARKET DATA. It produces statistically plausible 5-minute OHLCV
candles on the real NSE trading calendar so the game works out of the box. Every
dataset produced here is stored with ``is_synthetic=True`` and is labelled as
synthetic in the API and UI. Replace it with licensed historical data via the
admin upload page.

The model: a Markov regime chain (bull / bear / sideways) sets the daily drift,
volatility clusters through a GARCH-like recursion, overnight gaps are drawn from a
fat-tailed distribution, intraday volatility follows a U-shaped profile and some
sessions contain intraday reversals or range breakouts.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from . import calendar as cal


@dataclass(frozen=True)
class SyntheticSpec:
    symbol: str
    name: str
    kind: str  # index | stock
    start_price: float
    daily_vol: float  # typical daily return stdev (fraction)
    has_volume: bool
    tick: float = 0.05
    base_volume: float = 0.0


DEMO_SPECS: list[SyntheticSpec] = [
    SyntheticSpec("NIFTY50", "NIFTY 50", "index", 21700.0, 0.0085, False),
    SyntheticSpec("BANKNIFTY", "NIFTY BANK", "index", 47800.0, 0.0105, False),
    SyntheticSpec("SENSEX", "S&P BSE SENSEX", "index", 71800.0, 0.0083, False),
    SyntheticSpec("RELIANCE", "Reliance Industries", "stock", 2590.0, 0.0135, True, 0.05, 9.0e4),
    SyntheticSpec("HDFCBANK", "HDFC Bank", "stock", 1660.0, 0.0125, True, 0.05, 1.4e5),
    SyntheticSpec("INFY", "Infosys", "stock", 1560.0, 0.0140, True, 0.05, 8.0e4),
    SyntheticSpec("TCS", "Tata Consultancy Services", "stock", 3790.0, 0.0120, True, 0.05, 3.5e4),
]

_REGIMES = ("bull", "bear", "side")
_TRANSITION = np.array([
    [0.86, 0.04, 0.10],
    [0.06, 0.82, 0.12],
    [0.12, 0.10, 0.78],
])
_DRIFT = {"bull": 0.0016, "bear": -0.0017, "side": 0.0}


def _u_profile(n: int) -> np.ndarray:
    x = np.linspace(-1, 1, n)
    prof = 0.65 + 0.9 * x**2
    prof[0] *= 1.6
    return prof / np.sqrt((prof**2).mean())


def generate(spec: SyntheticSpec, start: date, end: date, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    days = cal.trading_days(start, end)
    n = cal.BARS_PER_SESSION
    sub = 5  # 1-minute sub-steps per 5-minute bar
    prof = _u_profile(n)
    regime = int(rng.integers(0, 3))
    var = spec.daily_vol**2
    price = spec.start_price
    rows = []
    for d in days:
        regime = int(rng.choice(3, p=_TRANSITION[regime]))
        name = _REGIMES[regime]
        # GARCH(1,1)-like volatility clustering on the daily scale
        shock = rng.standard_t(5) * np.sqrt(var) * 0.8
        var = 0.08 * spec.daily_vol**2 + 0.12 * shock**2 + 0.80 * var
        sigma = float(np.clip(np.sqrt(var), 0.45 * spec.daily_vol, 2.8 * spec.daily_vol))
        if rng.random() < 0.06:
            sigma *= rng.uniform(1.5, 2.3)  # event day
        drift = _DRIFT[name] * rng.uniform(0.4, 1.6)

        # Overnight gap
        gap = rng.standard_t(4) * 0.28 * sigma
        if rng.random() < 0.07:
            gap += np.sign(rng.standard_normal()) * rng.uniform(0.6, 1.6) * spec.daily_vol
        price *= 1 + gap

        # Intraday drift path, with optional reversal or breakout behaviour
        bar_drift = np.full(n, drift / n)
        kind = rng.random()
        if kind < 0.14:  # midday reversal
            k = int(rng.integers(20, 55))
            bar_drift[:k] = abs(drift) / n * 1.8 * np.sign(rng.standard_normal())
            bar_drift[k:] = -bar_drift[0] * 1.4
        elif kind < 0.26:  # quiet open then breakout
            k = int(rng.integers(25, 50))
            bar_drift[:k] = 0.0
            bar_drift[k:] = np.sign(drift if drift else rng.standard_normal()) * sigma * 1.1 / (n - k)

        step_sigma = sigma / np.sqrt(n * sub)
        for i, ts in enumerate(cal.session_bar_times(d)):
            rets = rng.standard_normal(sub) * step_sigma * prof[i] + bar_drift[i] / sub
            path = price * np.cumprod(1 + rets)
            o = price
            c = path[-1]
            hi = max(o, path.max()) * (1 + abs(rng.standard_normal()) * step_sigma * 0.35)
            lo = min(o, path.min()) * (1 - abs(rng.standard_normal()) * step_sigma * 0.35)
            if spec.has_volume:
                vol = spec.base_volume * prof[i] ** 1.5 * rng.lognormal(0, 0.35) * (1 + 40 * abs(c / o - 1))
                vol = float(round(vol))
            else:
                vol = np.nan
            rows.append((ts, spec.symbol, o, hi, lo, c, vol))
            price = c
    df = pd.DataFrame(rows, columns=["timestamp", "symbol", "open", "high", "low", "close", "volume"])
    for col in ["open", "high", "low", "close"]:
        df[col] = ((df[col] / spec.tick).round() * spec.tick).round(2)
    df["high"] = df[["open", "high", "close"]].max(axis=1)
    df["low"] = df[["open", "low", "close"]].min(axis=1)
    return df
