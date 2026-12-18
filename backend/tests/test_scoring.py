"""Scoring-engine unit tests: perfect, reversed, sideways, missing data, incomplete,
volatile, endpoint-only and gaming attempts."""
from __future__ import annotations

import numpy as np
import pytest

from app.scoring.engine import (
    ScoringError,
    ScoringInput,
    config_hash,
    load_config,
    score,
    score_with_baselines,
    zigzag_pivots,
)
from app.scoring.explain import explain

CFG = load_config("1.0.0")
BARS = 75


def make_visible(seed: int = 1, n: int = 300, start: float = 20000.0, step_sd: float = 8.0):
    rng = np.random.default_rng(seed)
    close = start + np.cumsum(rng.normal(0, step_sd, n))
    high = close + np.abs(rng.normal(0, step_sd * 0.6, n))
    low = close - np.abs(rng.normal(0, step_sd * 0.6, n))
    return high, low, close


def make_input(actual_close: np.ndarray, pred_slots, pred_prices, *, visible=None, sessions=1, slots=None, total_slots=None):
    vh, vl, vc = visible or make_visible()
    actual_close = np.asarray(actual_close, dtype=float)
    n = len(actual_close)
    slots = np.arange(n) if slots is None else np.asarray(slots)
    total = total_slots or (BARS * sessions)
    return ScoringInput(
        visible_high=vh, visible_low=vl, visible_close=vc,
        actual_open=np.concatenate([[vc[-1]], actual_close[:-1]]),
        actual_high=actual_close + 3, actual_low=actual_close - 3, actual_close=actual_close,
        actual_slots=slots, actual_sessions=slots // BARS,
        total_slots=total,
        pred_slots=np.asarray(pred_slots), pred_prices=np.asarray(pred_prices, dtype=float),
    )


def trend_path(anchor: float, n: int, total_move: float, noise: float = 0.0, seed: int = 7):
    rng = np.random.default_rng(seed)
    return anchor + np.linspace(total_move / n, total_move, n) + rng.normal(0, noise, n).cumsum() * 0.3


def anchor_of(visible=None):
    return float((visible or make_visible())[2][-1])


def test_perfect_prediction_scores_100():
    a0 = anchor_of()
    actual = trend_path(a0, BARS, 160, noise=6)
    r = score(make_input(actual, np.arange(BARS), actual), CFG)
    assert r["total"] >= 99.5
    assert all(v >= 99 for v in r["components"].values())


def test_perfect_prediction_multi_session_volatile():
    a0 = anchor_of()
    rng = np.random.default_rng(3)
    actual = a0 + np.cumsum(rng.normal(0, 30, BARS * 3))  # ~4x the visible volatility
    r = score(make_input(actual, np.arange(BARS * 3), actual, sessions=3), CFG)
    assert r["total"] >= 99.5
    assert len(r["sessions"]) == 3


def test_reversed_trend_scores_low():
    a0 = anchor_of()
    actual = trend_path(a0, BARS, 200)
    mirrored = 2 * a0 - actual
    r = score(make_input(actual, np.arange(BARS), mirrored), CFG)
    assert r["components"]["trend"] < 20
    assert r["metrics"]["direction_correct"] is False
    assert r["total"] < 30


def test_sideways_market_rewards_sideways_prediction():
    a0 = anchor_of()
    rng = np.random.default_rng(11)
    actual = a0 + rng.normal(0, 10, BARS)  # mean-reverting noise around the anchor
    flat = score(make_input(actual, [BARS - 1], [a0]), CFG)
    bullish = score(make_input(actual, [BARS - 1], [a0 + 250]), CFG)
    assert flat["metrics"]["actual_direction"] == 0
    assert flat["components"]["trend"] > bullish["components"]["trend"]
    assert flat["total"] > bullish["total"] + 15


def test_missing_candles_are_handled():
    a0 = anchor_of()
    full = trend_path(a0, BARS, 120)
    keep = np.array([i for i in range(BARS) if i % 7 != 3])  # data gaps inside the window
    r = score(make_input(full[keep], np.arange(BARS), full, slots=keep, total_slots=BARS), CFG)
    assert r["metrics"]["bars"] == len(keep)
    assert r["total"] >= 99


def test_missing_hidden_data_raises():
    with pytest.raises(ScoringError):
        score(make_input(np.array([]), [0], [20000.0]), CFG)


def test_missing_visible_data_raises():
    inp = make_input(np.array([1.0, 2.0]), [1], [2.0], visible=(np.array([1.0]), np.array([1.0]), np.array([1.0])))
    with pytest.raises(ScoringError):
        score(inp, CFG)


def test_invalid_prediction_raises():
    a0 = anchor_of()
    actual = trend_path(a0, BARS, 100)
    with pytest.raises(ScoringError):
        score(make_input(actual, [5, 5], [a0, a0]), CFG)
    with pytest.raises(ScoringError):
        score(make_input(actual, [5], [-1.0]), CFG)


def test_incomplete_drawing_is_penalised():
    a0 = anchor_of()
    actual = trend_path(a0, BARS, 150)
    half = BARS // 2
    full = score(make_input(actual, np.arange(BARS), actual), CFG)
    partial = score(make_input(actual, np.arange(half), actual[:half]), CFG)
    assert partial["metrics"]["coverage"] == pytest.approx(half / BARS)
    assert partial["multipliers"]["coverage"] < 0.4
    assert partial["total"] < full["total"] * 0.5
    _, tags = explain(partial)
    assert "incomplete_drawing" in tags


def test_single_correct_endpoint_cannot_score_perfect():
    a0 = anchor_of()
    # V-shaped day: sells off 250 then recovers to +60
    down = np.linspace(a0 - 8, a0 - 250, 38)
    up = np.linspace(a0 - 240, a0 + 60, BARS - 38)
    actual = np.concatenate([down, up])
    r = score(make_input(actual, [BARS - 1], [actual[-1]]), CFG)
    assert r["components"]["close"] > 99
    assert r["total"] < 75
    _, tags = explain(r)
    assert "missed_reversal" in tags


def test_erratic_wide_drawing_does_not_help():
    a0 = anchor_of()
    actual = trend_path(a0, BARS, 120, noise=4)
    smooth = score(make_input(actual, np.arange(0, BARS, 5), actual[::5]), CFG)
    zig = actual.copy()
    zig[::2] += 180
    zig[1::2] -= 180
    erratic = score(make_input(actual, np.arange(BARS), zig), CFG)
    assert erratic["multipliers"]["erratic"] < 1
    assert erratic["total"] < smooth["total"] - 30
    _, tags = explain(erratic)
    assert "erratic_path" in tags


def test_wide_range_prediction_is_not_rewarded():
    a0 = anchor_of()
    actual = trend_path(a0, BARS, 80)
    good = score(make_input(actual, [BARS - 1], [actual[-1]]), CFG)
    wide_slots = [10, 30, 50, BARS - 1]
    wide_prices = [a0 + 400, a0 - 400, a0 + 400, actual[-1]]
    wide = score(make_input(actual, wide_slots, wide_prices), CFG)
    assert wide["components"]["volatility"] < good["components"]["volatility"]
    assert wide["total"] < good["total"]


def test_volatile_market_normalises_by_visible_atr():
    calm_vis = make_visible(step_sd=4)
    wild_vis = make_visible(step_sd=20)
    a_calm, a_wild = anchor_of(calm_vis), anchor_of(wild_vis)
    move = 150
    calm = score(make_input(trend_path(a_calm, BARS, move), [BARS - 1], [a_calm + move - 60], visible=calm_vis), CFG)
    wild = score(make_input(trend_path(a_wild, BARS, move), [BARS - 1], [a_wild + move - 60], visible=wild_vis), CFG)
    # The same absolute error is more forgivable when the visible market was more volatile
    assert wild["components"]["close"] > calm["components"]["close"]


def test_deterministic_and_versioned():
    a0 = anchor_of()
    actual = trend_path(a0, BARS, 100, noise=5)
    inp = make_input(actual, [20, 50, 74], [a0 + 30, a0 + 60, a0 + 90])
    r1, r2 = score_with_baselines(inp, CFG), score_with_baselines(inp, CFG)
    assert r1["total"] == r2["total"] and r1["components"] == r2["components"]
    assert r1["version"] == "1.0.0"
    assert config_hash(CFG) == config_hash(load_config("1.0.0"))
    assert set(r1["baselines"]) == {"flat", "trend_continuation"}


def test_beats_flat_baseline_when_good():
    a0 = anchor_of()
    actual = trend_path(a0, BARS, 220, noise=4)
    r = score_with_baselines(make_input(actual, np.arange(0, BARS, 3), actual[::3]), CFG)
    assert r["beats"]["flat"] is True


def test_weights_sum_to_100():
    assert sum(CFG["weights"].values()) == 100


def test_zigzag_pivots():
    s = np.array([0, 1, 2, 5, 3, 1, 0, 2, 4, 6, 5], dtype=float)
    piv = zigzag_pivots(s, 3)
    assert [(i, t) for i, _, t in piv] == [(3, "H"), (6, "L")]
    assert zigzag_pivots(np.linspace(0, 10, 20), 2) == []
