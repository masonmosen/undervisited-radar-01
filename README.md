# Undervisited Radar

Rank the Roblox games most likely to pass 100,000 total visits within 30
days — using only the snapshot in front of us, with no network and no
third-party packages.

## How it works

For every game under 25,000 total visits, the program compares two daily
growth rates:

- **Observed rate (`r_use`).** The daily visit series is first winsorized:
  each day is capped at 3× the median of the nonzero days, so a single
  freak day cannot drive the whole estimate. A least-squares line is then
  fitted to log daily visits on the nonzero days, and its slope is shrunk
  toward zero by `n / (n + 9)`, where `n` is the number of nonzero days.
  A launch with two days of history keeps under a fifth of its raw slope;
  a full 14-day history keeps 60%.
- **Required rate (`r_need`).** Starting from the recent daily level (the
  last winsorized day, or the mean of the nonzero days when the last day
  is zero), how fast would daily visits have to grow, geometrically, for
  the game's total to reach 100,000 within 30 days? Solved by bisection.

The core score is the **margin**, `r_use - r_need`: how much faster a game
is already growing than it needs to. Three small bonuses are added — a
high favorites-to-visits share, a long average session, and a clean
log-linear fit — and two penalties subtracted: one for a one-day spike
that has already faded (peak not on the last day, over 3× the pre-peak
median, last day down to at most 70% of the peak; penalty `0.08 ·
log(peak / baseline) · decay`), and a flat penalty for games released
more than 60 days ago.

## How many games to list

The week the whole platform is having is read off the median growth of
all eligible games (raw, unshrunk slope, so the call does not move when
the per-game shrinkage is retuned):

| Platform median | Week type | Picks, at most |
| --- | --- | --- |
| ≥ 0.020 | viral | 10 |
| ≥ −0.002 | normal | 7 |
| otherwise | quiet | 3 |

A week where nothing breaks out is weaker still: if at least two of the
three platform medians (shrunk rate, raw rate, recent-vs-early log ratio)
sit far below quiet-week levels, the program outputs an empty list.
Listing games in a dead week scores 0, so saying nothing is the right
call.

Only games scoring at least −0.02 make the list, and ties are broken by
game id, so the output is fully deterministic.

## Running it

```sh
python3.13 main.py
```

The program reads the single `.in` file in the input directory and
writes `<id>.out` with `{"ranked": [...]}` to the output directory.
Directories come from `MAKEFUN_INPUT_DIR` / `MAKEFUN_OUTPUT_DIR` when
set, otherwise `/input` and `/output`. Python 3.13, standard library
only, about 0.1 s per snapshot.

## Measured on the practice snapshots

Scored with the kit checker (bar 0.4 on the practice weeks, 1.0 on the
sponsor example):

| Case | Score | Case | Score | Case | Score |
| --- | --- | --- | --- | --- | --- |
| ex1 | 1.0000 | p05 | 0.4483 | p09 | 0.7670 |
| p01 | 0.2961 | p06 | 0.6891 | p10 | 1.0000 |
| p02 | 0.4693 | p07 | 0.6500 | p11 | 1.0000 |
| p03 | 0.7654 | p08 | 0.8701 | p12 | 1.0000 |
| p04 | 0.5546 | | | | |

Total **9.51 / 13**, 12 of 13 cases passing (92 / 100 dev points). The
one miss, p01, is a quiet week whose second breakout was flat at the
snapshot (ranked 48th by every parameter setting tried) — the kind of
late riser nothing in the snapshot shows. Leave-one-out cross-validation
over the same grid holds 12 of 13 passes (total 9.36), and synthetic
quiet / viral / nothing-broke-out weeks built from the rules score 0.72,
1.00 and 1.00.

## License

MIT — see `LICENSE`.
