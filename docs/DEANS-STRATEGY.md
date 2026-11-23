# Dean's Strategy

The owner's request (2026-11-07), in their words:

> We're going to come up with a new strategy. It's going to be called "Dean's Strategy". I want
> it to make one trade every day only between 9:45 and 11:00. It'll risk the same amount every
> day. It'll have a 1:2 risk to reward. I want you to experiment with 2 or 3 indicators at a time
> in a combination, also for confirmations with each other. Just use the basic indicators mixing
> different parameters of each indicator and try to come up with the strategy that has the most
> green days per month and using the data we have from thetadata.

This plan was written down on 2026-11-07, before the search was run on any day, and is kept as
written. It follows The One's rules (docs/THE-ONE.md): search on the exploring years, check once
on years it hasn't seen, and only then on the years kept apart.

## How it trades

- **One trade a day,** on the first signal from a candle closing from 9:45 up to 11:00 AM. No
  signal, no trade that day.
- **The same risk every day:** one contract, sold once its bid is a fixed number of dollars
  under what was paid (a $0.50 stop risks $50), whatever the option cost.
- **1 : 2:** sold once its bid is twice that over what was paid (a $0.50 stop, a $1.00
  target). Neither by 3:45 PM, it's sold then, as the bot does every position.
- **The signal:** two or three basic indicators. Either a trigger (one indicator's event, such
  as the 9 EMA crossing the 21) with one or two others agreeing, or two or three that all agree
  at once.
- **Fills as the bot's:** bought at the ask when the signal's candle closes, only an option
  whose spread is 5 cents or less; sold at the bid; tastytrade's fees.

## What's searched (src/spy0dte/deans_search.py)

- **Indicators,** each with the settings traders use, on 1-, 3- and 5-minute candles: EMA
  crossovers (3/8, 5/13, 9/21, 12/26, 20/50), price against an EMA (9, 20, 50), RSI (7, 14),
  MACD (12/26/9, 8/17/9, 5/35/5), Bollinger Bands (20 at 2 and 1.5, 10 at 2), the stochastic
  (14, 5), VWAP, ADX and its DI lines (7, 14), CCI (14, 20), and the 30-minute trend.
- **Read as** states (RSI over 50, over 55 or under 45, MACD over its signal or over zero, %K
  over %D, ADX over 20 or 25, and so on) and events (crossings, RSI coming out of 30 or 20,
  Bollinger break-outs and moves back inside, CCI through 100, and so on).
- **The indicators start fresh each morning,** on that day's candles from 9:20 (the bot starts
  then, and sees those candles too), as the live bot's do. So the slow ones aren't ready by
  11:00 on longer candles, and those drop out by themselves.
- **The option:** $1 in the money, at the money, or $1 or $2 out of it.
- **The stop:** $0.15, $0.25, $0.35, $0.50, $0.75 or $1.00 an option, with the target at twice
  that.
- **The days:** ThetaData's real bid and ask for each minute on 2023-2024 only (The One's
  exploring years).

## Which one is Dean's Strategy

The version with **the most green days a month** (days that made money after fees) on
2023-2024, among those that made money in all with at least 100 trades. A tie goes to the one
that made more. It's written down unchanged as The One's next idea before it sees another day.

## How it's judged

1. **The check, once:** 2025-01-02 to 2026-11-04, by The One's rule. It must make money beyond
   luck by day, allowing for every idea The One has tried. Both halves of those days, by date,
   must make money, with at least 100 trades. Its green days a month are reported beside that.
2. **Only if it passes:** 2020-2022, once.
3. **Either way,** it's added to the bot as `deans-strategy`. It paper trades in its own
   account from the next trading day, so it builds a forward record of its own.

## A fix before the result was used (2026-11-07)

The first run of the search started each morning's indicators at 9:30. Its best version was
then replayed through the bot's own engine on 40 of the days, and the bot often entered sooner:
it gets SPY's candles from 9:20 and its indicators warm up on them. The search was changed to
read from 9:20 as the bot does, and the 40 days then matched the engine's trades to the cent.
The search was run again on the same 2023-2024 days. The way the one is chosen didn't change,
and the first run's result was thrown away. No other year was looked at.

## The search's result (2023-2024, run 2026-11-07)

6,914,280 versions were tried, and 947,847 of them (13.7%) made money on those years. The
first 500 by green days were nearly all alike: a stochastic crossing on 1-minute candles with
the trend's side confirmed, $1 in the money, a $1.00 stop and a $2.00 target.

**Dean's Strategy**, the one with the most green days a month:

- **Trigger:** the stochastic (14, 3, 3) %K crossing its %D on 1-minute candles: up for a
  call, down for a put.
- **Confirmed by:** the 20 EMA above the 50 EMA on 1-minute candles (below, for a put), and
  RSI (7) over 50 on 5-minute candles (under 50, for a put).
- **The option:** $1 in the money, one contract.
- **The stop:** $1.00 under what was paid ($100 at risk); the target $2.00 over it.

| | 2023-2024 |
|---|---|
| Days | 497 |
| Trades | 497 |
| Green days a month | 9.08 (of about 21) |
| Won | 43.9% |
| In all, after fees | +$7,355 |
| A day | +$14.80 |
| Halves | +$18.63, +$10.99 a day |

The best of nearly 7 million versions looks this good partly by luck. That's why the check
comes next. It's written down as The One's idea 5 (`DEANS_STRATEGY` in the_one.py), and it
matched the bot's own engine on 40 of these days to the cent.

## The check (2025-01-02 to 2026-11-04, run 2026-11-07): it didn't pass

| | 2023-2024 (searched) | 2025 to 2026-11-04 (the check) |
|---|---|---|
| Days | 497 | 459 |
| Trades | 497 | 457 |
| Green days a month | 9.08 | 7.39 |
| Won | 43.9% | 37.2% |
| In all, after fees | +$7,355 | +$378 |
| A day | +$14.80 | +$0.82 (cautious end −$14.36) |
| Halves | +$18.63, +$10.99 | −$3.35, +$4.98 |
| Months green | | 10 of 23 |
| Largest drawdown | | −$1,749 |

On the days it hadn't seen, it about broke even. It reached its $2.00 target 125 times and its
$1.00 stop 260 times, and held 72 to 3:45 PM. At 1 : 2 a trade has to win a third of the time
to break even, and a little more to pay its fees; it won 37%. By year it lost $279 in 2025 and
made $657 in 2026. Its calls made $788 and its puts lost $409. Its winning on 2023-2024 was
mostly the luck of being the best of nearly 7 million versions.

It didn't pass, so 2020-2022 stay unlooked at. As planned, it trades on paper in the bot as
`deans-strategy` from 2026-11-09, in its own account, building its own forward record. Its
exits are its own: the ratio each other strategy trades from its own past leaves it alone
(`exits.OWN_EXITS`).
