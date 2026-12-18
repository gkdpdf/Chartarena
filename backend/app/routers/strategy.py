from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Strategy, User
from ..schemas import RuleIn, StrategyIn
from ..security import get_current_user
from ..services import strategy as svc

router = APIRouter(prefix="/api/strategy", tags=["strategy"])


@router.get("/options")
def options(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return svc.options(db, user)


@router.get("/lab")
def lab(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return svc.lab(db, user)


@router.post("/backtest")
def backtest(body: RuleIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return svc.run_backtest(db, user, body.model_dump())


@router.get("/strategies")
def list_strategies(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return svc.list_strategies(db, user)


@router.post("/strategies", status_code=201)
def create_strategy(body: StrategyIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return svc.save_strategy(db, user, body.model_dump())


@router.put("/strategies/{strategy_id}")
def update_strategy(strategy_id: str, body: StrategyIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return svc.save_strategy(db, user, body.model_dump(), strategy_id)


@router.post("/backtest/strategies/{strategy_id}")
def run_strategy(strategy_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    s = db.get(Strategy, strategy_id)
    if s is None or s.user_id != user.id:
        from fastapi import HTTPException
        raise HTTPException(404, "Strategy not found")
    res = svc.run_backtest(db, user, s.rule)
    s.last_result = {k: res.get(k) for k in ("matches", "universe", "summary", "baseline", "edge_vs_baseline_atr", "synthetic", "too_few")}
    db.commit()
    return res


@router.delete("/strategies/{strategy_id}", status_code=204)
def delete_strategy(strategy_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    svc.delete_strategy(db, user, strategy_id)
    return Response(status_code=204)
