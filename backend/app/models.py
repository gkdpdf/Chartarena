"""SQLAlchemy ORM models.

Design notes
------------
* Hidden future candles are never stored in a client-reachable form: challenges only
  reference a dataset plus session indices. Candles live in Parquet storage and are
  sliced on the server.
* Every scoring result stores the scoring-engine version and config hash so results
  are reproducible after the engine evolves.
* ``plan`` / ``Organization`` hooks exist so premium tiers and private competitions can
  be added later without schema rewrites (no payments are implemented).
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

from .db import Base


class UTCDateTime(TypeDecorator):
    """Timezone-aware datetime stored in UTC on every backend (SQLite drops offsets)."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is not None:
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            value = value.astimezone(timezone.utc)
        return value

    def process_result_value(self, value, dialect):
        if value is not None:
            value = value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
        return value


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return uuid.uuid4().hex


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    username: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Monetisation readiness: "free" today; "premium"/"academy"/"org" later.
    plan: Mapped[str] = mapped_column(String(20), default="free")
    organization_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("organizations.id"), nullable=True)

    xp: Mapped[int] = mapped_column(Integer, default=0)
    current_streak: Mapped[int] = mapped_column(Integer, default=0)
    longest_streak: Mapped[int] = mapped_column(Integer, default=0)
    last_played_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    best_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    rank: Mapped[str] = mapped_column(String(40), default="Beginner")
    skill_rating: Mapped[float] = mapped_column(Float, default=0.0)

    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)

    achievements: Mapped[list[UserAchievement]] = relationship(back_populates="user", cascade="all, delete-orphan")


class Organization(Base):
    """Placeholder entity for future corporate/college competitions (not exposed in MVP UI)."""

    __tablename__ = "organizations"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(20), default="college")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


class Instrument(Base):
    __tablename__ = "instruments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(20), default="index")  # index | stock
    exchange: Mapped[str] = mapped_column(String(10), default="NSE")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


class Dataset(Base):
    __tablename__ = "datasets"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id"))
    name: Mapped[str] = mapped_column(String(160))
    source: Mapped[str] = mapped_column(String(255), default="upload")
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    storage_key: Mapped[str] = mapped_column(String(255))
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    session_count: Mapped[int] = mapped_column(Integer, default=0)
    complete_session_count: Mapped[int] = mapped_column(Integer, default=0)
    has_volume: Mapped[bool] = mapped_column(Boolean, default=False)
    start_ts: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    end_ts: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    validation_report: Mapped[dict] = mapped_column(JSON, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    uploaded_by: Mapped[str | None] = mapped_column(String(32), ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)

    instrument: Mapped[Instrument] = relationship()


class Challenge(Base):
    """A prediction window: `visible_sessions` sessions ending at `anchor_session_idx`
    (inclusive) are shown; the next `horizon_sessions` sessions are hidden."""

    __tablename__ = "challenges"
    __table_args__ = (
        UniqueConstraint("dataset_id", "anchor_session_idx", "horizon_sessions", name="uq_challenge_window"),
        Index("ix_challenge_regime", "regime"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), index=True)
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id"))
    anchor_session_idx: Mapped[int] = mapped_column(Integer)
    anchor_date: Mapped[date] = mapped_column(Date)
    visible_sessions: Mapped[int] = mapped_column(Integer)
    horizon_sessions: Mapped[int] = mapped_column(Integer)
    # Future-dependent label: server-only until an attempt is locked.
    regime: Mapped[str] = mapped_column(String(32))
    regime_metrics: Mapped[dict] = mapped_column(JSON, default=dict)
    # Market snapshot computed from the VISIBLE candles only (safe to show pre-lock).
    features: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    # Forward outcome from the HIDDEN candles: server-only, used by Strategy Lab backtests.
    outcome: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)

    dataset: Mapped[Dataset] = relationship()
    instrument: Mapped[Instrument] = relationship()


class DailyChallenge(Base):
    __tablename__ = "daily_challenges"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    challenge_id: Mapped[str] = mapped_column(ForeignKey("challenges.id", ondelete="CASCADE"))
    blind: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)

    challenge: Mapped[Challenge] = relationship()


class Attempt(Base):
    __tablename__ = "attempts"
    __table_args__ = (UniqueConstraint("user_id", "challenge_id", name="uq_attempt_user_challenge"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    challenge_id: Mapped[str] = mapped_column(ForeignKey("challenges.id", ondelete="CASCADE"), index=True)
    mode: Mapped[str] = mapped_column(String(20))  # quick | swing | blind | daily | regime
    blind: Mapped[bool] = mapped_column(Boolean, default=False)
    # Blind-mode transforms (server secret): display_price = real_price * price_factor
    price_factor: Mapped[float] = mapped_column(Float, default=1.0)
    status: Mapped[str] = mapped_column(String(12), default="active")  # active | scored | abandoned
    regime_guess: Mapped[str | None] = mapped_column(String(32), nullable=True)
    is_daily: Mapped[bool] = mapped_column(Boolean, default=False)
    daily_day: Mapped[date | None] = mapped_column(Date, nullable=True)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    locked_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    xp_awarded: Mapped[int] = mapped_column(Integer, default=0)

    challenge: Mapped[Challenge] = relationship()
    user: Mapped[User] = relationship()
    points: Mapped[list[PredictionPoint]] = relationship(
        back_populates="attempt", cascade="all, delete-orphan", order_by="PredictionPoint.seq"
    )
    result: Mapped[ScoringResult | None] = relationship(back_populates="attempt", uselist=False, cascade="all, delete-orphan")
    thesis: Mapped[Thesis | None] = relationship(back_populates="attempt", uselist=False, cascade="all, delete-orphan")


class PredictionPoint(Base):
    """Prediction vertex in chart (timestamp, price) space — never pixels."""

    __tablename__ = "prediction_points"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    attempt_id: Mapped[str] = mapped_column(ForeignKey("attempts.id", ondelete="CASCADE"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    slot_index: Mapped[int] = mapped_column(Integer)  # index into the future 5-minute slot grid
    display_ts: Mapped[int] = mapped_column(Integer)  # chart time sent by the client
    ts: Mapped[datetime] = mapped_column(UTCDateTime())  # real exchange timestamp
    display_price: Mapped[float] = mapped_column(Float)
    price: Mapped[float] = mapped_column(Float)  # real price level

    attempt: Mapped[Attempt] = relationship(back_populates="points")


class ScoringResult(Base):
    __tablename__ = "scoring_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    attempt_id: Mapped[str] = mapped_column(ForeignKey("attempts.id", ondelete="CASCADE"), unique=True)
    scoring_version: Mapped[str] = mapped_column(String(20))
    config_hash: Mapped[str] = mapped_column(String(64))
    total_score: Mapped[float] = mapped_column(Float)
    trend_score: Mapped[float] = mapped_column(Float)
    path_score: Mapped[float] = mapped_column(Float)
    close_score: Mapped[float] = mapped_column(Float)
    swing_score: Mapped[float] = mapped_column(Float)
    volatility_score: Mapped[float] = mapped_column(Float)
    direction_correct: Mapped[bool] = mapped_column(Boolean, default=False)
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    mistakes: Mapped[list] = mapped_column(JSON, default=list)
    explanations: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)

    attempt: Mapped[Attempt] = relationship(back_populates="result")


class LeaderboardEntry(Base):
    """One row per leaderboard-eligible scored attempt (first attempt per user per challenge)."""

    __tablename__ = "leaderboard_entries"
    __table_args__ = (
        UniqueConstraint("user_id", "challenge_id", name="uq_lb_user_challenge"),
        Index("ix_lb_week", "iso_week"),
        Index("ix_lb_month", "month"),
        Index("ix_lb_daily", "daily_day"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    attempt_id: Mapped[str] = mapped_column(ForeignKey("attempts.id", ondelete="CASCADE"), unique=True)
    challenge_id: Mapped[str] = mapped_column(ForeignKey("challenges.id", ondelete="CASCADE"))
    score: Mapped[float] = mapped_column(Float)
    mode: Mapped[str] = mapped_column(String(20))
    horizon_sessions: Mapped[int] = mapped_column(Integer)
    day: Mapped[date] = mapped_column(Date)
    iso_week: Mapped[str] = mapped_column(String(10))  # e.g. 2025-W07
    month: Mapped[str] = mapped_column(String(7))  # e.g. 2025-02
    daily_day: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


class Achievement(Base):
    __tablename__ = "achievements"

    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    description: Mapped[str] = mapped_column(String(255))
    icon: Mapped[str] = mapped_column(String(16), default="star")
    xp_reward: Mapped[int] = mapped_column(Integer, default=0)


class UserAchievement(Base):
    __tablename__ = "user_achievements"
    __table_args__ = (UniqueConstraint("user_id", "achievement_code", name="uq_user_achievement"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    achievement_code: Mapped[str] = mapped_column(ForeignKey("achievements.code"))
    attempt_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    earned_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)

    user: Mapped[User] = relationship(back_populates="achievements")
    achievement: Mapped[Achievement] = relationship()


class AppSetting(Base):
    """Admin-editable key/value configuration (challenge generation etc.)."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow)


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    action: Mapped[str] = mapped_column(String(64))
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


class Thesis(Base):
    """What the player was thinking when they locked: checklist, levels (support,
    resistance, liquidity), trade plan, plus an automatic visible-data market snapshot.
    Submitted together with the prediction and immutable afterwards."""

    __tablename__ = "theses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    attempt_id: Mapped[str] = mapped_column(ForeignKey("attempts.id", ondelete="CASCADE"), unique=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    bias: Mapped[str | None] = mapped_column(String(12), nullable=True)
    setup: Mapped[str | None] = mapped_column(String(32), nullable=True)
    signals: Mapped[list] = mapped_column(JSON, default=list)
    confidence: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tags: Mapped[list] = mapped_column(JSON, default=list)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    levels: Mapped[list] = mapped_column(JSON, default=list)  # [{kind, price, time}] in display units
    trade: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # {side, entry, stop, target} display units
    snapshot: Mapped[dict] = mapped_column(JSON, default=dict)  # real-price visible-only features
    evaluation: Mapped[dict] = mapped_column(JSON, default=dict)  # computed at lock from hidden candles
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)

    attempt: Mapped[Attempt] = relationship(back_populates="thesis")


class Strategy(Base):
    """A saved Strategy Lab rule set (conditions on visible-data features + exits)."""

    __tablename__ = "strategies"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    rule: Mapped[dict] = mapped_column(JSON, default=dict)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow)


class CandleBlob(Base):
    """Parquet candle files stored inside the database (CA_STORAGE_BACKEND=db), for
    hosts without a persistent disk (e.g. Render free web services)."""

    __tablename__ = "candle_blobs"

    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    data: Mapped[bytes] = mapped_column(LargeBinary)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow)
