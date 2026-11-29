# The strategies on QQQ

Asked on 2026-11-28 by the owner, after a review of a ChatGPT conversation that suggested testing
SPY and QQQ separately: "sure, we can try to implement all the ideas you think are worth trying
out". This plan was written and committed before any QQQ day was replayed. Code:
`src/spy0dte/qqq.py`.

## Why QQQ

SPY's past days are spent: every strategy has been judged on 2023-2026, so a verdict on them can
only come from days to come. QQQ (the Nasdaq-100 fund) is a market none of the strategies was
built, tuned or chosen on. It has had same-day options every trading day since November 2022, and
ThetaData has their prices until the subscription ends (about 2026-12-10).

QQQ moves with SPY (about 0.9 correlated) and shares its big days. So it's a second look at the
same days in another market, not a new stretch of time. A strategy that was lucky on SPY's days
could be lucky on QQQ's too. A pass here is evidence, not a verdict.

## The data

- **QQQ's same-day options by the minute.** ThetaData's bid and ask, strikes within $50 of QQQ at
  the open (`thetadata.fetch(symbol="QQQ")`, into `data/thetadata/qqq/minutes/`). That's every
  trading day 2023-01-03 to 2026-11-25. Mondays, Wednesdays and Fridays have them back to 2020.
- **QQQ's minute candles** from Alpaca (split-adjusted, as SPY's are), from 2019-10 so the
  strategies' look-back has days before the first one replayed.
- **The VIX family, the economic calendar and the fees** are the bot's own, unchanged. VIX is the
  S&P 500's volatility, not the Nasdaq's. The strategies read it as they do for SPY: it was known
  at the time either way.

## How it's replayed

`real_prices.py`'s replay, unchanged: the bot's own engine, risk limits, fees and fills (buy at
the ask, sell at the bid, a minute's quote shown only after its minute).

It's fed a data folder of its own (`data/research/qqq/data/`) in which QQQ stands in for SPY:
- QQQ's candles are saved under SPY's name;
- QQQ's options are written with SPY's symbols at QQQ's strikes and prices.

The trading code is untouched, and nothing in the bot's own data folder changes.

**The strategies:** every replayable one (`real_prices.replayable`), each in its own account, at
the exits in force on 2026-11-27 (as they trade now), unchanged: no setting is fitted to QQQ.

## How it's judged

**The check (`--check`), run once and refused after.** QQQ's 2023-01-03 to 2026-11-25, every
strategy judged once. A strategy makes money on QQQ when:
- the cautious end of its average day is above zero, allowing for every strategy judged
  (`reward_risk._judged`, the report card's rule);
- both halves of its days were up;
- it has at least 100 trades.

**Described as well, never judged:**
- all the strategies together;
- each strategy's QQQ result beside its SPY result on the same days (the 2023-2026 report's
  replay);
- by year;
- the biggest fifth of days against the rest.

**For a strategy that passes:**
1. QQQ's 2020-2022 (Mondays, Wednesdays and Fridays) is its holdout, replayed once
   (`--holdout`).
2. If it holds there, it goes to a forward record on SPY with its own written rule.

It only measures. Nothing trades on it.
