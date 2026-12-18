"""Deterministic, transparent prediction-scoring engine.

All inputs are plain numbers so the engine is pure and reproducible. Each result
records the engine version and a hash of the configuration used.

Notation
--------
* ``A`` — actual closes of the hidden candles, ``P`` — the user's prediction
  interpolated onto the same 5-minute slots. ``A'``/``P'`` prepend the last visible
  close (the anchor), so both series start from the same known price.
* ``atr`` — Wilder ATR of the *visible* candles only. A price error ``e`` made ``k``
  bars into the future is normalised as ``e / (atr * sqrt(k))`` because a random
  walk's expected deviation grows with the square root of time.
* ``gauss(z, tol) = exp(-0.5 * (z / tol)^2)`` maps a normalised error to [0, 1].
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from .. import indicators

CONFIG_DIR = Path(__file__).parent / "configs"
COMPONENTS = ("trend", "path", "close", "swing", "volatility")


class ScoringError(ValueError):
    pass


@lru_cache
def load_config(version: str) -> dict:
    path = CONFIG_DIR / f"{version}.json"
    if not path.exists():
        raise ScoringError(f"Unknown scoring version {version}")
    return json.loads(path.read_text())


def available_versions() -> list[str]:
    return sorted(p.stem for p in CONFIG_DIR.glob("*.json"))


def config_hash(cfg: dict) -> str:
    return hashlib.sha256(json.dumps(cfg, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


@dataclass
class ScoringInput:
    visible_high: np.ndarray
    visible_low: np.ndarray
    visible_close: np.ndarray
    actual_open: np.ndarray
    actual_high: np.ndarray
    actual_low: np.ndarray
    actual_close: np.ndarray
    actual_slots: np.ndarray  # slot index (0..total_slots-1) of each hidden candle
    actual_sessions: np.ndarray  # session number (0..horizon-1) of each hidden candle
    total_slots: int
    pred_slots: np.ndarray  # prediction vertices: slot indices (strictly increasing)
    pred_prices: np.ndarray


# ---------------------------------------------------------------- helpers

def gauss(z: float, tol: float) -> float:
    if not math.isfinite(z):
        return 0.0
    return float(math.exp(-0.5 * (z / tol) ** 2))


def _sign(delta: float, threshold: float) -> int:
    if delta > threshold:
        return 1
    if delta < -threshold:
        return -1
    return 0


def _dir_match(a: int, p: int, partial: float) -> float:
    if a == p:
        return 1.0
    if a == 0 or p == 0:
        return partial
    return 0.0


def _resample(series: np.ndarray, step: int) -> np.ndarray:
    idx = list(range(0, len(series), step))
    if idx[-1] != len(series) - 1:
        idx.append(len(series) - 1)
    return series[idx]


def zigzag_pivots(series: np.ndarray, threshold: float) -> list[tuple[int, float, str]]:
    """Interior turning points: extremes followed by a reversal of at least `threshold`.

    Returns (index, price, 'H'|'L'). A pivot is only confirmed by a subsequent reversal,
    so the last point can never be a pivot; the first point is excluded by definition.
    """
    s = np.asarray(series, dtype=float)
    n = len(s)
    if n < 3 or threshold <= 0:
        return []
    pivots: list[tuple[int, float, str]] = []
    direction = 0
    mx_i = mn_i = ext_i = 0
    for i in range(1, n):
        v = s[i]
        if direction == 0:
            if v > s[mx_i]:
                mx_i = i
            if v < s[mn_i]:
                mn_i = i
            if s[mx_i] - s[mn_i] >= threshold:
                if mx_i > mn_i:  # rallied off the low
                    if mn_i > 0 and s[0] - s[mn_i] >= threshold:
                        pivots.append((mn_i, float(s[mn_i]), "L"))
                    direction, ext_i = 1, mx_i
                else:  # sold off from the high
                    if mx_i > 0 and s[mx_i] - s[0] >= threshold:
                        pivots.append((mx_i, float(s[mx_i]), "H"))
                    direction, ext_i = -1, mn_i
        elif direction == 1:
            if v > s[ext_i]:
                ext_i = i
            elif s[ext_i] - v >= threshold:
                pivots.append((ext_i, float(s[ext_i]), "H"))
                direction, ext_i = -1, i
        else:
            if v < s[ext_i]:
                ext_i = i
            elif v - s[ext_i] >= threshold:
                pivots.append((ext_i, float(s[ext_i]), "L"))
                direction, ext_i = 1, i
    return pivots


def _max_adverse(series: np.ndarray, direction: int) -> float:
    """Largest pullback against `direction` (+1: drawdown from running max)."""
    if direction >= 0:
        return float(np.max(np.maximum.accumulate(series) - series))
    return float(np.max(series - np.minimum.accumulate(series)))


# ---------------------------------------------------------------- engine

def interpolate_prediction(pred_slots: np.ndarray, pred_prices: np.ndarray, anchor: float, at_slots: np.ndarray) -> np.ndarray:
    """Linear interpolation of prediction vertices onto candle slots.

    The anchor (last visible close) sits at slot -1. Slots after the last vertex are held
    flat at the last predicted price (and penalised separately through coverage).
    """
    xs = np.concatenate([[-1.0], pred_slots.astype(float)])
    ys = np.concatenate([[anchor], pred_prices.astype(float)])
    return np.interp(at_slots.astype(float), xs, ys)


def compute_atr(inp: ScoringInput, period: int) -> float:
    a = indicators.atr(inp.visible_high, inp.visible_low, inp.visible_close, period)
    anchor = float(inp.visible_close[-1])
    if not math.isfinite(a) or a <= 0:
        a = anchor * 0.0005
    return max(a, anchor * 1e-5)


def score(inp: ScoringInput, cfg: dict, *, apply_penalties: bool = True) -> dict[str, Any]:
    if len(inp.visible_close) < 2:
        raise ScoringError("Not enough visible candles to compute a volatility scale")
    if len(inp.actual_close) == 0:
        raise ScoringError("No hidden candles available for this challenge")
    if len(inp.pred_slots) < 1:
        raise ScoringError("Prediction has no points")
    if np.any(np.diff(inp.pred_slots) <= 0):
        raise ScoringError("Prediction slots must be strictly increasing")
    if not np.all(np.isfinite(inp.pred_prices)) or np.any(inp.pred_prices <= 0):
        raise ScoringError("Prediction prices must be positive finite numbers")

    anchor = float(inp.visible_close[-1])
    atr = compute_atr(inp, cfg["atr_period"])
    A = inp.actual_close.astype(float)
    P = interpolate_prediction(inp.pred_slots, inp.pred_prices, anchor, inp.actual_slots)
    n = len(A)
    k = np.arange(1, n + 1, dtype=float)
    Ap = np.concatenate([[anchor], A])
    Pp = np.concatenate([[anchor], P])
    horizon_scale = atr * math.sqrt(n)

    # ---- 1. Trend direction & directional consistency
    tc = cfg["trend"]
    overall_thr = tc["flat_threshold"] * horizon_scale
    act_dir = _sign(Ap[-1] - Ap[0], overall_thr)
    pred_dir = _sign(Pp[-1] - Pp[0], overall_thr)
    overall = _dir_match(act_dir, pred_dir, tc["flat_partial_credit"])
    interval_scores: dict[str, float] = {}
    for L in tc["intervals_bars"]:
        if L > n:
            continue
        chunk_scores, chunk_weights = [], []
        for s in range(0, n, L):
            e = min(s + L, n)
            if e - s < L * tc["min_chunk_fraction"]:
                continue
            thr = tc["flat_threshold"] * atr * math.sqrt(e - s)
            d_a = Ap[e] - Ap[s]
            chunk_scores.append(_dir_match(_sign(d_a, thr), _sign(Pp[e] - Pp[s], thr), tc["flat_partial_credit"]))
            # Significant actual moves dominate; quiet chunks still count a little.
            chunk_weights.append(abs(d_a) + tc["quiet_chunk_weight"] * thr)
        if chunk_scores:
            interval_scores[str(L)] = float(np.average(chunk_scores, weights=chunk_weights))
    multi = float(np.mean(list(interval_scores.values()))) if interval_scores else overall
    trend = tc["overall_weight"] * overall + (1 - tc["overall_weight"]) * multi

    # ---- 2. Price path accuracy
    pc = cfg["path"]
    z = np.abs(P - A) / (atr * np.sqrt(k))
    proximity = float(np.mean(np.exp(-0.5 * (z / pc["tolerance"]) ** 2)))
    if np.std(P) > 1e-9 and np.std(A) > 1e-9:
        corr = float(np.corrcoef(P, A)[0, 1])
        corr = max(0.0, corr) if math.isfinite(corr) else 0.0
    else:
        corr = 0.0
    path = pc["proximity_weight"] * proximity + pc["correlation_weight"] * corr

    # ---- 3. Final closing price
    close_err = abs(P[-1] - A[-1])
    close = gauss(close_err / horizon_scale, cfg["close"]["tolerance"])

    # ---- 4. Swing high / low and turning points
    sc = cfg["swing"]
    a_hi_i, a_lo_i = int(np.argmax(A)), int(np.argmin(A))
    p_hi_i, p_lo_i = int(np.argmax(P)), int(np.argmin(P))
    time_tol = max(1.0, sc["time_tolerance_fraction"] * n)

    def _extreme(pi: int, ai: int) -> tuple[float, float, float]:
        price_s = gauss(abs(P[pi] - A[ai]) / horizon_scale, sc["price_tolerance"])
        time_s = max(0.0, 1 - abs(pi - ai) / time_tol)
        return price_s * (0.5 + 0.5 * time_s), price_s, time_s

    hi_s, hi_price_s, hi_time_s = _extreme(p_hi_i, a_hi_i)
    lo_s, lo_price_s, lo_time_s = _extreme(p_lo_i, a_lo_i)
    extremes = (hi_s + lo_s) / 2

    act_range = float(Ap.max() - Ap.min())
    piv_thr = max(sc["pivot_min_atr"] * atr, sc["pivot_range_fraction"] * act_range)
    a_piv = zigzag_pivots(Ap, piv_thr)
    p_piv = zigzag_pivots(Pp, piv_thr)
    piv_time_tol = max(sc["pivot_time_tolerance_min_bars"], sc["pivot_time_tolerance_fraction"] * n)
    matched = 0.0
    used: set[int] = set()
    for ai, av, at in a_piv:
        best, best_j = 0.0, None
        for j, (pi, pv, pt) in enumerate(p_piv):
            if j in used or pt != at or abs(pi - ai) > piv_time_tol:
                continue
            q = gauss(abs(pv - av) / horizon_scale, sc["pivot_price_tolerance"]) * (1 - 0.5 * abs(pi - ai) / piv_time_tol)
            if q > best:
                best, best_j = q, j
        if best_j is not None:
            used.add(best_j)
            matched += best
    if not a_piv:
        pivots = max(0.0, 1 - sc["false_pivot_penalty"] * len(p_piv))
    elif not p_piv:
        pivots = 0.0
    else:
        precision, recall = matched / len(p_piv), matched / len(a_piv)
        pivots = 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)
    swing = sc["extremes_weight"] * extremes + sc["pivots_weight"] * pivots

    # ---- 5. Volatility & trading range
    vc = cfg["volatility"]
    pred_range = float(Pp.max() - Pp.min())
    floor = 0.5 * atr
    range_ratio = max(pred_range, floor) / max(act_range, floor)
    range_s = gauss(math.log(range_ratio), vc["range_log_tolerance"])
    r = vc["resolution_bars"]
    a_rv = float(np.sqrt(np.mean(np.diff(_resample(Ap, r)) ** 2)))
    p_rv = float(np.sqrt(np.mean(np.diff(_resample(Pp, r)) ** 2)))
    vfloor = 0.25 * atr
    rv_ratio = max(p_rv, vfloor) / max(a_rv, vfloor)
    rv_s = gauss(math.log(rv_ratio), vc["realized_log_tolerance"])
    volatility = vc["range_weight"] * range_s + (1 - vc["range_weight"]) * rv_s

    # ---- Weighted total & penalties
    comps = {"trend": trend, "path": path, "close": close, "swing": swing, "volatility": volatility}
    w = cfg["weights"]
    raw = sum(w[c] * comps[c] for c in COMPONENTS) / sum(w.values()) * 100

    pen = cfg["penalties"]
    last_slot = int(inp.pred_slots[-1])
    coverage = min(1.0, (last_slot + 1) / max(1, inp.total_slots))
    cov_mult = coverage ** pen["coverage_power"]
    er = pen["erratic_resolution_bars"]
    tv_a = float(np.sum(np.abs(np.diff(_resample(Ap, er)))))
    tv_p = float(np.sum(np.abs(np.diff(_resample(Pp, er)))))
    tv_ratio = tv_p / max(tv_a, atr)
    erratic_mult = 1.0
    if tv_ratio > pen["erratic_tv_ratio_threshold"]:
        erratic_mult = max(1 - pen["erratic_max_penalty"], math.exp(-pen["erratic_strength"] * (tv_ratio - pen["erratic_tv_ratio_threshold"])))
    if not apply_penalties:
        cov_mult = erratic_mult = 1.0
    total = raw * cov_mult * erratic_mult

    # ---- Session-by-session
    sessions = []
    for s in sorted(set(int(x) for x in inp.actual_sessions)):
        m = inp.actual_sessions == s
        idx = np.nonzero(m)[0]
        start_i = idx[0]  # index into Ap/Pp of the previous bar is start_i (offset by anchor)
        a_chg = float(A[idx[-1]] - Ap[start_i])
        p_chg = float(P[idx[-1]] - Pp[start_i])
        thr = tc["flat_threshold"] * atr * math.sqrt(len(idx))
        sa, sp = _sign(a_chg, thr), _sign(p_chg, thr)
        prox = float(np.mean(np.exp(-0.5 * (z[idx] / pc["tolerance"]) ** 2)))
        dscore = _dir_match(sa, sp, tc["flat_partial_credit"])
        sessions.append({
            "session": s + 1,
            "bars": int(len(idx)),
            "actual_change": a_chg,
            "predicted_change": p_chg,
            "actual_direction": sa,
            "predicted_direction": sp,
            "direction_score": dscore,
            "path_score": prox,
            "score": round(100 * (0.5 * dscore + 0.5 * prox), 1),
            "actual_close": float(A[idx[-1]]),
            "predicted_close": float(P[idx[-1]]),
            "actual_high": float(inp.actual_high[idx].max()),
            "actual_low": float(inp.actual_low[idx].min()),
            "predicted_high": float(P[idx].max()),
            "predicted_low": float(P[idx].min()),
        })

    dev = np.abs(P - A)
    dev_i = int(np.argmax(dev))
    pull_dir = act_dir if act_dir != 0 else 1

    return {
        "version": cfg["version"],
        "total": round(float(total), 1),
        "raw_total": round(float(raw), 2),
        "components": {c: round(float(comps[c]) * 100, 1) for c in COMPONENTS},
        "weights": dict(w),
        "multipliers": {"coverage": round(cov_mult, 4), "erratic": round(erratic_mult, 4)},
        "metrics": {
            "atr": atr,
            "anchor_close": anchor,
            "bars": n,
            "horizon_scale": horizon_scale,
            "coverage": coverage,
            "tv_ratio": tv_ratio,
            "actual_direction": act_dir,
            "predicted_direction": pred_dir,
            "direction_correct": act_dir == pred_dir,
            "trend_overall": overall,
            "trend_intervals": interval_scores,
            "path_proximity": proximity,
            "path_correlation": corr,
            "predicted_close": float(P[-1]),
            "actual_close": float(A[-1]),
            "close_error": float(close_err),
            "close_error_atr": float(close_err / atr),
            "max_deviation": float(dev[dev_i]),
            "max_deviation_atr": float(dev[dev_i] / atr),
            "max_deviation_bar": dev_i,
            "mean_abs_error": float(dev.mean()),
            "predicted_high": float(P[p_hi_i]),
            "predicted_high_bar": p_hi_i,
            "predicted_low": float(P[p_lo_i]),
            "predicted_low_bar": p_lo_i,
            "actual_high": float(inp.actual_high.max()),
            "actual_low": float(inp.actual_low.min()),
            "actual_close_high": float(A[a_hi_i]),
            "actual_close_high_bar": a_hi_i,
            "actual_close_low": float(A[a_lo_i]),
            "actual_close_low_bar": a_lo_i,
            "swing_high_score": hi_s,
            "swing_high_price_score": hi_price_s,
            "swing_high_time_score": hi_time_s,
            "swing_low_score": lo_s,
            "swing_low_price_score": lo_price_s,
            "swing_low_time_score": lo_time_s,
            "pivot_score": pivots,
            "pivot_threshold": piv_thr,
            "actual_pivots": [{"bar": i - 1, "price": v, "type": t} for i, v, t in a_piv],
            "predicted_pivots": [{"bar": i - 1, "price": v, "type": t} for i, v, t in p_piv],
            "actual_range": act_range,
            "predicted_range": pred_range,
            "range_ratio": range_ratio,
            "realized_vol_actual": a_rv,
            "realized_vol_predicted": p_rv,
            "realized_vol_ratio": rv_ratio,
            "actual_change": float(A[-1] - anchor),
            "predicted_change": float(P[-1] - anchor),
            "actual_pullback": _max_adverse(Ap, pull_dir),
            "predicted_pullback": _max_adverse(Pp, pull_dir),
        },
        "sessions": sessions,
        "series": {"predicted": [round(float(x), 4) for x in P]},
    }


# ---------------------------------------------------------------- baselines

def baseline_predictions(inp: ScoringInput, cfg: dict) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """Naive reference predictions defined on every slot."""
    slots = np.arange(inp.total_slots)
    anchor = float(inp.visible_close[-1])
    flat = np.full(inp.total_slots, anchor)
    lb = min(cfg["baselines"]["trend_lookback_bars"], len(inp.visible_close))
    y = inp.visible_close[-lb:].astype(float)
    slope = float(np.polyfit(np.arange(lb), y, 1)[0]) if lb >= 2 else 0.0
    trend = np.maximum(anchor + slope * (slots + 1), anchor * 0.01)
    return {"flat": (slots, flat), "trend_continuation": (slots, trend)}


def score_with_baselines(inp: ScoringInput, cfg: dict) -> dict[str, Any]:
    result = score(inp, cfg)
    base: dict[str, Any] = {}
    for name, (s, p) in baseline_predictions(inp, cfg).items():
        b_inp = ScoringInput(**{**inp.__dict__, "pred_slots": s, "pred_prices": p})
        b = score(b_inp, cfg)
        base[name] = {"total": b["total"], "components": b["components"], "series": b["series"]["predicted"]}
    result["baselines"] = base
    result["beats"] = {k: result["total"] > v["total"] for k, v in base.items()}
    return result
