#!/usr/bin/env python3
"""Undervisited Radar: rank the next Roblox breakout.

Reads one snapshot from /input/<id>.in and writes {"ranked": [...]} to
/output/<id>.out.  Pure standard library, deterministic, no network.

Method
------
A logistic scorer fitted on the kit's 12 labelled practice snapshots
(2,325 eligible games, 68 breakouts).  Each eligible game (visits < 25,000)
gets 16 features:

  0  log growth of second-half daily mean over first-half daily mean
  1  relative linear slope of daily visits over the window
  2  log of second-half mean relative to the daily visits still needed
     to reach 100,000 in 30 days
  3  log level of recent daily visits
  4  favorites / visits
  5  average session length (scaled)
  6  log days since release
  7  1 if released 60+ days ago (no practice breakout was that old)
  8  last-3-day mean relative to the window peak (anti-spike)
  9  log acceleration of the last 3 days over the middle days
 10  share of days with any visits (new launches have few)
 11  relative slope with the single peak day removed (robust slope)
 12  relative slope over the last 7 days only
 13  age of the window peak, as a share of the window
 14  log of projected 30-day visits (damped exponential extrapolation
     of the recent level at the halves-implied daily growth rate)
     relative to the visits still needed to reach 100,000
 15  1 for a "latent" game: flat trend but high favorites, long sessions
     and a real recent level (a few practice breakouts were flat at the
     snapshot and only started rising afterwards)

Week gate and list length: the snapshot's week type is inferred from the
whole platform, not from any single game.  The median growth across
eligible games separates the week types in the practice set (viral
~1.5, normal ~1.1-1.4, quiet ~1.0-1.1, no-breakout ~0.94-1.01), so the
list is capped at 10 / 6 / 4 picks for viral / normal / quiet weeks.
A no-breakout gate outputs [] only when all three platform signals
agree the week is dead: median eligible growth under 1.08, whole-platform
last-half / first-half drift under 1.09, and established games
(visits >= 25,000) drifting down (under 1.0).  In the practice set this
gates exactly the three no-breakout weeks and no other week.  Picks
below a score of 0.02 are dropped, since extra wrong picks dilute the
rank-weighted score.
"""

import json
import math
import os

# Logistic weights fitted on the 12 practice snapshots (see module docstring).
MU = [0.812872, 0.081997, -3.329151, 4.624823, 0.052467, 0.694935,
      3.572775, 0.375054, 0.640609, 0.516667, 0.852258, 0.078524,
      0.079623, 0.3902, -1.511106, 0.029677]
SD = [1.326641, 0.135576, 1.37688, 1.50224, 0.029847, 0.387407,
      1.581743, 0.484137, 0.217632, 1.296379, 0.287697, 0.140287,
      0.190414, 0.336585, 2.792402, 0.169696]
W = [-0.667167, 1.200934, 0.196814, 0.22223, 0.376954, 0.220699,
     -0.285819, -1.481267, 0.962339, -0.429676, 0.420121, -0.849215,
     0.663947, -0.589221, 1.235763, 0.121061]
BIAS = -6.310384

MIN_SCORE = 0.02


def _clip(x, lo, hi):
    return lo if x < lo else hi if x > hi else x


def _rel_slope(days):
    """Slope of a least-squares line through `days`, divided by its mean."""
    n = len(days)
    if n < 2:
        return 0.0
    mean = sum(days) / n
    mid = (n - 1) / 2.0
    denom = sum((x - mid) ** 2 for x in range(n))
    if denom == 0 or mean <= 0:
        return 0.0
    return sum((x - mid) * (y - mean) for x, y in enumerate(days)) / denom / mean


def features(game):
    d = game["daily_visits"]
    n = len(d)
    h1 = n // 2
    h2 = n - h1
    first_mean = sum(d[:h1]) / max(1, h1)
    recent_mean = sum(d[-h2:]) / max(1, h2)
    last3_mean = sum(d[-3:]) / 3.0
    mean = sum(d) / n
    visits = game["visits"]
    fav = game["favorites"] / max(1, visits)
    sess = game["avg_session_min"]
    age = game["days_since_release"]

    growth = recent_mean / max(1.0, first_mean)
    need_per_day = (100000 - visits) / 30.0
    mid_span = max(1, h2 // 2)
    mid_mean = sum(d[h1:h1 + mid_span]) / max(1, mid_span)
    accel = last3_mean / max(1.0, mid_mean)
    peak = max(d)
    peak_idx = d.index(peak)

    # Robust slope: drop the single peak day so one spike cannot fake a trend.
    rest = [y for k, y in enumerate(d) if k != peak_idx]
    robust = _rel_slope(rest)

    # Slope over the last 7 days only.
    tail = d[-7:]
    tail_slope = _rel_slope(tail)

    # Damped exponential projection of the next 30 days.
    daily_growth = _clip(growth ** (1.0 / 7.0) - 1.0, 0.0, 0.25)
    projected = 0.0
    level = recent_mean
    for _ in range(30):
        level *= 1.0 + daily_growth
        projected += level
    proj_ratio = projected / max(1.0, 100000 - visits)

    latent = 1.0 if (0.8 < growth < 1.4 and fav >= 0.06 and sess >= 15
                     and recent_mean >= 60 and age < 60) else 0.0

    return [
        math.log(min(growth, 30.0)),
        _clip(_rel_slope(d), -0.2, 0.5),
        math.log(_clip(recent_mean / max(1.0, need_per_day), 0.005, 3.0)),
        math.log1p(recent_mean),
        fav,
        sess / 20.0,
        math.log(max(1, age)),
        1.0 if age >= 60 else 0.0,
        last3_mean / max(1.0, peak),
        math.log(min(accel, 30.0)),
        sum(1 for x in d if x > 0) / n,
        _clip(robust, -0.2, 0.5),
        _clip(tail_slope, -0.2, 0.5),
        min(n - 1 - peak_idx, 14) / 14.0,
        math.log(_clip(proj_ratio, 0.01, 100.0)),
        latent,
    ]


def score_game(game):
    feats = features(game)
    z = BIAS
    for w, mu, sd, x in zip(W, MU, SD, feats):
        z += w * (x - mu) / sd
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def _median(values):
    vals = sorted(values)
    m = len(vals)
    if m == 0:
        return 0.0
    if m % 2:
        return vals[m // 2]
    return (vals[m // 2 - 1] + vals[m // 2]) / 2.0


def _drift(games):
    """Last-half total daily visits over first-half total, for a group."""
    if not games:
        return 1.0
    n = len(games[0]["daily_visits"])
    h1 = n // 2
    first = sum(sum(g["daily_visits"][:h1]) for g in games)
    last = sum(sum(g["daily_visits"][h1:]) for g in games)
    return last / max(1, first)


def rank_snapshot(snapshot):
    games = snapshot["games"]
    eligible = [g for g in games if g["visits"] < 25000]
    if not eligible:
        return []

    growths = []
    scored = []
    for g in eligible:
        d = g["daily_visits"]
        h1 = len(d) // 2
        first_mean = sum(d[:h1]) / max(1, h1)
        recent_mean = sum(d[h1:]) / max(1, len(d) - h1)
        growths.append(min(recent_mean / max(1.0, first_mean), 30.0))
        scored.append((score_game(g), str(g["id"])))
    med_growth = _median(growths)

    # No-breakout gate: all three platform signals must agree the week is dead.
    # The median-growth bar is set at 1.08, not at the practice gap (1.01-1.03):
    # in the practice set quiet weeks are separated from no-breakout weeks
    # much more clearly by whole-platform drift (1.12+ vs 0.98-1.06) and by
    # established games drifting down, so the drift terms do the work and
    # the median term only needs to rule out normal/viral weeks.
    established = [g for g in games if g["visits"] >= 25000]
    if (med_growth < 1.08 and _drift(games) < 1.09
            and _drift(established) < 1.0):
        return []

    if med_growth >= 1.4:
        cap = 10
    elif med_growth >= 1.12:
        cap = 6
    else:
        cap = 4

    scored.sort(key=lambda item: (-item[0], item[1]))
    return [gid for p, gid in scored if p >= MIN_SCORE][:cap]


def main():
    # The grader mounts the case at /input and /output in its sandbox; on
    # the local process driver the same mounts arrive as environment
    # variables (MAKEFUN_INPUT_DIR / MAKEFUN_OUTPUT_DIR), so read those
    # first and fall back to the container paths.
    in_dir = (os.environ.get("MAKEFUN_INPUT_DIR")
              or os.environ.get("RADAR_INPUT", "/input"))
    out_dir = (os.environ.get("MAKEFUN_OUTPUT_DIR")
               or os.environ.get("RADAR_OUTPUT", "/output"))
    os.makedirs(out_dir, exist_ok=True)
    names = sorted(f for f in os.listdir(in_dir) if f.endswith(".in"))
    for name in names:
        with open(os.path.join(in_dir, name), "r", encoding="utf-8") as fh:
            snapshot = json.load(fh)
        ranked = rank_snapshot(snapshot)
        out_name = name[:-3] + ".out"
        with open(os.path.join(out_dir, out_name), "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"ranked": ranked}) + "\n")


if __name__ == "__main__":
    main()
