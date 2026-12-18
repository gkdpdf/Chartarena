"""Leaderboards and player analytics."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Achievement, Attempt, Challenge, Instrument, LeaderboardEntry, ScoringResult, User, UserAchievement
from ..scoring.explain import MISTAKE_LABELS
from .challenges import today_ist
from .gamification import rank_progress, recent_scores, skill_rating
from .regimes import REGIMES

MIN_GAMES = {"weekly": 3, "monthly": 5, "all": 10}


def leaderboard(db: Session, period: str, day: date | None = None, limit: int = 50, me: User | None = None) -> dict:
    today = today_ist()
    if period == "daily":
        d = day or today
        rows = db.execute(
            select(LeaderboardEntry.user_id, User.username, User.rank, LeaderboardEntry.score, LeaderboardEntry.created_at)
            .join(User, User.id == LeaderboardEntry.user_id)
            .where(LeaderboardEntry.daily_day == d)
            .order_by(LeaderboardEntry.score.desc(), LeaderboardEntry.created_at.asc())
        ).all()
        entries = [
            {"position": i + 1, "user_id": r.user_id, "username": r.username, "rank": r.rank, "score": r.score,
             "games": 1, "best": r.score, "average": r.score}
            for i, r in enumerate(rows)
        ]
        label = d.isoformat()
        min_games = 1
    else:
        q = (
            select(
                LeaderboardEntry.user_id, User.username, User.rank,
                func.count().label("games"), func.avg(LeaderboardEntry.score).label("average"),
                func.max(LeaderboardEntry.score).label("best"), func.sum(LeaderboardEntry.score).label("total"),
            )
            .join(User, User.id == LeaderboardEntry.user_id)
            .group_by(LeaderboardEntry.user_id, User.username, User.rank)
        )
        if period == "weekly":
            iso = today.isocalendar()
            label = f"{iso.year}-W{iso.week:02d}"
            q = q.where(LeaderboardEntry.iso_week == label)
        elif period == "monthly":
            label = today.strftime("%Y-%m")
            q = q.where(LeaderboardEntry.month == label)
        else:
            label = "All time"
        min_games = MIN_GAMES[period]
        rows = db.execute(q).all()
        ranked = sorted(rows, key=lambda r: (-(r.games >= min_games), -float(r.average), -r.games))
        entries = []
        pos = 0
        for r in ranked:
            qualified = r.games >= min_games
            if qualified:
                pos += 1
            entries.append({
                "position": pos if qualified else None, "user_id": r.user_id, "username": r.username, "rank": r.rank,
                "games": int(r.games), "average": round(float(r.average), 1), "best": round(float(r.best), 1),
                "score": round(float(r.average), 1), "qualified": qualified,
            })
    mine = next((e for e in entries if me and e["user_id"] == me.id), None)
    return {
        "period": period, "label": label, "min_games": min_games,
        "entries": entries[:limit], "me": mine, "total_players": len(entries),
    }


def history(db: Session, user: User, limit: int = 20, offset: int = 0) -> list[dict]:
    rows = db.execute(
        select(Attempt, ScoringResult, Challenge, Instrument)
        .join(ScoringResult, ScoringResult.attempt_id == Attempt.id)
        .join(Challenge, Challenge.id == Attempt.challenge_id)
        .join(Instrument, Instrument.id == Challenge.instrument_id)
        .where(Attempt.user_id == user.id, Attempt.status == "scored")
        .order_by(Attempt.locked_at.desc())
        .limit(limit).offset(offset)
    ).all()
    from .game import MODES, identity_revealed

    out = []
    for a, r, c, inst in rows:
        shown = identity_revealed(a)
        out.append({
            "attempt_id": a.id, "mode": a.mode, "mode_name": MODES[a.mode]["name"], "blind": a.blind,
            "is_daily": a.is_daily, "horizon_sessions": c.horizon_sessions,
            "symbol": inst.symbol if shown else None, "anchor_date": c.anchor_date.isoformat() if shown else None,
            "regime": c.regime, "regime_name": REGIMES.get(c.regime, c.regime),
            "score": r.total_score, "direction_correct": r.direction_correct, "xp": a.xp_awarded,
            "locked_at": a.locked_at.isoformat() if a.locked_at else None,
        })
    return out


def profile(db: Session, user: User) -> dict:
    rows = db.execute(
        select(Attempt, ScoringResult, Challenge)
        .join(ScoringResult, ScoringResult.attempt_id == Attempt.id)
        .join(Challenge, Challenge.id == Attempt.challenge_id)
        .where(Attempt.user_id == user.id, Attempt.status == "scored")
        .order_by(Attempt.locked_at.asc())
    ).all()
    scores = [r.total_score for _, r, _ in rows]
    n = len(scores)
    rating = skill_rating(recent_scores(db, user.id))

    timeline, rolling = [], []
    for i, (a, r, c) in enumerate(rows):
        window = scores[max(0, i - 4): i + 1]
        timeline.append({
            "index": i + 1, "date": a.locked_at.date().isoformat() if a.locked_at else None,
            "score": r.total_score, "rolling_avg": round(sum(window) / len(window), 1),
        })
    improvement = None
    if n >= 6:
        k = max(3, n // 3)
        improvement = round(sum(scores[-k:]) / k - sum(scores[:k]) / k, 1)

    def bucket(key_fn) -> dict:
        agg: dict[str, list[float]] = defaultdict(list)
        dir_ok: dict[str, list[bool]] = defaultdict(list)
        for a, r, c in rows:
            key = key_fn(a, r, c)
            agg[key].append(r.total_score)
            dir_ok[key].append(r.direction_correct)
        return {
            k: {"games": len(v), "average": round(sum(v) / len(v), 1),
                "direction_accuracy": round(100 * sum(dir_ok[k]) / len(dir_ok[k]), 1)}
            for k, v in agg.items()
        }

    by_bias = bucket(lambda a, r, c: c.regime_metrics.get("bias", "sideways"))
    by_regime = bucket(lambda a, r, c: c.regime)
    by_horizon = bucket(lambda a, r, c: f"{c.horizon_sessions}")
    by_mode = bucket(lambda a, r, c: a.mode)

    components = {"trend": [], "path": [], "close": [], "swing": [], "volatility": []}
    mistakes: Counter = Counter()
    for _, r, _ in rows:
        components["trend"].append(r.trend_score)
        components["path"].append(r.path_score)
        components["close"].append(r.close_score)
        components["swing"].append(r.swing_score)
        components["volatility"].append(r.volatility_score)
        mistakes.update(r.mistakes or [])

    insights: list[str] = []
    eligible = {k: v for k, v in by_regime.items() if v["games"] >= 2}
    if eligible:
        best = max(eligible.items(), key=lambda kv: kv[1]["average"])
        worst = min(eligible.items(), key=lambda kv: kv[1]["average"])
        insights.append(f"You read {REGIMES.get(best[0], best[0]).lower()} conditions best (average {best[1]['average']}).")
        if worst[0] != best[0]:
            insights.append(f"{REGIMES.get(worst[0], worst[0])} conditions are your weakest (average {worst[1]['average']}).")
    if n:
        comp_avgs = {k: sum(v) / len(v) for k, v in components.items()}
        strongest = max(comp_avgs, key=comp_avgs.get)
        weakest = min(comp_avgs, key=comp_avgs.get)
        labels = {"trend": "trend direction", "path": "price-path tracking", "close": "final-price accuracy",
                  "swing": "swing-point timing", "volatility": "volatility estimation"}
        insights.append(f"Your strongest skill is {labels[strongest]}; focus practice on {labels[weakest]}.")
    if mistakes:
        top = mistakes.most_common(1)[0][0]
        insights.append(f"Most frequent mistake: {MISTAKE_LABELS.get(top, top).lower()}.")
    if improvement is not None:
        insights.append(
            f"Your recent games average {abs(improvement)} points {'higher' if improvement >= 0 else 'lower'} than your first ones."
        )

    earned = db.execute(
        select(UserAchievement.achievement_code, UserAchievement.earned_at).where(UserAchievement.user_id == user.id)
    ).all()
    earned_map = {c: t for c, t in earned}
    achievements = [
        {"code": a.code, "name": a.name, "description": a.description, "icon": a.icon, "xp_reward": a.xp_reward,
         "earned": a.code in earned_map, "earned_at": earned_map[a.code].isoformat() if a.code in earned_map else None}
        for a in db.scalars(select(Achievement).order_by(Achievement.xp_reward)).all()
    ]
    return {
        "user": {
            "id": user.id, "username": user.username, "email": user.email, "is_admin": user.is_admin,
            "xp": user.xp, "current_streak": user.current_streak, "longest_streak": user.longest_streak,
            "best_score": user.best_score, "plan": user.plan, "created_at": user.created_at.isoformat(),
        },
        "rank": rank_progress(n, rating),
        "stats": {
            "games": n,
            "average": round(sum(scores) / n, 1) if n else None,
            "best": max(scores) if n else None,
            "worst": min(scores) if n else None,
            "direction_accuracy": round(100 * sum(r.direction_correct for _, r, _ in rows) / n, 1) if n else None,
            "improvement": improvement,
            "beat_flat_rate": round(100 * sum(bool(r.details.get("beats", {}).get("flat")) for _, r, _ in rows) / n, 1) if n else None,
        },
        "timeline": timeline,
        "by_market": by_bias,
        "by_regime": {k: {**v, "name": REGIMES.get(k, k)} for k, v in by_regime.items()},
        "by_horizon": by_horizon,
        "by_mode": by_mode,
        "components": {k: round(sum(v) / len(v), 1) if v else None for k, v in components.items()},
        "mistakes": [{"code": k, "label": MISTAKE_LABELS.get(k, k), "count": c} for k, c in mistakes.most_common(8)],
        "insights": insights,
        "achievements": achievements,
        "recent": history(db, user, limit=10),
    }
