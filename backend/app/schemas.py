from __future__ import annotations

from datetime import date

from pydantic import BaseModel, EmailStr, Field, field_validator


class SignupIn(BaseModel):
    email: EmailStr
    username: str = Field(min_length=3, max_length=24)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("username")
    @classmethod
    def _username(cls, v: str) -> str:
        v = v.strip()
        if not v.replace("_", "").replace("-", "").isalnum():
            raise ValueError("Username may contain letters, numbers, '-' and '_' only")
        return v


class LoginIn(BaseModel):
    email: str = Field(max_length=255)
    password: str = Field(max_length=128)


class StartGameIn(BaseModel):
    mode: str
    horizon: int | None = Field(default=None, ge=1, le=3)
    symbol: str | None = None
    blind: bool | None = None


class PointIn(BaseModel):
    time: int
    price: float


class ThesisIn(BaseModel):
    bias: str | None = None
    setup: str | None = None
    signals: list[str] = Field(default_factory=list, max_length=40)
    confidence: int | None = None
    tags: list[str] = Field(default_factory=list, max_length=20)
    notes: str | None = Field(default=None, max_length=2000)


class LevelIn(BaseModel):
    kind: str
    price: float
    time: int | None = None


class TradeIn(BaseModel):
    side: str
    entry: float
    stop: float
    target: float


class LockIn(BaseModel):
    points: list[PointIn] = Field(max_length=1000)
    regime_guess: str | None = None
    thesis: ThesisIn | None = None
    levels: list[LevelIn] = Field(default_factory=list, max_length=50)
    trade: TradeIn | None = None


class ConditionIn(BaseModel):
    feature: str
    op: str
    value: float | str


class RuleIn(BaseModel):
    conditions: list[ConditionIn] = Field(default_factory=list, max_length=12)
    side: str = "long"
    horizon: int = Field(default=1, ge=1, le=3)
    exit: str = "hold"  # hold | bracket
    stop_atr: float = Field(default=8.0, gt=0, le=200)
    target_atr: float = Field(default=16.0, gt=0, le=400)
    symbols: list[str] = Field(default_factory=list, max_length=20)


class StrategyIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    rule: RuleIn
    notes: str | None = Field(default=None, max_length=2000)


class GameConfigIn(BaseModel):
    visible_sessions_min: int | None = None
    visible_sessions_max: int | None = None
    horizons: list[int] | None = None
    anchor_step: int | None = None
    daily_horizon: int | None = None
    daily_blind: bool | None = None
    regime_mode_horizons: list[int] | None = None
    exclusion_sessions: int | None = None


class DatasetPatch(BaseModel):
    enabled: bool | None = None
    name: str | None = Field(default=None, max_length=160)


class DailyOverrideIn(BaseModel):
    day: date
    challenge_id: str
