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

## What it found (2026-11-30)

Explored on 2023-01-03 to 2024-12-31: 497 days, 106 option buyers asked and 105 ran (stressed-breakout
reads VIX, which these days' replays lack). The kept result is
`data/research/strike-ladder/explore.json`.

**No delta was a finalist: buying at the money, as the strategies do now, was as good as any.** The
check ran with none (`check.json`). Its days (2025-01-02 to 2026-09-25) stay unspent for strike
choice, and the recorded days after them weren't replayed: the code describes those only alongside
a finalist.

| Delta bought | A day against as they are | Cautious end to best | Halves | Strategies better / worse |
|---|---|---|---|---|
| 0.30 | −$119 | −$327 to +$88 | +$1, −$239 | 32 / 71 |
| 0.40 | −$69 | −$173 to +$36 | −$5, −$132 | 37 / 67 |
| 0.60 | +$15 | −$69 to +$99 | −$27, +$56 | 61 / 43 |
| 0.70 | −$56 | −$189 to +$78 | −$104, −$7 | 43 / 61 |

The trades, described, at one contract each:

| | Trades | A trade | Won | Average win | Average loss | Delta bought | Price paid | Skipped, no option near |
|---|---|---|---|---|---|---|---|---|
| As they are | 80,623 | −$1.11 | 23% | $98 | −$31 | 0.50 | $1.02 | 141 |
| 0.30 | 79,658 | −$1.87 | 20% | $70 | −$19 | 0.30 | $0.48 | 2,719 |
| 0.40 | 78,345 | −$1.58 | 22% | $85 | −$26 | 0.40 | $0.73 | 5,709 |
| 0.60 | 77,633 | −$1.06 | 24% | $111 | −$37 | 0.60 | $1.38 | 5,220 |
| 0.70 | 76,483 | −$1.53 | 24% | $123 | −$42 | 0.70 | $1.82 | 4,410 |

- **Out of the money loses more.** The cheaper option needs a bigger move, and its wins shrank more
  than its losses: at 0.30 a trade lost $1.87, against $1.11 at the money.
- **In the money is bigger both ways.** On the biggest fifth of days 0.60 and 0.70 made more than as
  they are (+$206 and +$283 a day), and on the rest they lost more (−$33 and −$141). That split is
  hindsight, described and never judged: a day's range is known only after its close.
- **Every delta loses.** −$1.06 to −$1.87 a trade. No choice of strike turns these strategies'
  trades into money.
- **Fewer trades flatter each delta** (from the research audit, 2026-11-30). Every delta traded
  fewer trades than as they are (965 to 4,140 fewer), partly the entries skipped for want of an
  option near the target. While the average trade loses $1.11, trading less alone is worth +$2.16,
  +$5.10, +$6.69 and +$9.26 a day to 0.30, 0.40, 0.60 and 0.70, and the judgment doesn't set that
  against skipping as many trades at random. It favoured the deltas, and still none was a finalist.
  About 45% of 0.60's +$15 a day is that alone. A trade at 0.60 lost $1.06 against $1.11, which is
  no difference that matters. A later version needs a random-skip control.
- **The ladder is coarse.** With SPY's strikes $1 apart, a same-day option's delta jumps about 0.15
  from one strike to the next in the morning. So a target can fall between strikes: 0.40 was skipped
  more often than 0.30.
- **Each strategy at each delta** is in explore.json, described only, never recommended.

**What it means:** the strategies already buy the right option. The strike was never where their
losses came from.

**Other looks at strike choice on these days, named for the record** (each would only raise the
bar, and no delta's cautious end was above zero at 16):
- On 2023-2024: Dean's Strategy's search and the TradingView tuning (in the plan), the indicator
  and retest searches' "$2 in, at it, $2 out" (docs/THE-ONE.md), and the event study's strike
  chosen from $0 to $5 in the money (docs/EVENTS.md), each for its own entries.
- On the check's days: the days-to-expiry test judged another option for the same entry on
  2023-01-03 to 2026-11-04: a different expiration, not a different strike, counted in `TRIED`.
  The 2023-2026 report described every strategy as it trades.

**The order of things.**
- The plan was committed at 06:16 on 11/30, and the code and tests at 06:34.
- The replay began at 06:37. A guard stopped it at 9:10 AM, so as not to slow the live bot, with 419
  of 497 days kept (2024-09-06 the last).
- It resumed after the evening run at 16:47 with the same code; the one commit between touched only
  modules outside the trading code. Every day carries the same version, and every day's as-they-are
  row matches the debit spreads' replay of 11/29 exactly.
- The explore's result came at 17:14. The research auditor reviewed it before the check, which ran
  at 21:00.
