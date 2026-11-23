# EMA, VWAP and RSI with $10 exits

The owner, 2026-11-14: "let's build it on common, but effective indicators, maybe a main one and
then 2 more for confirmation, you can pick them. then it should be either a call or put depending
on the direction. when it get's out, let's try dollar amounts this time, we'll start by having if
the strategy wins $10 then we'll take profit, or if it loses $10 we'll exit the trade. As for
times it'll skip, any time where big nes is expected until it's confirmed that a trend may be set
because of it."

This is the plan, written and committed before any day was replayed. The code is
`src/spy0dte/ema_vwap_rsi.py`. It's The One's idea 7 (docs/THE-ONE.md): the same days, the same
rule for passing. It only measures. If it passes, trading it on paper is the owner's call.

## The strategy

On the bot's 1-minute candles, the indicators the bot already keeps for every strategy:

- **The main signal: the 9 EMA crossing the 21 EMA** on the candle that just closed. Crossing up
  buys a call, crossing down buys a put. It's the most common trend signal in day trading.
- **Confirmation 1: VWAP.** SPY's close above VWAP for a call, below it for a put.
- **Confirmation 2: RSI (14).** Above 50 for a call, below 50 for a put.
- **The option:** one contract expiring that day, at the strike nearest SPY, bought at the ask.
- **Out:** once the option's bid is $0.10 over what was paid (+$10 a contract) or $0.10 under
  it (−$10), checked on every quote. Neither by 3:45 PM: the bot sells it then, as always.
- **When:** entries on candles closing from 9:45 AM to 3:00 PM (the bot's usual hours), up to 6
  trades a day, one at a time, two candles' wait after each (the bot's usual limits).

$10 is the move on the option's price. tastytrade's fees take about $1.24 a round trip, so a win
nets about +$8.76 and a loss about −$11.24, before any gap past the exit.

The indicators were picked for being the most common, before any day was looked at. Nothing
about them is tuned.

## The news rule

**Big news** is fixed before any day is replayed: the jobs report, CPI, PCE, PPI, retail sales,
GDP, both ISM reports, and the Fed's decision, press conference and minutes (`BIG`). Over the
years they come from the release record the event study uses (docs/EVENTS.md), at the minute
each came out. They're on a calendar beforehand, so the bot can know them in advance.

- **From 15 minutes before a big release, no new trades.** For one before the open (most come at
  8:30), from the open.
- **Until a trend is confirmed.** That's a 5-minute candle closing above or below SPY's range of
  the 15 minutes after the release (for one before the open, the first 15 minutes of the
  session, 9:30 to 9:45).
- **Then only trades that way** (calls after a break up, puts after a break down), until the next
  big release.

The bot's own news pause also stays on, as it is live: no new trades from 5 minutes before a
high-impact release to 10 after, and anything held is sold as a pause begins.

## The versions explored

Fixed now, before any day is replayed. Stop and target in dollars a contract:

| | Stop | Target |
|---|---|---|
| **The owner's** | **$10** | **$10** |
| | $10 | $20 |
| | $20 | $10 |
| | $20 | $20 |
| | $25 | $50 |
| | $50 | $50 |
| | $50 | $100 |
| | $100 | $100 |

And, described only, never checked: $10 / $10 without the news rule, to show what the rule does.

## How it's priced

Each day is replayed once through the bot's own engine, limits, fills and fees at real option
prices (`real_prices.day_events`: ThetaData's minutes, else the bot's own recordings), every
version in its own account. Fills are the simulated broker's: the ask to buy, the bid to sell,
250 ms late, fees on every fill.

## The days and the rule (The One's)

- **Explore:** 2023 and 2024, as often as needed.
- **Check:** 2025-01-02 to 2026-11-04, once, refused once run.
- **2020-2022:** once, only if it passes the check.
- **Passing** means three things:
  - the cautious end of its average day is above zero, allowing for The One's 7 ideas;
  - both halves of the days are up;
  - it traded on at least 100 days.
  - A day it didn't trade counts as $0.
- **Which version is checked:** the one with the best cautious end among those that pass on the
  exploring years. If none passes there, nothing is checked, and 2025-2026 stay unspent for it.

**Described for every version:** trades, how many won, the average win and loss, how long trades
were held, the worst day, the biggest drop from a high (drawdown), green days a month, and
days with big news against the rest.

## The exploring years, 2023-2024 (2026-11-14)

All 497 days (data/the-one/ema-vwap-rsi/explore.json), at the bar for 7 ideas.

**No version makes money: none passes, so nothing is checked.** 2025 to 2026-11-04 stay unspent
for it.

| Stop / target | Trades | Won | Average win | Average loss | Held (median) | Two years | A day | Range (luck) | Biggest drop |
|---|---|---|---|---|---|---|---|---|---|
| **$10 / $10 (the owner's)** | 2,306 | 44% | +$13.46 | −$14.74 | 4 min | **−$5,144** | −$10.35 | −$13.90 to −$6.80 | −$5,411 |
| $10 / $20 | 2,280 | 31% | +$24.37 | −$14.66 | 5 min | −$5,995 | −$12.06 | −$16.54 to −$7.58 | −$6,139 |
| $20 / $10 | 2,118 | 59% | +$13.49 | −$24.32 | 7 min | −$4,589 | −$9.23 | −$13.66 to −$4.81 | −$4,936 |
| $20 / $20 | 2,033 | 45% | +$24.29 | −$24.23 | 11 min | −$4,916 | −$9.89 | −$15.49 to −$4.29 | −$5,192 |
| $25 / $50 | 1,677 | 31% | +$53.76 | −$28.65 | 23 min | −$4,612 | −$9.28 | −$17.05 to −$1.51 | −$5,398 |
| $50 / $50 | 1,177 | 44% | +$53.49 | −$46.95 | 50 min | −$3,035 | −$6.11 | −$14.67 to +$2.46 | −$5,018 |
| $50 / $100 | 1,015 | 33% | +$87.91 | −$47.44 | 69 min | −$2,675 | −$5.38 | −$15.98 to +$5.22 | −$4,493 |
| $100 / $100 | 718 | 41% | +$90.30 | −$69.52 | 146 min | −$3,248 | −$6.53 | −$17.45 to +$4.38 | −$4,317 |
| $10 / $10, no news rule | 2,683 | 45% | +$13.76 | −$14.94 | 4 min | −$5,530 | −$11.13 | −$14.98 to −$7.27 | −$5,790 |

One contract a trade, after fees. "Range (luck)" is how far luck could move the average day.

- **The owner's $10 / $10 loses for sure:** even luck's best end is −$6.80 a day. Only 1 month of
  24 was green.
- **It loses about $2.23 a trade, about what a trade costs.** Each trade pays the spread (buying
  at the ask, selling at the bid) and about $1.24 in fees.
- **The signal does no better than a coin flip.** Buying at the ask and selling at the bid
  starts each trade a cent or two behind. So the option needs to move $10 plus that to win, and
  only $10 less that to lose. A coin flip then wins about 45% of the time, and this won 44%.
- **The exits land past $10,** at +$13.46 and −$14.74 on average. The past years' quotes are a
  minute apart, and a same-day option often moves more than $0.10 in a minute. That's the same
  both ways, so it doesn't explain the loss.
- **Wider exits lose less a day, because they trade less.** Every version lost $2.17 to $4.52 a
  trade, and none came within luck of making money on its days.
- **The news rule changed little:** −$5,144 with it against −$5,530 without. It took 377 fewer
  trades, and the $386 it saved is about $1 a trade, less than the average trade lost. That's
  what trading less saves, not a sign that trades around news were worse.

## What it means (2026-11-14)

- **This combination, the most common in day trading, has no edge in SPY's same-day options.**
  Its trades go either way about as often as a coin's.
- **Dollar exits don't change that.** Small ones pay the trade's cost more often, and large ones
  less often, but every one lost on the average trade.
- **Waiting out big news didn't matter much either way:** the trades it skipped lost about as
  the others did.
- **2025 to 2026-11-04 stay unspent for it,** and The One's count of ideas tried is now 7.
