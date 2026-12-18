"""Strategy Lab: learn which of your own parameters work, then backtest rules.

Two data sources:

* **Your games** — every locked attempt stores a thesis (bias, setup, signals,
  confidence, tags, levels, trade plan) plus an automatic visible-data snapshot. The
  lab groups your results by each of these to show where your reads are reliable.
* **The challenge pool** — every challenge window stores visible-only features and a
  server-only forward outcome. A rule (conditions on features + side + exits) is
  evaluated over all windows of one horizon, one window per instrument per day.

Leakage controls: backtests only return aggregates (no per-date list of unplayed
windows), need at least ``MIN_MATCHES`` matches, and skip windows near today's daily
challenge. Results on synthetic datasets are flagged as not evidence of a real edge.
"""
from __future__ import annotations

import math
from collections import defaultdict
from statistics import median

import numpy as np
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Attempt, Challenge, DailyChallenge, Dataset, Instrument, ScoringResult, Strategy, Thesis, User
from . import challenges as chs
from . import market
from .features import BIASES, BUCKETS, LEVEL_KINDS, NUMERIC_FEATURES, SETUPS, SIGNALS, auto_signals
from .regimes import REGIMES
from .thesis import simulate_trade

MIN_MATCHES = 15
MAX_SIMULATED = 1500
MIN_GROUP = 3
NUM_OPS = (">", ">=", "<", "<=", "==", "!=")
CAT_OPS = ("is", "is_not")
AUTO_DETECTABLE = {
    "ema_bull_stack", "ema_bear_stack", "above_ema200", "below_ema200", "rsi_overbought", "rsi_oversold",
    "higher_highs", "lower_lows", "range_compression", "vol_expansion", "gap_up", "gap_down", "pdh_break",
    "pdl_break", "volume_spike", "above_vwap", "below_vwap",
}


def options(db: Session, user: User) -> dict:
    tags: dict[str, int] = defaultdict(int)
    for (tl,) in db.execute(select(Thesis.tags).where(Thesis.user_id == user.id)):
        for t in tl or []:
            tags[t] += 1
    return {
        "biases": BIASES,
        "setups": SETUPS,
        "signals": [{"code": k, "label": v, "auto": k in AUTO_DETECTABLE} for k, v in SIGNALS.items()],
        "level_kinds": LEVEL_KINDS,
        "features": [{"code": k, "label": v[0], "help": v[1]} for k, v in NUMERIC_FEATURES.items()],
        "buckets": [{"code": k, "label": v[0], "values": v[1]} for k, v in BUCKETS.items()],
        "num_ops": list(NUM_OPS),
        "cat_ops": list(CAT_OPS),
        "regimes": REGIMES,
        "tags": [t for t, _ in sorted(tags.items(), key=lambda kv: -kv[1])][:50],
        "min_matches": MIN_MATCHES,
    }


# ------------------------------------------------------------------ your parameters

def _rows(db: Session, user: User) -> list[dict]:
    q = (
        select(Thesis, ScoringResult, Attempt, Challenge)
        .join(Attempt, Attempt.id == Thesis.attempt_id)
        .join(ScoringResult, ScoringResult.attempt_id == Attempt.id)
        .join(Challenge, Challenge.id == Attempt.challenge_id)
        .where(Thesis.user_id == user.id, Attempt.status == "scored")
        .order_by(Attempt.locked_at)
    )
    out = []
    for th, r, a, ch in db.execute(q):
        ev = th.evaluation or {}
        tr = ev.get("trade") or None
        out.append({
            "attempt_id": a.id, "score": r.total_score, "direction_correct": r.direction_correct,
            "horizon": ch.horizon_sessions, "mode": a.mode, "regime": ch.regime,
            "bias": th.bias, "bias_correct": ev.get("bias_correct"), "actual_bias": ev.get("actual_bias"),
            "setup": th.setup, "signals": th.signals or [], "confidence": th.confidence, "tags": th.tags or [],
            "buckets": (th.snapshot or {}).get("buckets", {}),
            "auto_signals": (th.snapshot or {}).get("auto_signals") or auto_signals(th.snapshot or {}),
            "trade": tr if tr and tr.get("filled") else None, "has_trade": bool(th.trade),
            "levels": ev.get("levels", []),
            "locked_at": a.locked_at.isoformat() if a.locked_at else None,
        })
    return out


def _stats(rows: list[dict]) -> dict:
    n = len(rows)
    biased = [r for r in rows if r["bias_correct"] is not None]
    trades = [r["trade"] for r in rows if r["trade"] and "r" in r["trade"]]
    rs = [t["r"] for t in trades]
    return {
        "n": n,
        "avg_score": round(sum(r["score"] for r in rows) / n, 1) if n else None,
        "dir_acc": round(100 * sum(r["direction_correct"] for r in rows) / n, 1) if n else None,
        "bias_n": len(biased),
        "bias_acc": round(100 * sum(r["bias_correct"] for r in biased) / len(biased), 1) if biased else None,
        "trades": len(rs),
        "win_rate": round(100 * sum(x > 0 for x in rs) / len(rs), 1) if rs else None,
        "avg_r": round(sum(rs) / len(rs), 2) if rs else None,
        "total_r": round(sum(rs), 2) if rs else None,
    }


def _group(rows: list[dict], keys_of, labels: dict | None = None) -> list[dict]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        for k in keys_of(r):
            if k is not None and k != "":
                groups[str(k)].append(r)
    out = [{"key": k, "label": (labels or {}).get(k, k), **_stats(v)} for k, v in groups.items()]
    return sorted(out, key=lambda g: (-g["n"], g["label"]))


def lab(db: Session, user: User) -> dict:
    rows = _rows(db, user)
    total = len(rows)
    with_thesis = [r for r in rows if r["bias"] or r["setup"] or r["signals"] or r["tags"] or r["has_trade"] or r["levels"]]
    sections = [
        {"key": "bias", "title": "Your bias call", "groups": _group(rows, lambda r: [r["bias"]], BIASES)},
        {"key": "setup", "title": "Setup you traded", "groups": _group(rows, lambda r: [r["setup"]], SETUPS)},
        {"key": "signal", "title": "Signals you saw", "groups": _group(rows, lambda r: r["signals"], SIGNALS)},
        {"key": "confidence", "title": "Your confidence", "groups": _group(rows, lambda r: [r["confidence"]], {str(i): f"{i} / 5" for i in range(1, 6)})},
        {"key": "tag", "title": "Your tags", "groups": _group(rows, lambda r: r["tags"])},
        {"key": "regime", "title": "Actual market regime", "groups": _group(rows, lambda r: [r["regime"]], REGIMES)},
        {"key": "horizon", "title": "Horizon", "groups": _group(rows, lambda r: [r["horizon"]], {"1": "1 session", "2": "2 sessions", "3": "3 sessions"})},
    ]
    for code, (title, values) in BUCKETS.items():
        sections.append({
            "key": f"bucket.{code}", "title": f"Snapshot · {title}", "bucket": code,
            "groups": _group(rows, lambda r, c=code: [r["buckets"].get(c)], values),
        })
    # How well your ticked signals match what the data shows (auto-detectable ones only)
    for g in sections[2]["groups"]:
        if g["key"] in AUTO_DETECTABLE:
            ticked = [r for r in rows if g["key"] in r["signals"]]
            g["auto_agree"] = round(100 * sum(g["key"] in r["auto_signals"] for r in ticked) / len(ticked), 1) if ticked else None

    # Levels / liquidity
    lv_rows: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        for lv in r["levels"]:
            lv_rows[lv["kind"]].append(lv)
    levels = []
    for kind, items in lv_rows.items():
        touched = [x for x in items if x.get("touched")]
        levels.append({
            "kind": kind, "label": LEVEL_KINDS.get(kind, kind), "n": len(items),
            "touched_pct": round(100 * len(touched) / len(items), 1),
            "reversed_pct": round(100 * sum(x["outcome"] == "reversed" for x in touched) / len(touched), 1) if touched else None,
            "broke_pct": round(100 * sum(x["outcome"] == "broke" for x in touched) / len(touched), 1) if touched else None,
            "avg_distance_atr": round(sum(x["distance_atr"] for x in items) / len(items), 1),
            "held_pct": round(100 * sum(x["outcome"] in ("untouched", "reversed") for x in items) / len(items), 1),
        })

    plans = [r for r in rows if r["has_trade"]]
    filled = [r["trade"] for r in rows if r["trade"] and "r" in r["trade"]]
    rs = [t["r"] for t in filled]
    trades = {
        "plans": len(plans), "filled": len(filled),
        "win_rate": round(100 * sum(x > 0 for x in rs) / len(rs), 1) if rs else None,
        "avg_r": round(sum(rs) / len(rs), 2) if rs else None,
        "total_r": round(sum(rs), 2) if rs else None,
        "best_r": max(rs) if rs else None, "worst_r": min(rs) if rs else None,
        "by_exit": {k: sum(t["exit_reason"] == k for t in filled) for k in ("target", "stop", "time")},
        "avg_planned_rr": round(sum(t.get("planned_rr", 0) for t in filled) / len(filled), 2) if filled else None,
        "equity": [round(float(x), 2) for x in np.cumsum(rs)] if rs else [],
    }
    return {
        "games": total, "with_thesis": len(with_thesis), "overall": _stats(rows),
        "sections": sections, "levels": sorted(levels, key=lambda x: -x["n"]), "trades": trades,
        "insights": _insights(rows, sections, levels, trades), "min_group": MIN_GROUP,
    }


def _insights(rows, sections, levels, trades) -> list[dict]:
    out: list[dict] = []
    if not rows:
        return [{"kind": "neutral", "text": "Play a few rounds and fill in the thesis panel before locking — the lab learns from what you record."}]
    cands = [(s, g) for s in sections if s["key"] not in ("regime", "horizon") for g in s["groups"] if g["n"] >= MIN_GROUP]
    if len(cands) >= 2:
        ranked = sorted(cands, key=lambda x: x[1]["avg_score"])
        (s1, lo_g), (s2, hi_g) = ranked[0], ranked[-1]
        if hi_g["avg_score"] - lo_g["avg_score"] >= 3:
            out.append({"kind": "positive", "text": f"Strongest read: {s2['title'].lower()} = “{hi_g['label']}” — average score {hi_g['avg_score']} over {hi_g['n']} games."})
            out.append({"kind": "negative", "text": f"Weakest read: {s1['title'].lower()} = “{lo_g['label']}” — average score {lo_g['avg_score']} over {lo_g['n']} games."})
    if len({(s['key'], g['key']) for s, g in cands}) < 4:
        out.append({"kind": "neutral", "text": f"Only a few parameter groups have {MIN_GROUP}+ games so far — vary and keep recording your setups so the comparisons become meaningful."})
    tcands = [(s, g) for s, g in cands if g["trades"] >= MIN_GROUP]
    if tcands:
        s, g = max(tcands, key=lambda x: x[1]["avg_r"])
        if g["avg_r"] > 0:
            out.append({"kind": "positive", "text": f"Best trade-plan expectancy: {s['title'].lower()} = “{g['label']}” at {g['avg_r']:+.2f}R per trade ({g['trades']} trades, {g['win_rate']}% wins)."})
        else:
            out.append({"kind": "negative", "text": f"No parameter group has a positive trade expectancy yet (best: “{g['label']}” at {g['avg_r']:+.2f}R over {g['trades']} trades). Review stop placement and reward:risk."})
    conf = {g["key"]: g for g in sections[3]["groups"]}
    hi = [conf[k] for k in ("4", "5") if k in conf]
    lo = [conf[k] for k in ("1", "2") if k in conf]
    if hi and lo and sum(g["n"] for g in hi) >= MIN_GROUP and sum(g["n"] for g in lo) >= MIN_GROUP:
        avg = lambda gs: sum(g["avg_score"] * g["n"] for g in gs) / sum(g["n"] for g in gs)
        a, b = avg(hi), avg(lo)
        if a > b + 3:
            out.append({"kind": "positive", "text": f"Your confidence is calibrated: high-confidence calls average {a:.0f} vs {b:.0f} for low-confidence ones."})
        else:
            out.append({"kind": "mixed", "text": f"High-confidence calls average {a:.0f} vs {b:.0f} for low-confidence ones — confidence is not yet predicting your accuracy."})
    biased = [r for r in rows if r["bias_correct"] is not None]
    if len(biased) >= MIN_GROUP:
        acc = 100 * sum(r["bias_correct"] for r in biased) / len(biased)
        out.append({"kind": "positive" if acc >= 50 else "negative", "text": f"Your bias call matched the actual direction {acc:.0f}% of the time ({len(biased)} calls; three outcomes, so ~33% is chance)."})
    for lv in levels:
        if lv["n"] >= MIN_GROUP and lv["kind"] in ("bsl", "ssl"):
            out.append({"kind": "neutral", "text": f"{lv['label']}: price reached {lv['touched_pct']:.0f}% of the levels you marked; {lv['reversed_pct'] or 0:.0f}% of those sweeps reversed within an hour."})
        if lv["n"] >= MIN_GROUP and lv["kind"] in ("support", "resistance"):
            out.append({"kind": "neutral", "text": f"{lv['label']} levels held (untouched or rejected) {lv['held_pct']:.0f}% of the time across {lv['n']} levels."})
    sig = sections[2]["groups"]
    mis = [g for g in sig if g.get("auto_agree") is not None and g["n"] >= MIN_GROUP and g["auto_agree"] < 60]
    for g in mis[:2]:
        out.append({"kind": "mixed", "text": f"When you ticked “{g['label']}”, the data confirmed it only {g['auto_agree']:.0f}% of the time — double-check how you read it."})
    return out


# ------------------------------------------------------------------ rule backtests

def validate_rule(rule: dict) -> dict:
    if rule.get("side") not in ("long", "short"):
        raise HTTPException(422, "Side must be long or short")
    if rule.get("exit") not in ("hold", "bracket"):
        raise HTTPException(422, "Exit must be hold or bracket")
    for c in rule.get("conditions", []):
        f, op, v = c["feature"], c["op"], c["value"]
        if f.startswith("bucket."):
            b = f.split(".", 1)[1]
            if b not in BUCKETS or op not in CAT_OPS or v not in BUCKETS[b][1]:
                raise HTTPException(422, f"Invalid condition on {f}")
        else:
            if f not in NUMERIC_FEATURES or op not in NUM_OPS:
                raise HTTPException(422, f"Invalid condition on {f}")
            if not isinstance(v, (int, float)) or not math.isfinite(v):
                raise HTTPException(422, f"Condition value for {f} must be a number")
    return rule


def _match(fx: dict, conds: list[dict]) -> bool:
    for c in conds:
        f, op, v = c["feature"], c["op"], c["value"]
        if f.startswith("bucket."):
            x = (fx.get("buckets") or {}).get(f.split(".", 1)[1])
            if (x == v) != (op == "is"):
                return False
            continue
        x = fx.get(f)
        if x is None:
            return False
        x = float(x)
        ok = {">": x > v, ">=": x >= v, "<": x < v, "<=": x <= v, "==": abs(x - v) < 1e-9, "!=": abs(x - v) >= 1e-9}[op]
        if not ok:
            return False
    return True


def _summary(rets: list[float], rs: list[float] | None) -> dict:
    n = len(rets)
    arr = np.array(rets, dtype=float)
    pos, neg = arr[arr > 0].sum(), -arr[arr < 0].sum()
    eq = np.cumsum(arr)
    dd = float((np.maximum.accumulate(np.concatenate([[0.0], eq]))[1:] - eq).max()) if n else 0.0
    sd = float(arr.std(ddof=1)) if n > 1 else 0.0
    out = {
        "n": n, "win_rate": round(100 * float((arr > 0).mean()), 1) if n else None,
        "avg_ret_atr": round(float(arr.mean()), 3) if n else None,
        "median_ret_atr": round(float(median(rets)), 3) if n else None,
        "total_ret_atr": round(float(arr.sum()), 2),
        "profit_factor": round(float(pos / neg), 2) if neg > 0 else None,
        "max_drawdown_atr": round(dd, 2),
        "t_stat": round(float(arr.mean() / (sd / math.sqrt(n))), 2) if n > 1 and sd > 0 else None,
    }
    if rs:
        out["avg_r"] = round(float(np.mean(rs)), 3)
        out["total_r"] = round(float(np.sum(rs)), 2)
    return out


def _universe(db: Session, rule: dict):
    q = (
        select(Challenge, Dataset, Instrument.symbol)
        .join(Dataset, Dataset.id == Challenge.dataset_id)
        .join(Instrument, Instrument.id == Challenge.instrument_id)
        .where(Challenge.horizon_sessions == rule["horizon"], Dataset.enabled.is_(True), Challenge.features.is_not(None))
        .order_by(Challenge.anchor_date, Challenge.dataset_id, Challenge.visible_sessions.desc())
    )
    if rule.get("symbols"):
        q = q.where(Instrument.symbol.in_(rule["symbols"]))
    dc = db.get(DailyChallenge, chs.today_ist())
    excl = int(chs.get_game_config(db)["exclusion_sessions"]) + 3
    seen = set()
    out = []
    for ch, ds, sym in db.execute(q):
        k = (ch.dataset_id, ch.anchor_date)
        if k in seen:
            continue
        seen.add(k)
        if dc and dc.challenge.dataset_id == ch.dataset_id and abs(dc.challenge.anchor_session_idx - ch.anchor_session_idx) <= excl:
            continue
        out.append((ch, ds, sym))
    return out


def run_backtest(db: Session, user: User, rule: dict) -> dict:
    rule = validate_rule(rule)
    sgn = 1 if rule["side"] == "long" else -1
    universe = _universe(db, rule)
    matches = [(ch, ds, sym) for ch, ds, sym in universe if _match(ch.features or {}, rule["conditions"])]
    synthetic = any(ds.is_synthetic for _, ds, _ in matches)
    base_rets = [sgn * ch.outcome["ret_atr"] for ch, _, _ in universe if ch.outcome]
    res: dict = {
        "rule": rule, "universe": len(universe), "matches": len(matches),
        "coverage_pct": round(100 * len(matches) / len(universe), 1) if universe else 0,
        "baseline": _summary(base_rets, None) if base_rets else None,
        "synthetic": synthetic, "warnings": [],
    }
    if synthetic:
        res["warnings"].append("Includes SYNTHETIC demo data. Patterns found here come from the demo generator, not from real markets — import real history before trusting any edge.")
    if len(matches) < MIN_MATCHES:
        res["too_few"] = True
        res["warnings"].append(f"Only {len(matches)} matching windows — at least {MIN_MATCHES} are needed to report results. Loosen the conditions.")
        return res
    if rule["horizon"] > 1:
        res["warnings"].append("Multi-session windows on consecutive days overlap, so trades are not fully independent.")

    # Hold exits read the stored outcome; only bracket exits replay candles (capped).
    step = 1 if rule["exit"] == "hold" else max(1, math.ceil(len(matches) / MAX_SIMULATED))
    sample = matches[::step]
    if step > 1:
        res["warnings"].append(f"Simulated every {step}th match ({len(sample)} of {len(matches)}).")
    trades = []
    for ch, ds, sym in sample:
        atr = float(ch.features["atr"])
        if rule["exit"] == "hold":
            o = ch.outcome
            trades.append({"sym": sym, "regime": ch.regime, "ret": sgn * o["ret_atr"], "r": None, "pct": sgn * o["ret_pct"], "ch": ch.id})
            continue
        hid = market.hidden_frame(ds, ch)
        last = float(ch.features["close"])
        sim = simulate_trade(
            rule["side"], None, rule["stop_atr"] * atr, None, None,
            hid["open"].to_numpy(float), hid["high"].to_numpy(float), hid["low"].to_numpy(float), hid["close"].to_numpy(float),
            last, atr, target_dist=rule["target_atr"] * atr,
        )
        trades.append({"sym": sym, "regime": ch.regime, "ret": sim["ret_atr"], "r": sim.get("r"), "pct": sim["ret_pct"],
                       "exit": sim["exit_reason"], "ch": ch.id})

    rets = [t["ret"] for t in trades]
    rs = [t["r"] for t in trades if t["r"] is not None] or None
    res["summary"] = _summary(rets, rs)
    res["summary"]["avg_ret_pct"] = round(float(np.mean([t["pct"] for t in trades])), 4)
    if res["baseline"]:
        res["edge_vs_baseline_atr"] = round(res["summary"]["avg_ret_atr"] - res["baseline"]["avg_ret_atr"], 3)
    if rule["exit"] == "bracket":
        res["exits"] = {k: sum(t.get("exit") == k for t in trades) for k in ("target", "stop", "time")}
    eq = np.cumsum(rets)
    stride = max(1, len(eq) // 300)
    res["equity"] = [round(float(x), 2) for x in eq[::stride]]
    for key, name, labels in (("sym", "by_symbol", None), ("regime", "by_regime", REGIMES)):
        g: dict[str, list[float]] = defaultdict(list)
        for t in trades:
            g[t[key]].append(t["ret"])
        res[name] = sorted(
            [{"key": k, "label": (labels or {}).get(k, k), **_summary(v, None)} for k, v in g.items()],
            key=lambda x: -x["n"],
        )
    # Your own played windows that match (safe to list: you have already seen them)
    played = {
        a.challenge_id: a.id for a in db.scalars(
            select(Attempt).where(Attempt.user_id == user.id, Attempt.status == "scored")
        )
    }
    match_ids = {ch.id for ch, _, _ in matches}
    res["played"] = [
        {"attempt_id": aid, "ret_atr": next((t["ret"] for t in trades if t["ch"] == cid), None)}
        for cid, aid in played.items() if cid in match_ids
    ][:50]
    return res


# ------------------------------------------------------------------ saved strategies

def _strategy_out(s: Strategy) -> dict:
    return {"id": s.id, "name": s.name, "rule": s.rule, "notes": s.notes, "last_result": s.last_result,
            "created_at": s.created_at.isoformat(), "updated_at": s.updated_at.isoformat() if s.updated_at else None}


def list_strategies(db: Session, user: User) -> list[dict]:
    rows = db.scalars(select(Strategy).where(Strategy.user_id == user.id).order_by(Strategy.updated_at.desc()))
    return [_strategy_out(s) for s in rows]


def save_strategy(db: Session, user: User, body: dict, strategy_id: str | None = None) -> dict:
    validate_rule(body["rule"])
    if strategy_id:
        s = db.get(Strategy, strategy_id)
        if s is None or s.user_id != user.id:
            raise HTTPException(404, "Strategy not found")
    else:
        if db.query(Strategy).filter(Strategy.user_id == user.id).count() >= 50:
            raise HTTPException(409, "You can keep at most 50 strategies")
        s = Strategy(user_id=user.id)
        db.add(s)
    s.name, s.rule, s.notes = body["name"].strip(), body["rule"], body.get("notes")
    if body.get("last_result") is not None:
        s.last_result = body["last_result"]
    db.commit()
    db.refresh(s)
    return _strategy_out(s)


def delete_strategy(db: Session, user: User, strategy_id: str) -> None:
    s = db.get(Strategy, strategy_id)
    if s is None or s.user_id != user.id:
        raise HTTPException(404, "Strategy not found")
    db.delete(s)
    db.commit()
