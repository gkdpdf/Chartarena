"""Gameplay: starting attempts, serving the visible window, locking and scoring.

Leakage rules enforced here
---------------------------
* ``public_challenge`` only ever touches ``market.visible_frame``. Future slot times
  come from the exchange calendar, not from hidden data.
* Hidden candles are read only inside ``lock_and_score`` and ``result_payload``, and
  the latter refuses to run until the attempt has been scored.
* Blind attempts transform time (sessions become "Day 1..N" on a fixed fake base date)
  and price (rebased so the last visible close is 10,000). The instrument, date and
  real price level are withheld until the attempt is locked (and, for the daily
  challenge, until the day is over).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any

import numpy as np
import pandas as pd
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import indicators
from ..config import get_settings
from ..data import calendar as cal
from ..models import Attempt, Dataset, LeaderboardEntry, PredictionPoint, ScoringResult, Thesis, User
from ..scoring.engine import ScoringError, ScoringInput, config_hash, load_config, score_with_baselines
from ..scoring.explain import MISTAKE_LABELS, explain
from . import challenges as chs
from . import features as feat
from . import market
from . import thesis as thesis_svc
from .gamification import apply_progress
from .regimes import REGIMES

IST_OFFSET = 19800  # seconds; chart times are IST wall-clock encoded as UTC epochs
BLIND_BASE = 978307200  # 2001-01-01T00:00:00Z — arbitrary, never a real session
BLIND_PRICE = 10000.0
PRICE_BAND = 0.25  # predictions must stay within ±25% of the last visible close

MODES = {
    "quick": {"name": "Quick Prediction", "horizons": [1], "blind": False},
    "swing": {"name": "Swing Predictor", "horizons": [2, 3], "blind": False},
    "blind": {"name": "Blind Chart Challenge", "horizons": [1, 2, 3], "blind": True},
    "daily": {"name": "Daily Challenge", "horizons": None, "blind": True},
    "regime": {"name": "Market Regime Challenge", "horizons": None, "blind": False},
}


@dataclass
class Transform:
    blind: bool
    factor: float
    session_dates: list[date]  # visible + hidden session dates, in order

    def chart_time(self, ts: pd.Timestamp) -> int:
        if not self.blind:
            return int(ts.timestamp()) + IST_OFFSET
        k = self.session_dates.index(ts.date())
        return BLIND_BASE + k * 86400 + ts.hour * 3600 + ts.minute * 60

    def price(self, p: float) -> float:
        return round(float(p) * self.factor, 2)


def _transform(attempt: Attempt, visible: pd.DataFrame) -> Transform:
    ch = attempt.challenge
    vis_dates = sorted(set(visible["timestamp"].dt.date))
    fut_dates = cal.next_trading_days(ch.anchor_date, ch.horizon_sessions)
    return Transform(attempt.blind, attempt.price_factor, vis_dates + fut_dates)


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------------ start

def start_attempt(db: Session, user: User, mode: str, horizon: int | None, symbol: str | None, blind: bool | None) -> Attempt:
    if mode not in MODES:
        raise HTTPException(400, f"Unknown mode '{mode}'")
    cfg = chs.get_game_config(db)
    spec = MODES[mode]

    if mode == "daily":
        day = chs.today_ist()
        existing = db.scalar(select(Attempt).where(Attempt.user_id == user.id, Attempt.daily_day == day))
        if existing:
            return existing
        dc = chs.get_or_create_daily(db, day)
        if dc is None:
            raise HTTPException(503, "No challenges available. An administrator must import data first.")
        challenge = dc.challenge
        if db.scalar(select(Attempt).where(Attempt.user_id == user.id, Attempt.challenge_id == challenge.id)):
            raise HTTPException(409, "You have already played this chart in another mode, so it cannot count for today's leaderboard.")
        is_blind, is_daily = dc.blind, True
    else:
        if mode == "regime":
            horizons = cfg["regime_mode_horizons"]
        else:
            horizons = [h for h in spec["horizons"] if h in cfg["horizons"]]
        if horizon is not None:
            if horizon not in horizons:
                raise HTTPException(400, f"Horizon {horizon} is not available for {spec['name']}")
            horizons = [horizon]
        if not horizons:
            raise HTTPException(400, "This mode is disabled by the administrator")
        challenge = chs.pick_challenge(db, user.id, horizons, symbol=symbol, balanced_regimes=(mode == "regime"))
        if challenge is None:
            raise HTTPException(404, "No unplayed challenges match these settings. Try another instrument or horizon.")
        is_blind = True if spec["blind"] else bool(blind)
        is_daily = False
        # Only one active attempt at a time: abandon the previous unlocked one.
        for old in db.scalars(select(Attempt).where(Attempt.user_id == user.id, Attempt.status == "active", Attempt.is_daily.is_(False))):
            old.status = "abandoned"

    ds = db.get(Dataset, challenge.dataset_id)
    vis = market.visible_frame(ds, challenge)
    factor = BLIND_PRICE / float(vis["close"].iloc[-1]) if is_blind else 1.0
    attempt = Attempt(
        user_id=user.id,
        challenge_id=challenge.id,
        mode=mode,
        blind=is_blind,
        price_factor=factor,
        is_daily=is_daily,
        daily_day=chs.today_ist() if is_daily else None,
    )
    db.add(attempt)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "You already have an attempt for this challenge")
    db.refresh(attempt)
    return attempt


# ------------------------------------------------------------------ public view

def _series(times: list[int], values: np.ndarray) -> list[dict]:
    return [{"time": t, "value": round(float(v), 2)} for t, v in zip(times, values) if math.isfinite(v)]


def _session_label(d: date, k: int, blind: bool) -> str:
    return f"Day {k + 1}" if blind else d.strftime("%a %d %b %Y")


def identity_payload(attempt: Attempt, db: Session) -> dict:
    ch = attempt.challenge
    ds = db.get(Dataset, ch.dataset_id)
    return {
        "symbol": ch.instrument.symbol,
        "name": ch.instrument.name,
        "kind": ch.instrument.kind,
        "dataset": ds.name,
        "is_synthetic": ds.is_synthetic,
        "anchor_date": ch.anchor_date.isoformat(),
        "future_dates": [d.isoformat() for d in cal.next_trading_days(ch.anchor_date, ch.horizon_sessions)],
    }


def identity_revealed(attempt: Attempt) -> bool:
    if not attempt.blind:
        return True
    if attempt.status != "scored":
        return False
    # Daily challenge identities stay hidden until the day ends, so finished players
    # cannot leak the real chart to those still playing.
    return not (attempt.is_daily and attempt.daily_day is not None and attempt.daily_day >= chs.today_ist())


def public_challenge(db: Session, attempt: Attempt) -> dict[str, Any]:
    ch = attempt.challenge
    ds = db.get(Dataset, ch.dataset_id)
    vis = market.visible_frame(ds, ch)
    tf = _transform(attempt, vis)
    times = [tf.chart_time(t) for t in vis["timestamp"]]
    f = tf.factor
    o, h, l, c = (vis[k].to_numpy(dtype=float) * f for k in ("open", "high", "low", "close"))
    has_volume = bool(ds.has_volume and vis["volume"].notna().all())
    candles = []
    for i, t in enumerate(times):
        row = {"time": t, "open": round(o[i], 2), "high": round(h[i], 2), "low": round(l[i], 2), "close": round(c[i], 2)}
        if has_volume:
            row["volume"] = float(vis["volume"].iloc[i])
        candles.append(row)
    slots = market.future_slot_times(ch.anchor_date, ch.horizon_sessions)
    slot_times = [tf.chart_time(t) for t in slots]

    scaled = vis.assign(open=o, high=h, low=l, close=c)
    ind = {
        "ema20": _series(times, indicators.ema(c, 20)),
        "ema50": _series(times, indicators.ema(c, 50)),
        "ema200": _series(times, indicators.ema(c, 200)),
        "rsi14": _series(times, indicators.rsi(c, 14)),
        "vwap": _series(times, indicators.vwap(scaled)) if has_volume else [],
    }
    atr = indicators.atr(h, l, c, 14)
    anchor = float(c[-1])
    snap = feat.public_snapshot(feat.snapshot(scaled, has_volume))
    sessions = []
    for k, d in enumerate(tf.session_dates):
        first = cal.session_bar_times(d)[0]
        sessions.append({
            "time": tf.chart_time(pd.Timestamp(first)),
            "label": _session_label(d, k, attempt.blind),
            "future": k >= len(tf.session_dates) - ch.horizon_sessions,
        })
    revealed = identity_revealed(attempt)
    return {
        "attempt_id": attempt.id,
        "challenge_id": ch.id,
        "status": attempt.status,
        "mode": attempt.mode,
        "mode_name": MODES[attempt.mode]["name"],
        "blind": attempt.blind,
        "is_daily": attempt.is_daily,
        "daily_day": attempt.daily_day.isoformat() if attempt.daily_day else None,
        "time_mode": "blind" if attempt.blind else "ist",
        "blind_base": BLIND_BASE,
        "horizon_sessions": ch.horizon_sessions,
        "visible_sessions": ch.visible_sessions,
        "is_synthetic": ds.is_synthetic,
        "has_volume": has_volume,
        "instrument": identity_payload(attempt, db) if revealed else None,
        "candles": candles,
        "future_slots": slot_times,
        "sessions": sessions,
        "indicators": ind,
        "anchor": {"time": times[-1], "close": round(anchor, 2)},
        "atr": round(atr, 4),
        "snapshot": snap,
        "price_bounds": {"min": round(anchor * (1 - PRICE_BAND), 2), "max": round(anchor * (1 + PRICE_BAND), 2)},
        "regimes": REGIMES,
        "started_at": attempt.started_at.isoformat(),
        "locked_at": attempt.locked_at.isoformat() if attempt.locked_at else None,
        "scoring_version": get_settings().scoring_version,
    }


# ------------------------------------------------------------------ lock & score

def _validate_points(points: list[dict], slot_times: list[int], anchor: float) -> list[tuple[int, int, float]]:
    if len(points) < 2:
        raise HTTPException(422, "Draw at least two prediction points")
    if len(points) > len(slot_times):
        raise HTTPException(422, "Too many prediction points")
    slot_of = {t: i for i, t in enumerate(slot_times)}
    lo, hi = anchor * (1 - PRICE_BAND), anchor * (1 + PRICE_BAND)
    out = []
    prev = -1
    for p in points:
        t, price = p["time"], p["price"]
        if t not in slot_of:
            raise HTTPException(422, f"Point time {t} is not a valid future 5-minute slot")
        idx = slot_of[t]
        if idx <= prev:
            raise HTTPException(422, "Prediction points must be in strictly increasing time order")
        if not (isinstance(price, (int, float)) and math.isfinite(price) and lo <= price <= hi):
            raise HTTPException(422, f"Point price {price} is outside the allowed range {lo:.2f}–{hi:.2f}")
        out.append((idx, t, float(price)))
        prev = idx
    return out


def _scoring_input(vis: pd.DataFrame, hid: pd.DataFrame, tf: Transform,
                   slot_real: list[pd.Timestamp], pred: list[tuple[int, float]]) -> ScoringInput:
    f = tf.factor
    slot_idx = {t: i for i, t in enumerate(slot_real)}
    actual_slots = np.array([slot_idx[pd.Timestamp(t)] for t in hid["timestamp"]])
    return ScoringInput(
        visible_high=vis["high"].to_numpy(float) * f,
        visible_low=vis["low"].to_numpy(float) * f,
        visible_close=vis["close"].to_numpy(float) * f,
        actual_open=hid["open"].to_numpy(float) * f,
        actual_high=hid["high"].to_numpy(float) * f,
        actual_low=hid["low"].to_numpy(float) * f,
        actual_close=hid["close"].to_numpy(float) * f,
        actual_slots=actual_slots,
        actual_sessions=hid["session"].to_numpy(int),
        total_slots=len(slot_real),
        pred_slots=np.array([s for s, _ in pred]),
        pred_prices=np.array([p for _, p in pred]),
    )


def lock_and_score(db: Session, user: User, attempt_id: str, points: list[dict], regime_guess: str | None,
                   thesis: dict | None = None, levels: list[dict] | None = None, trade: dict | None = None) -> dict:
    q = select(Attempt).where(Attempt.id == attempt_id)
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        q = q.with_for_update()
    attempt = db.scalar(q)
    if attempt is None or attempt.user_id != user.id:
        raise HTTPException(404, "Attempt not found")
    if attempt.status != "active":
        raise HTTPException(409, "This prediction is already locked and cannot be modified")
    if regime_guess is not None and regime_guess not in REGIMES:
        raise HTTPException(422, "Unknown regime")

    ch = attempt.challenge
    ds = db.get(Dataset, ch.dataset_id)
    vis = market.visible_frame(ds, ch)
    tf = _transform(attempt, vis)
    slot_real = market.future_slot_times(ch.anchor_date, ch.horizon_sessions)
    slot_times = [tf.chart_time(t) for t in slot_real]
    anchor = tf.price(vis["close"].iloc[-1])
    validated = _validate_points(points, slot_times, anchor)
    vis_times = {tf.chart_time(t) for t in vis["timestamp"]}
    th = thesis_svc.validate(thesis, levels, trade, (anchor * (1 - PRICE_BAND), anchor * (1 + PRICE_BAND)),
                             vis_times | set(slot_times))

    hid = market.hidden_frame(ds, ch)
    inp = _scoring_input(vis, hid, tf, slot_real, [(i, p) for i, _, p in validated])
    version = get_settings().scoring_version
    cfg = load_config(version)
    try:
        res = score_with_baselines(inp, cfg)
    except ScoringError as exc:
        raise HTTPException(422, str(exc))
    explanations, mistakes = explain(res)
    f = tf.factor
    atr_disp = indicators.atr(inp.visible_high, inp.visible_low, inp.visible_close, cfg["atr_period"])
    evaluation = thesis_svc.evaluate(
        th, anchor, hid["open"].to_numpy(float) * f, inp.actual_high, inp.actual_low, inp.actual_close,
        atr_disp, cfg["trend"]["flat_threshold"],
    )

    now = _now()
    attempt.status = "scored"
    attempt.locked_at = now
    attempt.regime_guess = regime_guess
    for seq, (idx, t, p) in enumerate(validated):
        db.add(PredictionPoint(
            attempt_id=attempt.id, seq=seq, slot_index=idx, display_ts=t,
            ts=slot_real[idx].to_pydatetime(), display_price=p, price=p / tf.factor,
        ))
    details = {k: res[k] for k in ("raw_total", "weights", "multipliers", "metrics", "sessions", "baselines", "beats")}
    details["series"] = res["series"]
    details["price_factor"] = tf.factor
    result = ScoringResult(
        attempt_id=attempt.id,
        scoring_version=version,
        config_hash=config_hash(cfg),
        total_score=res["total"],
        trend_score=res["components"]["trend"],
        path_score=res["components"]["path"],
        close_score=res["components"]["close"],
        swing_score=res["components"]["swing"],
        volatility_score=res["components"]["volatility"],
        direction_correct=bool(res["metrics"]["direction_correct"]),
        details=details,
        mistakes=mistakes,
        explanations=explanations,
    )
    db.add(result)
    db.add(Thesis(
        attempt_id=attempt.id, user_id=user.id, bias=th["bias"], setup=th["setup"], signals=th["signals"],
        confidence=th["confidence"], tags=th["tags"], notes=th["notes"], levels=th["levels"], trade=th["trade"],
        snapshot=ch.features or feat.snapshot(vis, ds.has_volume), evaluation=evaluation,
    ))
    db.flush()

    play_day = now.astimezone(cal.IST).date()
    progress = apply_progress(db, user, attempt, result, play_day)
    result.details = {**details, "progress": progress}

    # Leaderboard: one entry per user per challenge (attempts are unique per challenge).
    iso = play_day.isocalendar()
    db.add(LeaderboardEntry(
        user_id=user.id, attempt_id=attempt.id, challenge_id=ch.id, score=res["total"],
        mode=attempt.mode, horizon_sessions=ch.horizon_sessions, day=play_day,
        iso_week=f"{iso.year}-W{iso.week:02d}", month=play_day.strftime("%Y-%m"),
        daily_day=attempt.daily_day if attempt.is_daily else None,
    ))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "This prediction is already locked and cannot be modified")
    return result_payload(db, user, attempt.id)


# ------------------------------------------------------------------ results

def result_payload(db: Session, user: User, attempt_id: str) -> dict:
    attempt = db.get(Attempt, attempt_id)
    if attempt is None or (attempt.user_id != user.id and not user.is_admin):
        raise HTTPException(404, "Attempt not found")
    if attempt.status != "scored" or attempt.result is None:
        raise HTTPException(403, "Results are only available after the prediction is locked")
    ch = attempt.challenge
    ds = db.get(Dataset, ch.dataset_id)
    vis = market.visible_frame(ds, ch)
    tf = _transform(attempt, vis)
    hid = market.hidden_frame(ds, ch)
    has_volume = bool(ds.has_volume and hid["volume"].notna().all())
    future = []
    for row in hid.itertuples(index=False):
        item = {"time": tf.chart_time(row.timestamp), "open": tf.price(row.open), "high": tf.price(row.high),
                "low": tf.price(row.low), "close": tf.price(row.close)}
        if has_volume:
            item["volume"] = float(row.volume)
        future.append(item)
    r = attempt.result
    d = r.details
    slot_real = market.future_slot_times(ch.anchor_date, ch.horizon_sessions)
    actual_times = [tf.chart_time(t) for t in hid["timestamp"]]
    baselines = {
        k: [{"time": tf.chart_time(slot_real[i]), "value": round(v, 2)} for i, v in enumerate(b["series"])]
        for k, b in d["baselines"].items()
    }
    return {
        "attempt_id": attempt.id,
        "challenge_id": ch.id,
        "mode": attempt.mode,
        "mode_name": MODES[attempt.mode]["name"],
        "blind": attempt.blind,
        "is_daily": attempt.is_daily,
        "horizon_sessions": ch.horizon_sessions,
        "locked_at": attempt.locked_at.isoformat() if attempt.locked_at else None,
        "future_candles": future,
        "prediction": [{"time": p.display_ts, "price": p.display_price} for p in attempt.points],
        "prediction_series": [{"time": t, "value": v} for t, v in zip(actual_times, d["series"]["predicted"])],
        "baseline_series": baselines,
        "score": {
            "total": r.total_score,
            "components": {
                "trend": r.trend_score, "path": r.path_score, "close": r.close_score,
                "swing": r.swing_score, "volatility": r.volatility_score,
            },
            "weights": d["weights"],
            "raw_total": d["raw_total"],
            "multipliers": d["multipliers"],
            "metrics": d["metrics"],
            "sessions": d["sessions"],
            "baselines": {k: {"total": v["total"], "components": v["components"]} for k, v in d["baselines"].items()},
            "beats": d["beats"],
            "version": r.scoring_version,
            "config_hash": r.config_hash,
        },
        "explanations": r.explanations,
        "mistakes": [{"code": m, "label": MISTAKE_LABELS.get(m, m)} for m in r.mistakes],
        "regime": {"code": ch.regime, "name": REGIMES.get(ch.regime, ch.regime), "metrics": ch.regime_metrics},
        "regime_guess": attempt.regime_guess,
        "progress": d.get("progress"),
        "instrument": identity_payload(attempt, db) if identity_revealed(attempt) else None,
        "identity_hidden_until": attempt.daily_day.isoformat() if attempt.is_daily and not identity_revealed(attempt) else None,
        "is_synthetic": ds.is_synthetic,
        "thesis": thesis_payload(attempt, actual_times),
    }


def thesis_payload(attempt: Attempt, actual_times: list[int]) -> dict | None:
    t = attempt.thesis
    if t is None:
        return None

    def at(i):
        return actual_times[i] if i is not None and 0 <= i < len(actual_times) else None

    ev = dict(t.evaluation or {})
    ev["levels"] = [{**lv, "touch_time": at(lv.get("touch_bar"))} for lv in ev.get("levels", [])]
    if ev.get("trade"):
        tr = ev["trade"]
        ev["trade"] = {**tr, "fill_time": at(tr.get("fill_bar")), "exit_time": at(tr.get("exit_bar"))}
    return {
        "bias": t.bias, "setup": t.setup, "signals": t.signals, "confidence": t.confidence, "tags": t.tags,
        "notes": t.notes, "levels": t.levels, "trade": t.trade,
        "snapshot": feat.public_snapshot(t.snapshot or {}), "evaluation": ev,
    }
