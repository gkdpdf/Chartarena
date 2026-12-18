from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Attempt, User
from ..schemas import LockIn, StartGameIn
from ..security import get_current_user
from ..services import challenges as chs
from ..services import game

router = APIRouter(prefix="/api/game", tags=["game"])


@router.post("/start")
def start(body: StartGameIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    attempt = game.start_attempt(db, user, body.mode, body.horizon, body.symbol, body.blind)
    return game.public_challenge(db, attempt)


@router.get("/attempts/{attempt_id}")
def get_attempt(attempt_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    attempt = db.get(Attempt, attempt_id)
    if attempt is None or attempt.user_id != user.id:
        raise HTTPException(404, "Attempt not found")
    return game.public_challenge(db, attempt)


@router.post("/attempts/{attempt_id}/lock")
def lock(attempt_id: str, body: LockIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return game.lock_and_score(
        db, user, attempt_id, [p.model_dump() for p in body.points], body.regime_guess,
        thesis=body.thesis.model_dump() if body.thesis else None,
        levels=[lv.model_dump() for lv in body.levels],
        trade=body.trade.model_dump() if body.trade else None,
    )


@router.get("/attempts/{attempt_id}/result")
def result(attempt_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return game.result_payload(db, user, attempt_id)


@router.get("/daily")
def daily_status(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    day = chs.today_ist()
    attempt = db.scalar(select(Attempt).where(Attempt.user_id == user.id, Attempt.daily_day == day))
    dc = chs.get_or_create_daily(db, day)
    return {
        "day": day.isoformat(),
        "available": dc is not None,
        "horizon_sessions": dc.challenge.horizon_sessions if dc else None,
        "attempt_id": attempt.id if attempt else None,
        "status": attempt.status if attempt else None,
        "score": attempt.result.total_score if attempt and attempt.result else None,
    }


@router.get("/active")
def active(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    attempt = db.scalar(
        select(Attempt).where(Attempt.user_id == user.id, Attempt.status == "active").order_by(Attempt.started_at.desc())
    )
    return {"attempt_id": attempt.id if attempt else None, "mode": attempt.mode if attempt else None}
