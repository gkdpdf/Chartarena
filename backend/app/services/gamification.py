"""XP, streaks, ranks and achievements."""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Achievement, Attempt, Challenge, ScoringResult, User, UserAchievement

# Ranks require both volume and sustained skill. The skill rating is a shrunk average
# of the last RATING_WINDOW scores: (sum + PRIOR_MEAN * PRIOR_N) / (n + PRIOR_N), so a
# single lucky score cannot jump ranks.
RATING_WINDOW = 25
PRIOR_MEAN = 40.0
PRIOR_N = 5
RANKS = [
    # name, min games, min rating
    ("Beginner", 0, 0.0),
    ("Chart Explorer", 5, 45.0),
    ("Trend Hunter", 15, 52.0),
    ("Market Analyst", 30, 58.0),
    ("Price Action Expert", 50, 64.0),
    ("Chart Master", 100, 70.0),
]

ACHIEVEMENTS = [
    ("first_prediction", "First Prediction", "Complete your first challenge.", "flag", 10),
    ("score_70", "Sharp Eye", "Score 70 or more in a challenge.", "eye", 20),
    ("score_85", "Market Whisperer", "Score 85 or more in a challenge.", "zap", 40),
    ("score_95", "Clairvoyant", "Score 95 or more in a challenge.", "crown", 80),
    ("beat_baselines", "Beat the Bots", "Beat both the flat and trend-continuation baselines.", "cpu", 15),
    ("streak_3", "On a Roll", "Play on 3 consecutive days.", "flame", 20),
    ("streak_7", "Weekly Ritual", "Play on 7 consecutive days.", "flame", 50),
    ("games_10", "Getting Serious", "Complete 10 challenges.", "layers", 25),
    ("games_50", "Chart Veteran", "Complete 50 challenges.", "award", 75),
    ("daily_5", "Daily Devotee", "Complete 5 daily challenges.", "calendar", 30),
    ("regime_reader", "Regime Reader", "Correctly call the market regime 5 times.", "compass", 40),
    ("all_regimes", "Every Weather", "Complete a challenge in every market regime.", "globe", 60),
    ("swing_80", "Swing Master", "Score 80+ on a 3-session swing prediction.", "trending-up", 50),
    ("blind_75", "Blind Faith", "Score 75+ on a blind chart.", "eye-off", 30),
]


def ensure_achievements(db: Session) -> None:
    existing = set(db.scalars(select(Achievement.code)).all())
    for code, name, desc, icon, xp in ACHIEVEMENTS:
        if code not in existing:
            db.add(Achievement(code=code, name=name, description=desc, icon=icon, xp_reward=xp))
    db.flush()


def recent_scores(db: Session, user_id: str, limit: int = RATING_WINDOW) -> list[float]:
    return list(db.scalars(
        select(ScoringResult.total_score)
        .join(Attempt, Attempt.id == ScoringResult.attempt_id)
        .where(Attempt.user_id == user_id)
        .order_by(Attempt.locked_at.desc())
        .limit(limit)
    ).all())


def skill_rating(scores: list[float]) -> float:
    return (sum(scores) + PRIOR_MEAN * PRIOR_N) / (len(scores) + PRIOR_N)


def rank_for(games: int, rating: float) -> str:
    name = RANKS[0][0]
    for r, g, m in RANKS:
        if games >= g and rating >= m:
            name = r
    return name


def rank_progress(games: int, rating: float) -> dict:
    current = rank_for(games, rating)
    names = [r[0] for r in RANKS]
    i = names.index(current)
    nxt = RANKS[i + 1] if i + 1 < len(RANKS) else None
    return {
        "rank": current,
        "rank_index": i,
        "ranks": [{"name": r, "min_games": g, "min_rating": m} for r, g, m in RANKS],
        "next": None if nxt is None else {
            "name": nxt[0], "games_needed": max(0, nxt[1] - games), "rating_needed": round(max(0.0, nxt[2] - rating), 1),
        },
        "rating": round(rating, 1),
        "games": games,
    }


def _games(db: Session, user_id: str, **filters) -> int:
    q = select(func.count()).select_from(Attempt).where(Attempt.user_id == user_id, Attempt.status == "scored")
    for k, v in filters.items():
        q = q.where(getattr(Attempt, k) == v)
    return int(db.scalar(q) or 0)


def apply_progress(db: Session, user: User, attempt: Attempt, result: ScoringResult, play_day: date) -> dict:
    """Update XP, streak, personal best, rank and achievements after a scored attempt."""
    total = result.total_score
    beats = result.details.get("beats", {})
    regime_correct = attempt.regime_guess is not None and attempt.regime_guess == attempt.challenge.regime

    # Streak (calendar days in IST)
    if user.last_played_on == play_day:
        pass
    elif user.last_played_on == play_day - timedelta(days=1):
        user.current_streak += 1
    else:
        user.current_streak = 1
    user.last_played_on = play_day
    user.longest_streak = max(user.longest_streak, user.current_streak)

    breakdown = {"base": 10, "score": int(round(total * 0.5))}
    if attempt.is_daily:
        breakdown["daily"] = 20
    if regime_correct:
        breakdown["regime_call"] = 15
    if beats and all(beats.values()):
        breakdown["beat_baselines"] = 10
    breakdown["streak"] = min(user.current_streak, 7) * 2

    new_best = user.best_score is None or total > user.best_score
    if new_best:
        user.best_score = total

    # Achievements
    ensure_achievements(db)
    have = set(db.scalars(select(UserAchievement.achievement_code).where(UserAchievement.user_id == user.id)).all())
    games = _games(db, user.id)
    earned: list[str] = []

    def grant(code: str, cond: bool) -> None:
        if cond and code not in have:
            earned.append(code)

    grant("first_prediction", games >= 1)
    grant("score_70", total >= 70)
    grant("score_85", total >= 85)
    grant("score_95", total >= 95)
    grant("beat_baselines", bool(beats) and all(beats.values()))
    grant("streak_3", user.current_streak >= 3)
    grant("streak_7", user.current_streak >= 7)
    grant("games_10", games >= 10)
    grant("games_50", games >= 50)
    grant("daily_5", _games(db, user.id, is_daily=True) >= 5)
    if "regime_reader" not in have:
        correct = db.scalar(
            select(func.count()).select_from(Attempt).join(Challenge, Challenge.id == Attempt.challenge_id)
            .where(Attempt.user_id == user.id, Attempt.status == "scored", Attempt.regime_guess == Challenge.regime)
        )
        grant("regime_reader", int(correct or 0) >= 5)
    if "all_regimes" not in have:
        from .regimes import REGIMES

        seen = set(db.scalars(
            select(Challenge.regime).join(Attempt, Attempt.challenge_id == Challenge.id)
            .where(Attempt.user_id == user.id, Attempt.status == "scored").distinct()
        ).all())
        grant("all_regimes", set(REGIMES) <= seen)
    grant("swing_80", attempt.challenge.horizon_sessions == 3 and total >= 80)
    grant("blind_75", attempt.blind and total >= 75)

    rewards = {a.code: a for a in db.scalars(select(Achievement).where(Achievement.code.in_(earned))).all()} if earned else {}
    for code in earned:
        db.add(UserAchievement(user_id=user.id, achievement_code=code, attempt_id=attempt.id))
    if earned:
        breakdown["achievements"] = sum(rewards[c].xp_reward for c in earned)

    xp = sum(breakdown.values())
    user.xp += xp
    attempt.xp_awarded = xp

    old_rank = user.rank
    rating = skill_rating(recent_scores(db, user.id))
    user.skill_rating = round(rating, 2)
    user.rank = rank_for(games, rating)
    return {
        "xp": xp,
        "xp_breakdown": breakdown,
        "total_xp": user.xp,
        "streak": user.current_streak,
        "personal_best": new_best,
        "achievements": [
            {"code": c, "name": rewards[c].name, "description": rewards[c].description, "icon": rewards[c].icon}
            for c in earned
        ],
        "rank": user.rank,
        "rank_up": user.rank != old_rank,
        "regime_call_correct": regime_correct if attempt.regime_guess else None,
    }
