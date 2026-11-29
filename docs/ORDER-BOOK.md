# Does the order book tell SPY's next move?

Asked by the owner on 2026-11-28 ("yes", to testing Level 2). This plan was written and committed
before any of its numbers were worked out.

## The data

SPY's order book on NYSE Arca, bought from Databento with the owner's free credits
(`databento_book.py`). There are 132 trading days, 2026-05-15 to 2026-11-20 (11/23 couldn't be
had). Each day is kept as one row a second, 9:30 AM to 4:00 PM:
- the ten best prices on each side and the shares at each;
- that second's trades by the side that started them;
- the shares newly offered and cancelled on each side.

Arca is SPY's own exchange but holds only part of its trading, so this is part of the whole book.

## The readings

Each is worked out at the end of every minute from 9:45 to 3:30, from the 5 minutes before it
only. Each is signed so that plus means buyers:

1. **Top imbalance:** (shares at the best bid − at the best ask) ÷ both, averaged over the 5
   minutes.
2. **Depth imbalance:** the same over all ten levels each side.
3. **Walls:** (the largest single level on the bid side − the largest on the ask side) ÷ both,
   averaged.
4. **Pulled orders:** (shares cancelled on the ask side − on the bid side) ÷ both, over the 5
   minutes. Offers pulled away from the price are read as buyers' pressure.
5. **Who's in a hurry:** (shares traded by buyers lifting the ask − by sellers hitting the bid) ÷
   both, over the 5 minutes. This is the order flow the bot already estimates, measured here on
   Arca's own book.

## The question and how it's judged

Does a reading tell how far SPY's midpoint moves in the next **5, 15 or 30 minutes**? The move is
measured from one second after the reading, so it never uses that minute's own data.

That's 5 readings × 3 horizons = **15 tests**:
- Within each day, the reading and the move are ranked against each other (Spearman's rho, every
  minute from 9:45 to 3:30 that the horizon fits in the session).
- The day's rho is one number, so overlapping minutes inside a day never count as many. A test is
  the average of the days' rhos against zero, with its standard error from the spread across days.
- Either sign counts: a reading the move goes against is as useful as one it follows.

**Explore** on 2026-05-15 to 2026-08-31 (about 76 days). A finalist has a two-sided p under
0.05 / 15 there.

**Check once** on 2026-09-01 to 2026-11-20 (about 56 days), only for finalists, at the same bar
and with the same sign (`--check`, refused once run).

**What a pass would and wouldn't mean.** It would say the book tells the next minutes, not that a
trade on it pays. A pass goes on to its own written plan:
- a strategy buying SPY's same-day option on the reading, at the real option prices of these
  days, after costs;
- then a forward record from the bot's own top-of-book file (`data/book/`, recorded from
  2026-11-24), the only part of the book the bot sees live.

Nothing trades on this study.

## Explored (2026-11-28): three finalists

Over 74 days (2026-05-15 to 2026-08-31), with the bar at p < 0.0033:

| Reading and horizon | Average day's rho | Days it pointed right | p |
|---|---|---|---|
| Top imbalance, next 30 min | +0.094 | 66% | 0.0000015 |
| Depth imbalance, next 30 min | −0.076 | 35% (the other way, 65%) | 0.00085 |
| Top imbalance, next 15 min | +0.053 | 66% | 0.002 |

Nothing else reached the bar: the walls, the pulled orders, and who traded in a hurry. The depth
reading is read the other way round from the top one. More shares waiting all down the bid side
went with SPY falling over the next half hour, and more shares at the best bid with it rising.

These three are checked once, next, on 2026-09-01 to 2026-11-20.

## The check (2026-11-28): none passed

On 58 days (2026-09-01 to 2026-11-20), with the bar still at p < 0.0033:

| Finalist | Explored | Checked | Days it pointed right | p |
|---|---|---|---|---|
| Top imbalance, next 30 min | +0.094 | +0.003 | 55% | 0.90 |
| Top imbalance, next 15 min | +0.053 | +0.005 | 55% | 0.78 |
| Depth imbalance, next 30 min | −0.076 | −0.039 | 59% (the other way) | 0.072 |

The top imbalance's lean over the summer was gone by the autumn. The depth reading still leaned
the same way but about half as much, within luck. So on Arca's book, at the minutes the bot can
act on, the order book told SPY's next move no better than chance. Faster horizons (seconds)
weren't asked: the bot can't act on them, and an option's spread is wider than what they're
worth.

September to November are now spent for these readings. A new order-book idea is judged on days
the bot records from now on (`data/book/`), or on more bought days, with its own plan.
