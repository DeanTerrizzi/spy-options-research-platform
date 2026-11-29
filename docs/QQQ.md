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

## What it found (2026-11-29)

The check ran once on QQQ's 971 full trading days, 2023-01-03 to 2026-11-25. The 8 half days
aren't replayed, as with SPY. It covered 154,028 trades, with nothing fitted to QQQ. All 116
strategies ran on the 49 days with VIX's minutes (the bot's recordings). On the other 922 days, 114
ran: the two that read VIX sat out, as in SPY's replay. The kept result is
`data/research/qqq/check.json`.

**No strategy made money on QQQ.** None passed, so QQQ's 2020-2022 holdout wasn't run and those
days stay unspent.

**Together**, at one contract each:
- −$488,632, or −$503 a day and −$3.17 a trade, with 30% of days green;
- every year lost: 2023 −$138,726, 2024 −$98,136, 2025 −$247,678, 2026 −$4,092.

**Beside SPY**, on the 963 days both replays have (SPY's ends 2026-11-13):
- SPY lost $174,013, or −$1.10 a trade, with about as many trades (157,684);
- the options' spreads were about the same. On every 20th day, the $1 to $3 options at 10:30 were
  $0.02 wide in both markets: 1.3% of the price on QQQ against 1.0% on SPY;
- so QQQ lost more in its trades, not in getting in and out.

**The big days pay here too:** the biggest fifth of days by QQQ's range made +$1,393,010, and the
rest lost $1,881,642.

**The strategies, described:**
- 20 of 116 were up on QQQ, none beyond luck. The best were:
  - noise-area, +$10,475 over 1,001 trades (SPY +$1,455);
  - orb-5, +$5,623 (SPY +$5,223);
  - gap-and-go, +$5,359 over 236 trades (SPY +$2,214);
  - deans-strategy, +$4,628 (SPY +$7,733).
- 9 were up in both markets: deans-strategy, gap-and-go, noise-area, orb-5, orb-htf,
  sr-break-pairs-day, stoch-pullback, trend-day-rider and turn-of-month-dip.
- Two were up every year on QQQ: deans-strategy and noise-area.
- 13 were worse than nothing beyond luck. The worst were fisher-turn (−$20,291) and vwap-pullback,
  the baseline (−$18,404).
- SPY's order carried over a little: the strategies' totals rank alike in the two markets at a
  rank correlation of 0.42.
- Of the four strategies up every year on SPY, only turn-of-month-dip was up on QQQ (+$1,778, down
  in 2023).

**What it means:** the strategies' losses on SPY aren't SPY's alone. On a market none of them was
built on, they lose more, and in the same shape: the big days pay, and the rest lose more than that.

QQQ's 2023-2026 days are now spent for these strategies. QQQ's 2020-2022 options are kept, unspent:
Mondays, Wednesdays and Fridays, 352 days in `data/thetadata/qqq/minutes/`, copied to the owner's
Drive with the rest of the bought data.
