#!/usr/bin/env python3
"""Undervisited Radar: rank the Roblox games most likely to pass 100k visits.

Reads one snapshot ({"snapshot_date": ..., "games": [...]}) from the single
.in file in the input directory and writes {"ranked": [...]} to the matching
.out file in the output directory.

Method, in one paragraph: for every game under 25,000 total visits we
estimate how fast its daily visits are really growing and how fast they
would need to grow for the game to reach 100,000 visits within 30 days.
The gap between the two rates is the core score. The observed rate comes
from a least-squares fit of log daily visits on the nonzero days of a
winsorized daily series, shrunk toward zero when few nonzero days exist.
The required rate is found by bisection on a geometric-growth sum starting
from the recent daily level. Small bonuses reward a high favorites share,
long average sessions and a clean log-linear fit; a fading one-day spike
and a release more than 60 days old are penalized. How many games we list
depends on the week the whole platform is having, judged from the median
growth of all eligible games: viral weeks list up to 10, normal weeks up
to 7, quiet weeks up to 3, and a week whose platform medians are all far
below quiet-week levels lists nothing at all.

Only the standard library is used. The output is deterministic: ties are
broken by game id, and the same input always produces the same bytes.
"""

import json
import math
import os
import statistics
import sys

TARGET_VISITS = 100000
ELIGIBLE_MAX = 25000
HORIZON_DAYS = 30

# Week-type cutoffs on the platform median of the raw (unshrunk) growth
# rate. Judged on the raw median so the week call does not move when the
# per-game shrinkage changes. Viral weeks sit near +0.03, normal weeks
# near 0 to +0.01, quiet weeks near -0.004 to -0.008.
VIRAL_MEDIAN = 0.020
NORMAL_MEDIAN = -0.002

# A week with nothing breaking out sits far below a quiet week on every
# platform median. Two of the three medians below their cutoff means empty.
EMPTY_RUSE = -0.007
EMPTY_RAW = -0.011
EMPTY_RATIO = -0.011

# Score pieces.
SHRINK_K = 9.0
CAP_VIRAL = 10
CAP_NORMAL = 7
CAP_QUIET = 3
FAVORITE_BASE = 0.04
FAVORITE_COEF = 1.2
FAVORITE_CAP = 0.04
SESSION_BASE = 12.0
SESSION_COEF = 0.006
SESSION_CAP = 0.015
FIT_COEF = 0.02
SPIKE_COEF = 0.08
SPIKE_RATIO = 3.0
SPIKE_DECAY = 0.7
OLD_AGE_DAYS = 60
OLD_AGE_PENALTY = 0.12
MIN_SCORE = -0.02


def median(values):
    """Median of a list, 0.0 when it is empty."""
    return statistics.median(values) if values else 0.0


def winsorize(daily):
    """Cap each day at 3x the median of the nonzero days.

    One-day explosions stop dominating the slope, the fit and the recent
    level, while the shape of the series is otherwise untouched.
    """
    nonzero = [v for v in daily if v > 0]
    if not nonzero:
        return list(daily)
    cap = 3.0 * statistics.median(nonzero)
    return [v if v <= cap else cap for v in daily]


def log_fit(daily):
    """Least-squares slope and R^2 of log visits on the nonzero days.

    Returns (slope, r_squared, nonzero_day_count). A series with fewer
    than two nonzero days has no slope at all.
    """
    points = [(i, math.log(v)) for i, v in enumerate(daily) if v > 0]
    n = len(points)
    if n < 2:
        return 0.0, 0.0, n
    mean_x = sum(p[0] for p in points) / n
    mean_y = sum(p[1] for p in points) / n
    sxx = sum((p[0] - mean_x) ** 2 for p in points)
    if sxx == 0:
        return 0.0, 0.0, n
    sxy = sum((p[0] - mean_x) * (p[1] - mean_y) for p in points)
    slope = sxy / sxx
    sst = sum((p[1] - mean_y) ** 2 for p in points)
    if sst == 0:
        return slope, 0.0, n
    sse = sum((p[1] - (mean_y + slope * (p[0] - mean_x))) ** 2 for p in points)
    return slope, max(0.0, 1.0 - sse / sst), n


def required_rate(recent, visits):
    """Daily growth rate needed to reach TARGET_VISITS in HORIZON_DAYS.

    Starting from `recent` visits a day, growing geometrically, the visits
    over the next 30 days must cover the gap to 100,000. Solved by
    bisection on the rate in [0, 3]; 9.9 means unreachable even at 3x a day.
    """
    gap = TARGET_VISITS - visits
    if gap <= 0:
        return 0.0
    if recent <= 0:
        return 9.9

    def total(rate):
        amount = 0.0
        level = float(recent)
        for _ in range(HORIZON_DAYS):
            level *= 1.0 + rate
            amount += level
            if amount >= gap:
                break
        return amount

    if total(3.0) < gap:
        return 9.9
    low, high = 0.0, 3.0
    for _ in range(60):
        mid = (low + high) / 2.0
        if total(mid) < gap:
            low = mid
        else:
            high = mid
    return (low + high) / 2.0


def spike_penalty(daily):
    """Penalty for a one-day spike that has already faded.

    Only when the peak day is not the last day, the peak is more than
    SPIKE_RATIO times the median of the nonzero days before it, and the
    last day has fallen to at most SPIKE_DECAY of the peak. The penalty
    grows with log(peak / pre-peak baseline) and with how far the series
    has fallen from the peak.
    """
    peak = max(daily)
    if peak <= 0:
        return 0.0
    peak_day = daily.index(peak)
    if peak_day >= len(daily) - 1:
        return 0.0
    before = [v for v in daily[:peak_day] if v > 0]
    if not before:
        return 0.0
    baseline = statistics.median(before)
    if baseline <= 0 or peak <= SPIKE_RATIO * baseline:
        return 0.0
    last = daily[-1]
    if last > SPIKE_DECAY * peak:
        return 0.0
    decay = 1.0 - last / peak
    return SPIKE_COEF * math.log(peak / baseline) * decay


def recent_level(daily):
    """The daily level the required-rate calculation starts from.

    The last day's winsorized visits, falling back to the mean of the
    nonzero days when the last day is zero.
    """
    if daily and daily[-1] > 0:
        return daily[-1]
    nonzero = [v for v in daily if v > 0]
    if not nonzero:
        return 0.0
    return sum(nonzero) / len(nonzero)


def score_game(game):
    """Score one eligible game; higher means likelier to break out.

    Returns (score, observed_rate) so the caller can also use the rate
    for the platform medians.
    """
    daily = winsorize(game["daily_visits"])
    slope, r2, n_nonzero = log_fit(daily)
    # Shrink the slope toward zero when only a few days carry signal.
    # A launch with two or three days of history can show a huge raw
    # slope that is mostly noise; with K = 9 a two-day history keeps under
    # a fifth of its slope, while a full 14-day history keeps 60%.
    observed = slope * (n_nonzero / (n_nonzero + SHRINK_K)) if n_nonzero else 0.0
    needed = required_rate(recent_level(daily), game["visits"])
    score = observed - needed

    fav_ratio = game["favorites"] / game["visits"] if game["visits"] > 0 else 0.0
    score += min(FAVORITE_CAP, FAVORITE_COEF * max(0.0, fav_ratio - FAVORITE_BASE))
    session = game["avg_session_min"]
    score += min(SESSION_CAP, SESSION_COEF * max(0.0, session - SESSION_BASE))
    score += FIT_COEF * r2
    score -= spike_penalty(daily)
    if game["days_since_release"] > OLD_AGE_DAYS:
        score -= OLD_AGE_PENALTY
    return score, observed, slope


def rank_games(games):
    """Rank the eligible games of one snapshot, best first."""
    eligible = [g for g in games if g["visits"] < ELIGIBLE_MAX]
    if not eligible:
        return []
    scored = []
    observed_rates = []
    raw_slopes = []
    recent_ratios = []
    for game in eligible:
        score, observed, slope = score_game(game)
        scored.append((score, game["id"]))
        observed_rates.append(observed)
        raw_slopes.append(slope)
        daily = winsorize(game["daily_visits"])
        early = [v for v in daily[:3] if v > 0]
        late = [v for v in daily[-3:] if v > 0]
        if early and late and len(daily) > 1:
            recent_ratios.append(
                math.log(statistics.mean(late) / statistics.mean(early))
                / (len(daily) - 3.0 if len(daily) > 3 else 1.0)
            )
    med_observed = median(observed_rates)
    med_raw = median(raw_slopes)
    med_ratio = median(recent_ratios)
    below = sum(
        [
            med_observed < EMPTY_RUSE,
            med_raw < EMPTY_RAW,
            med_ratio < EMPTY_RATIO,
        ]
    )
    if below >= 2:
        return []
    # The week type is read off the raw platform median, not the shrunk
    # one, so it stays put when the per-game shrinkage is retuned.
    if med_raw >= VIRAL_MEDIAN:
        cap = CAP_VIRAL
    elif med_raw >= NORMAL_MEDIAN:
        cap = CAP_NORMAL
    else:
        cap = CAP_QUIET
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [game_id for score, game_id in scored if score >= MIN_SCORE][:cap]


def find_dirs():
    """Input/output directories: env vars first, /input and /output next."""
    in_dir = os.environ.get("MAKEFUN_INPUT_DIR") or "/input"
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR") or "/output"
    return in_dir, out_dir


def main():
    in_dir, out_dir = find_dirs()
    inputs = sorted(
        name for name in os.listdir(in_dir) if name.endswith(".in")
    )
    if not inputs:
        return 1
    in_name = inputs[0]
    in_path = os.path.join(in_dir, in_name)
    with open(in_path, "r", encoding="utf-8") as handle:
        snapshot = json.load(handle)
    ranked = rank_games(snapshot.get("games", []))
    out_name = in_name[:-3] + ".out"
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, out_name), "w", encoding="utf-8") as handle:
        handle.write(json.dumps({"ranked": ranked}, separators=(",", ":")) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
