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

## Explored (2026-11-23)

Of the 143 tests, 18 were finalists on the exploring years (p under 0.05 / 143):

- **Five tell their own timeframe's next bar, all at 1 and 5 minutes, and all the same way:**
  after closes in a row, a new 20-bar low or RSI under 30, the next bar leans back. A 1-minute
  down streak was followed by +0.0012% on average. That's under a cent on SPY, and part of it is
  the bid and ask taking turns at the minute's last trade. Nothing on an hour, a day, a week or a
  month told the next bar.
- **Thirteen tell how big the session runs, none how straight.** The day before matters most. The
  sessions after these days ran smaller, as logged ranges against the usual:
  - after an NR7 day: −0.22;
  - after three or more higher closes: −0.20;
  - after a close at the highest of 20 days: −0.24;
  - after an up trend: −0.13.

  The sessions after these days ran bigger:
  - after three or more lower closes: +0.45;
  - after a close at the lowest of 20 days: +0.58;
  - after RSI under 30: +0.85.

  Some weekly and monthly patterns came out too.
- **None of the 33 patterns known before the open told how straight the session runs.** That's
  the one that decides the bot's day.

**Made stricter after the explore**, which the rules allow only that way:
- **The flaw.** The plan counted each session alone. But a session's size is like its
  neighbors', and a week's or month's pattern covers every session in it, so that count
  understates the doubt.
- **The fix.** A question-2 finalist must also pass with each month's sessions counted together,
  at the same bar.
- **Too few to judge.** Any comparison with fewer than 10 separate clusters on either side counts
  as too few.

With that count, five finalists stay under the bar on the exploring years: all the day-before
patterns above except RSI under 30 (too few months) and the up trend.

## The check (2026-11-23): 7 of 18 passed

Run once on the checking years (SPY 2021 to 2026-11-20, the S&P 500 2001 to 2026):

| Pattern | The session after it, logged range against the usual | Explored | Checked | Passed |
|---|---|---|---|---|
| NR7 the day before | smaller | −0.22 | −0.23 | yes |
| 3+ higher closes the day before | smaller | −0.20 | −0.25 | yes |
| A 20-day high the day before | smaller | −0.24 | −0.32 | yes |
| An up trend the day before | smaller | −0.13 | −0.17 | yes |
| 3+ lower closes the day before | bigger | +0.45 | +0.30 | yes |
| A 20-day low the day before | bigger | +0.58 | +0.46 | yes |
| RSI under 30 the day before | bigger | +0.85 | +0.65 | no: too few months |
| Week or month patterns (6) | | | | no |

Of the next-bar finalists, only the 1-minute up streak passed: the next minute leaned down by
0.0009%, under a cent and too small to trade. The rest didn't hold.

**What it means:**
- **A session's size.** It can be told a little from the day before: after a quiet or rising day
  sessions ran smaller, after a falling one bigger. That's volatility rising when the market falls
  and settling while it climbs, a long-known pattern. It's also close to what the morning forecast
  and the 9:45 flag already use (yesterday's size, the 10-day trend, an NR7 day). Whether it adds
  anything to them wasn't asked here.
- **The things that matter more.** No pattern on any timeframe told SPY's next bar beyond a cent,
  or how straight a session runs, and straightness is what decides the bot's day.
- **Weekly and monthly patterns** told nothing that held.

## The forward record

The six that passed are kept from 2026-11-24, each session with its day-before patterns, its size
and its straightness: the evening step "keep the day-before patterns' forward record"
(`timeframe_study.forward`). It's judged once, at its 250th session (about November 2027). A
pattern holds if it's under 0.05 / 6 both ways of counting and leans the same way. This rule was
written after the check, before any of its days.

## Round 2: a pattern that agrees with a trade (plan, written 2026-11-23 before its numbers)

At the owner's "sure", after round 1: do the strategies' trades go better when a timeframe's
pattern points the same way as the trade?

**The trades.** Every entry the minute history keeps since 2023 (`data/history/learn/`): its
direction, the moment its candle closed, and how far SPY went its way by the strategy's own exit,
in dollars (`move`). SPY's dollars, not an option's price: an option near the money moves about
half as many dollars a share, so a difference of $0.10 of SPY is about $5 a contract. Both sides
of each comparison pay the same costs, so they cancel out of it.

**The patterns.** The four of the eleven that point a way, each as a pair: up or down trend,
three or more closes up or down, a 20-bar high or low, and RSI 70 or over, or 30 or under. They're
read on seven timeframes as they stood when the trade's candle closed:
- 1, 5 and 15 minutes and an hour: the last bar finished by then;
- a day: the day before;
- a week or a month: the last one finished, from SPY's own closes.

**The test.** For each pair and timeframe, compare the trades the pattern agrees with against
those it opposes, by the average of `move`:
- *agrees*: a call with the up side, or a put with the down side;
- *opposes*: a call with the down side, or a put with the up side.

The same day's trades are counted together, and for weeks and months the same month's. Either way
round counts: following the pattern or fading it. That's 4 pairs × 7 timeframes = 28 tests.

**Explore, then check once.** Explore on 2023-2024. A finalist has p under 0.05 / 28 there. The
check runs once, on 2025 to 2026-11-20, at the same bar and the same way round, with fewer than 10
clusters a side too few. Those years have been used to judge the strategies themselves, so a pass
is evidence, then a forward record. Nothing changes how the bot trades on this alone.

### Round 2 explored (2026-11-23): no finalist, so nothing checked

On 2023-2024 none of the 28 tests reached the bar (0.05 / 28 = 0.00179). Each figure is the
average dollars SPY went the trades' way by their exits:

| Timeframe and pattern | Trades it agreed with | Trades it opposed | Difference | p |
|---|---|---|---|---|
| 1-minute trend | +$0.016 (149,908) | −$0.009 (37,352) | +$0.025 | 0.0018 |
| 5-minute streak | +$0.019 (42,844) | −$0.018 (23,285) | +$0.037 | 0.0029 |
| 5-minute RSI | +$0.036 (29,296) | −$0.012 (8,687) | +$0.048 | 0.0098 |
| 5-minute 20-bar high or low | +$0.024 (53,304) | −$0.010 (19,865) | +$0.034 | 0.010 |
| The other 24 | | | | 0.011 to 1 |

The nearest ones all say the same small thing: on 1 and 5 minutes, a trade going the way SPY was
just moving went a little further its way than one going against it. At +$0.025 to +$0.05 of SPY,
that's about $1 to $2.50 a contract, under what a round trip costs. On an hour, a day, a week or
a month nothing came near. RSI on weeks and months had fewer than 10 months a side, too few to
judge.

With no finalist the check ran with none (`agree-check.json`), so 2025-2026 stay unspent for
these tests. The strategies already have a 30-minute trend filter of their own (`htf_filter`).
Nothing here suggests a timeframe filter would turn their trades around.
