# Which entries to skip

The owner, 2026-11-14, answering "If you want to keep going, I'd look at which entries to skip
in the first place, since that's where the money goes" (docs/WORTH-HOLDING.md found the losses
come from the entries and their stops, not from holding on): "sure".

This is the plan, written and committed before any rule was counted. The code is
`src/spy0dte/skip_entries.py`. It only measures: no trade changes.

## What's been asked already

- **Facts at entry, one at a time:** conditions.py groups every trade by each fact known at entry
  (time, VIX, trend, choppiness and more). Nothing held up.
- **A model of them all:** ml.py and edge.py. Neither beat chance.
- **The time of day:** timeofday.py (no half hour pays) and morning.py (entries 9:45 to 11:00
  only: failed).
- **Only the first trade of the day:** docs/ONCE-A-DAY.md. On 2023-2024 the second and later
  trades, taken after a stop, lost the most. The group that looked best once a day failed its
  check.

None of them asked about the day so far: how the strategy's own trades have gone today, and how
SPY has moved. That's what's new here.

## The rules (4, fixed before any was counted)

1. **After a loss:** skip a strategy's entries once one of its trades has lost today.
2. **After two losses:** skip them once two have.
3. **On a quiet day so far:** skip any entry while SPY's range so far (its high less its low
   since 9:30) is under the usual range by the same minute. The usual range is the middle value
   of that range on the 20 full trading days before (worth_holding.py's way, minute by minute).
4. **Against the day:** skip an entry whose direction is against SPY's move from the open so
   far (a call while SPY is under its open, a put while it's over).

Everything a rule uses is known at entry:
- SPY's candles that ended a full minute before the entry's minute.
- The strategy's trades today that were over by then. A strategy holds one trade at a time, so
  every earlier trade of its day is over before its next entry.

## The trades and the exits

- **The trades:** the 100 option buyers' trades of docs/WORTH-HOLDING.md, 2023-2024, at real
  option prices (data/research/worth-holding/days/). No new replay is needed to explore.
- **Two exits:** as traded now (each strategy's ratio in force on 2026-11-13, else 2:1) and no
  target (held to the stop or the close). 8 comparisons in all.

## How it's judged

**Against skipping as many trades at random, by day.** While the average trade loses, skipping
any trades "helps", so losing less proves nothing (CLAUDE.md, "Conditions and the report card").
- On each day, a rule skips some number of trades.
- Skipping that many at random would be worth that number times the day's average trade.
- The rule's edge that day is what its skipped trades lost, less what random ones would have.

**A finalist:**
- The cautious end of its average day's edge is above zero, allowing for 136 comparisons: these
  8 and the 128 asked about the same trades on the same days (docs/WORTH-HOLDING.md).
- Both halves of the days are up.

**Then the full engine.** The shortcut can't see the entries a skip makes possible: a strategy
that skips a trade is free to take another sooner. So a finalist is traded by the bot's own
engine with the rule built in, on the same days, against the same bar.

**Then the check, once.** 2025-01-01 to 2026-11-04, only for a finalist that passed the full
engine. Refused once run. As in docs/WORTH-HOLDING.md, those days are weaker evidence, because
the report card looked at them. So a rule that passes is judged on the days from 2026-11-05
before anything trades it, and switching it on is the owner's call.

## Described for each rule (not judged)

- How many trades it skipped, and what they made on average against the trades it kept.
- What it would have saved against the trades as they are (not against random).
- Its edge on SPY's biggest fifth of days and on the rest.

## The exploring years, 2023-2024 (2026-11-14)

All 497 days, 74,198 trades (data/research/skip-entries/explore.json). As they are, they lost
$109,741 as traded now.

**None is a finalist,** so nothing went through the full engine and the check ran with none.

| Rule | Trades skipped | Skipped, a trade | Kept, a trade | Saved against as is | Edge over random, a day (luck's range) |
|---|---|---|---|---|---|
| After a loss | 37,337 | −$2.31 | −$0.63 | $86,347 | −$151 (−$318 to +$16) |
| After two losses | 18,085 | −$2.31 | −$1.21 | $41,701 | −$134 (−$258 to −$11) |
| On a quiet day so far | 41,617 | −$2.60 | −$0.05 | $108,064 | −$301 (−$453 to −$149) |
| Against the day | 29,730 | −$2.42 | −$0.85 | $71,837 | +$13 (−$269 to +$295) |

As traded now; no target came out the same way.

**What each one shows:**
- **Against the day:** within luck overall, and two different days inside it. On SPY's biggest
  fifth of days, skipping trades against the move gained about $600 a day: on a trend day, the
  trades fighting it lose. On the rest it cost $95 to $147 a day, because on ordinary days the
  trades against the morning's move did better. That's the day's shape again, which
  docs/DAY-TYPES.md found can't be told ahead.
- **On a quiet day so far:** it skipped 56% of the trades and saved 98% of the loss. The trades
  it kept lost 5 cents each on average. Skipping 56% at random across all days would have saved
  about $61,600 of the $109,741, so most of what it saved came from leaving out the quiet days'
  trades, which lose more. Within a day it did worse than random, beyond luck: on a day that
  turned busy, the trades taken after it turned did worse than those taken before. The judged
  test compares within days on purpose, so it gives no credit for picking out quiet days. That
  question already has its own test, decided ahead: skipping the days the 9:45 big-day flag
  calls quiet, judged once at 40 such days (docs/BIG-DAYS.md). And with the quiet days' trades
  left out, what's left only came to about break-even, not a profit.
- **After a loss, after two:** the plain totals look good (skipped trades lost $2.31 each, kept
  ones $0.63). Within a day they did worse than random. Both readings are biased here, as
  docs/ONCE-A-DAY.md found for the same kind of rule:
  - The plain total favors the rule. Bad days bring many losses, so they bring many skips.
  - The comparison with random trades of the day works against it. The loss that triggers the
    rule is kept, and it pulls the day's average down.

  The once-a-day study's group check is the fairest answer to "stop after the first trade". It
  failed on 2025-2026.

## What it means (2026-11-14)

- **No rule from the day so far picks the losing entries out of a day beyond luck.** The
  nearest, skipping trades against SPY's move, wins on trend days and loses on the rest.
- **Quiet days are where the most is lost,** which was already known (a day is decided by how far
  SPY moves). Skipping them left a strategy set that about breaks even, not one that makes money.
  The 9:45 flag's forward test is the honest way to judge acting on it.
- **2025 to 2026-11-04 stay unchecked for these rules.** A changed rule (against the day only on
  busy days, for one) would be formed after seeing these results, so it can only be judged on
  days to come.
