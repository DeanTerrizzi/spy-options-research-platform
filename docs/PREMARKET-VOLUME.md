# Volume before the open and the size of the day

The owner, 2026-11-17: "is there any way maybe we can use volume during the overnight and premarket
to somehow determine if a day is going to be bigger than usual or not?"

This is the plan, written and committed before any of it was tested. The research is
`src/spy0dte/premarket_volume.py`. It only measures: nothing here trades.

## What's known already

- docs/DAY-TYPES.md measured SPY's pre-market volume (4:00 to 9:30) against the days before for how
  big a day is: AUC 0.585 on 2023-2024, within luck. Its size models used it among many facts and
  were checked on 2025 to 2026-11-04.
- The 9:45 big-day flag (docs/BIG-DAYS.md) uses volume after the open (`volume_so_far`, left out
  live) but nothing from before it. surprise_days.py had no volume from before the open either.
- Overnight futures volume has never been measured: tastytrade keeps only the last 8,000 candles of
  a kind, and the nightly keeping of every minute (night_watch.py) began on 2026-11-17.

## What it asks

By 9:45, does how much traded before the open tell (a) a day whose rest is bigger than usual (the
flag's own target: SPY's range from 9:45 to the close above the 70th percentile of the 250 days
before, `big_days._big`) and (b) a day the straddle pays (`pays`, `runs`: surprise_days.py's, at
9:45)? And (c) does it add anything to the flag?

## The facts (family V), fixed before any was looked at

From Alpaca's minutes as traded (every exchange), each against its mean over the same window on the
20 trading days before (a ratio: 1 is usual):

- `V_pre`: SPY's volume 4:00 to 9:29 AM.
- `V_pre_early`, `V_pre_late`: the same, 4:00 to 7:59 and 8:00 to 9:29.
- `V_pre_range`: SPY's high less low from 4:00 to 9:29 against its usual the same way, and
  `V_pre_per_range`: `V_pre` over `V_pre_range` (much trading without much movement, or the reverse).
- `V_after`: SPY's volume the evening before, 4:00 to 7:59 PM.
- `V_qqq_pre`: QQQ's volume 4:00 to 9:29.
- `V_abroad_pre`: the mean of the twelve country funds' own ratios (foreign_markets.py's `FUNDS`,
  4:00 to 9:29).

8 facts. The first 15 minutes of the session aren't here: they're the flag's `volume_so_far`.

## How it's judged

- **(a) and (b), one fact at a time:** surprise_days.py's walk (`walk_scores`) against each of `big`,
  `pays` and `runs` (24 tries), judged at the bar for every try so far (surprise_days' 1,788, foreign
  markets' 98, and these 26: 1,912). A finalist's AUC has its cautious end above 0.5, both halves
  above 0.5, and for `pays` and `runs` the VIX-priced versions agree (AUC above 0.5).
- **(c), added to the flag** (2 tries): the flag's own walk-forward forecast (`big_days.forecast`,
  boosted, its live facts) against the same with the 8 V facts added, on the same days. It adds if
  the AUC's gain over the flag, by a paired bootstrap of days, has its cautious end above 0 at the
  bar, and is above 0 in both halves; and the flagged fifth's straddle and the bot's money do no
  worse than the flag's own flagged fifth (described).

## The days

- **Exploring:** 2020-01-02 to 2024-12-31.
- **(a) and (b)'s check:** once, 2025-01-02 to 2026-09-25, finalists only, frozen as in
  docs/FOREIGN-MARKETS.md (the recorded days from 2026-09-28 on left out), passing by the same rule:
  AUC's cautious end above 0.5 at one-sided 5% over the number of finalists, both halves above 0.5,
  and the flagged fifth's straddle beating as many random check days' (p under 5% over the finalists)
  for `pays` and `runs`; for `big`, the flagged fifth's share of big days above as many random days'.
  `check` refuses to run twice. Every fact is described there afterwards, apart.
- **(c)** is a rule built on the flag, whose years are spent (docs/BIG-DAYS.md): it's described on
  2025 to 2026-09-25 and, if it adds on the exploring years, judged only on days to come, at 40
  flagged days.
- **Overnight futures volume:** described on the recorded nights (S&P and Nasdaq futures by the half
  hour from 2026-09-24, the overnight's volume against the nights before), beside whether each day
  was big and paid; judged only on days to come, from data/futures/.

## What it found (2026-11-17)

**Volume before the open tells a bigger day, and it held on unseen days.** On 2020-2024, five of the
8 facts told the days whose rest was big at the bar for 1,912 tries: SPY's volume 4:00 to 9:29
against usual (AUC 0.657, cautious end 0.569, halves 0.642 and 0.672), its early and late parts (0.650,
0.646), its pre-market range (0.652) and QQQ's volume (0.640). The evening before (0.527), the
funds abroad (0.571) and volume against the range (0.547) didn't pass.

**The check** (once, 431 days, 2025-01-02 to 2026-09-25) passed all five for `big`: AUC 0.656 to
0.680, both halves above 0.6, and on the fifth of days with the most of each, 48% to 56% were big
against 30% of all days (p under 0.001 against as many random days).

**But it tells nothing the options and the flag don't.**
- For the days the straddle pays or SPY runs further than it priced, every fact was a coin flip on
  both stretches (AUC 0.46 to 0.54): a busy morning is priced.
- Added to the 9:45 flag, it took the flag's AUC from 0.740 to 0.735 on 2020-2024 (the gain's
  cautious end -0.056, both halves below 0), and from 0.784 to 0.776 described on 2025-26; the
  flagged fifth was big 63% of the time without it and 59% with it (73% and 69% on 2025-26).

So pre-market volume is a fair early sign of a bigger day, at 9:30 instead of 9:45, and a worse one
than the flag. It isn't a way to the days that pay. (It's counted from every exchange, Alpaca's;
the bot's own feed counts about half, so a live version would set its own against its own usual.)

**The recorded nights** (hindsight, 31 nights with S&P futures' half hours): the overnight volume of
S&P futures against the nights before was 1.06 before days that paid and 0.92 before the rest, 1.08
and 0.94 for big days; but the busiest nights (11/4 1.94, 11/6 1.55, 11/3 1.50) came before days that
went nowhere, and 11/5 had 0.97. Judged on days to come, from data/futures/.

