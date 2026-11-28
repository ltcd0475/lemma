"""Pure-Python FSRS-4.5 scheduler and graph-propagation utilities."""

from __future__ import annotations

import math
import time
from typing import Any, Dict, Optional

DAY_MS = 86_400_000
HOUR_MS = 3_600_000
TEN_MIN_MS = 600_000
TARGET_RETENTION = 0.9

# Default FSRS-4.5 parameters (19 weights)
W = (
    0.40255,  # w0: initial stability for Again (1)
    1.18385,  # w1: initial stability for Hard (2)
    3.173,    # w2: initial stability for Good (3)
    15.69105, # w3: initial stability for Easy (4)
    7.1949,   # w4: initial difficulty base
    0.5345,   # w5: initial difficulty slope
    1.4604,   # w6: difficulty delta
    0.0046,   # w7: mean reversion factor
    1.54575,  # w8: recall stability factor
    0.1192,   # w9: stability decay exponent
    1.01925,  # w10: retrievability gain factor
    1.9395,   # w11: lapse stability base
    0.11,     # w12: lapse difficulty exponent
    0.29605,  # w13: lapse stability exponent
    2.2698,   # w14: lapse retrievability exponent
    0.2315,   # w15: hard penalty
    2.9898,   # w16: easy bonus
    0.51655,  # w17: short-term stability base
    0.6621,   # w18: short-term stability decay
)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _clamp_rating(rating: int) -> int:
    try:
        r = int(rating)
    except (TypeError, ValueError):
        r = 3
    return max(1, min(4, r))


def _now_ms(now_ms: Optional[int] = None) -> int:
    return int(time.time() * 1000) if now_ms is None else int(now_ms)


def _init_difficulty(rating: int) -> float:
    r = _clamp_rating(rating)
    return _clamp(W[4] - math.exp(W[5] * (r - 1)) + 1.0, 1.0, 10.0)


def compute_retrievability(
    stability: float,
    last_review_ms: int,
    now_ms: Optional[int] = None,
) -> float:
    """Compute FSRS power-law retrievability R(t, S) = (1 + t / (9 * S))^-1."""
    if stability <= 0.0 or last_review_ms <= 0:
        return 0.0
    current_ms = _now_ms(now_ms)
    elapsed_days = max(0.0, (current_ms - int(last_review_ms)) / DAY_MS)
    return _clamp((1.0 + elapsed_days / (9.0 * max(float(stability), 0.05))) ** -1.0, 0.0, 1.0)


def create_initial_fsrs_card(
    rating: int = 3,
    now_ms: Optional[int] = None,
) -> Dict[str, Any]:
    """Create initial FSRS card state upon learning or first review."""
    r = _clamp_rating(rating)
    ts = _now_ms(now_ms)
    stability = round(max(0.1, float(W[r - 1])), 4)
    difficulty = round(_init_difficulty(r), 4)

    if r == 1:
        interval_days = 0.0
        next_review_ms = ts + TEN_MIN_MS
        state = "relearning"
        lapses = 1
    else:
        interval_days = float(max(1, round(stability)))
        next_review_ms = ts + int(interval_days * DAY_MS)
        state = "review"
        lapses = 0

    return {
        "stability": stability,
        "difficulty": difficulty,
        "reps": 1,
        "lapses": lapses,
        "state": state,
        "last_rating": r,
        "last_review_ms": ts,
        "next_review_ms": next_review_ms,
        "interval_days": interval_days,
        "delta_stability": stability,
    }


def schedule_fsrs_review(
    card: Optional[Dict[str, Any]],
    rating: int,
    now_ms: Optional[int] = None,
) -> Dict[str, Any]:
    """Advance an FSRS card state for rating in {1: Forgot, 2: Hard, 3: Good, 4: Easy}."""
    r = _clamp_rating(rating)
    ts = _now_ms(now_ms)
    if not card or int(card.get("reps", 0) or 0) <= 0:
        return create_initial_fsrs_card(rating=r, now_ms=ts)

    old_s = max(0.1, float(card.get("stability", W[2]) or W[2]))
    old_d = _clamp(float(card.get("difficulty", W[4]) or W[4]), 1.0, 10.0)
    reps = int(card.get("reps", 0) or 0) + 1
    lapses = int(card.get("lapses", 0) or 0)
    last_review_ms = int(card.get("last_review_ms", ts) or ts)
    prev_interval = float(card.get("interval_days", 0.0) or 0.0)

    retrievability = compute_retrievability(old_s, last_review_ms, now_ms=ts)
    d_mean = _init_difficulty(4)
    new_d = _clamp(W[7] * d_mean + (1.0 - W[7]) * (old_d - W[6] * (r - 3)), 1.0, 10.0)

    if r == 1:
        post_lapse = (
            W[11]
            * (new_d ** -W[12])
            * (((old_s + 1.0) ** W[13]) - 1.0)
            * math.exp(W[14] * (1.0 - retrievability))
        )
        new_s = max(0.1, min(old_s, post_lapse))
        interval_days = 0.0
        next_review_ms = ts + TEN_MIN_MS
        state = "relearning"
        lapses += 1
    else:
        hard_penalty = W[15] if r == 2 else 1.0
        easy_bonus = W[16] if r == 4 else 1.0
        eff_r = min(retrievability, 0.94) if r >= 3 and retrievability > 0.94 else retrievability
        growth = (
            math.exp(W[8])
            * (11.0 - new_d)
            * (old_s ** -W[9])
            * (math.exp(W[10] * (1.0 - eff_r)) - 1.0)
            * hard_penalty
            * easy_bonus
        )
        new_s = max(old_s + 0.1, old_s * (1.0 + max(0.05, growth)))
        raw_days = max(1, round(new_s))
        if r == 2:
            raw_days = max(1, min(raw_days, max(1, round(old_s * 1.35))))
        elif r == 3:
            raw_days = max(1, int(max(raw_days, round(prev_interval) + (1 if prev_interval >= 1 else 0))))
        elif r == 4:
            good_days = max(1, round(old_s * 1.5))
            raw_days = max(2, int(max(raw_days, good_days + 1, round(prev_interval) + 2)))
        interval_days = float(raw_days)
        next_review_ms = ts + int(interval_days * DAY_MS)
        state = "review"

    return {
        "stability": round(new_s, 4),
        "difficulty": round(new_d, 4),
        "reps": reps,
        "lapses": lapses,
        "state": state,
        "last_rating": r,
        "last_review_ms": ts,
        "next_review_ms": next_review_ms,
        "interval_days": interval_days,
        "delta_stability": round(max(0.0, new_s - old_s), 4),
    }


def apply_implicit_prerequisite_credit(
    prereq_card: Dict[str, Any],
    dependent_delta_stability: float,
    credit_factor: float = 0.35,
    now_ms: Optional[int] = None,
) -> Dict[str, Any]:
    """Propagate partial stability boost (0.35x) to an already-learned 1-hop prerequisite."""
    ts = _now_ms(now_ms)
    updated = dict(prereq_card or {})
    if dependent_delta_stability <= 0.0:
        return updated

    old_s = max(0.1, float(updated.get("stability", W[2]) or W[2]))
    boost = min(old_s * 1.5, max(0.15, float(dependent_delta_stability) * float(credit_factor)))
    new_s = round(old_s + boost, 4)
    interval_days = float(max(1, round(new_s)))
    old_next = int(updated.get("next_review_ms", ts) or ts)
    extended_next = max(old_next, ts + int(interval_days * DAY_MS))

    updated["stability"] = new_s
    updated["interval_days"] = interval_days
    updated["next_review_ms"] = extended_next
    updated["last_implicit_boost_ms"] = ts
    updated["delta_stability"] = round(new_s - old_s, 4)
    return updated


def format_interval_vi(next_review_ms: int, now_ms: Optional[int] = None) -> str:
    """Format interval until next review as concise Vietnamese UI text."""
    ts = _now_ms(now_ms)
    diff_ms = max(0, int(next_review_ms) - ts)
    if diff_ms < HOUR_MS:
        mins = max(1, round(diff_ms / 60_000))
        return f"{mins} phút"
    if diff_ms < DAY_MS:
        return "trong ngày"
    days = max(1, round(diff_ms / DAY_MS))
    return f"{days} ngày"


def preview_rating_intervals(
    card: Optional[Dict[str, Any]],
    now_ms: Optional[int] = None,
) -> Dict[str, str]:
    """Return 0ms preview interval strings for ratings 1..4."""
    ts = _now_ms(now_ms)
    previews: Dict[str, str] = {}
    for rating in (1, 2, 3, 4):
        sim = schedule_fsrs_review(card, rating, now_ms=ts)
        previews[str(rating)] = format_interval_vi(sim["next_review_ms"], now_ms=ts)
    return previews
