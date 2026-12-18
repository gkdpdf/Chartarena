"""Server-side access to candle windows. Hidden candles only leave this module through
the scoring path or after an attempt has been locked."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from functools import lru_cache

import numpy as np
import pandas as pd

from ..data import calendar as cal
from ..data.storage import get_store
from ..models import Challenge, Dataset


@dataclass(frozen=True)
class SessionIndex:
    dates: tuple[date, ...]
    starts: tuple[int, ...]
    ends: tuple[int, ...]  # exclusive
    complete: tuple[bool, ...]


def load_frame(dataset: Dataset) -> pd.DataFrame:
    return get_store().read(dataset.storage_key)


@lru_cache(maxsize=64)
def _session_index_cached(storage_key: str, rows: int) -> SessionIndex:
    df = get_store().read(storage_key)
    days = df["timestamp"].dt.date.to_numpy()
    dates, starts, ends, complete = [], [], [], []
    if len(days):
        change = np.nonzero(days[1:] != days[:-1])[0] + 1
        bounds = np.concatenate([[0], change, [len(days)]])
        for s, e in zip(bounds[:-1], bounds[1:]):
            dates.append(days[s])
            starts.append(int(s))
            ends.append(int(e))
            complete.append(int(e - s) == cal.BARS_PER_SESSION)
    return SessionIndex(tuple(dates), tuple(starts), tuple(ends), tuple(complete))


def session_index(dataset: Dataset) -> SessionIndex:
    return _session_index_cached(dataset.storage_key, dataset.row_count)


def window_is_valid(idx: SessionIndex, anchor: int, visible: int, horizon: int) -> bool:
    lo, hi = anchor - visible + 1, anchor + horizon
    if lo < 0 or hi >= len(idx.dates):
        return False
    if not all(idx.complete[lo : hi + 1]):
        return False
    # Sessions must be consecutive exchange trading days (no missing sessions in between)
    expected = [idx.dates[lo]] + cal.next_trading_days(idx.dates[lo], hi - lo)
    return list(idx.dates[lo : hi + 1]) == expected


def visible_frame(dataset: Dataset, ch: Challenge) -> pd.DataFrame:
    idx = session_index(dataset)
    lo = ch.anchor_session_idx - ch.visible_sessions + 1
    df = load_frame(dataset)
    return df.iloc[idx.starts[lo] : idx.ends[ch.anchor_session_idx]].reset_index(drop=True)


def hidden_frame(dataset: Dataset, ch: Challenge) -> pd.DataFrame:
    """SERVER-ONLY: future candles. Never serialise before the attempt is locked."""
    idx = session_index(dataset)
    first = ch.anchor_session_idx + 1
    last = ch.anchor_session_idx + ch.horizon_sessions
    df = load_frame(dataset)
    out = df.iloc[idx.starts[first] : idx.ends[last]].reset_index(drop=True)
    sess_dates = list(idx.dates[first : last + 1])
    out["session"] = out["timestamp"].dt.date.map({d: i for i, d in enumerate(sess_dates)})
    return out


def future_slot_times(anchor_date: date, horizon: int) -> list[pd.Timestamp]:
    """Expected future 5-minute slots, derived from the public exchange calendar only
    (never from the hidden data), so they leak nothing about the future."""
    out = []
    for d in cal.next_trading_days(anchor_date, horizon):
        out.extend(pd.Timestamp(t) for t in cal.session_bar_times(d))
    return out
