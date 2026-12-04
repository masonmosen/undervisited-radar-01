# Undervisited Radar

Rank the next Roblox breakout — a [make.fun](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4) bounty entry.

`main.py` (Python 3.13, standard library only) reads one snapshot from
`/input/<id>.in` and writes `{"ranked": [...]}` to `/output/<id>.out`:
the eligible games (under 25,000 visits) most likely to pass 100,000
visits within the 30 days after the snapshot, likeliest first, at most 10.

## How it works

A logistic scorer fitted on the kit's 12 labelled practice snapshots
(2,325 eligible games, 68 breakouts). Each game gets 16 features:
second-half vs first-half growth, relative linear slope (whole window,
peak-day-removed, and last-7-days), recent level vs the daily visits
still needed to reach 100,000, favorites/visits, session length, age
(no practice breakout was 60+ days old), an anti-spike term (last-3-day
mean vs the window peak), acceleration, launch coverage, a damped
exponential 30-day projection, and a "latent" flag for flat games with
high favorites and long sessions.

The week type is inferred from the whole platform: the median growth
across eligible games caps the list at 10 (viral), 6 (normal) or 4
(quiet) picks. A no-breakout gate returns `[]` only when three platform
signals agree the week is dead (median eligible growth < 1.02,
whole-platform drift < 1.09, established games drifting down).

## Local results (practice set, bar 0.4)

| case | type | score |
| ---- | ---- | ----- |
| p01 | quiet | 0.168 |
| p02 | quiet | 0.195 |
| p03 | quiet | 0.637 |
| p04 | normal | 0.433 |
| p05 | normal | 0.454 |
| p06 | normal | 0.510 |
| p07 | viral | 0.237 |
| p08 | viral | 0.753 |
| p09 | viral | 0.571 |
| p10 | none | 1.000 |
| p11 | none | 1.000 |
| p12 | none | 1.000 |

9 of 12 practice cases pass at bar 0.4 (72 of 96 points), plus ex1
passes at 1.0. Leave-one-case-out validation gives the same 72 points,
so the fit is not just memorizing one week.

## Run

```sh
python3 main.py   # reads /input/*.in, writes /output/*.out
```
