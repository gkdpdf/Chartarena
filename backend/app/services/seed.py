"""Bootstrap: admin account, achievements and (if no data exists) synthetic demo datasets."""
from __future__ import annotations

import logging
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..data.synthetic import DEMO_SPECS, generate
from ..data.validation import normalize_and_validate
from ..models import AppSetting, Challenge, Dataset, Instrument, User
from ..security import hash_password
from .challenges import ensure_features, generate_challenges, store_dataset
from .gamification import ensure_achievements

log = logging.getLogger("chartarena.seed")

DEMO_START = date(2024, 1, 1)
DEMO_END = date(2025, 6, 30)


def ensure_admin(db: Session) -> None:
    s = get_settings()
    if db.scalar(select(User).where(User.email == s.admin_email)) is None:
        # CA_ADMIN_EMAIL may change between deploys; never collide with an existing username.
        username, n = s.admin_username, 1
        while db.scalar(select(User).where(User.username == username)) is not None:
            n += 1
            username = f"{s.admin_username}{n}"
        db.add(User(email=s.admin_email, username=username, password_hash=hash_password(s.admin_password), is_admin=True))
        db.commit()
        log.info("Created admin user %s", s.admin_email)


def seed_demo_data(db: Session, start: date = DEMO_START, end: date = DEMO_END, specs=DEMO_SPECS) -> int:
    """Seed synthetic datasets. Resumable: instruments that already have a synthetic
    dataset are skipped, so an interrupted seed (e.g. a host going to sleep) continues
    where it stopped on the next start."""
    created = 0
    have = set(db.scalars(
        select(Instrument.symbol).join(Dataset, Dataset.instrument_id == Instrument.id).where(Dataset.is_synthetic.is_(True))
    ))
    for i, spec in enumerate(specs):
        if spec.symbol in have:
            continue
        df = generate(spec, start, end, seed=1000 + i)
        df, report = normalize_and_validate(df)
        if not report.ok:
            raise RuntimeError(f"Synthetic data for {spec.symbol} failed validation: {report.errors}")
        ds = store_dataset(
            db, df, report,
            name=f"SYNTHETIC DEMO — {spec.name} 5m ({start:%b %Y}–{end:%b %Y})",
            instrument_name=spec.name, kind=spec.kind,
            source="ChartArena synthetic generator (NOT real NSE/BSE history)",
            is_synthetic=True,
        )
        n = generate_challenges(db, ds)
        db.commit()
        created += 1
        log.info("Seeded synthetic dataset %s with %d challenges", spec.symbol, n)
    return created


def bootstrap(db: Session) -> None:
    ensure_achievements(db)
    db.commit()
    ensure_admin(db)
    s = get_settings()
    # Seed once (resumably); afterwards an admin may delete demo datasets for good.
    flag = db.get(AppSetting, "demo_seed")
    has_real = db.scalar(select(func.count()).select_from(Dataset).where(Dataset.is_synthetic.is_(False)))
    if s.auto_seed_demo and not has_real and not (flag and flag.value.get("done")):
        seed_demo_data(db)
        db.merge(AppSetting(key="demo_seed", value={"done": True}))
        db.commit()
    # Datasets whose challenge generation was interrupted
    for ds in db.scalars(select(Dataset).where(Dataset.enabled.is_(True))).all():
        if not db.scalar(select(func.count()).select_from(Challenge).where(Challenge.dataset_id == ds.id)):
            n = generate_challenges(db, ds)
            db.commit()
            log.info("Generated %d challenges for %s", n, ds.name)
    n = ensure_features(db)
    if n:
        log.info("Backfilled strategy features for %d challenges", n)
