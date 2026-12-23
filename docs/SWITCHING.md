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
  paper trader started on the last day before the month. It leaves out the ones its report card grades losing, so
  that's 103 today, of 116. The list is kept with each month's choice.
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
- **A day counts** when the paper trader started at least half of the month's list. Any other day is left out for
  both sides, and the record says so. A strategy that didn't start, whatever the reason, counts as zero on both
  sides.
- **If something is missing:** a choice waits for the replay of every day it needs, and up to five trading days for
  the prices of the last one before the month. The month's days wait with it. With fewer than 20 strategies to
  choose from the record stops, and the evening run says so.

**Two versions are kept and judged:** *quiet days sat out*, as above, and *every day*, the same ten without
sitting out against ten average strategies without sitting out. Whether sitting out quiet days pays by itself is the
flag's own test (docs/BIG-DAYS.md, use 2), judged there and not here.

## Judged once

At the **500th day counted** (about the end of December 2028), on those 500 days alone. If that many haven't come by
December 31, 2029, it's judged on the days through that one, or called too few to judge under 250.

For each version three averages are taken, each with its range at one-sided 0.0125 (0.025, shared between the two
versions):

1. **The account:** what it made a day.
2. **The gap:** the account less ten average strategies, a day.
3. **The gap at the same size:** the account less ten average strategies sized up to swing as much from day to day as
   the ten do. The ten best lately tend to be the ones that swing most, so in a good stretch they come out ahead by
   betting bigger alone.

Each range is counted twice, by day and by month (the ten stay the same all month, so its days aren't separate
tries), and the wider one is used. An average **passes** when its range is above zero and so is each half of the
days. Each version gets one of these:

- **It works:** all three pass.
- **Switching helps, but it doesn't pay:** both gaps pass and the account doesn't.
- **It could be just a bigger bet:** the gap passes, but not at the same size.
- **No better than not switching:** the gap's average is zero or less.
- **Unclear:** anything else.

The owner is told, and the verdict is kept and never redone. The rules don't change before then: a changed rule is a
new test with its own days. Even "it works" doesn't touch the bar for real money, which stands as it is.

## What's known going in

The years up to now have been looked at, so they only describe. They were also replayed at exits partly chosen from
those same years, which flatters both sides, and the list of 103 leaves out strategies known today to have lost.

**This rule on the past,** every day traded, ten contracts a side, with today's list of 103:

| Days | The ten best lately | Ten average | Gap a day | At the same size |
|---|---|---|---|---|
| July 2023 to December 22, 2026 (864) | +$45,473 | +$11,857 | +$39 (t 1.5) | +$28 (t 1.5) |
| Of those, before September 28, 2026 (804) | -$3,159 | -$8,013 | +$6 (t 0.3) | +$12 (t 0.7) |

With all 116 the gaps are $48 (t 1.7) and $12 (t 0.6). Either way it's within luck, and most of it came from this
fall. The ten swing 1.8 times as much as ten average ones.

- **Eight ways of switching were tried** on January 4, 2024 to December 22, 2026, every 21 trading days: the ten best,
  or every one ahead, over the last 20, 60, 120 or 250 days. None beat as many average strategies beyond luck (the
  best t was 1.8, and 2.2 when the auditor started two days earlier; eight tries need 2.7). All eight lost money
  before September 28, 2026. 120 and 250 days did better than 20 and 60. 120 was taken from those results, which is
  why only days to come can judge it.
- **The day it switches matters a lot, which is a sign of luck.** From January 2024 to September 25, 2026, with all
  116, the ten lost $5,512 switching on each month's first day, $8,579 every 21 trading days from January 2, and
  $18,865 every 21 from January 4.
- **"Unclear" is the likeliest end.** From 2024 on, the gap swung by about $800 a day and the account by about $1,400,
  and they averaged $50 and $58 (all 116). Over 500 days the gap would have to average about $80 a day, and the
  account about $140, to be beyond luck. If the past averages are real, the account's part passes about one time in
  ten.
- **The account with quiet days sat out will often be idle.** The flag calls about 30% of days quiet, set on the
  year before, and after a stormy stretch it does so for weeks: 14 of its first 28 days live, 13 of the 16 from
  December 1 to 22, 2026. And on 2023 to November 13, 2026 the days it calls quiet lost less than the rest
  (-$91 a day against -$209, all strategies after 9:47).
- **The choice leans on replays of slightly different ages.** When the trading code changes, old days are replayed
  again 40 a night, so January's ten will rest on some of each. Eight days replayed both ways matched to within $4.
- **Why keep it, then?** It costs nothing, it's the fair way to test the owner's idea, and a large effect would show.

About six of the ten stay from one month to the next.

## Changed on December 23, 2026, before the first day

- **A second version.** The plan as first committed judged only the version with quiet days sat out. A dry run of the
  code on December 1 to 22 showed how many the flag calls quiet, which would have left the question about switching
  with few days to answer it. So the version that trades every day is judged too, each at 0.0125, which keeps the
  chance of a false pass in all at 0.025. The dry run also showed what they made on those 16 days: +$6,527 sitting
  out (ten average ones +$2,034) and +$18,450 trading every day (+$5,046).
- **After an audit** (the project's research auditor, the same evening): the gap at the same size was added, which
  can only make passing harder; a day counts from half of the list instead of nine in ten, because the report card
  drops strategies after they lose, and that would have left days out because of results; the last judging day is
  fixed; the background figures use the real list; and each choice and day is a file of its own, written once and
  copied off this disk.
