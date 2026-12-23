# The switching account

The owner, 2026-12-23: "I think we have to refine our best strategies to where they change with the market over
time. No one strategy is ever going to last forever."

This is the plan, written and committed on 2026-12-23, before any of the days it's judged on. The code is
`src/spy0dte/switching.py`. It's a paper account worked out from the bot's own paper trades: it changes nothing
about how the bot trades.

## The question

Does switching each month to the strategies that have done best lately beat not switching, and does it make money?

## The rules

- **The strategies to choose from:** those that can be replayed at real option prices (day_kinds.py) and that the
  paper trader trades. About 113 today. The list is kept with each month's choice.
- **The choice:** before each month's first trading day, the **ten** strategies with the most money made, after
  fees at one contract a trade, over the last **120 trading days replayed**. A tie goes by name. A strategy with no
  trade in those days can't be chosen. The choice uses only days before the month, and it's never changed once made.
- **The account:** each of the ten trades one contract a trade, as it does on paper already. Its results are the
  bot's own paper fills, with their real-time prices and fees.
- **Quiet days are sat out:** on a day the 9:45 flag calls quiet (big_days.py), the account opens nothing from
  the moment the flag was made (about 9:47). Trades already open run on. A day without a flag trades as usual.
- **Not switching, to compare:** ten average strategies, which is ten times the average result of every strategy on
  the month's list, **sitting out the same hours**. Only the choosing differs.
- **From January 2027:** the first ten are chosen on the evening of December 31, 2026, and the first day is
  January 4, 2027.
- **A day counts** when the paper trader started that day with at least nine in ten of the month's list. Any other
  day is left out for both sides, and the record says so. A chosen strategy that didn't start counts as zero.

**Two versions are kept and judged:** *quiet days sat out*, as above, and *every day*, the same ten without
sitting out against ten average strategies without sitting out. Whether sitting out quiet days pays by itself is the
flag's own test (docs/BIG-DAYS.md, use 2), judged there and not here.

## Judged once

At the **500th day counted** (about the end of December 2028), on those 500 days alone. If that many haven't come by
December 31, 2029, it's judged then on what there is, as long as that's 250 days.

For each version two averages are taken, each with its range at one-sided 0.0125 (0.025, shared between the two
versions):

1. **The account:** what it made a day.
2. **The gap:** the account less ten average strategies, a day.

Each range is counted twice, by day and by month (the ten stay the same all month, so its days aren't separate
tries), and the wider one is used.

Each version gets one of these:

- **It works:** both ranges are above zero, and both averages are above zero in each half of the days.
- **Switching helps, but it doesn't pay:** the gap passes that test and the account doesn't.
- **No better than not switching:** the gap's average is zero or less.
- **Unclear:** anything else.

The owner is told, and the verdict is kept and never redone. The rules don't change before then: a changed rule is a
new test with its own days. Even "it works" doesn't touch the bar for real money, which stands as it is.

## What's known going in

The years up to now have been looked at, so they only describe. They were also replayed at exits partly chosen from
those same years, which flatters both sides.

- **Eight ways of switching were tried** on 2024 to December 22, 2026, every 21 trading days: the ten best, or
  every one ahead, over the last 20, 60, 120 or 250 days. None beat as many strategies at random beyond luck
  (the best t was 1.8, where eight tries need 2.7). All eight lost money before September 28, 2026. The longer
  memories did better than the shorter ones, which is why this uses 120.
- **This exact rule, at real months and without sitting out,** from July 2023 to December 22, 2026: the ten made
  +$45,083 and ten average strategies +$3,758, a gap of $48 a day (t 1.9 by day, 1.7 by month). Before September 28,
  2026, the ten lost $3,549 and ten average ones lost $13,476, a gap of $12 a day (t 0.6). So nearly all of it
  came from this fall.
- **The day it switches matters a lot, which is a sign of luck.** From January 2024 to September 25, 2026 the ten
  lost $5,512 switching on the first of the month, and $18,865 switching every 21 trading days.
- **"Unclear" is the likeliest end.** The gap swings by about $800 a day and the account by about $1,400. Over 500
  days the gap would have to average about $80 a day, and the account about $140, to be beyond luck. The past
  averages were $50 and $58. If those are real, the account's part passes about one time in ten.
- **The account with quiet days sat out will often be idle.** The flag calls about 30% of days quiet, set on the
  year before, and after a stormy stretch it does so for weeks: 14 of its first 28 days live, 13 of the 16 from
  December 1 to 22, 2026. And on 2023 to November 13, 2026 the days it calls quiet lost less than the rest
  (-$91 a day against -$209, all strategies after 9:47).
- **Why keep it, then?** It costs nothing, it's the fair way to test the owner's idea, and a large effect would show.

About six of the ten stay from one month to the next.

## Changed on December 23, 2026, before the first day

The plan as first committed judged only the version with quiet days sat out. A dry run of the code on December's days
showed how many the flag calls quiet, which would have left the question about switching with few days to answer
it. So the version that trades every day is judged too, and the bar went from one-sided 0.025 to 0.0125 for each. The
dry run also showed December's results for both versions. Neither was dropped or favored for them.
