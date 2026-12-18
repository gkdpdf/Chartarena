"""End-to-end API tests: gameplay, leakage prevention, locking, leaderboard, admin."""
from __future__ import annotations

import io
import json
import re

import pandas as pd
import pytest

from app.data import calendar as cal
from app.models import Attempt
from app.db import SessionLocal
from app.services import market
from app.models import Dataset

from .conftest import signup


def _draw(ch: dict, every: int = 5, drift: float = 0.0) -> list[dict]:
    a = ch["anchor"]["close"]
    slots = ch["future_slots"]
    pts = [{"time": t, "price": round(a + drift * (i + 1), 2)} for i, t in enumerate(slots) if i % every == 0]
    if pts[-1]["time"] != slots[-1]:
        pts.append({"time": slots[-1], "price": round(a + drift * len(slots), 2)})
    return pts


def test_health_and_meta(client):
    assert client.get("/api/health").json() == {"status": "ok"}
    meta = client.get("/api/meta").json()
    assert meta["any_synthetic"] is True
    assert {i["symbol"] for i in meta["instruments"]} == {"NIFTY50", "RELIANCE"}
    assert meta["challenge_count"] > 0


def test_auth_required(client):
    assert client.post("/api/game/start", json={"mode": "quick"}).status_code == 401
    assert client.get("/api/profile").status_code == 401


def test_signup_login_duplicate(client):
    h = signup(client, "dupe")
    assert client.get("/api/auth/me", headers=h).json()["username"] == "dupe"
    r = client.post("/api/auth/signup", json={"email": "dupe@example.com", "username": "dupe2", "password": "password123"})
    assert r.status_code == 409
    bad = client.post("/api/auth/login", json={"email": "dupe@example.com", "password": "wrongpass"})
    assert bad.status_code == 401


def test_start_does_not_leak_future(client, user_headers):
    r = client.post("/api/game/start", json={"mode": "quick", "symbol": "NIFTY50"}, headers=user_headers)
    assert r.status_code == 200, r.text
    ch = r.json()
    body = json.dumps(ch)
    # No regime label, no future candles
    assert "regime\":" not in body.replace('"regimes":', "")
    assert "future_candles" not in ch
    assert ch["candles"][-1]["time"] == ch["anchor"]["time"]
    assert all(c["time"] < ch["future_slots"][0] for c in ch["candles"])
    assert len(ch["future_slots"]) == cal.BARS_PER_SESSION
    assert 3 * 75 <= len(ch["candles"]) <= 5 * 75
    # Hidden candle prices must not appear anywhere in the payload
    with SessionLocal() as db:
        att = db.get(Attempt, ch["attempt_id"])
        ds = db.get(Dataset, att.challenge.dataset_id)
        hidden = market.hidden_frame(ds, att.challenge)
    vis_closes = {c["close"] for c in ch["candles"]}
    leaked = [p for p in hidden["close"].round(2).tolist()
              if p not in vis_closes and re.search(rf'"close": {re.escape(str(p))}[,}}]', body)]
    assert not leaked
    # Index data has no volume -> no VWAP
    assert ch["has_volume"] is False and ch["indicators"]["vwap"] == []
    # Indicators only cover visible candles
    assert max(p["time"] for p in ch["indicators"]["ema20"]) <= ch["anchor"]["time"]
    # Result is unavailable before locking
    assert client.get(f"/api/game/attempts/{ch['attempt_id']}/result", headers=user_headers).status_code == 403


def test_full_game_flow_and_no_modification(client, user_headers):
    ch = client.post("/api/game/start", json={"mode": "quick", "symbol": "RELIANCE"}, headers=user_headers).json()
    assert ch["has_volume"] is True and len(ch["indicators"]["vwap"]) > 0
    pts = _draw(ch, every=7, drift=0.3)
    r = client.post(f"/api/game/attempts/{ch['attempt_id']}/lock", json={"points": pts, "regime_guess": "bullish_trend"}, headers=user_headers)
    assert r.status_code == 200, r.text
    res = r.json()
    assert 0 <= res["score"]["total"] <= 100
    assert set(res["score"]["components"]) == {"trend", "path", "close", "swing", "volatility"}
    assert len(res["future_candles"]) == 75
    assert res["regime"]["code"]
    assert res["score"]["version"] == "1.0.0" and len(res["score"]["config_hash"]) == 64
    assert res["explanations"]
    assert res["progress"]["xp"] > 0
    assert set(res["baseline_series"]) == {"flat", "trend_continuation"}
    # Locked: re-submission is refused and the stored prediction is unchanged
    again = client.post(f"/api/game/attempts/{ch['attempt_id']}/lock", json={"points": _draw(ch, drift=-1)}, headers=user_headers)
    assert again.status_code == 409
    res2 = client.get(f"/api/game/attempts/{ch['attempt_id']}/result", headers=user_headers).json()
    assert res2["prediction"] == res["prediction"]
    assert res2["score"]["total"] == res["score"]["total"]


def test_other_user_cannot_access_attempt(client, user_headers):
    ch = client.post("/api/game/start", json={"mode": "quick"}, headers=user_headers).json()
    other = signup(client)
    assert client.get(f"/api/game/attempts/{ch['attempt_id']}", headers=other).status_code == 404
    r = client.post(f"/api/game/attempts/{ch['attempt_id']}/lock", json={"points": _draw(ch)}, headers=other)
    assert r.status_code == 404


@pytest.mark.parametrize("mutate,code", [
    (lambda pts, ch: pts[:1], 422),  # too few points
    (lambda pts, ch: [{**pts[0], "time": pts[0]["time"] + 1}] + pts[1:], 422),  # off-grid time
    (lambda pts, ch: list(reversed(pts)), 422),  # not increasing
    (lambda pts, ch: [{**pts[0], "price": ch["anchor"]["close"] * 3}] + pts[1:], 422),  # absurd price
    (lambda pts, ch: [{"time": ch["candles"][-5]["time"], "price": 1.0}] + pts, 422),  # in the past
])
def test_backend_validates_prediction(client, mutate, code):
    h = signup(client)
    ch = client.post("/api/game/start", json={"mode": "quick"}, headers=h).json()
    pts = _draw(ch)
    r = client.post(f"/api/game/attempts/{ch['attempt_id']}/lock", json={"points": mutate(pts, ch)}, headers=h)
    assert r.status_code == code, r.text
    # Rejected submissions do not lock the attempt
    ok = client.post(f"/api/game/attempts/{ch['attempt_id']}/lock", json={"points": pts}, headers=h)
    assert ok.status_code == 200


def test_blind_mode_hides_identity(client):
    h = signup(client)
    ch = client.post("/api/game/start", json={"mode": "blind", "horizon": 2}, headers=h).json()
    assert ch["blind"] is True and ch["instrument"] is None
    assert ch["anchor"]["close"] == 10000.0
    assert ch["time_mode"] == "blind"
    assert ch["candles"][0]["time"] < 978307200 + 6 * 86400  # fake base date, not a real session
    assert all(s["label"].startswith("Day ") for s in ch["sessions"])
    assert len(ch["future_slots"]) == 150
    res = client.post(f"/api/game/attempts/{ch['attempt_id']}/lock", json={"points": _draw(ch, drift=0.5)}, headers=h).json()
    assert res["instrument"] is not None  # revealed after locking (non-daily)
    assert res["future_candles"][0]["time"] == ch["future_slots"][0]


def test_daily_challenge_same_for_all_and_single_attempt(client):
    h1, h2 = signup(client), signup(client)
    c1 = client.post("/api/game/start", json={"mode": "daily"}, headers=h1).json()
    c2 = client.post("/api/game/start", json={"mode": "daily"}, headers=h2).json()
    assert c1["challenge_id"] == c2["challenge_id"] and c1["is_daily"] and c1["blind"]
    again = client.post("/api/game/start", json={"mode": "daily"}, headers=h1).json()
    assert again["attempt_id"] == c1["attempt_id"]  # resumes, never a fresh attempt
    for h, c in ((h1, c1), (h2, c2)):
        res = client.post(f"/api/game/attempts/{c['attempt_id']}/lock", json={"points": _draw(c)}, headers=h).json()
        assert res["instrument"] is None and res["identity_hidden_until"]
    lb = client.get("/api/leaderboard?period=daily", headers=h1).json()
    assert lb["total_players"] >= 2
    assert client.get("/api/game/daily", headers=h1).json()["status"] == "scored"


def test_no_repeat_challenges_and_abandon(client):
    h = signup(client)
    seen = set()
    me = client.get("/api/auth/me", headers=h).json()["id"]
    for _ in range(4):
        ch = client.post("/api/game/start", json={"mode": "quick", "symbol": "NIFTY50"}, headers=h).json()
        assert ch["challenge_id"] not in seen
        seen.add(ch["challenge_id"])
    # Starting a new game abandons the previous unlocked one; it cannot be locked later
    with SessionLocal() as db:
        statuses = [a.status for a in db.query(Attempt).filter(Attempt.user_id == me)]
    assert statuses.count("active") == 1 and statuses.count("abandoned") == 3


def test_regime_mode_and_guess(client):
    h = signup(client)
    ch = client.post("/api/game/start", json={"mode": "regime"}, headers=h).json()
    res = client.post(f"/api/game/attempts/{ch['attempt_id']}/lock",
                      json={"points": _draw(ch), "regime_guess": "sideways"}, headers=h).json()
    assert res["regime_guess"] == "sideways"
    assert res["progress"]["regime_call_correct"] == (res["regime"]["code"] == "sideways")


def test_profile_and_leaderboards(client):
    h = signup(client)
    for drift in (0.2, -0.2, 0.0):
        ch = client.post("/api/game/start", json={"mode": "quick"}, headers=h).json()
        client.post(f"/api/game/attempts/{ch['attempt_id']}/lock", json={"points": _draw(ch, drift=drift)}, headers=h)
    p = client.get("/api/profile", headers=h).json()
    assert p["stats"]["games"] == 3
    assert len(p["timeline"]) == 3 and p["recent"]
    assert any(a["code"] == "first_prediction" and a["earned"] for a in p["achievements"])
    assert p["rank"]["rank"] == "Beginner"  # ranks need sustained performance
    for period in ("weekly", "monthly", "all"):
        lb = client.get(f"/api/leaderboard?period={period}", headers=h).json()
        assert lb["me"]["games"] >= 3


def test_admin_requires_admin(client, user_headers, admin_headers):
    assert client.get("/api/admin/datasets", headers=user_headers).status_code == 403
    r = client.get("/api/admin/datasets", headers=admin_headers)
    assert r.status_code == 200 and len(r.json()["items"]) == 2
    assert client.get("/api/admin/stats", headers=admin_headers).json()["challenges"] > 0


def _csv_upload(days: list, symbol="TESTCO", drop: int | None = None, dup: bool = False, bad: bool = False) -> bytes:
    rows = []
    price = 100.0
    for d in days:
        for i, t in enumerate(cal.session_bar_times(d)):
            if drop is not None and d == days[2] and i == drop:
                continue
            rows.append({"timestamp": t.strftime("%Y-%m-%d %H:%M:%S"), "symbol": symbol, "open": price,
                         "high": price + 1, "low": price - 1, "close": price + 0.2, "volume": 1000 + i})
            price += 0.2
    if dup:
        rows.append(dict(rows[10]))
    if bad:
        rows[20]["high"] = rows[20]["low"] - 5
    return pd.DataFrame(rows).to_csv(index=False).encode()


def test_admin_upload_validation(client, admin_headers):
    days = cal.trading_days(pd.Timestamp("2024-04-01").date(), pd.Timestamp("2024-05-10").date())
    content = _csv_upload(days, drop=30, dup=True, bad=True)
    r = client.post("/api/admin/datasets/upload", headers=admin_headers,
                    data={"dry_run": "true", "kind": "stock"}, files={"file": ("t.csv", io.BytesIO(content), "text/csv")})
    rep = r.json()["report"]
    assert r.json()["stored"] is False
    assert rep["duplicate_timestamps"] == 1 and rep["invalid_ohlc_rows"] == 1
    assert rep["incomplete_sessions"] and rep["missing_candles"] >= 1
    r = client.post("/api/admin/datasets/upload", headers=admin_headers,
                    data={"kind": "stock", "instrument_name": "Test Co"}, files={"file": ("t.csv", io.BytesIO(content), "text/csv")})
    body = r.json()
    assert body["stored"] is True and body["challenges_created"] > 0
    assert body["dataset"]["has_volume"] is True
    # Missing column is rejected
    bad = pd.DataFrame({"timestamp": ["2024-04-01 09:15:00"], "open": [1]}).to_csv(index=False).encode()
    r = client.post("/api/admin/datasets/upload", headers=admin_headers, files={"file": ("b.csv", io.BytesIO(bad), "text/csv")})
    assert r.json()["stored"] is False and "Missing required columns" in r.json()["report"]["errors"][0]
    # Disable / delete
    ds_id = body["dataset"]["id"]
    assert client.patch(f"/api/admin/datasets/{ds_id}", json={"enabled": False}, headers=admin_headers).json()["enabled"] is False
    assert client.delete(f"/api/admin/datasets/{ds_id}", headers=admin_headers).json()["deleted"] is True


def test_admin_config(client, admin_headers):
    cfg = client.get("/api/admin/config", headers=admin_headers).json()
    assert cfg["visible_sessions_min"] == 3
    r = client.put("/api/admin/config", json={"visible_sessions_min": 6}, headers=admin_headers)
    assert r.status_code == 422
    r = client.put("/api/admin/config", json={"exclusion_sessions": 2}, headers=admin_headers)
    assert r.json()["exclusion_sessions"] == 2
    assert client.get("/api/admin/daily", headers=admin_headers).json()["items"]


def test_rate_limiter():
    from app.ratelimit import RateLimiter

    rl = RateLimiter()
    assert all(rl.allow("k", 3)[0] for _ in range(3))
    ok, retry = rl.allow("k", 3)
    assert ok is False and retry > 0
