# Days to expiry: same-day options or 1 to 7 days out?

The owner's question (2026-11-07): would the day trades do better buying options that expire
1 to 7 days later instead of the same day, since those lose less to time decay? Over the 30
days of paper trades before it, time decay took $21.76 of the $23.76 a day trade made from
SPY's direction (costs.py's Greek split). But options further out also gain less on a fast
move (gamma), which is where the biggest days came from. So it's measured, not assumed.

This rule was written down on 2026-11-07, before any price of an option 1 to 7 days out was
looked at, and is kept as written. A changed rule is a new test, judged on days after it.

## What's compared

- **The same trades, priced as different options.** Every strategy the real-price replay
  replays that buys options (`real_prices.replayable`, the credit spreads left out), its
  entries from SPY's minute candles as the candle test has them. Exits as every strategy
  trades from 2026-11-09, fixed for this test: its own stop at 1R, a 2:1 target, and the
  3:45 PM close; nothing else. The entries and exits come from SPY, so they are the same
  whichever option is bought: only the option differs.
- **The option:** the strike nearest SPY, as the bot buys, of the expiration 0 days out (the
  same day) or 1, 2, 3, 4, 5, 6 or 7 calendar days out (a Friday's next Monday is 3). On a
  day with no expiration that many days out (before 2022 SPY's options expired only on
  Mondays, Wednesdays and Fridays), that number of days isn't tested that day.
- **Fills and costs as the bot's:** the real bid and ask by the minute (ThetaData's, kept in
  `data/thetadata/minutes/` and `data/thetadata/near/`), bought at the ask and sold at the
  bid, shown to the engine as `real_prices.py` shows them; the bot's own engine, risk limits
  and tastytrade's fees.

## How it's judged

For each number of days out (1 to 7), against the same-day options on the same days:

1. Each day's result with it, less the same-day options' result that day, for all the
   strategies together.
2. It's **better** only if the cautious end of that difference (one-sided, at 1 - 0.05/7:
   seven numbers of days are tried, so the bar is seven times higher) is above zero, and
   both halves of the days, by date, show it better.
3. Separately, whether it **makes money**: its own result by day, judged the same way.

The days, split before looking:

- **First:** 2023-01-03 to 2026-11-04, the minute history's years.
- **Then, only for a number of days that passed:** 2020 to 2022, once.
- **Then forward:** the bot's own recording of these options from 2026-11-09 on.

How it's run: `uv run python -m spy0dte.dte` (src/spy0dte/dte.py), and `--holdout` for the
second span. A strategy takes only options it sees as expiring that day, so each option further
out is shown to it under a same-day symbol, its own prices unchanged; the trading code isn't
touched.

The verdicts go in this file. If one passes all three, switching the paper bot to it is the
owner's call.

## The verdict on 2023 to 2026-11-04 (run 2026-11-07)

86 strategies, 956 days, at ThetaData's real bid and ask by the minute. Each number of days out
is set against the same-day options on the days both were quoted (`data/dte/summary.json`).

| Days out | Days | Trades | A trade | A day | Against the same day, a day | Halves | Verdict |
|---|---|---|---|---|---|---|---|
| 0 (same day) | 956 | 190,727 | −$3.05 | −$609 | | | loses |
| 1 | 753 | 149,964 | −$2.66 | −$530 | +$29.88 (−$8.89 to +$68.65) | +$66.93, −$7.07 | not better: within luck |
| 2 | 558 | 109,592 | −$3.38 | −$663 | −$8.02 | +$92.19, −$108.22 | not better |
| 3 | 536 | 105,056 | −$3.53 | −$692 | −$28.04 | +$51.17, −$107.24 | not better |
| 4 | 534 | 104,908 | −$3.51 | −$689 | −$88.92 | +$3.18, −$181.02 | worse, beyond luck |
| 5 | 554 | 109,190 | −$3.63 | −$716 | −$144.07 | −$31.66, −$256.48 | worse, beyond luck |
| 6 | 746 | 145,852 | −$3.66 | −$715 | −$174.56 | −$24.99, −$324.13 | worse, beyond luck |
| 7 | 922 | 178,362 | −$3.83 | −$740 | −$137.15 | +$2.19, −$276.49 | worse, beyond luck |

None is better by the rule, and none makes money: every number of days out loses on its own,
beyond luck. One day out lost the least, $0.39 a trade less than the same day, but that's within
luck and the later half of the days didn't show it. From four days out on, the options did worse
than the same day's, beyond luck. Paying less in time decay didn't make up for gaining less
when SPY moved.

Nothing passed, so 2020 to 2022 stay unlooked at, as the rule says. The bot keeps trading the
same-day options. Its own recording of these options from 2026-11-09 goes on, for any later test.
