"""Thesis capture, trade/level evaluation, Strategy Lab and cloud-deployment helpers."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from app.config import Settings
from app.services.thesis import evaluate_level, simulate_trade

from .conftest import signup
from .test_api import _draw


def _start(client, h, **kw):
    r = client.post("/api/game/start", json={"mode": "quick", **kw}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def _bars(rows):
    a = np.array(rows, dtype=float)
    return a[:, 0], a[:, 1], a[:, 2], a[:, 3]  # o, h, l, c


# ------------------------------------------------------------------ trade simulation

def test_long_hits_target():
    o, h, l, c = _bars([[100, 101, 99.5, 100.5], [100.5, 103, 100.4, 102.8], [102.8, 106, 102, 105]])
    t = simulate_trade("long", None, None, 98.0, 105.0, o, h, l, c, anchor=100.0, atr=1.0)
    assert t["filled"] and t["market_entry"] and t["exit_reason"] == "target"
    assert t["fill_price"] == 100 and t["exit_price"] == 105 and t["r"] == pytest.approx(2.5)


def test_stop_assumed_first_when_bar_hits_both():
    o, h, l, c = _bars([[100, 100.2, 99.8, 100], [100, 106, 97, 101]])
    t = simulate_trade("long", None, None, 98.0, 105.0, o, h, l, c, anchor=100.0, atr=1.0)
    assert t["exit_reason"] == "stop" and t["r"] == pytest.approx(-1.0)


def test_gap_through_stop_fills_at_open():
    o, h, l, c = _bars([[100, 100.5, 99.5, 100], [95, 96, 94, 95]])
    t = simulate_trade("long", None, None, 98.0, 110.0, o, h, l, c, anchor=100.0, atr=1.0)
    assert t["exit_reason"] == "stop" and t["exit_price"] == 95 and t["r"] == pytest.approx(-2.5)


def test_limit_entry_not_filled_and_short_side():
    o, h, l, c = _bars([[100, 101, 99.5, 100.5], [100.5, 101.5, 100, 101]])
    t = simulate_trade("long", 97.0, None, 95.0, 104.0, o, h, l, c, anchor=100.0, atr=1.0)
    assert t["filled"] is False and t["exit_reason"] == "not_filled"
    o, h, l, c = _bars([[100, 100.3, 99, 99.2], [99.2, 99.4, 96, 96.5]])
    s = simulate_trade("short", None, None, 102.0, 97.0, o, h, l, c, anchor=100.0, atr=1.0)
    assert s["exit_reason"] == "target" and s["r"] == pytest.approx(1.5)


def test_level_sweep_reversal_vs_break():
    # Price pokes above 105 then falls back hard -> liquidity grab / rejection
    rows = [[100, 101, 99, 100.5]] * 3 + [[103, 105.6, 102.5, 104], [104, 104.2, 100, 100.5]] + [[100.5, 101, 99, 99.5]] * 12
    o, h, l, c = _bars(rows)
    ev = evaluate_level({"kind": "bsl", "price": 105.0}, 100.0, o, h, l, c, atr=1.0)
    assert ev["touched"] and ev["outcome"] == "reversed" and ev["side"] == "above"
    rows = [[100, 101, 99, 100.5]] * 3 + [[103, 105.6, 102.5, 105.5]] + [[106, 108, 105.8, 107.5]] * 12
    o, h, l, c = _bars(rows)
    assert evaluate_level({"kind": "resistance", "price": 105.0}, 100.0, o, h, l, c, atr=1.0)["outcome"] == "broke"
    assert evaluate_level({"kind": "ssl", "price": 90.0}, 100.0, o, h, l, c, atr=1.0)["outcome"] == "untouched"


# ------------------------------------------------------------------ thesis via API

def _thesis_body(ch):
    a = ch["anchor"]["close"]
    atr = ch["atr"]
    return {
        "points": _draw(ch, drift=atr * 0.05),
        "thesis": {"bias": "bullish", "setup": "pullback", "signals": ["ema_bull_stack", "near_support"],
                   "confidence": 4, "tags": ["Opening Drive", "my-setup"], "notes": "Buying the dip"},
        "levels": [
            {"kind": "support", "price": round(a - 5 * atr, 2), "time": ch["candles"][-20]["time"]},
            {"kind": "bsl", "price": round(a + 8 * atr, 2), "time": None},
        ],
        "trade": {"side": "long", "entry": a, "stop": round(a - 6 * atr, 2), "target": round(a + 12 * atr, 2)},
    }


def test_snapshot_is_visible_only_and_scale_free(client):
    h = signup(client)
    ch = _start(client, h, blind=True)
    snap = ch["snapshot"]
    assert "close" not in snap and "atr" not in snap
    assert 0 <= snap["rsi14"] <= 100 and snap["buckets"]["rsi_zone"]
    assert isinstance(snap["auto_signals"], list)


def test_lock_with_thesis_levels_and_trade(client):
    h = signup(client)
    ch = _start(client, h)
    r = client.post(f"/api/game/attempts/{ch['attempt_id']}/lock", json=_thesis_body(ch), headers=h)
    assert r.status_code == 200, r.text
    th = r.json()["thesis"]
    assert th["bias"] == "bullish" and th["tags"] == ["opening drive", "my-setup"] and th["confidence"] == 4
    ev = th["evaluation"]
    assert ev["actual_bias"] in ("bullish", "bearish", "sideways")
    assert ev["bias_correct"] == (ev["actual_bias"] == "bullish")
    assert len(ev["levels"]) == 2 and {lv["kind"] for lv in ev["levels"]} == {"support", "bsl"}
    assert ev["trade"]["filled"] and ev["trade"]["market_entry"] and ev["trade"]["planned_rr"] == pytest.approx(2.0, abs=0.01)
    assert ev["trade"]["exit_reason"] in ("target", "stop", "time")
    # Thesis is immutable with the prediction
    again = client.post(f"/api/game/attempts/{ch['attempt_id']}/lock", json=_thesis_body(ch), headers=h)
    assert again.status_code == 409


@pytest.mark.parametrize("mutate,msg", [
    (lambda b, ch: b["trade"].update(stop=b["trade"]["target"] + 1), "stop-loss < entry < target"),
    (lambda b, ch: b["thesis"].update(signals=["made_up"]), "Unknown signal"),
    (lambda b, ch: b["levels"].append({"kind": "ssl", "price": ch["anchor"]["close"] * 2}), "outside the allowed range"),
    (lambda b, ch: b["levels"].append({"kind": "lair", "price": ch["anchor"]["close"]}), "Unknown level kind"),
    (lambda b, ch: b["thesis"].update(confidence=9), "Confidence"),
    (lambda b, ch: b["thesis"].update(tags=["<script>"]), "Tag"),
])
def test_thesis_validation(client, mutate, msg):
    h = signup(client)
    ch = _start(client, h)
    body = _thesis_body(ch)
    mutate(body, ch)
    r = client.post(f"/api/game/attempts/{ch['attempt_id']}/lock", json=body, headers=h)
    assert r.status_code == 422 and msg in r.text
    # A rejected lock leaves the attempt playable
    ok = client.post(f"/api/game/attempts/{ch['attempt_id']}/lock", json={"points": _draw(ch)}, headers=h)
    assert ok.status_code == 200
    assert ok.json()["thesis"]["evaluation"]["trade"] is None


def test_lab_groups_my_parameters(client):
    h = signup(client)
    for _ in range(3):
        ch = _start(client, h)
        assert client.post(f"/api/game/attempts/{ch['attempt_id']}/lock", json=_thesis_body(ch), headers=h).status_code == 200
    lab = client.get("/api/strategy/lab", headers=h).json()
    assert lab["games"] == 3 and lab["with_thesis"] == 3
    setup = next(s for s in lab["sections"] if s["key"] == "setup")
    assert setup["groups"][0]["key"] == "pullback" and setup["groups"][0]["n"] == 3
    tags = next(s for s in lab["sections"] if s["key"] == "tag")
    assert {g["key"] for g in tags["groups"]} == {"opening drive", "my-setup"}
    sig = next(s for s in lab["sections"] if s["key"] == "signal")
    assert next(g for g in sig["groups"] if g["key"] == "ema_bull_stack")["auto_agree"] is not None
    assert lab["trades"]["plans"] == 3 and lab["levels"]
    assert any(i["kind"] == "positive" for i in lab["insights"])
    opts = client.get("/api/strategy/options", headers=h).json()
    assert opts["tags"][:2] and "opening drive" in opts["tags"]
    # Another player's lab is independent
    assert client.get("/api/strategy/lab", headers=signup(client)).json()["games"] == 0


# ------------------------------------------------------------------ backtests

def test_backtest_hold_and_bracket(client):
    h = signup(client)
    base = {"side": "long", "horizon": 1, "exit": "hold", "conditions": []}
    r = client.post("/api/strategy/backtest", json=base, headers=h).json()
    assert r["matches"] == r["universe"] > 15 and r["synthetic"] is True
    assert r["summary"]["n"] == r["matches"] and r["warnings"]
    # Unconditioned long hold equals the baseline
    assert r["edge_vs_baseline_atr"] == pytest.approx(0, abs=1e-3)
    assert "played" in r and r["by_symbol"] and r["by_regime"]
    br = client.post("/api/strategy/backtest", json={**base, "exit": "bracket", "stop_atr": 6, "target_atr": 12,
                                                     "conditions": [{"feature": "bucket.trend_state", "op": "is_not", "value": "mixed"}]},
                     headers=h).json()
    assert br["matches"] < br["universe"] and sum(br["exits"].values()) == br["summary"]["n"]
    assert br["summary"]["avg_r"] is not None
    short = client.post("/api/strategy/backtest", json={**base, "side": "short"}, headers=h).json()
    assert short["summary"]["avg_ret_atr"] == pytest.approx(-r["summary"]["avg_ret_atr"], abs=1e-3)


def test_backtest_guards(client):
    h = signup(client)
    few = client.post("/api/strategy/backtest", json={"conditions": [{"feature": "rsi14", "op": ">", "value": 1000}]}, headers=h).json()
    assert few["too_few"] is True and "summary" not in few and "equity" not in few
    for bad in (
        {"conditions": [{"feature": "future_return", "op": ">", "value": 0}]},
        {"conditions": [{"feature": "rsi14", "op": "~", "value": 1}]},
        {"conditions": [{"feature": "bucket.rsi_zone", "op": "is", "value": "lunar"}]},
        {"side": "sideways"},
    ):
        assert client.post("/api/strategy/backtest", json=bad, headers=h).status_code == 422
    assert client.post("/api/strategy/backtest", json={}).status_code == 401


def test_saved_strategies_crud(client):
    h = signup(client)
    body = {"name": "Oversold bounce", "rule": {"side": "long", "conditions": [{"feature": "rsi14", "op": "<", "value": 45}]}}
    s = client.post("/api/strategy/strategies", json=body, headers=h)
    assert s.status_code == 201
    sid = s.json()["id"]
    run = client.post(f"/api/strategy/backtest/strategies/{sid}", headers=h)
    assert run.status_code == 200
    listed = client.get("/api/strategy/strategies", headers=h).json()
    assert listed[0]["last_result"]["matches"] == run.json()["matches"]
    other = signup(client)
    assert client.put(f"/api/strategy/strategies/{sid}", json=body, headers=other).status_code == 404
    assert client.delete(f"/api/strategy/strategies/{sid}", headers=other).status_code == 404
    upd = client.put(f"/api/strategy/strategies/{sid}", json={**body, "name": "Renamed"}, headers=h)
    assert upd.json()["name"] == "Renamed"
    assert client.delete(f"/api/strategy/strategies/{sid}", headers=h).status_code == 204
    assert client.get("/api/strategy/strategies", headers=h).json() == []


# ------------------------------------------------------------------ deployment helpers

def test_database_url_normalisation_and_production_guard():
    s = Settings(database_url="postgres://u:p@host/db?sslmode=require")
    assert s.database_url == "postgresql+psycopg://u:p@host/db?sslmode=require"
    assert Settings(database_url="postgresql://u:p@h/d").database_url.startswith("postgresql+psycopg://")
    with pytest.raises(RuntimeError, match="CA_JWT_SECRET"):
        Settings(environment="production", database_url="postgresql://u:p@h/d", jwt_secret="dev-only-x").check_production()
    Settings(environment="production", database_url="postgresql://u:p@h/d",
             jwt_secret="x" * 40, admin_password="a-strong-password").check_production()


def test_database_candle_store_roundtrip(app):
    from app.data.storage import DatabaseParquetStore

    store = DatabaseParquetStore()
    ts = pd.date_range("2024-01-02 09:15", periods=3, freq="5min", tz="Asia/Kolkata")
    df = pd.DataFrame({"timestamp": ts, "symbol": "X", "open": [1.0, 2, 3], "high": [2.0, 3, 4],
                       "low": [0.5, 1, 2], "close": [1.5, 2.5, 3.5], "volume": [None, None, None]})
    store.write("roundtrip", df)
    back = store.read("roundtrip")
    assert back["close"].tolist() == [1.5, 2.5, 3.5] and str(back["timestamp"].dt.tz) == "Asia/Kolkata"
    store.delete("roundtrip")
    with pytest.raises(FileNotFoundError):
        store._read_bytes("roundtrip")


def test_rate_limit_key_uses_trusted_hop(monkeypatch):
    from starlette.requests import Request

    from app import ratelimit
    from app.config import get_settings

    req = Request({"type": "http", "headers": [(b"x-forwarded-for", b"6.6.6.6, 1.2.3.4, 10.0.0.1")], "client": ("9.9.9.9", 1)})
    monkeypatch.setattr(get_settings(), "proxy_hops", 1)
    assert ratelimit._client_key(req) == "ip:10.0.0.1"
    monkeypatch.setattr(get_settings(), "proxy_hops", 2)
    assert ratelimit._client_key(req) == "ip:1.2.3.4"
    monkeypatch.setattr(get_settings(), "proxy_hops", 0)
    assert ratelimit._client_key(req) == "ip:9.9.9.9"
