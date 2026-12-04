# Undervisited Radar -- rank the next Roblox breakout.
#
# Reads one snapshot (JSON) from the input directory and writes a ranked
# list of at most 10 eligible game ids (visits < 25,000) to the output
# directory.  Standard library only, fully deterministic.
#
# Method
# ------
# A game breaks out when its visits reach 100,000 within 30 days after the
# snapshot.  No game is anywhere near that pace today (the fastest recent
# pace in the practice data is still under half of what is needed), so a
# breakout is a bet on sustained acceleration, not on current volume.
#
# For each eligible game we estimate two numbers, from a winsorized
# daily series (each day capped at 3x the median nonzero day, so one
# freak day cannot fake a climb):
#
#   r_use   -- its daily log-growth rate, from a least-squares fit of
#              log(daily_visits + 1) against day over the days with
#              nonzero visits.  The estimate is shrunk toward zero by
#              nz / (nz + 3), where nz is the number of nonzero days, so a
#              three-day-old launch does not outrank a two-week steady
#              climber on the strength of three noisy points.
#   r_need  -- the daily log-growth rate the game *would need*, starting
#              from its recent level, for its visits to reach 100,000 in
#              30 days (geometric growth, solved by bisection).
#
# The core score is the margin r_use - r_need: how much faster the game is
# already growing than it must grow.  Three staying-power signals adjust
# it, because a spike that fades is worth less than steady growth:
#
#   + favorites share (log ratio against a 5% baseline),
#   + average session length (capped at 25 minutes),
#   + the R^2 of the log-linear fit (a clean exponential climb scores
#     above a jagged one),
#   + a spike penalty (recent 3-day mean vs the window peak),
#   - a fading-spike penalty (a peak day in the past that towers over
#     its own baseline while the latest day has already decayed),
#   - an age penalty for games older than 60 days (no practice breakout
#     is older than 59 days; old games almost never re-accelerate).
#
# Week type is inferred from the whole platform, since the snapshot never
# says it: the median second-half / first-half growth of eligible games,
# and the same median over established (>= 25,000 visits) games.  A viral
# week drifts up everywhere, a quiet week drifts down, and a week where
# nothing broke out is slower and weaker still.  The medians set both the
# list size (viral 10, normal 7, quiet 3) and the empty-list gate: when
# both medians sit well below quiet-week levels, nothing is likely to
# break out, and the program answers with an empty list rather than
# spending picks that can only score zero.
#
# I/O
# ---
# Input and output directories come from MAKEFUN_INPUT_DIR and
# MAKEFUN_OUTPUT_DIR, falling back to /input and /output.  The program
# reads the single *.in file in the input directory and writes
# <id>.out (same stem) in the output directory.

import json
import math
import os
import statistics
import sys

TARGET = 100000
ELIGIBLE_MAX = 25000
HORIZON_DAYS = 30

# Week-type medians (second-half / first-half daily growth).
GATE_MED_ELIGIBLE = 1.02   # below this, and old games below 0.89: no breakouts
GATE_MED_OLD = 0.89
VIRAL_MED = 1.40           # at or above: viral week, list 10
NORMAL_MED = 1.08          # at or above: normal week, list 7; else quiet, list 3
LIST_VIRAL = 10
LIST_NORMAL = 7
LIST_QUIET = 3

# Score weights (fitted on the 12 public practice snapshots).
SHRINK_K = 3.0             # evidence shrinkage for the growth-rate estimate
LEVEL_LAST3_W = 0.5        # recent level = w * last3 + (1 - w) * last7
W_FAV = 0.02               # log favorites-share bonus
W_SESS = 0.002             # per-minute session bonus (capped at 25 min)
W_R2 = 0.10                # log-fit consistency bonus
W_SPIKE = 0.10             # recent-mean / peak bonus
W_FADE = 0.08              # fading one-day-spike penalty (see score_game)
W_AGE = 0.20               # log age penalty above 60 days
MIN_SCORE = -0.10          # picks must score above this


def median(values):
    return statistics.median(values) if values else 0.0


def log_slope_nonzero(daily):
    """Least-squares slope of log(v + 1) vs day, over nonzero days only.

    Returns 0.0 when fewer than two days have visits: a single day of
    history carries no growth information.
    """
    pts = [(i, math.log(v + 1.0)) for i, v in enumerate(daily) if v > 0]
    n = len(pts)
    if n < 2:
        return 0.0
    sx = sum(p[0] for p in pts)
    sy = sum(p[1] for p in pts)
    sxx = sum(p[0] * p[0] for p in pts)
    sxy = sum(p[0] * p[1] for p in pts)
    den = n * sxx - sx * sx
    if den == 0:
        return 0.0
    return (n * sxy - sx * sy) / den


def log_fit_r2(daily):
    """R^2 of the log-linear fit over nonzero days (0 when undefined)."""
    pts = [(i, math.log(v + 1.0)) for i, v in enumerate(daily) if v > 0]
    if len(pts) < 3:
        return 0.0
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    mx = sum(xs) / len(xs)
    my = sum(ys) / len(ys)
    sxy = sum((x - mx) * (y - my) for x, y in pts)
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx == 0 or syy == 0:
        return 0.0
    return (sxy * sxy) / (sxx * syy)


def needed_rate(level, gap):
    """Daily log-growth rate r with level * (e^(30r) - 1) / r == gap.

    Bisection on r in [-0.04, 0.60].  A level already covering the gap in
    30 flat days needs a negative rate; a zero level can never get there.
    """
    if level <= 0:
        return 0.60
    if level * HORIZON_DAYS >= gap:
        return -0.05
    lo, hi = -0.04, 0.60
    for _ in range(30):
        mid = (lo + hi) / 2.0
        if abs(mid) < 1e-9:
            total = level * HORIZON_DAYS
        else:
            total = level * (math.exp(HORIZON_DAYS * mid) - 1.0) / mid
        if total < gap:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def half_growth(game):
    """(second-half daily sum + 1) / (first-half daily sum + 1)."""
    daily = game["daily_visits"]
    h = len(daily) // 2
    return (sum(daily[h:]) + 1.0) / (sum(daily[:h]) + 1.0)


def week_medians(games):
    eligible = [g for g in games if g["visits"] < ELIGIBLE_MAX]
    old = [g for g in games if g["visits"] >= ELIGIBLE_MAX]
    return median([half_growth(g) for g in eligible]), median([half_growth(g) for g in old])


def winsorized(daily, cap_mult=3.0):
    """Daily visits with single-day outliers capped.

    A one-day spike (a game featured for a day, then fading) inflates
    both the log-growth slope and the recent level, so the raw series
    makes a fading spike look like sustained acceleration.  Capping
    each day at cap_mult times the median nonzero day keeps a genuine
    exponential climb (whose recent days sit near the cap) almost
    intact while cutting a lone spike day down to size.
    """
    nonzero = [v for v in daily if v > 0]
    if not nonzero:
        return list(daily)
    cap = cap_mult * median(nonzero)
    return [v if v <= cap else cap for v in daily]


def score_game(game):
    """Margin over the growth rate the game needs, plus staying power."""
    daily = winsorized(game["daily_visits"])
    n = len(daily)
    last3 = sum(daily[-3:]) / 3.0
    last7 = sum(daily[-7:]) / 7.0 if n >= 7 else sum(daily) / float(n)
    level = LEVEL_LAST3_W * last3 + (1.0 - LEVEL_LAST3_W) * last7

    nz = sum(1 for v in daily if v > 0)
    raw_rate = log_slope_nonzero(daily)
    rate = raw_rate * (nz / (nz + SHRINK_K))

    need = needed_rate(level, TARGET - game["visits"])
    score = rate - need

    fav_share = game["favorites"] / max(1, game["visits"])
    score += W_FAV * math.log(max(0.005, min(0.30, fav_share)) / 0.05)
    score += W_SESS * min(25.0, game["avg_session_min"])
    score += W_R2 * log_fit_r2(daily)

    peak = max(daily) if daily else 0
    spike = (last3 / peak) if peak > 0 else 1.0
    score += W_SPIKE * (spike - 0.7)

    # Fading-spike penalty: when the peak day sits in the past, towers
    # over the days before it, and the latest day has already fallen
    # well below it, the game is a one-day feature fading out, not a
    # climb.  The penalty grows with how far the peak stands above its
    # own baseline and with how far the last day has decayed from it.
    raw = game["daily_visits"]
    pk = max(raw) if raw else 0
    if pk > 0:
        pk_i = raw.index(pk)
        before = [v for v in raw[:pk_i] if v > 0]
        base = median(before) if before else 0.0
        if pk_i < len(raw) - 1 and base > 0 and pk > 3 * base:
            decay = raw[-1] / pk
            score -= W_FADE * math.log(pk / base) * max(0.0, 0.8 - decay)

    age = game["days_since_release"]
    if age > 60:
        score -= W_AGE * math.log(age / 60.0)
    return score


def rank_games(snapshot):
    games = snapshot["games"]
    med_eligible, med_old = week_medians(games)

    # Nothing-breaks-out gate: both platform medians far below quiet-week
    # levels.  An empty list is the only answer that scores on such a week.
    if med_eligible < GATE_MED_ELIGIBLE and med_old < GATE_MED_OLD:
        return []

    if med_eligible >= VIRAL_MED:
        limit = LIST_VIRAL
    elif med_eligible >= NORMAL_MED:
        limit = LIST_NORMAL
    else:
        limit = LIST_QUIET

    scored = []
    for game in games:
        if game["visits"] >= ELIGIBLE_MAX:
            continue
        scored.append((score_game(game), game["id"]))
    # Highest score first; id breaks ties so the order is deterministic.
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [gid for s, gid in scored[:limit] if s > MIN_SCORE]


def main():
    in_dir = os.environ.get("MAKEFUN_INPUT_DIR") or "/input"
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR") or "/output"

    in_files = sorted(f for f in os.listdir(in_dir) if f.endswith(".in"))
    if not in_files:
        return 1
    in_name = in_files[0]
    in_path = os.path.join(in_dir, in_name)
    with open(in_path, "r", encoding="utf-8") as fh:
        snapshot = json.load(fh)

    ranked = rank_games(snapshot)

    stem = in_name[:-3] if in_name.endswith(".in") else in_name
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, stem + ".out")
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({"ranked": ranked}, ensure_ascii=True) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
