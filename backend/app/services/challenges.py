"""Dataset ingestion, challenge-pool generation, selection and daily challenges."""
from __future__ import annotations

import hashlib
import random
from datetime import date, datetime

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import get_settings
from ..data import calendar as cal
from ..data.storage import get_store
from ..data.validation import ValidationReport
from ..models import AppSetting, Attempt, Challenge, DailyChallenge, Dataset, Instrument, new_id
from . import market
from . import features as feat
from .regimes import REGIMES, classify

DEFAULT_GAME_CONFIG = {
    "visible_sessions_min": 3,
    "visible_sessions_max": 5,
    "horizons": [1, 2, 3],
    "anchor_step": 1,  # generate a challenge window every N sessions
    "daily_horizon": 1,
    "daily_blind": True,
    "regime_mode_horizons": [1, 2],
    "exclusion_sessions": 3,  # don't serve windows within N sessions of one already attempted
}


def get_game_config(db: Session) -> dict:
    row = db.get(AppSetting, "game_config")
    cfg = dict(DEFAULT_GAME_CONFIG)
    if row:
        cfg.update(row.value)
    return cfg


def set_game_config(db: Session, values: dict) -> dict:
    cfg = get_game_config(db)
    cfg.update({k: v for k, v in values.items() if k in DEFAULT_GAME_CONFIG})
    lo, hi = int(cfg["visible_sessions_min"]), int(cfg["visible_sessions_max"])
    if not (3 <= lo <= hi <= 5):
        raise ValueError("Visible sessions must satisfy 3 <= min <= max <= 5")
    hz = sorted({int(h) for h in cfg["horizons"]})
    if not hz or any(h not in (1, 2, 3) for h in hz):
        raise ValueError("Horizons must be a subset of [1, 2, 3]")
    cfg["horizons"] = hz
    if int(cfg["daily_horizon"]) not in hz:
        raise ValueError("Daily horizon must be one of the enabled horizons")
    cfg["regime_mode_horizons"] = [h for h in sorted({int(h) for h in cfg["regime_mode_horizons"]}) if h in hz] or [hz[0]]
    cfg["anchor_step"] = max(1, int(cfg["anchor_step"]))
    cfg["exclusion_sessions"] = max(0, int(cfg["exclusion_sessions"]))
    row = db.get(AppSetting, "game_config")
    if row:
        row.value = cfg
    else:
        db.add(AppSetting(key="game_config", value=cfg))
    db.commit()
    return cfg


def get_or_create_instrument(db: Session, symbol: str, name: str | None = None, kind: str = "index") -> Instrument:
    inst = db.scalar(select(Instrument).where(Instrument.symbol == symbol))
    if inst is None:
        inst = Instrument(symbol=symbol, name=name or symbol, kind=kind)
        db.add(inst)
        db.flush()
    return inst


def store_dataset(
    db: Session,
    df: pd.DataFrame,
    report: ValidationReport,
    *,
    name: str,
    instrument_name: str | None,
    kind: str,
    source: str,
    is_synthetic: bool,
    uploaded_by: str | None = None,
) -> Dataset:
    symbol = report.symbols[0]
    inst = get_or_create_instrument(db, symbol, instrument_name, kind)
    ds_id = new_id()
    key = f"{symbol}_{ds_id}"
    get_store().write(key, df)
    ds = Dataset(
        id=ds_id,
        instrument_id=inst.id,
        name=name,
        source=source,
        is_synthetic=is_synthetic,
        storage_key=key,
        row_count=len(df),
        session_count=report.sessions,
        complete_session_count=report.complete_sessions,
        has_volume=report.has_volume,
        start_ts=df["timestamp"].iloc[0].to_pydatetime(),
        end_ts=df["timestamp"].iloc[-1].to_pydatetime(),
        validation_report=report.to_dict(),
        uploaded_by=uploaded_by,
    )
    db.add(ds)
    db.flush()
    return ds


def generate_challenges(db: Session, ds: Dataset, cfg: dict | None = None) -> int:
    """Create challenge windows for every valid anchor session. Idempotent."""
    cfg = cfg or get_game_config(db)
    idx = market.session_index(ds)
    df = market.load_frame(ds)
    existing = {
        (a, h) for a, h in db.execute(
            select(Challenge.anchor_session_idx, Challenge.horizon_sessions).where(Challenge.dataset_id == ds.id)
        )
    }
    rng = random.Random(f"{ds.id}-visible")
    created = 0
    vmin, vmax = int(cfg["visible_sessions_min"]), int(cfg["visible_sessions_max"])
    for anchor in range(vmax - 1, len(idx.dates), int(cfg["anchor_step"])):
        visible = rng.randint(vmin, vmax)
        for h in cfg["horizons"]:
            if (anchor, h) in existing or not market.window_is_valid(idx, anchor, visible, h):
                continue
            lo = anchor - visible + 1
            vis = df.iloc[idx.starts[lo] : idx.ends[anchor]]
            hid = df.iloc[idx.starts[anchor + 1] : idx.ends[anchor + h]]
            regime, metrics = classify(vis, hid)
            fx = feat.snapshot(vis, ds.has_volume)
            db.add(Challenge(
                dataset_id=ds.id,
                instrument_id=ds.instrument_id,
                anchor_session_idx=anchor,
                anchor_date=idx.dates[anchor],
                visible_sessions=visible,
                horizon_sessions=h,
                regime=regime,
                regime_metrics=metrics,
                features=fx,
                outcome=feat.outcome(vis, hid, fx["atr"]),
            ))
            created += 1
    db.flush()
    return created


def ensure_features(db: Session, batch: int = 400) -> int:
    """Backfill snapshot features / outcomes for challenges created before they existed.
    Commits in batches so it can resume if the process stops part-way."""
    done = 0
    for ds in db.scalars(select(Dataset)).all():
        while True:
            rows = db.scalars(
                select(Challenge).where(Challenge.dataset_id == ds.id, Challenge.features.is_(None)).limit(batch)
            ).all()
            if not rows:
                break
            for ch in rows:
                vis = market.visible_frame(ds, ch)
                hid = market.hidden_frame(ds, ch)
                fx = feat.snapshot(vis, ds.has_volume)
                ch.features = fx
                ch.outcome = feat.outcome(vis, hid, fx["atr"])
            db.commit()
            done += len(rows)
    return done


def _excluded_windows(db: Session, user_id: str) -> dict[str, list[int]]:
    rows = db.execute(
        select(Challenge.dataset_id, Challenge.anchor_session_idx)
        .join(Attempt, Attempt.challenge_id == Challenge.id)
        .where(Attempt.user_id == user_id)
    ).all()
    out: dict[str, list[int]] = {}
    for ds_id, a in rows:
        out.setdefault(ds_id, []).append(a)
    return out


def pick_challenge(
    db: Session,
    user_id: str,
    horizons: list[int],
    *,
    symbol: str | None = None,
    balanced_regimes: bool = False,
    rng: random.Random | None = None,
) -> Challenge | None:
    rng = rng or random.Random()
    cfg = get_game_config(db)
    q = (
        select(Challenge.id, Challenge.dataset_id, Challenge.anchor_session_idx, Challenge.regime)
        .join(Dataset, Dataset.id == Challenge.dataset_id)
        .where(Dataset.enabled.is_(True), Challenge.horizon_sessions.in_(horizons))
    )
    if symbol:
        q = q.join(Instrument, Instrument.id == Challenge.instrument_id).where(Instrument.symbol == symbol)
    rows = db.execute(q).all()
    excl = _excluded_windows(db, user_id)
    gap = int(cfg["exclusion_sessions"])
    rows = [r for r in rows if not any(abs(r.anchor_session_idx - a) <= gap for a in excl.get(r.dataset_id, ()))]
    if not rows:
        return None
    if balanced_regimes:
        regimes = sorted({r.regime for r in rows})
        target = rng.choice(regimes)
        rows = [r for r in rows if r.regime == target]
    return db.get(Challenge, rng.choice(rows).id)


def today_ist() -> date:
    return datetime.now(cal.IST).date()


def get_or_create_daily(db: Session, day: date) -> DailyChallenge | None:
    dc = db.get(DailyChallenge, day)
    if dc:
        return dc
    cfg = get_game_config(db)
    ids = db.scalars(
        select(Challenge.id)
        .join(Dataset, Dataset.id == Challenge.dataset_id)
        .where(Dataset.enabled.is_(True), Challenge.horizon_sessions == int(cfg["daily_horizon"]))
        .order_by(Challenge.id)
    ).all()
    if not ids:
        return None
    used = set(db.scalars(select(DailyChallenge.challenge_id)).all())
    fresh = [i for i in ids if i not in used] or list(ids)
    seed = hashlib.sha256(f"{get_settings().jwt_secret}:daily:{day.isoformat()}".encode()).hexdigest()
    dc = DailyChallenge(day=day, challenge_id=fresh[int(seed, 16) % len(fresh)], blind=bool(cfg["daily_blind"]))
    db.add(dc)
    try:
        db.commit()
    except IntegrityError:  # another request created it concurrently
        db.rollback()
        return db.get(DailyChallenge, day)
    return dc


def regime_counts(db: Session) -> dict[str, int]:
    out = {k: 0 for k in REGIMES}
    for regime, n in db.execute(select(Challenge.regime, func.count()).group_by(Challenge.regime)):
        out[regime] = int(n)
    return out

