"""Parsing and validation of uploaded OHLCV files (CSV or Parquet).

Required columns: timestamp, symbol, open, high, low, close, volume (volume may be null).
Timestamps without a timezone are interpreted as Asia/Kolkata; timezone-aware ones are
converted. Each candle is labelled by its 5-minute *open* time.
"""
from __future__ import annotations

import io
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import calendar as cal

REQUIRED = ["timestamp", "symbol", "open", "high", "low", "close", "volume"]


class DatasetError(ValueError):
    pass


@dataclass
class ValidationReport:
    rows_in: int = 0
    rows_out: int = 0
    duplicate_timestamps: int = 0
    invalid_ohlc_rows: int = 0
    off_grid_rows: int = 0
    non_trading_day_rows: int = 0
    missing_candles: int = 0
    sessions: int = 0
    complete_sessions: int = 0
    incomplete_sessions: list[str] = field(default_factory=list)
    missing_sessions: list[str] = field(default_factory=list)
    symbols: list[str] = field(default_factory=list)
    has_volume: bool = False
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def to_dict(self) -> dict:
        d = self.__dict__.copy()
        d["incomplete_sessions"] = self.incomplete_sessions[:200]
        d["missing_sessions"] = self.missing_sessions[:200]
        d["ok"] = self.ok
        return d


def read_upload(filename: str, content: bytes) -> pd.DataFrame:
    name = filename.lower()
    try:
        if name.endswith(".parquet") or name.endswith(".pq"):
            df = pd.read_parquet(io.BytesIO(content))
        elif name.endswith(".csv") or name.endswith(".txt"):
            df = pd.read_csv(io.BytesIO(content))
        else:
            raise DatasetError("Unsupported file type: upload .csv or .parquet")
    except DatasetError:
        raise
    except Exception as exc:  # parsing failures from pandas/pyarrow
        raise DatasetError(f"Could not parse file: {exc}") from exc
    df.columns = [str(c).strip().lower() for c in df.columns]
    return df


def normalize_and_validate(
    df: pd.DataFrame,
    symbol_override: str | None = None,
    drop_invalid: bool = True,
) -> tuple[pd.DataFrame, ValidationReport]:
    rep = ValidationReport(rows_in=len(df))
    if symbol_override:
        df = df.assign(symbol=symbol_override)
    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        rep.errors.append(f"Missing required columns: {', '.join(missing)}")
        return df, rep
    if df.empty:
        rep.errors.append("File contains no rows")
        return df, rep

    df = df[REQUIRED].copy()
    ts = pd.to_datetime(df["timestamp"], errors="coerce", utc=False, format="mixed")
    bad_ts = int(ts.isna().sum())
    if bad_ts:
        rep.errors.append(f"{bad_ts} rows have unparseable timestamps")
        return df, rep
    if ts.dt.tz is None:
        ts = ts.dt.tz_localize(cal.IST)
    else:
        ts = ts.dt.tz_convert(cal.IST)
    df["timestamp"] = ts
    df["symbol"] = df["symbol"].astype(str).str.strip().str.upper()
    rep.symbols = sorted(df["symbol"].unique().tolist())
    if len(rep.symbols) > 1:
        rep.errors.append(f"A dataset must contain exactly one symbol; found {rep.symbols}")
        return df, rep
    for c in ["open", "high", "low", "close", "volume"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")

    # Duplicates
    dup = df["timestamp"].duplicated(keep="first")
    rep.duplicate_timestamps = int(dup.sum())
    if rep.duplicate_timestamps:
        rep.warnings.append(f"{rep.duplicate_timestamps} duplicate timestamps removed (first occurrence kept)")
        df = df[~dup]

    # OHLC sanity
    o, h, l, c = df["open"], df["high"], df["low"], df["close"]
    invalid = (
        o.isna() | h.isna() | l.isna() | c.isna()
        | (o <= 0) | (h <= 0) | (l <= 0) | (c <= 0)
        | (h < np.maximum(o, c)) | (l > np.minimum(o, c)) | (h < l)
        | (df["volume"].notna() & (df["volume"] < 0))
    )
    rep.invalid_ohlc_rows = int(invalid.sum())
    if rep.invalid_ohlc_rows:
        if drop_invalid:
            rep.warnings.append(f"{rep.invalid_ohlc_rows} rows with invalid OHLC/volume values removed")
            df = df[~invalid]
        else:
            rep.errors.append(f"{rep.invalid_ohlc_rows} rows with invalid OHLC/volume values")
            return df, rep

    # Grid + calendar
    bar_idx = cal.session_bar_index(df["timestamp"])
    off = bar_idx < 0
    rep.off_grid_rows = int(off.sum())
    if rep.off_grid_rows:
        rep.warnings.append(f"{rep.off_grid_rows} rows outside the 09:15–15:30 5-minute grid removed")
        df = df[~off]
    days = df["timestamp"].dt.date
    non_trading = ~days.map(cal.is_trading_day)
    rep.non_trading_day_rows = int(non_trading.sum())
    if rep.non_trading_day_rows:
        rep.warnings.append(f"{rep.non_trading_day_rows} rows on weekends/exchange holidays removed")
        df = df[~non_trading]

    df = df.sort_values("timestamp").reset_index(drop=True)
    if df.empty:
        rep.errors.append("No valid rows remain after validation")
        return df, rep

    counts = df.groupby(df["timestamp"].dt.date).size()
    rep.sessions = int(len(counts))
    complete = counts == cal.BARS_PER_SESSION
    rep.complete_sessions = int(complete.sum())
    rep.incomplete_sessions = [f"{d.isoformat()} ({n}/{cal.BARS_PER_SESSION})" for d, n in counts[~complete].items()]
    rep.missing_candles = int((cal.BARS_PER_SESSION - counts[~complete]).clip(lower=0).sum())
    expected = cal.trading_days(counts.index.min(), counts.index.max())
    present = set(counts.index)
    rep.missing_sessions = [d.isoformat() for d in expected if d not in present]
    if rep.incomplete_sessions:
        rep.warnings.append(
            f"{len(rep.incomplete_sessions)} incomplete sessions ({rep.missing_candles} missing candles); "
            "they are excluded from challenge windows"
        )
    if rep.missing_sessions:
        rep.warnings.append(f"{len(rep.missing_sessions)} trading sessions missing from the date range")
    rep.has_volume = bool(df["volume"].notna().mean() > 0.98 and (df["volume"].fillna(0) > 0).mean() > 0.9)
    if not rep.has_volume:
        df["volume"] = np.nan
        rep.warnings.append("Volume unavailable or incomplete: volume and VWAP will be disabled for this dataset")
    if rep.complete_sessions < 8:
        rep.errors.append("At least 8 complete trading sessions are required to build challenges")
    rep.rows_out = int(len(df))
    return df, rep
