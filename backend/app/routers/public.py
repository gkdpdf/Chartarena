from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..models import Achievement, Challenge, Dataset, Instrument, User
from ..scoring.engine import available_versions, config_hash, load_config
from ..security import get_current_user
from ..services import analytics
from ..services.game import MODES
from ..services.gamification import RANKS
from ..services.regimes import REGIMES

router = APIRouter(prefix="/api", tags=["public"])


@router.get("/health")
def health():
    return {"status": "ok"}


@router.get("/meta")
def meta(db: Session = Depends(get_db)):
    rows = db.execute(
        select(Instrument.symbol, Instrument.name, Instrument.kind,
               func.bool_or(Dataset.is_synthetic) if db.bind.dialect.name == "postgresql" else func.max(Dataset.is_synthetic),
               func.count(func.distinct(Dataset.id)))
        .join(Dataset, Dataset.instrument_id == Instrument.id)
        .where(Dataset.enabled.is_(True))
        .group_by(Instrument.symbol, Instrument.name, Instrument.kind)
        .order_by(Instrument.kind, Instrument.symbol)
    ).all()
    challenges = db.scalar(
        select(func.count()).select_from(Challenge).join(Dataset, Dataset.id == Challenge.dataset_id).where(Dataset.enabled.is_(True))
    )
    s = get_settings()
    return {
        "modes": [{"code": k, "name": v["name"], "horizons": v["horizons"], "blind": v["blind"]} for k, v in MODES.items()],
        "regimes": REGIMES,
        "instruments": [{"symbol": r[0], "name": r[1], "kind": r[2], "is_synthetic": bool(r[3])} for r in rows],
        "any_synthetic": any(bool(r[3]) for r in rows),
        "challenge_count": int(challenges or 0),
        "scoring_version": s.scoring_version,
        "ranks": [{"name": r, "min_games": g, "min_rating": m} for r, g, m in RANKS],
        "achievements": [
            {"code": a.code, "name": a.name, "description": a.description, "icon": a.icon}
            for a in db.scalars(select(Achievement)).all()
        ],
    }


@router.get("/scoring/config")
def scoring_config(version: str | None = None):
    v = version or get_settings().scoring_version
    try:
        cfg = load_config(v)
    except ValueError:
        raise HTTPException(404, "Unknown scoring version")
    return {"version": v, "hash": config_hash(cfg), "config": cfg, "available": available_versions()}


@router.get("/leaderboard")
def leaderboard(
    period: str = Query("weekly", pattern="^(daily|weekly|monthly|all)$"),
    day: date | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return analytics.leaderboard(db, period, day, me=user)


@router.get("/profile")
def profile(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return analytics.profile(db, user)


@router.get("/profile/history")
def history(limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0),
            db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return {"items": analytics.history(db, user, limit, offset)}
