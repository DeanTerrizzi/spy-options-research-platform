# Catching sharp moves sooner

The owner (2026-11-10): "I want us to try to see if we can maybe find a strategy to scalp sharp
moves as early as possible", then "in realtime right now ... there was a sharp move today but I
think we would've gotten in too late. is there any way to scan it sooner?", and "sure" to building
it. This plan was written that afternoon, before any of it was built or run. Results are added
below it with their date.

## What was measured first (2026-11-10, descriptive)

The bot's move watcher (`moves.MoveWatcher`) already checks every 5-second bar and alerts when SPY
has moved 0.25% within 5 minutes. Replayed on the 32 recorded days since 2026-09-28:

| Rule | Alerts a day | Became a 0.25% move the same way within 5 minutes |
|---|---|---|
| 0.25% in 5 min (the alert) | 2.0 | all |
| 0.20% in 3 min | 2.1 | 58% |
| 0.15% in 2 min | 3.2 | 33% |
| 0.10% in 1 min | 5.2 | 19% |

On 2026-11-10 the 0.20% rule fired 25 seconds before the alert. The alert itself isn't late: the
moves are fast (that morning's went from nothing to 0.27% in about 2 minutes). What is late is
the strategies: the ones that trade moves decide only when a 5-minute candle closes, plus 6
seconds, so they act up to 5 minutes after a move starts.

## 1. Two paper twins: the same rule, deciding at different speeds

- **`early-move`:** decides on every 5-second bar, the moment SPY has moved at least 0.20% within
  3 minutes (the trade-off above, chosen before any trade was looked at).
- **`early-move-candle`:** the identical rule, decided only when each 1-minute candle closes.

**The rule, for both:**
- **Entry:** in the direction of the move: a call after a rise, a put after a drop. Regular hours
  only, entries 9:31 AM to 3:00 PM, at most 3 a day, one at a time; after a move fires, the next
  can't for 15 minutes (as the alert).
- **Stop:** where half the move is given back (its middle).
- **Target:** 1 times that risk. Out after 10 minutes at most, or at 3:45 PM.
- **Everything else is the bot's as it is:** the option nearest SPY, a spread no wider than $0.05,
  the news pauses, its fills and fees.
- Both keep these exits (in `exits.OWN_EXITS`), never a ratio chosen from the past.

**The forward test:** both paper trade from 2026-11-11.
- Each is judged once, at its 100th trade or on 2027-11-10, by The One's rule (`the_one.judged`)
  allowing for the 2.
- Beside it, what reacting sooner was worth: the difference between the twins, trade for trade
  where both took the same move, and in all.
- The nightly backtest replays the recorded 5-second bars, so `early-move` acts on the same bars
  there as live. The real-price replay (minute candles only) can't show the difference, so these
  two are judged on the paper record.

## 2. Does order flow warn early? (the 28 recorded days, descriptive)

The recorder keeps SPY's buy and sell volume every 5 seconds (`data/flow/`), estimated from each
trade against the quote. Measured once on every recorded day with flow, before anything is built
on it:
- **Before each sharp move** (the alert's rule on the 5-second bars, its start the window's
  extreme price): how often a one-sided burst came the same way in the 60 seconds before the
  move started, against how often one came in any 60 seconds.
- **The burst:** a 5-second bucket whose buy-minus-sell share is at least 0.6 one way, on at
  least 3 times the day's median bucket volume so far.
- **After each burst:** how often SPY moved 0.10% its way within 60 seconds, against how often it
  did from any bucket.

It's 28 days, so it can only say whether this is worth building on. Nothing trades on it.

## Order flow, measured (2026-11-10): no early warning

Every recorded day with both the flow and 5-second bars (28 days, 2026-09-30 to 2026-11-10), by
the burst rule above:

| | Came | By chance |
|---|---|---|
| Sharp moves (0.25% in 5 min) with a same-side burst in the minute before they began | 6 of 60 (10%) | about 16% (a burst either way in 32% of minutes) |
| SPY moving 0.10% a burst's way within 60 seconds | 1% of 5,636 bursts (201 a day) | 1% from any 5 seconds |

The buying and selling the recorder estimates every 5 seconds doesn't lead SPY's sharp moves: they
came after a one-sided burst less often than chance, and a burst said nothing of the next minute.
It's an estimate (each trade against the quote), in 5-second buckets, from the bot's feed. A
faster or fuller feed might show something these don't, but nothing here is worth building on.
The twins above are the remaining test.
