"""Rule-based performance explanations derived strictly from computed metrics.

Every sentence is produced by an explicit rule over the scoring output: there is no
generated or free-form commentary. Each rule also emits a stable mistake tag that the
analytics dashboard aggregates.
"""
from __future__ import annotations

from typing import Any

DIR_WORD = {1: "bullish", -1: "bearish", 0: "sideways"}

MISTAKE_LABELS = {
    "wrong_direction": "Predicted the wrong direction",
    "missed_trend": "Called sideways when the market trended",
    "false_trend": "Predicted a trend in a sideways market",
    "underestimated_move": "Underestimated the size of the move",
    "overestimated_move": "Overestimated the size of the move",
    "underestimated_pullback": "Underestimated the pullback",
    "missed_reversal": "Missed the reversal",
    "missed_turning_points": "Missed turning points",
    "false_turning_points": "Predicted turning points that never came",
    "mistimed_swings": "Mistimed swing highs/lows",
    "overestimated_volatility": "Overestimated volatility",
    "underestimated_volatility": "Underestimated volatility",
    "close_far": "Final price far from the actual close",
    "incomplete_drawing": "Incomplete prediction drawing",
    "erratic_path": "Erratic, over-drawn path",
    "below_flat_baseline": "Scored below the flat-price baseline",
}


def _fmt(x: float) -> str:
    return f"{x:,.2f}" if abs(x) < 1000 else f"{x:,.0f}"


def explain(result: dict[str, Any]) -> tuple[list[dict[str, str]], list[str]]:
    m = result["metrics"]
    c = result["components"]
    out: list[dict[str, str]] = []
    tags: list[str] = []
    atr = m["atr"]

    def add(kind: str, text: str, tag: str | None = None) -> None:
        out.append({"kind": kind, "text": text})
        if tag and tag not in tags:
            tags.append(tag)

    a_dir, p_dir = m["actual_direction"], m["predicted_direction"]
    a_chg, p_chg = m["actual_change"], m["predicted_change"]

    # Headline
    total = result["total"]
    if total >= 85:
        add("positive", f"Outstanding read: {total:.1f}/100.")
    elif total >= 70:
        add("positive", f"Strong prediction: {total:.1f}/100.")
    elif total < 35:
        add("negative", f"Tough round: {total:.1f}/100.")

    # Direction / trend + qualifier
    reversal_present = len(m["actual_pivots"]) > 0
    vol_over = m["range_ratio"] > 1.5
    vol_under = m["range_ratio"] < 0.6
    if a_dir == p_dir and a_dir != 0:
        qualifier = ""
        tag = None
        if a_dir == 1 or a_dir == -1:
            pull_a, pull_p = m["actual_pullback"], m["predicted_pullback"]
            if pull_a > 2 * atr and pull_a > 1.5 * max(pull_p, 1e-9):
                word = "pullback" if a_dir == 1 else "counter-trend bounce"
                qualifier = f" but underestimated the {word} ({_fmt(pull_a)} actual vs {_fmt(pull_p)} predicted)"
                tag = "underestimated_pullback"
            elif vol_over:
                qualifier = " but overestimated volatility"
                tag = "overestimated_volatility"
        if qualifier:
            add("mixed", f"You correctly identified the {DIR_WORD[a_dir]} trend{qualifier}.", tag)
        else:
            add("positive", f"You correctly identified the {DIR_WORD[a_dir]} trend.")
        ratio = abs(p_chg) / max(abs(a_chg), 1e-9)
        if ratio < 0.6:
            add("negative", f"The move was larger than you expected: {_fmt(a_chg)} actual vs {_fmt(p_chg)} predicted.", "underestimated_move")
        elif ratio > 1.6:
            add("negative", f"You expected a bigger move ({_fmt(p_chg)}) than the market delivered ({_fmt(a_chg)}).", "overestimated_move")
    elif a_dir == p_dir == 0:
        add("positive", "You correctly anticipated a sideways, range-bound market.")
    elif a_dir != 0 and p_dir == -a_dir:
        add("negative", f"You expected a {DIR_WORD[p_dir]} move, but the market was {DIR_WORD[a_dir]} ({_fmt(a_chg)}).", "wrong_direction")
    elif a_dir != 0 and p_dir == 0:
        add("negative", f"You predicted a flat market, but it trended {DIR_WORD[a_dir]} ({_fmt(a_chg)}).", "missed_trend")
    else:
        add("negative", f"You predicted a {DIR_WORD[p_dir]} trend, but the market moved sideways.", "false_trend")

    # Directional consistency across sub-intervals
    if m["trend_intervals"]:
        short = [v for k, v in m["trend_intervals"].items() if int(k) <= 12]
        if short and sum(short) / len(short) < 0.45 and m["trend_overall"] == 1.0:
            add("mixed", "You got the overall direction right, but the intraday swings along the way went against your path.")

    # Final price vs turning points
    close_good = c["close"] >= 75
    if reversal_present and m["pivot_score"] < 0.4:
        if close_good:
            add("mixed", "Your final price prediction was accurate, but you missed the reversal.", "missed_reversal")
        else:
            n = len(m["actual_pivots"])
            add("negative", f"The market made {n} significant turning point{'s' if n > 1 else ''} that your path did not capture.", "missed_turning_points")
    elif reversal_present and m["pivot_score"] >= 0.6:
        add("positive", "You anticipated the market's turning point well.")
    elif not reversal_present and len(m["predicted_pivots"]) >= 2:
        add("negative", "You drew several reversals, but the market moved without major turning points.", "false_turning_points")
    if close_good and not (reversal_present and m["pivot_score"] < 0.4):
        add("positive", f"Your final price was close: {_fmt(m['predicted_close'])} predicted vs {_fmt(m['actual_close'])} actual.")
    elif c["close"] < 25:
        add("negative", f"Your final price was {m['close_error_atr']:.1f} ATR away from the actual close.", "close_far")

    # Swing timing
    for side in ("high", "low"):
        if m[f"swing_{side}_price_score"] > 0.7 and m[f"swing_{side}_time_score"] < 0.3:
            add("mixed", f"You estimated the swing {side} level well but mistimed when it would occur.", "mistimed_swings")

    # Volatility (when not already stated in the trend sentence)
    if vol_over and "overestimated_volatility" not in tags:
        if a_dir == p_dir:
            add("mixed", "You predicted the market direction correctly but overestimated volatility.", "overestimated_volatility")
        else:
            add("negative", f"Your predicted range ({_fmt(m['predicted_range'])}) was much wider than the actual range ({_fmt(m['actual_range'])}).", "overestimated_volatility")
    elif vol_under:
        add("negative", f"The market's range ({_fmt(m['actual_range'])}) was much wider than you expected ({_fmt(m['predicted_range'])}).", "underestimated_volatility")
    elif c["volatility"] >= 80:
        add("positive", "Your expected trading range matched the market's volatility well.")

    # Penalties
    if m["coverage"] < 0.98:
        add("negative", f"Your drawing covered only {m['coverage'] * 100:.0f}% of the prediction window, which reduced your score.", "incomplete_drawing")
    if result["multipliers"]["erratic"] < 0.999:
        add("negative", f"Your path was {m['tv_ratio']:.1f}× choppier than the market at 30-minute resolution; erratic drawings are penalised.", "erratic_path")

    # Baselines
    base = result.get("baselines") or {}
    if base:
        flat, trend = base["flat"]["total"], base["trend_continuation"]["total"]
        if total > flat and total > trend:
            add("positive", f"You beat both naive baselines (flat {flat:.1f}, trend continuation {trend:.1f}).")
        elif total <= flat:
            add("negative", f"A simple 'no change' prediction would have scored {flat:.1f}.", "below_flat_baseline")
        else:
            add("neutral", f"You beat the flat baseline ({flat:.1f}) but not trend continuation ({trend:.1f}).")
    return out, tags
