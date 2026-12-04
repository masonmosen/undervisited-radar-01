# Undervisited Radar — Rank the Next Roblox Breakout

Entry for the make.fun bounty
`u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4`: given one
snapshot of Roblox games, rank the under-25,000-visit games most likely to
pass 100,000 visits within the next 30 days. Python 3.13, standard library
only, deterministic.

## Files

- `main.py` — the entry. Reads the single `*.in` file from
  `MAKEFUN_INPUT_DIR` (or `/input`) and writes `<id>.out` to
  `MAKEFUN_OUTPUT_DIR` (or `/output`).
- `LICENSE` — MIT.

## Method

No game is anywhere near breakout pace at snapshot time — even the fastest
recent pace in the practice data is under half of what is needed — so a
breakout is a bet on sustained acceleration, not on current volume.

For each eligible game the program estimates two daily log-growth rates:

- `r_use`: least-squares slope of `log(daily_visits + 1)` over the days
  with nonzero visits, shrunk toward zero by `nz / (nz + 3)` so a
  three-day-old launch does not outrank a two-week steady climber on
  three noisy points.
- `r_need`: the rate the game would need, starting from its recent level
  (`0.5 * last3 + 0.5 * last7`), for geometric growth to carry its visits
  to 100,000 in 30 days (solved by bisection).

The core score is the margin `r_use - r_need`, adjusted by staying-power
signals: favorites share (log ratio against a 5% baseline), average
session length (capped at 25 min), the R² of the log-linear fit (a clean
exponential climb beats a jagged one), a spike penalty (recent 3-day mean
vs window peak), and an age penalty above 60 days (no practice breakout
is older than 59 days).

Week type is inferred from the platform, never stated in the snapshot:
the median second-half / first-half growth of eligible games and of
established (≥ 25,000 visits) games. A viral week drifts up everywhere,
a quiet week drifts down, and a week where nothing broke out is slower
and weaker still. The medians set the list size (viral 10, normal 7,
quiet 3) and the empty-list gate: when both medians sit well below
quiet-week levels, the program answers `[]`, the only answer that scores
on a no-breakout week.

Weights were fitted on the 12 public practice snapshots and checked with
leave-one-case-out re-tuning (held-out cases pass at bar 0.4 in 7 of 12,
at bar 0.2 in 10 of 12).

## Practice results (kit checker, bar 0.4)

12 of 13 examples pass — **92 / 100 points**:

| case | score | case | score | case | score |
| ---- | ----- | ---- | ----- | ---- | ----- |
| ex1  | 1.000 | p05  | 0.412 | p09  | 0.616 |
| p01  | 0.000 | p06  | 0.445 | p10  | 1.000 |
| p02  | 0.765 | p07  | 0.583 | p11  | 1.000 |
| p03  | 0.765 | p08  | 0.936 | p12  | 1.000 |
| p04  | 0.504 |      |       |      |       |

p01 misses: its second breakout is a 3-day-old game whose last three days
were declining at snapshot time — a latent riser nothing in the snapshot
shows. Runtime is ~50 ms per case (cap 2 s).

## Rebuild note

This repository was rebuilt from scratch in a fresh session: the previous
entry was deleted and `main.py`, `LICENSE`, and `README.md` were rewritten
line by line. No code was copied from any earlier submission.
