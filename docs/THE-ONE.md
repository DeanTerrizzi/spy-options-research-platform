# The One

The owner's goal, in their words (2026-11-06): "create the One strategy ... that can net us a
positive P/L including fees ... every day doesn't have to be green but I want a profit overall."

This file is the plan and the record. The code is `src/spy0dte/the_one.py`.

## How we keep from fooling ourselves

Searching through enough ideas will always turn up one that looked great in the past by luck.
So the days are split by date, and the split was fixed before anything was looked at:

| Days | What they're for | How often |
|---|---|---|
| 2023 and 2024 (the exploring years) | finding an idea | as often as needed |
| Jan 2025 to Nov 4 2026 (the checking years) | testing an idea written down beforehand | once per idea |
| 2020 to 2022 (kept apart) | a last test, for an idea that passed | once |
| Nov 5 2026 on (forward) | the record from here on, then paper trading | every evening |

An idea **passes** when all three are true on the days it's tested on:
- the cautious end of its average day is above $0 (95% sure, made stricter for every idea
  written down: the same rule as the report card's),
- both halves of the days made money,
- it traded at least 100 times.

The code enforces "once": the check keeps what it found in `data/the-one/check.json` and refuses
to run an idea again. A new idea gets its own single check, against a higher bar.

All prices are real (ThetaData's minute quotes), with fills as pessimistic as the bot's own:
sell at the bid, buy at the ask, and tastytrade's fees as charged ($1 a contract to open, either
way; nothing to close; about 12 cents a contract in pass-through fees).

## What the exploring years showed (2023-2024)

1. **Buying same-day options loses.** At every time of day, in the direction SPY had been
   going or against it, an at-the-money option bought and held to the close lost $9 to $19 a
   trade. Options cost more than SPY's moves paid. This is why the bot's 86 option-buying
   strategies lose.
2. **Selling them earns what buyers overpay**, but not evenly:
   - Calls one to three strikes above SPY, sold between about 1:30 and 3:00 PM, earned $5 to $12
     a contract after fees. That held in both years, even though SPY rose in both, which works
     against a call seller.
   - Puts earned too, but swung far more (one day lost $1,354 on a single contract).
   - Options far from SPY earn less than the $1.12 fee.
3. **A call credit spread** (sell a call, buy a cheaper one $5 above it, so the loss is capped)
   kept most of that, if held to the close:
   - Closing it at 3:45 PM, as the bot's engine does with everything, gave about half back.
   - Stop-losses cost more than they saved.
   - A credit under about $10 a spread didn't pay its fees.
   - The last trading day of a month lost on average. Big buy orders meet the close then, and 4
     of the 8 worst days were month-ends.
   - The edge grew with how much movement the options priced in: almost nothing on the calmest
     days, $10 to $20 a day on the more nervous ones.

## Idea 1: the afternoon call spread (`afternoon-calls`, written down 2026-11-06)

Every trading day, except half days and the last trading day of a month:
1. At 2:45 PM, take the expected move: the at-the-money call's midpoint plus the at-the-money
   put's.
2. Sell the call at the first whole-dollar strike at least half an expected move above SPY.
   Buy the call $5 above it. One spread, at the bid and the ask.
3. Only if the credit is at least $0.15 a share ($15 a spread).
4. No stop. At 3:58 PM, if SPY is within $0.50 of the sold strike, or past it, buy both back.
   Otherwise let both expire.

On the exploring years: $2,861 for one spread over 502 days ($5.70 a day), 266 trades, a worst
day of -$135, a largest drawdown of -$179, and 20 of 24 months green. Most days it doesn't
trade (the credit is too small).

The most it can lose in a day is about $500 a spread, less the credit. It needs about $500 of
buying power per spread.

### The verdict (2026-11-06): passed the check, failed the years kept apart

| Stage | Days | Trades | In all | A day | Cautious end | Halves | Worst day | Largest drawdown | Green months |
|---|---|---|---|---|---|---|---|---|---|
| Exploring, 2023-2024 | 502 | 266 | +$2,861 | +$5.70 | +$3.96 | +$5.37, +$6.03 | -$135 | -$179 | 20 of 24 |
| Checking, 2025 to Nov 4 2026 | 462 | 299 | +$1,946 | +$4.21 | +$0.37 | +$7.55, +$0.87 | -$465 | -$916 | 15 of 23 |
| Kept apart, 2020-2022 | 484 | 278 | -$1,829 | -$3.78 | -$9.09 | -$2.40, -$5.16 | -$466 | -$2,872 | 20 of 36 |

It passed the checking years narrowly, then lost in the years kept apart, so it is not The One.
By year, a trade made:

| 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|
| -$9.85 | -$7.71 | -$4.10 | +$10.27 | +$11.25 | +$11.38 | +$1.61 |

So the afternoon calls' overpricing was real from 2023 to 2025, when same-day options trading
boomed, but it wasn't there before and it's fading in 2026. It also lost in 2021, a calm, rising
year, so it isn't only crashes and bear markets that hurt it. An edge in option prices can come
and go as the people trading them change. The evening run keeps its forward record (`forward`,
`data/the-one/forward.json`), so we'll see if 2026's fade continues. The bot recorded only the
60 options nearest SPY's morning price, so on a day SPY moved far (Nov 5: down 4%) there was
nothing to price it with; from Nov 9 it adds strikes as SPY moves, and Nov 5 and 6 are priced
from ThetaData's minutes.

The years kept apart have now been seen once, so they're a weaker test for the next idea:
anything designed knowing this result can't be judged on them.

## Idea 2: SPY's intraday momentum, in shares (`intraday-momentum`, written down 2026-11-06)

A published rule, used exactly as published: Zarattini, Aziz and Barbon, "Beat the Market: An
Effective Intraday Momentum Strategy for S&P500 ETF (SPY)" (2024). Over May 2007 to April 2024
they report 19.6% a year after costs. The idea: SPY usually wanders a typical distance from its
open by each time of day. When it goes well past that distance, buyers or sellers are pushing
hard, and the push tends to carry on to the close.

Every full trading day (not half days):
1. The **noise area**: for each minute of the day, how far SPY was from its open at that minute
   on average over the 14 days before. The top of the area is the higher of today's open and
   yesterday's close, plus that distance; the bottom is the lower of the two, minus it.
2. **VWAP**: the average price paid for SPY today, weighed by volume.
3. On the hour and half hour, 10:00 AM to 3:30 PM: **long** if SPY is above both the top and
   VWAP, **short** if it is below both the bottom and VWAP, otherwise out.
4. Out at the 4 PM close.
5. **Size**: a $25,000 account (the least a day trader's account may hold), with up to 4 times
   that in SPY (the usual day-trading limit), less when SPY has been swinging more: aiming for
   the account to move about 2% on a typical day. It came to about $68,000 of SPY, roughly 140
   shares, on an average day.
6. **Costs**: a cent a share against us on every buy and sale (SPY's spread is a cent; the paper
   allowed a tenth of a cent), the SEC's and FINRA's fees on every sale. tastytrade charges no
   commission on shares.

What the exploring years showed (2023-2024):
- $11,932 on the $25,000 account over 487 days: $24.50 a day. It traded on 305 days (437
  trades) and sat out the rest. Both halves made money, as did every quarter.
- 16 of 24 months were green. The worst day lost $778, and the largest drawdown was $1,634.
- Most of the money came from a few big days: the best 10 days made $8,500. That's how trend
  following works: many small losses and flat days, then a few days that run.
- It held up when the details were changed: fills a minute late (about $19 a day), 2 or 3 cents of
  slippage a share ($22 and $19 a day), or a look back of 10 or 20 days ($22 and $19 a day).
- The same signals traded with same-day options lost almost all of it: the best option version
  made $3.79 a trade, within luck, against $14 a trade for 100 shares before costs. The
  options' price is the problem again.
- Without the leverage it still made money, but less and less surely: at most 1 times the
  account (no borrowing), $6 a day.
- The other famous momentum rule, the last half hour following the first (Gao, Han, Li and
  Zhou, 2018), lost on both years.

Two things weaken its tests, said before its check:
- Trend following was picked partly because trend followers came out best of the bot's 96
  strategies in the real-price replay, which covered 2023 to 2026 and so the checking years
  too. The rule's settings are the paper's, unchanged, so nothing in them was fitted to those
  years, but the choice of the kind of idea wasn't blind to them.
- The paper's own years (2007 to April 2024) include the years kept apart (2020-2022), so for
  this idea those years are the authors' ground, not new. The checking years, all after the
  paper, are its real test.

To trade it for real, it would need a margin account of at least $25,000 (the day-trading rule),
shorting SPY, and share trading in the bot, which it doesn't have. Nothing changes until it
passes.

### The verdict (2026-11-06): failed its check

| Stage | Days | Days traded | In all | A day | Cautious end | Halves | Worst day | Largest drawdown | Green months |
|---|---|---|---|---|---|---|---|---|---|
| Exploring, 2023-2024 | 487 | 305 | +$11,932 | +$24.50 | +$5.31 | +$30.13, +$18.89 | -$778 | -$1,634 | 16 of 24 |
| Checking, 2025 to Nov 4 2026 | 462 | 282 | -$4,035 | -$8.73 | -$29.51 | -$1.37, -$16.10 | -$722 | -$6,923 | 6 of 23 |

By year: 2023 and 2024 made about $6,000 each, 2025 lost $825, and 2026 to Nov 4 lost $3,210.
It lost on long trades and short trades alike, and in 17 of 23 months. It lost before costs too:
of the $4,035, the cent a share came to $833 and the fees to $790, so $2,412 was the moves
themselves. So it isn't the fills: after the paper came out, SPY's breakouts stopped carrying on
to the close often enough to pay for the false starts. It doesn't go to the years kept apart.

Its forward record goes on each evening. Its first day, Nov 5 (SPY down 4%), made $1,480 on a
short: on a day like that it does what it should. The question it failed is the ordinary days in
between.

The checking years have now been seen for momentum in SPY's shares too: an idea built on its
opposite (selling breakouts, fading moves) couldn't be judged fairly on them.

## Idea 3: the best indicator rule (`ema-morning`, written down 2026-11-06)

The owner asked for "the best indicator we can come up with based on the data we have now, we
can vary all the numbers a normal trader would consider". The search (`indicator_search.py`)
was set before any result: 43 indicator rules (moving-average crossovers, RSI, Bollinger Bands,
MACD, VWAP crosses, opening-range and channel breakouts; trend or reversal; 1- and 5-minute
candles), 36 setups (morning, all day or afternoon; 1 or 3 trades a day; with or without
following the day's VWAP; $2 in, at, or $2 out of the money), and 48 exits (targets, stops and
time limits), each trade bought at the real ask and sold at the real bid by the minute, with
tastytrade's fees. 67,248 versions, on 2023-2024 only.

Only 9.7% of them made money; the average lost $5.22 a day. The best:
1. On 5-minute candles, when the 20-candle moving average crosses above the 50, buy a call;
   below, a put. Only from 9:45 to 11:30 AM, at most 3 a day, and only if SPY is on that side
   of the day's VWAP.
2. The option $2 in the money, bought at the ask the minute after the candle.
3. Sell at the bid at +100%, at -50%, after 30 minutes, or at 3:45 PM.

On the exploring years: $3,202 over 497 days on one contract a trade ($6.44 a day), 164 trades,
worst day -$205, largest drawdown -$408, 20 of 24 months green, both halves up.

Said before its check: in a search this size, the best of about 1,500 sets of entries can look
this good by luck alone (164 random morning trades, given the best of the 48 exits, scored
this well rarely, but there were 1,500 tries). The check is what tells.

### The verdict (2026-11-06): failed its check

| Stage | Days | Trades | In all | A day | Cautious end | Halves | Worst day | Largest drawdown | Green months |
|---|---|---|---|---|---|---|---|---|---|
| Exploring, 2023-2024 | 497 | 164 | +$3,202 | +$6.44 | +$2.14 | +$3.30, +$9.57 | -$205 | -$408 | 20 of 24 |
| Checking, 2025 to Nov 4 2026 | 459 | 139 days traded | -$86 | -$0.19 | -$6.49 | -$6.96, +$6.55 | -$266 | -$1,861 | 9 of 23 |

On days it hadn't seen, the best of 67,248 versions about broke even: what luck alone predicted.
It doesn't go to the years kept apart. Its forward record needs ThetaData's minutes, so it stops
with them.

## Idea 4: the opening range's break and retest (`opening-retest`, written down 2026-11-07)

The owner asked for a break-and-retest strategy that makes money over the years, trying
different ways it can work and different places to take profit and cut losses. The search
(`retest_search.py`) was set before any result:
- 5 levels: the opening range after 5, 15, 30 or 60 minutes, and the day before's high and low.
- 48 ways it works: 1- or 5-minute candles; a break closing past the level by nothing or 0.05%;
  a retest reaching it or within 0.05% of it, within 15, 30 or 60 minutes; entering on the
  retest candle or the first after it turning the break's way.
- 12 setups: with or without VWAP; 1 or 2 trades a day; $2 in the money, at it, or $2 out.
- 40 exits: the stop just past the retest or 0.1% wider; a target of 1, 1.5, 2 or 3 times the
  risk or none; held 30, 60 or 120 minutes or to 3:45 PM.
Each trade was bought at the real ask and sold at the real bid by the minute, with tastytrade's
fees. 114,900 versions, on 2023-2024 only.

Only 4.9% of them made money. The best:
1. The first 15 minutes' high and low. On 5-minute candles, SPY closes at least 0.05% past
   one of them.
2. Within an hour it comes back within 0.05% of it without closing 0.05% back through it, and
   then a candle closes the break's way, still past the level: buy a call (a put for a break
   down), at the money, if SPY is on that side of the day's VWAP. At most one a day.
3. The stop is 5 cents past the retest's extreme; no target; held to 3:45 PM.

On the exploring years: $3,879 over 497 days on one contract a trade ($7.81 a day), 363 trades,
both halves up ($10.04 and $5.58 a day).

Said before its check: this is weaker than idea 3 was (t 1.92 against 3.40), and in a search
this size the best can look this good by luck alone. Its neighbours look alike (the 5- and
15-minute ranges, waiting for the turn, one trade a day, no target and held long), which is a
pattern, not proof. The check is what tells.

### The verdict (2026-11-07): failed its check

| Stage | Days | Trades | In all | A day | Cautious end | Halves | Worst day | Largest drawdown | Green months |
|---|---|---|---|---|---|---|---|---|---|
| Exploring, 2023-2024 | 497 | 363 | +$3,879 | +$7.81 | | +$10.04, +$5.58 | | | |
| Checking, 2025 to Nov 4 2026 | 459 | 319 | +$1,367 | +$2.98 | -$9.35 | +$9.83, -$3.85 | -$205 | -$1,878 | 10 of 23 |

On days it hadn't seen it made a little, $1,367, but 23% of its trades won and its five best
days made $3,776, more than it all: 2025 +$1,958, 2026 so far -$590. That's within luck, and
the later half lost. It doesn't go to the years kept apart. Its forward record goes on nightly
while the bot records, as every idea's does.

## Idea 5: Dean's Strategy (`deans-strategy`, written down 2026-11-07)

The owner's design: one trade a day from 9:45 to 11:00 AM, the same risk every day, 1 : 2, from
two or three basic indicators confirming each other, chosen for the most green days a month.
The search tried 6,914,280 versions on 2023-2024 (deans_search.py; the plan, the search and the
result are in docs/DEANS-STRATEGY.md). Its pick: the stochastic (14) crossing on 1-minute
candles, with the 20 EMA on the 50's side and RSI (7) on 50's side on 5-minute candles agreeing;
one contract $1 in the money, out at $1.00 lost or $2.00 made, else at 3:45 PM. On 2023-2024:
497 trades, 9.08 green days a month, +$14.80 a day. Judged by the same rule as every idea, now
allowing for five.

### The verdict (2026-11-07): failed its check

On 2025-01-02 to 2026-11-04: 457 trades, +$378 in all, $0.82 a day (cautious end −$14.36),
halves −$3.35 and +$4.98, 7.39 green days a month (against 9.08 where it was found), won 37.2%,
10 of 23 months green. About break-even, and within luck. 2020-2022 stay unlooked at. It paper
trades in the bot as `deans-strategy` from 2026-11-09, for the owner's own forward record.

## Idea 6: selling put spreads every day (`put-spreads`, written down 2026-11-07)

The owner chose to try a different way of trading rather than another signal: selling SPY's
monthly options, the insurance seller's trade. sell_search.py ran 96 versions fixed beforehand
on 2023-2024 at ThetaData's end-of-day prices: put spreads or iron condors, 10, 16 or 30 delta,
$5 or $10 wide, about 45 days out, managed or held to expiry, one sold every trading day. 40 of
the 96 made money; none was clear of luck even there, and every one made less than holding SPY
with the money it tied up. Its pick, by the best cautious end: a 10-delta put spread $5 wide,
bought back at half the credit kept, else held to expiry: $4,453 over the two years ($9.00 a
day) on $12,367 at most tied up, where SPY made $6,662 with as much.

### The verdict (2026-11-07): failed its check

On 2025-01-02 to 2026-11-04: +$326 in all, $0.71 a day (cautious end −$35.83), halves −$9.55
and +$10.96. 18 of 23 months were green, mostly $150 to $450 each, but March and April 2025
(the tariff sell-off) lost $3,954 between them, the worst day −$2,417, the largest drawdown
−$6,304. On the $14,240 it tied up at most, holding SPY made $4,437 over the same days. The
insurance seller's trade as it's usually described: small steady gains, given back in a crash.
2020-2022 stay unlooked at.

## Idea 7: EMA, VWAP and RSI with $10 exits (`ema-vwap-rsi`, 2026-11-14)

The owner's design: a main indicator and two confirmations (Claude picked the 9 EMA crossing the
21, with VWAP and RSI agreeing), a call or a put by direction, out at $10 up or $10 down, and no
trades around big news until SPY breaks out after it. Tested through the bot's own engine at
real prices, with seven other dollar amounts (docs/EMA-VWAP-RSI.md, ema_vwap_rsi.py).

### The verdict (2026-11-14): failed on the exploring years, not checked

$10 / $10 lost $5,144 on 2023-2024 (2,306 trades, −$2.23 each, 44% won), for sure: even luck's
best end was −$6.80 a day. Every other amount lost too, $2.17 to $4.52 a trade. The signal won
as often as a coin would once the spread is paid. Nothing passed, so 2025-2026 stay unspent for
it. It counts as an idea tried.

## Ideas 8-12: what works for people online (2026-11-14)

At the owner's asking, after idea 7, five published ideas as their sources describe them
(docs/ONLINE-IDEAS.md, online_ideas.py): Option Alpha's opening range breakout sold as a credit
spread, Options Cafe's 5-minute opening range breakout, Theta Profits' 1:45 PM iron butterfly,
and the owner's EMA, VWAP and RSI signal sold as a credit spread ($10 either way, or held).

### The verdict (2026-11-14): all failed on the exploring years, not checked

All five lost on 2023-2024 at natural prices with tastytrade's fees. Option Alpha's opening
range spread came nearest: −$683 over two years, 72% of trades won, within luck. The owner's
signal sold lost for sure. Holding to 3:59 instead of 3:45 didn't help. 2025-2026 stay unspent
for all five, and the count of ideas tried is 12.

## What we learned that holds

- Buying same-day SPY options loses to what they cost, at every time of day and in either
  direction. That's the bot's 86 option buyers' problem.
- Selling them earned money in some years and lost in others. Nothing so far earns in all.
- Searching harder doesn't find an edge, it finds luck: the best of 67,248 indicator versions
  made money on the years it was picked from and broke even on the next two.
- Following SPY's intraday trends in shares, the best-documented intraday rule there is, made
  money in 2023 and 2024 and lost in 2025 and 2026. Two years of good results weren't enough to
  tell a lasting edge from a passing one, twice now: that's why every idea gets a check.
- Stops and closing early (3:45) cost credit spreads more than they saved.
- The bot's fee model charges nothing to sell an option to open; tastytrade charges $1. That
  flatters every credit spread by $1 a sold contract held to expiry. Fixing it changes the
  trading code, which is the owner's call.

## Next ideas

The owner asked on 2026-11-06 to keep the research going. Looked at after idea 2's check, on the
exploring years only:
- **SPY overnight, against the last hour.** After a sharp fall in the last hour (the worst tenth
  of days), SPY gained 0.17% on average by the next open, a known pattern (end-of-day selling
  that wasn't news). But that's about 25 nights a year: too few to pass the 100-trade rule, and
  on other nights there was little to it.
- **Selling the at-the-money straddle** (a call and a put at the same strike) and holding it to
  the close: about even at 10 AM, $13.48 a day at 3 PM. That's the same afternoon overpricing
  idea 1 used, which lost in 2020-2022 and is fading in 2026: not a new idea.
- **Intraday momentum in other markets** (the same published rule, on the most traded fund for
  each of gold, silver, oil, natural gas, long and medium Treasuries, the dollar, the euro and
  the yen; chosen before any of their days was looked at). Oil's and the three currency funds
  trade too thinly to test minute by minute (their whole session was there on 91%, 3%, 0% and
  0% of days; the bar, set beforehand, was 95%). On the other five, the moves were there: before
  costs every one made money in 2023-2024, $16,237 together had each traded the whole $25,000.
  But they cost more to trade than SPY for what they move (silver's fund is $26 a share, so a
  cent is 4 times SPY's share of the price), and a cent a share each way ate it all: the five
  together, each with a fifth of the account, lost $3,763 ($7.73 a day), and every variation
  lost too. Not written down: it fails before a check.

- **Stocks in play** (the same authors' 2024 rule for single stocks: each morning the 20 stocks
  trading most above their usual first five minutes, bought or sold short as their first five
  minutes broke out, with a stop a tenth of a typical day's range away, out at 4 PM). Tested on
  the US stocks Alpaca lists, from their own minutes. (Corrected 2026-12-23: this said "the delisted
  ones too". Alpaca's list has some of those, but leaves out most companies that merged or failed:
  27 of 35 checked by name, docs/NIGHT-AND-DAY.md. The result below is for the stocks it had.) It
  lost on every month of 2023-2024: -$46,852 on the $25,000 account, 7,941 trades, 7% of them winners. Two
  things did it. The stop is so tight that the breakout's own minute reached it in most trades,
  and a minute's candle can't show whether that came before or after the entry (counted against
  us, as the bot's tests always do). And a cent a share each way is a big share of so small a
  risk. With no slippage and no fees it would have made money (+0.13 of the risk a trade): the
  paper's results need fills nobody trading from home gets. A wider stop lost less but never
  made money. Not written down: it fails before a check.

- **Selling options a month or more out** (2026-11-06; the owner: "let's focus on options"). The
  options trade with the longest public record, never tested here before because every other
  price here was a same-day option's: each trading day, sell a SPY put about 45 days out, at the
  strike with about a 16% chance of finishing in the money, and buy back at half the credit or
  21 days before expiry (as tastytrade teaches it). ThetaData's end-of-day prices of the monthly
  expirations, sold at the bid and bought at the ask (about 3 cents a spread from the midpoint:
  fair), tastytrade's fees. June 2023 to 2024, while SPY rose 39% (41% with dividends):

  | Way of selling, on the money it ties up | Made | Worst fall |
  |---|---|---|
  | A put spread ($5 wide), half the credit or 21 days | +1% | -34% |
  | A put spread held to expiry | +36% | -42% |
  | A put alone, half the credit or 21 days | +12% | -6% |
  | A put alone, held to expiry | +20% | -14% |
  | A put alone, nearer the money (30% chance), half or 21 days | +28% | -20% |

  None beat simply holding SPY over the same months, in a market that rose almost without a
  break, which is when selling puts does best. Selling puts is a way of owning the market with
  its gains capped, so it earns about what the market earns, less. The protection a spread buys
  (the cheaper put below) costs most of what the sale brings in. Call spreads and iron condors
  lost outright. None passes the rule. Not written down.

What's next, in order:
0. **Day trades from now on** (the owner, 2026-11-06: "focus less on scalping and more on day
   trading"): a new idea is a day trade in SPY's same-day options, bought or sold and held for
   hours, closed by the end of the day. Not scalps.
1. **Watch the ideas forward**: the evening run keeps every idea's record from Nov 5 on.
2. The ThetaData plan has every SPY option's end-of-day price from 2020 until about Dec 5, 2026;
   the monthly expirations are being kept (far_options.py) for any later options idea.
