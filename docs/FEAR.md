# Fear in the market

Asked on 2026-11-28 by the owner: "let's see if we can do some research on the fear in the
market and backtesting based on it". This plan was written and committed before any of its
numbers were worked out. Code: `src/spy0dte/fear.py`.

## The fear gauge

A daily reading from 0 (extreme fear) to 100 (extreme greed), built the way CNN's Fear & Greed
Index is described. It averages seven parts, each worked out at a day's close from that day and
the days before only:

| Part | Reading | Toward fear when |
|---|---|---|
| Momentum | SPY's close against its 125-day average | it's lower |
| Strength | stocks at a 52-week closing high minus those at a low, as a share of the stocks priced $5 and up | lower |
| Breadth | over 20 days, the volume of stocks that rose minus those that fell, as a share of all | lower |
| Put/call | the 5-day average of SPY's options' put volume over call volume | higher |
| Volatility | VIX against its 50-day average | higher |
| Safe havens | SPY's 20-day return minus long Treasuries' (TLT) | lower |
| Junk bonds | high-yield bonds' (HYG) 20-day return minus 7-10 year Treasuries' (IEF) | lower |

Each part becomes a score from 0 to 100: where today's value ranks among the 252 trading days to
today. A part pointing toward fear is turned round, so 0 is always fear. The gauge is the average
of the parts that day has, and needs at least five of the seven. CNN's bands are used as they
publish them: under 25 extreme fear, under 45 fear.

**Sources:**
- every listed stock's daily candles from Alpaca, since 2019-11;
- SPY, TLT, HYG and IEF's daily candles from Alpaca, adjusted for dividends;
- VIX from Cboe;
- the put/call volume from ThetaData's SPY options to 2026-11-06, then the bot's own recording.

The gauge is known at a close, so it's used for the session after it.

## The three questions

Each is about days the gauge read fear (under 45) and extreme fear (under 25), set against all
other days.

1. **Calls or puts on fearful mornings.** For every entry the minute history keeps since 2023
   (each strategy's own exits), how far SPY went its way, in dollars. Each day gives one number:
   the calls' average move minus the puts'. Fearful days are compared with the others on that
   number. Plus means buying the dip did better; minus, riding the fear. That's 2 tests.
2. **The strategies in fear.** Each strategy's trades at real option prices, as it trades now
   (once_a_day.py's replay), added up by day. There's 1 test for all strategies together in
   each band, and 1 for each strategy family (as the app groups them) in fear only. A fearful
   day doing worse is the same as sitting it out beating sitting out as many random days.
3. **SPY after fear.** SPY's close-to-close return over the next 1, 5 and 20 sessions after a
   fearful close, against after the others. The 5- and 20-day returns overlap, so days of the same
   month are counted together. That's 2 bands × 3 horizons = 6 tests.

`TRIED` is all of them: 2 + 2 + the number of families + 6. Every test is two-sided, a difference
of means with its standard error across days (or months).

**Explore** on 2023-01-03 to 2024-12-31. A finalist has p under 0.05 / `TRIED` there.

**Check once** on 2025-01-02 to the last day each source has (about 2026-11-13), only for
finalists, at the same bar and the same sign (`--check`, refused once run).

These years have been used before for nearby questions: the market factors' VIX and momentum,
and the swing rules' fear-spike and put/call rules. So a pass is evidence, then a forward record
before it changes a trade.

## Also

The gauge goes on the app's Today page as information, with each part shown, whatever the
research finds. Nothing trades on it.

## Explored (2026-11-28): no finalist, so nothing was checked

The gauge reads as it should on days whose mood is known:

| Day | Reading |
|---|---|
| 2025-04-08 (the tariff crash) | 1.4, extreme fear |
| 2024-08-05 (the yen carry unwind) | 7.4, extreme fear |
| 2023-10-27 | 16.9, extreme fear |
| 2024-07-16 (the summer's highs) | 79.7, extreme greed |

On 2023-2024, 26% of sessions followed a fearful close and 6% an extreme one.

None of the 27 tests reached the bar (0.05 / 27 = 0.00185). The nearest:

| Question | Fearful days | Other days | p |
|---|---|---|---|
| Candle-pattern strategies, a day | +$15.73 | −$14.71 | 0.044 |
| All strategies together, a day | +$598 | −$498 | 0.10 |
| SPY over the next 5 sessions | +0.90% | +0.32% | 0.10 |
| SPY over the next 20 sessions | +2.78% | +1.47% | 0.14 |
| Calls' move minus puts' (fear) | +$0.015 | +$0.010 | 0.89 |

**What it says:**
- **The strategies.** They did better after fearful closes, but within luck. That fits what's
  known: fearful days are bigger days, and the bot moves like a set of straddles.
- **SPY afterwards.** It rose a little more after fear, the buy-the-dip lean, also within luck.
- **Calls against puts.** On fearful mornings neither went further than the other.
- **Too few to judge.** Extreme fear's 5- and 20-day questions had fewer than 10 separate months on
  their side.

The check ran with none (`check.json`), so 2025-2026 stay unspent for these questions. The gauge
goes on the app as information.

## On the app

The Today page's **Fear and greed** card shows the gauge at the close before the day shown, its
seven parts with their scores, and the last 90 closes. The evening run keeps it up to date ("keep
the fear gauge"). Put/call ends on 2026-11-06 with ThetaData's file, so the live reading averages
the other six parts. The bot's own put/call file was meant to come from the recorder's options-market
file, which tastytrade's feed never filled. On 2026-11-27's close it read 14.5, extreme fear.
