# The morning window: trade 9:45 to 11:00, and after it only on a trend day

The owner's idea (2026-11-07): trade when SPY's options are busiest, 9:45 to 11:00 AM, and
keep every other time out of the bot unless it's a clear trend day past 11 (from news or
anything alike). The owner chose to test it before the bot trades it, with a trend day
defined by a big morning move.

What was known before: the time-of-day test over the years (timeofday.py, 958 days, each
strategy's own exits) found no half hour that made money after costs, and none better or
worse than the rest of its days beyond luck; 10:00 to 10:30 lost $4.10 a trade, against
$2.71 for the whole day. That's why it's tested, not assumed.

This rule was written down on 2026-11-07, before the test was run on any day, and is kept as
written. A changed rule is a new test, judged on days after it.

## What's compared

- **The same strategies, at real prices.** Every strategy the real-price replay replays that
  buys options (`real_prices.replayable`, the credit spreads left out), through the bot's own
  engine, limits, fees and fills, at the same-day options' real bid and ask by the minute
  (ThetaData's), as `real_prices.py` shows them. The exits fixed for the test as the bot's
  fallback from 2026-11-09: its own stop at 1R, a 2:1 target, and the close.
- **Three ways, each the same strategies on the same days:**
  1. **All day:** entries whenever the strategy takes them, as now.
  2. **The window:** only entries the strategy decides on (its candle's end) from 9:45 up to
     11:00.
  3. **The window, and trend days:** the window, and after 11:00 entries in the trend's
     direction only (calls on an up trend, puts on a down one), on a trend day.
- **A trend day**, decided once at 11:00 from what's known then:
  - SPY's move from its 9:30 open to the close of its 10:59 minute is at least half its usual
    daily range: the average of high minus low over the 14 trading days before; and
  - every minute's close from the minute ending 10:01 to the one ending 11:00 is on the move's
    side of VWAP (from 9:30, each minute's high, low and close averaged, weighted by volume).
  - Without 14 earlier days or a whole morning of minutes, it isn't a trend day.

## How it's judged

Leaving trades out loses less whenever the average trade loses, whichever trades are left
out. So each of the two ways is judged against leaving as many out at random, by day:

1. **Better than skipping at random:** each day, its result less what as many of that day's
   all-day trades would make on average (their count times the all-day trades' average that
   day). It passes only if the cautious end of that difference (one-sided, at 1 - 0.05/2: two
   ways are tried) is above zero, and both halves of the days, by date, show it above zero.
2. **Against all day**, by day, the same way: shown, not what it passes on.
3. **Whether it makes money:** its own result by day, the same way.

The days, split before looking:

- **First:** 2023-01-03 to 2026-11-04, the minute history's years.
- **Then, only for a way that passed:** 2020 to 2022, once.
- **Then forward**, if the owner switches it on.

How it's run: `uv run python -m spy0dte.morning` (src/spy0dte/morning.py), and `--holdout` for
the second span. The window and the trend day are the test's own wrapper around each
strategy's entries; the trading code isn't touched. If a way passes both spans, switching the
bot to it is the owner's call.

The verdicts go in this file.

## The verdict on 2023 to 2026-11-04 (run 2026-11-07)

86 strategies, 956 days, at ThetaData's real bid and ask by the minute, with the 2:1 exits
(`data/morning/summary.json`). 45 days were up trend days by the rule, 65 down.

| Way | Trades | A trade | A day | Against leaving as many out at random, a day | Halves | Verdict |
|---|---|---|---|---|---|---|
| All day | 190,727 | −$3.05 | −$609 | | | loses |
| 9:45 to 11:00 | 71,307 | −$3.49 | −$260 | −$9.39 (−$80.74 to +$61.96) | −$40.87, +$22.09 | not better: within luck |
| The window and trend days | 80,913 | −$3.62 | −$306 | −$97.77 (−$165.30 to −$30.23) | −$100.46, −$95.07 | worse, beyond luck |

Neither way passed, and neither made money. The window lost $349 a day less than all day only
because it made 63% fewer trades. Each of its trades lost more than an all-day trade ($3.49
against $3.05), so leaving as many trades out at random did as well. The trend-day trades
after 11 did worse still: the 9,606 of them lost about $4.56 each, so adding them made it worse,
beyond luck.

Nothing passed, so 2020 to 2022 stay unlooked at, as the rule says. The bot keeps trading all
day.
