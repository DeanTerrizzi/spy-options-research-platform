# The TradingView indicators, paired

The owner (2026-11-09), after the tuning failed its check: "do some extensive research for each
one, pair them with one or two indicators and vary the entry and exit based on strength and
weakness in one direction. then experiment with scalping and intraday trading. do this for all the
tradingview indicators."

This plan was written on 2026-11-09, before any paired version was tried, and is kept as written;
results are added below it with their date. `tv_pairs.py` does it, on `tv_tuning.py`'s tester (the
exploring arrays' real option quotes, bought at the ask at a candle's end, sold at the bid, the stop
first within a minute, tastytrade's fees). It only measures until a version passes. The owner's
2026-11-06 choice of day trades on R : R exits stands for the bot; the scalps and time limits here
are tried at the owner's asking and change nothing unless one passes.

## The signals

Each TradingView port at its published settings (docs/TRADINGVIEW.md), on SPY's 1, 3, 5 and
15-minute candles, regular hours, counted on through the days:
- DeMARK's perfected 9, Sequential 13 and Combo 13, stop at each one's risk level;
- Zeiierman's Rolling Candle Profile BUY and SELL, stop past its anchor or the last 5 candles;
- Zeiierman's profile levels, as the bounce and as the break, stop a buffer past the level;
- theUltimator5's Wyckoff entry, and its events (a Phase C test, SOS/SOW, LPS/LPSY or Phase E as
  each is confirmed), stops as in the tuning.

## Strength and weakness in the trade's direction

Seven readings on the same candles, each judged against the trade's side (a call's up, a put's
down), in two states:
- **ADX (14):** strong with it (ADX 25 or more, its DI on the trade's side); weak (ADX under 20).
- **RSI (14):** with it (on the trade's side of 50); stretched against it (30 or less before a call,
  70 or more before a put).
- **EMA (20):** with it (the close on the trade's side and the EMA sloping its way over 3 candles);
  against it (the close on the other side: a pullback).
- **VWAP (the day's):** the close on the trade's side; on the other side.
- **MACD (12, 26, 9):** its histogram on the trade's side and growing its way; on the other side.
- **The day:** the close on the trade's side of the day's open; on the other side.
- **Choppiness (14):** trending (under 50); choppy (over 61.8).

**Pairs:** no reading, any one reading in either state (14), or two readings of different kinds,
each in either state (84): 99 in all.

## Entries and exits

- **Entry:** at the signal candle's close, or confirmed: at the close of the first of the next 3
  candles to close beyond the signal candle's high (a call) or low (a put), the stop unchanged.
- **Direction:** as the indicator means it, or the reverse (the stop the same distance the other
  way).
- **Around:** 9:50 AM to 3:00 PM or 9:50 to 11:30; at most 1 or 3 entries a day, one position at a
  time; the strike nearest SPY or $1 in the money.
- **Scalps:** the stop 0.5 or 1 times the signal's, a target of 0.5 or 1 R, out after 5, 15 or 30
  minutes (12 exits).
- **Day trades, R : R:** the stop 1 or 1.5 times, a target of 1, 2 or 3 R or none, out at 3:45 PM
  (8 exits).
- **Day trades, strength fades:** the stop 1 or 1.5 times, no target, and out at the close of the
  first candle on which a reading turns against the trade: the close crosses the EMA (20) or the
  VWAP, RSI crosses 50, MACD's histogram crosses zero, or the DIs cross (10 exits).

About 95,000 versions for each of 36 signal sets, 3.4 million in all.

## The days, finalists and the bar

- **Explore: 2023-01-03 to 2024-12-31** (searched once before, for the tuning; a new search on them
  is exploring, as often as needed).
- **Finalists:** for each indicator (DeMARK, the Rolling Candle Profile, the profile levels,
  Wyckoff) and each style (scalp, day trade), the qualifying version (100 or more trades, both
  halves of the days making money) with the highest cautious end of its mean day (the mean less
  1.645 standard errors, every exploring day counted, $0 a day without a trade): at most 8.
- Each finalist is built as a strategy and replayed through the bot's engine on the exploring days
  before its check, with a test holding it to the tester's signals.
- **Check: 2025-01-02 to 2026-11-06**, once each, through the bot's engine at real prices, by The
  One's rule (`the_one.judged`): the cautious end of the mean day above zero allowing for every
  version judged on these days (the 7 default ports, the 3 tuned finalists and these finalists),
  both halves making money, and at least 100 trades.
- **Holdout: 2020-2022**, once, for a finalist that passes (not Wyckoff's: its 2016-2022 are
  spent); then forward from the next trading day, in paper trading.

## The search (2026-11-09)

32 signal sets (the plan's 36 was a miscount: 8 signal kinds on 4 candle sizes), 95,040 versions
around each (`research/tv-pairs/explore-*.json`). Two details fixed in writing the tester: the
readings are judged at the entry candle (the signal's, or the confirming one's), and a bounce trades
its strongest level touched (once a day), not the next strongest when that one's spent.

| | Scalps: traded, made money, qualify | Day trades: traded, made money, qualify |
|---|---|---|
| DeMARK 9-13 | 306,576, 67,799, 532 | 423,432, 136,530, 9,879 |
| Rolling Candle Profile | 117,264, 20,049, 701 | 166,644, 39,738, 4,393 |
| Profile levels | 257,832, 42,685, 763 | 383,976, 108,023, 13,531 |
| Wyckoff | 106,752, 34,559, 0 | 140,580, 37,600, 0 |

**The finalists** (mean a day over the 497 exploring days, its cautious end, and a trade):

| | Signal, candles | Paired with | Entry | Exit | Exploring days |
|---|---|---|---|---|---|
| `exhaustion-9-pairs-scalp` | perfected 9, 5-min | VWAP with it, MACD with it | confirmed, reversed, all day, 3 a day, $1 in | stop 1x, 0.5 R, 30 min | 205 trades, +$2.00 a day (+$0.16), +$4.84 a trade |
| `exhaustion-9-pairs-day` | perfected 9, 3-min | VWAP with it, MACD with it | confirmed, reversed, all day, 1 a day, $1 in | stop 1x, 3 R | 216 trades, +$9.79 (+$4.11), +$22.52 |
| `rolling-profile-pairs-scalp` | BUY/SELL, 5-min | ADX strong with it, MACD with it | at once, as meant, all day, 3 a day, nearest | stop 1x, 1 R, 30 min | 203 trades, +$2.65 (+$0.34), +$6.50 |
| `rolling-profile-pairs-day` | BUY/SELL, 3-min | ADX strong with it, trending | at once, as meant, all day, 3 a day, $1 in | stop 1x, 3 R | 378 trades, +$11.84 (+$4.12), +$15.57 |
| `sr-bounce-pairs-scalp` | bounce, 5-min | ADX strong with it, MACD with it | at once, reversed, all day, 1 a day, nearest | stop 1x, 1 R, 30 min | 102 trades, +$1.07 (+$0.23), +$5.22 |
| `sr-break-pairs-day` | break, 5-min | none | confirmed, as meant, 9:50-11:30, 1 a day, $1 in | stop 1.5x, 3 R | 152 trades, +$10.86 (+$4.82), +$35.52 |

Wyckoff has no finalist (it never reached 100 trades). Every finalist trades with the move: the
DeMARK and bounce signals reversed into continuation bets, and the readings asking for strength on
the trade's side. The scalps make a few dollars a trade before the check; the day trades more. Each
is built as a strategy (`tradingview.PAIRED`, on `Gauges`), and a test holds each to enter on the
tester's candles, sides and stops. Allowing for every version judged on the check's days, the bar
is set for 16 (the 7 default ports, the 3 tuned finalists, these 6).

## Through the engine, and the check (2026-11-09)

Kept in `research/tv-pairs/check.json`, never redone. On the exploring days the engine kept each
finalist's result (within a few trades and dollars; the two level finalists trade more there, as
before, from the morning's rebuild of their levels).

| | Exploring days, engine | **Check, 2025-01-02 to 2026-11-06** | Check: halves (a day) | By year (a trade) | Cautious end (16 judged) |
|---|---|---|---|---|---|
| `sr-bounce-pairs-scalp` | 141 trades, +$4.80 a trade | 146 trades, **+$6.13 a trade**, +$1.94 a day, 56% won | +$2.58, +$1.31 | 2025 +$6.92, 2026 +$5.44 | -$1.77 |
| `sr-break-pairs-day` | 192, +$25.62 | 218, +$4.20, +$1.98, 35% | +$0.83, +$3.13 | -$0.13, +$8.60 | -$12.68 |
| `exhaustion-9-pairs-scalp` | 193, +$5.84 | 192, +$2.57, +$1.07, 58% | +$2.65, -$0.50 | +$4.30, +$0.20 | -$3.74 |
| `exhaustion-9-pairs-day` | 214, +$21.16 | 219, +$1.35, +$0.64, 30% | +$13.63, -$12.28 | +$25.07, -$31.39 | -$13.14 |
| `rolling-profile-pairs-day` | 359, +$14.24 | 346, +$0.48, +$0.36, 38% | -$9.59, +$10.27 | -$10.70, +$13.47 | -$19.39 |
| `rolling-profile-pairs-scalp` | 203, +$7.24 | 179, -$4.21, -$1.63, 41% | +$0.45, -$3.71 | -$0.85, -$7.24 | -$6.43 |

**None passes**, so the holdout isn't run and none trades. Unlike the tuning's finalists (each lost
$8 to $16 a trade on these days), five of these six made a little money on them, most of it too
unsteady to tell from luck. The nearest is `sr-bounce-pairs-scalp`: Zeiierman's levels' bounce
traded the other way (a bounce off support: a put, betting the level gives way) only when ADX shows a
strong trend on the trade's side and MACD agrees, out at 1 R or after 30 minutes: up in both years
and both halves, but about $6 a trade on 146 trades is short of a bar that allows for 16 versions
judged on these days (its cautious end -$1.77 a day).

**What it says:** pairing the indicators with strength in the trade's direction turned the tuning's
losses into something near break-even after costs; the scalps on a strong, agreeing trend did best.
It isn't an edge the bar can tell from luck yet. Days from 2026-11-09 on are the only ones left that
none of these versions has seen.

## The forward test (the rule written 2026-11-09, before it began)

The owner (2026-11-09): "sure, you can do that", to paper trading the finalists as a forward test.
All six paper trade from 2026-11-10, the bot's next start, each in its own account as every
strategy does, with the exits the search chose (kept out of the nightly exit choice, as Dean's
Strategy is). Their fills are the paper trader's, on the live quotes: the real test.
- **Judged once each,** by The One's rule (`the_one.judged`) over its days from 2026-11-10 (every
  trading day counted, $0 a day it didn't trade): the cautious end of its mean day above zero
  allowing for the 6 in this test, both halves making money, and at least 100 trades.
- **When:** on its 100th paper trade, or on 2027-11-09 if it hasn't reached 100 by then (then too
  few to judge: it fails).
- Nothing about them changes in the meantime; a changed version is a new strategy with its own test.
  A pass is reported to the owner; it moves nothing toward real money on its own (readiness.py's
  bar is the owner's).
