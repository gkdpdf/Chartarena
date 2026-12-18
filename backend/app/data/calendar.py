"""NSE/BSE equity trading calendar (Asia/Kolkata).

Regular session: 09:15–15:30 IST. 5-minute candles are labelled by their *open*
time, so a full session has 75 candles: 09:15, 09:20, ..., 15:25.

Exchange holidays are listed below for 2023–2025, transcribed from the NSE
trading-holiday circulars. Verify them against the official circular before
importing real data for other years. Extra holidays can be appended via the
``CA_EXTRA_HOLIDAYS`` environment variable (comma-separated ISO dates) or edited in
this file. Special sessions (e.g. Muhurat trading) are not part of regular
gameplay windows and are treated as incomplete sessions by the validator.
"""
from __future__ import annotations

import os
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

IST = ZoneInfo("Asia/Kolkata")
SESSION_OPEN = time(9, 15)
SESSION_CLOSE = time(15, 30)
BAR_MINUTES = 5
BARS_PER_SESSION = 75  # (15:30 - 09:15) / 5 min

_HOLIDAYS = {
    # 2023
    "2023-01-26", "2023-03-07", "2023-03-30", "2023-04-04", "2023-04-07", "2023-04-14",
    "2023-05-01", "2023-06-29", "2023-08-15", "2023-09-19", "2023-10-02", "2023-10-24",
    "2023-11-14", "2023-11-27", "2023-12-25",
    # 2024
    "2024-01-22", "2024-01-26", "2024-03-08", "2024-03-25", "2024-03-29", "2024-04-11",
    "2024-04-17", "2024-05-01", "2024-05-20", "2024-06-17", "2024-07-17", "2024-08-15",
    "2024-10-02", "2024-11-01", "2024-11-15", "2024-11-20", "2024-12-25",
    # 2025
    "2025-02-26", "2025-03-14", "2025-03-31", "2025-04-10", "2025-04-14", "2025-04-18",
    "2025-05-01", "2025-08-15", "2025-08-27", "2025-10-02", "2025-10-21", "2025-10-22",
    "2025-11-05", "2025-12-25",
}


def holidays() -> set[date]:
    extra = os.environ.get("CA_EXTRA_HOLIDAYS", "")
    items = set(_HOLIDAYS) | {s.strip() for s in extra.split(",") if s.strip()}
    return {date.fromisoformat(s) for s in items}


_HOLIDAY_CACHE = holidays()


def is_trading_day(d: date) -> bool:
    return d.weekday() < 5 and d not in _HOLIDAY_CACHE


def trading_days(start: date, end: date) -> list[date]:
    out, d = [], start
    while d <= end:
        if is_trading_day(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def next_trading_days(after: date, n: int) -> list[date]:
    out, d = [], after
    while len(out) < n:
        d += timedelta(days=1)
        if is_trading_day(d):
            out.append(d)
    return out


def session_bar_times(d: date) -> list[datetime]:
    """Timezone-aware IST open times of all 5-minute bars of a regular session."""
    start = datetime.combine(d, SESSION_OPEN, tzinfo=IST)
    return [start + timedelta(minutes=BAR_MINUTES * i) for i in range(BARS_PER_SESSION)]


def session_bar_index(ts: pd.Series) -> pd.Series:
    """Bar index within the session (0..74) for IST-aware timestamps; -1 if off-grid."""
    minutes = ts.dt.hour * 60 + ts.dt.minute - (SESSION_OPEN.hour * 60 + SESSION_OPEN.minute)
    ok = (minutes >= 0) & (minutes % BAR_MINUTES == 0) & (ts.dt.second == 0) & (minutes < BARS_PER_SESSION * BAR_MINUTES)
    return (minutes // BAR_MINUTES).where(ok, -1).astype(int)
