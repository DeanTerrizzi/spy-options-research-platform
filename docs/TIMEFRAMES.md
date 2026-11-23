# Patterns on every timeframe

Asked on 2026-11-23 by the owner: "do research on every single time frame, could be from 1 minute
charts to monthly charts and yearly charts ... patterns that we can flag and help our strategies or
information". The first part is the Today page's Every timeframe card (`timeframes.py`). It
describes how the next bar went after each pattern and judges nothing. This is the second part,
the judgment.

This plan was written and committed before any of its numbers were worked out.

## What's tested

**The patterns** are the card's eleven, unchanged (`timeframes.flags_of`), each read from its
bar and the bars before only:
- inside bar, outside bar, NR7;
- three or more closes in a row up, or down;
- a close at the highest, or the lowest, of the last 20;
- RSI(14) at 70 or over, or 30 or under;
- an up trend or a down trend (the close against its 20- and 50-bar averages).

**The timeframes:**
- 1, 5 and 15 minutes, an hour, and a day, from SPY's regular-hours minutes since 2016. Intraday
  bars start at 9:30 each session.
- Weeks and months, from the S&P 500's daily closes since 1975 (Cboe's), each bar's open, high and
  low being those of its closes.
- Years have 51 bars, too few to judge: they're described only.
- Shiller's monthly prices go back to 1871 but aren't used. They're each month's average price,
  not its last, and an average makes the next month look like the last one's continuation by
  construction.

## The two questions

**1. Does a pattern tell its own timeframe's next bar?** After a flagged bar, does the next bar
move differently, on average and in percent, from the next bar after any other bar? Intraday, the
next bar is in the same session. That's 11 patterns × 7 timeframes = 77 tests.

The difference is set against its standard error. Bars of one session are counted together, as
one cluster, because they're alike. Daily, weekly and monthly bars are each their own cluster.

**2. Does a pattern on a day, a week or a month, known before the open, tell how the session
goes?** For each session from 9:45 to 3:45:
- its *size*: the range, against the middle of the 20 sessions before, logged;
- its *straightness*: SPY's net move over the distance it travelled minute by minute. This
  decides the bot's day: the choppiest fifth of days since 2023 was green 1 day in 100, the
  straightest fifth 91 (docs/SIT-OUT.md).

The facts are each pattern on the last finished day, week and month before the session (the week
and month from SPY's own closes, as of the close before). Flagged sessions are set against the
rest, each session its own cluster. That's 11 patterns × 3 timeframes × 2 targets = 66 tests.

Together that's 143 tests.

## Explore, then check once

- SPY's timeframes explore on 2016 to 2020 and are checked on 2021 to 2026-11-20.
- The S&P 500's weeks and months explore on 1975 to 2000 and are checked on 2001 to 2026.

A test is a finalist only if its explore p is under 0.05 / 143. Only finalists go to the check,
which runs once (`--check`, refused once run). A finalist passes if the check's p is also under
0.05 / 143 and it leans the same way.

The checking years have been used by other studies for nearby questions: the day types used
facts like an inside day, NR7 and the 20- and 50-day averages, and the indicator searches used
RSI and streaks in trading rules. So a pass here is evidence, not a rule. Anything that passes
gets a forward record on days to come before it informs a strategy, and nothing changes how the
bot trades on this study alone.

## Not in this round

Whether the strategies' own trades do better when a pattern agrees with them. The real-price
replay keeps each trade's result, not whether it was a call or a put, so this needs the entries'
directions first. It's a later round with its own plan.
