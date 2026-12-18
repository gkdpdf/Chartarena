from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..data.storage import get_store
from ..data.validation import DatasetError, normalize_and_validate, read_upload
from ..db import get_db
from ..models import Attempt, AuditLog, Challenge, DailyChallenge, Dataset, Instrument, ScoringResult, User
from ..schemas import DailyOverrideIn, DatasetPatch, GameConfigIn
from ..security import get_admin_user
from ..services import challenges as chs
from ..services.regimes import REGIMES

router = APIRouter(prefix="/api/admin", tags=["admin"])
MAX_UPLOAD_BYTES = 200 * 1024 * 1024


def _dataset_out(db: Session, ds: Dataset) -> dict:
    n = db.scalar(select(func.count()).select_from(Challenge).where(Challenge.dataset_id == ds.id))
    regimes = dict(db.execute(
        select(Challenge.regime, func.count()).where(Challenge.dataset_id == ds.id).group_by(Challenge.regime)
    ).all())
    return {
        "id": ds.id, "name": ds.name, "symbol": ds.instrument.symbol, "instrument": ds.instrument.name,
        "kind": ds.instrument.kind, "source": ds.source, "is_synthetic": ds.is_synthetic, "enabled": ds.enabled,
        "rows": ds.row_count, "sessions": ds.session_count, "complete_sessions": ds.complete_session_count,
        "has_volume": ds.has_volume, "start": ds.start_ts.isoformat() if ds.start_ts else None,
        "end": ds.end_ts.isoformat() if ds.end_ts else None, "challenges": int(n or 0), "regimes": regimes,
        "validation": ds.validation_report, "created_at": ds.created_at.isoformat(),
    }


def _audit(db: Session, user: User, action: str, detail: dict) -> None:
    db.add(AuditLog(user_id=user.id, action=action, detail=detail))


@router.get("/datasets")
def list_datasets(db: Session = Depends(get_db), _: User = Depends(get_admin_user)):
    rows = db.scalars(select(Dataset).order_by(Dataset.created_at.desc())).all()
    return {"items": [_dataset_out(db, d) for d in rows]}


@router.post("/datasets/upload")
async def upload_dataset(
    file: UploadFile = File(...),
    name: str = Form(""),
    symbol: str = Form(""),
    instrument_name: str = Form(""),
    kind: str = Form("index"),
    is_synthetic: bool = Form(False),
    drop_invalid: bool = Form(True),
    dry_run: bool = Form(False),
    db: Session = Depends(get_db),
    admin: User = Depends(get_admin_user),
):
    content = await file.read()
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File too large (max 200 MB)")
    if kind not in ("index", "stock"):
        raise HTTPException(422, "kind must be 'index' or 'stock'")
    try:
        raw = read_upload(file.filename or "upload.csv", content)
    except DatasetError as exc:
        raise HTTPException(422, str(exc))
    df, report = normalize_and_validate(raw, symbol.strip().upper() or None, drop_invalid=drop_invalid)
    if dry_run or not report.ok:
        return {"stored": False, "report": report.to_dict()}
    ds = chs.store_dataset(
        db, df, report,
        name=name.strip() or f"{report.symbols[0]} 5m upload ({file.filename})",
        instrument_name=instrument_name.strip() or None, kind=kind,
        source=f"upload:{file.filename}", is_synthetic=is_synthetic, uploaded_by=admin.id,
    )
    created = chs.generate_challenges(db, ds)
    _audit(db, admin, "dataset.upload", {"dataset_id": ds.id, "rows": len(df), "challenges": created})
    db.commit()
    return {"stored": True, "report": report.to_dict(), "dataset": _dataset_out(db, ds), "challenges_created": created}


@router.patch("/datasets/{dataset_id}")
def patch_dataset(dataset_id: str, body: DatasetPatch, db: Session = Depends(get_db), admin: User = Depends(get_admin_user)):
    ds = db.get(Dataset, dataset_id)
    if ds is None:
        raise HTTPException(404, "Dataset not found")
    if body.enabled is not None:
        ds.enabled = body.enabled
    if body.name:
        ds.name = body.name
    _audit(db, admin, "dataset.update", {"dataset_id": ds.id, **body.model_dump(exclude_none=True)})
    db.commit()
    return _dataset_out(db, ds)


@router.delete("/datasets/{dataset_id}")
def delete_dataset(dataset_id: str, db: Session = Depends(get_db), admin: User = Depends(get_admin_user)):
    ds = db.get(Dataset, dataset_id)
    if ds is None:
        raise HTTPException(404, "Dataset not found")
    played = db.scalar(
        select(func.count()).select_from(Attempt).join(Challenge, Challenge.id == Attempt.challenge_id)
        .where(Challenge.dataset_id == ds.id)
    )
    if played:
        raise HTTPException(409, "This dataset has player attempts; disable it instead of deleting so results stay reproducible")
    db.query(DailyChallenge).filter(DailyChallenge.challenge_id.in_(select(Challenge.id).where(Challenge.dataset_id == ds.id))).delete(synchronize_session=False)
    db.query(Challenge).filter(Challenge.dataset_id == ds.id).delete(synchronize_session=False)
    key = ds.storage_key
    db.delete(ds)
    _audit(db, admin, "dataset.delete", {"dataset_id": dataset_id})
    db.commit()
    get_store().delete(key)
    return {"deleted": True}


@router.post("/datasets/{dataset_id}/generate")
def regenerate(dataset_id: str, db: Session = Depends(get_db), admin: User = Depends(get_admin_user)):
    ds = db.get(Dataset, dataset_id)
    if ds is None:
        raise HTTPException(404, "Dataset not found")
    created = chs.generate_challenges(db, ds)
    _audit(db, admin, "challenges.generate", {"dataset_id": ds.id, "created": created})
    db.commit()
    return {"created": created, "dataset": _dataset_out(db, ds)}


@router.get("/config")
def get_config(db: Session = Depends(get_db), _: User = Depends(get_admin_user)):
    return chs.get_game_config(db)


@router.put("/config")
def put_config(body: GameConfigIn, db: Session = Depends(get_db), admin: User = Depends(get_admin_user)):
    try:
        cfg = chs.set_game_config(db, body.model_dump(exclude_none=True))
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    _audit(db, admin, "config.update", cfg)
    db.commit()
    return cfg


@router.get("/stats")
def stats(db: Session = Depends(get_db), _: User = Depends(get_admin_user)):
    return {
        "users": db.scalar(select(func.count()).select_from(User)),
        "attempts": db.scalar(select(func.count()).select_from(Attempt)),
        "scored": db.scalar(select(func.count()).select_from(ScoringResult)),
        "average_score": db.scalar(select(func.avg(ScoringResult.total_score))),
        "challenges": db.scalar(select(func.count()).select_from(Challenge)),
        "regimes": chs.regime_counts(db),
        "regime_names": REGIMES,
        "instruments": db.scalar(select(func.count()).select_from(Instrument)),
    }


@router.get("/daily")
def list_daily(db: Session = Depends(get_db), _: User = Depends(get_admin_user)):
    today = chs.today_ist()
    for i in range(0, 7):
        chs.get_or_create_daily(db, today + timedelta(days=i))
    rows = db.scalars(select(DailyChallenge).order_by(DailyChallenge.day.desc()).limit(30)).all()
    out = []
    for dc in rows:
        c = dc.challenge
        plays = db.scalar(select(func.count()).select_from(Attempt).where(Attempt.daily_day == dc.day))
        out.append({
            "day": dc.day.isoformat(), "challenge_id": c.id, "symbol": c.instrument.symbol,
            "anchor_date": c.anchor_date.isoformat(), "horizon_sessions": c.horizon_sessions,
            "regime": c.regime, "blind": dc.blind, "plays": int(plays or 0),
        })
    return {"items": out}


@router.put("/daily")
def override_daily(body: DailyOverrideIn, db: Session = Depends(get_db), admin: User = Depends(get_admin_user)):
    if body.day < chs.today_ist():
        raise HTTPException(422, "Past daily challenges cannot be changed")
    ch = db.get(Challenge, body.challenge_id)
    if ch is None:
        raise HTTPException(404, "Challenge not found")
    if db.scalar(select(func.count()).select_from(Attempt).where(Attempt.daily_day == body.day)):
        raise HTTPException(409, "Players have already started this daily challenge")
    dc = db.get(DailyChallenge, body.day)
    cfg = chs.get_game_config(db)
    if dc:
        dc.challenge_id = ch.id
    else:
        db.add(DailyChallenge(day=body.day, challenge_id=ch.id, blind=bool(cfg["daily_blind"])))
    _audit(db, admin, "daily.override", {"day": body.day.isoformat(), "challenge_id": ch.id})
    db.commit()
    return {"ok": True}


@router.get("/challenges")
def list_challenges(regime: str | None = None, symbol: str | None = None, horizon: int | None = None,
                    limit: int = 50, db: Session = Depends(get_db), _: User = Depends(get_admin_user)):
    q = select(Challenge).join(Instrument, Instrument.id == Challenge.instrument_id)
    if regime:
        q = q.where(Challenge.regime == regime)
    if symbol:
        q = q.where(Instrument.symbol == symbol)
    if horizon:
        q = q.where(Challenge.horizon_sessions == horizon)
    rows = db.scalars(q.order_by(Challenge.anchor_date.desc()).limit(min(limit, 200))).all()
    return {"items": [
        {"id": c.id, "symbol": c.instrument.symbol, "anchor_date": c.anchor_date.isoformat(),
         "visible_sessions": c.visible_sessions, "horizon_sessions": c.horizon_sessions, "regime": c.regime}
        for c in rows
    ]}
