# The strike ladder: which option to buy

Asked on 2026-11-30 by the owner ("are you analyzing options really in depth with all the greeks
involved? what about different strike prices in and out of the money", then "sure" to this
plan). This plan was written and committed before any of its days was replayed. Code:
`src/spy0dte/strike_ladder.py`.

## The question

The option buyers buy the strike nearest SPY (at the money, a delta of about 0.50), with a tight
spread. Would they do better buying further out of the money (cheaper, and it needs a bigger move)
or further in the money (dearer, and it moves more like SPY itself)?

Delta is the option's move for each $1 SPY moves, and roughly the chance it ends in the money.
Choosing by delta, not by a number of strikes, keeps the choice alike through the day. A
same-day option's delta changes far more between strikes late in the day than in the morning.

## What's replayed

The option buyers among the replayable strategies (`real_prices.replayable`, less the credit
spreads), each through the bot's own engine at real option prices:
- at the exits in force on 2026-11-27, as they trade now;
- **as they are:** the option the strategy picks itself;
- **at a delta of 0.30, 0.40, 0.60 and 0.70:** the same entry, buying the option whose delta is
  nearest that.

**How the option is picked.** Delta is worked out the way the credit spreads already work it out
(`options.implied_vol` and `options.greeks`): from each option's own midpoint, with the time left
to the close.
- Only options within the strategy's own spread limit (`max_spread`) are looked at.
- The one whose delta is nearest the target is bought, if it's within 0.10 of it.
- If none is, the entry is skipped, as the bot skips an entry with no tight option today. Those
  skips are counted and described.

**What stays the same.** It's a research wrapper around the strategy's `_pick_option`, so the
trading code isn't changed (as `real_prices`' break-even stop is tested). Everything else is the
strategy's own: the entry, the exits in SPY's terms, the risk limits, the fees. A premium-based
exit is read on the option actually bought. Fills are the engine's: the ask in, the bid out, 250 ms
later, with fees.

**One contract a trade, as the bot trades.** A higher-delta option costs more and moves more with
SPY, so its wins and its losses are both bigger. The average delta and premium bought are
described beside each result.

## How it's judged

The rule for a variant in `real_prices.py`, as with the debit spreads:
- each delta against the strategies as they are, by day, all the option buyers together;
- each day's number is the day's total at that delta minus the day's total as they are;
- judged by `reward_risk._judged`, allowing for **16**: these 4 deltas, the debit spreads' 3
  widths, cost_ideas.py's 2 cheaper ways and the days-to-expiry test's 7 expirations. All of them
  ask the same question: another option for the same entry.

A **finalist** has its cautious end above zero and both halves of the days ahead.

**Described as well, never judged:**
- each strategy's result at each delta;
- the biggest fifth of days against the rest, and the morning against the afternoon;
- the trades' win rate, average win and average loss;
- the average delta and premium bought;
- the entries skipped for want of an option near the target.

## The days

**Explore** on 2023-01-03 to 2024-12-31.

**Check once** on 2025-01-02 to 2026-09-25, finalists only, at the same bar and the same sign
(`--check`, refused once run; the explore refuses to run again after it).

What's been seen of strike choice before, and how this handles it:
- **2026-09-28 onward:** cost_ideas.py has measured one strike in the money on every recorded day
  since 2026-09-28, so the check stops before then. Those days (to 2026-11-25) are replayed and
  described apart, never judged.
- **2023-2024:** the searches that chose Dean's Strategy's rule and tuned the TradingView ports
  tried strike offsets on these years, and their checks judged those rules on 2025-2026. That was
  for those strategies alone. "As they are" keeps the strike each was given, and the question here
  (one strike choice for every option buyer together) hasn't been asked of those days.

**No holdout is left.** 2020-2022 are spent for the 58 paper winners, which are most of these
strategies. A delta that passes the check is not switched on from this study: switching it on means
a delta picker in the trading code, which is the owner's call, and it would be judged on days to
come with its own rule written first.

It only measures. Nothing trades on it.
