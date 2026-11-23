# Keeping what a trade has made (2026-11-12)

The owner (2026-11-12): "after analyzing these strategies we have I see a lot of them made some
money throughout the day but were held too long to the point where they lost money, how can we fix
this. Do some extensive research on the matter."

This plan was written that evening, before any of the tests below was run. Results are added
below it with their date.

## What the paper record shows (2026-11-09 to 11-12, descriptive)

Since 2026-11-09 every strategy exits on its reward : risk: its stop at 1R, a target of 1, 1.5, 2
or 3R or none, and the 3:45 PM close; nothing else. Each paper trade was priced from the recorded
quotes at every change, as selling it then would have gone (the bid, less every fee):

| Option buyers, 4 days | Trades | Net | Ever ahead after fees | Ahead $25 or more | ...of them ended losing | What those gave back |
|---|---|---|---|---|---|---|
| All | 599 | +$5,051 | 84% | 280 | 126 | $47,156 |
| No target, held to the close | 343 | +$4,979 | 88% | 197 | 106 | $44,076 |
| 2:1 | 79 | +$442 | 85% | 35 | 10 | $1,324 |
| 1:1 | 122 | −$394 | 73% | 21 | 1 | $140 |

**The owner is right, and the reason is the exits.**
- **Most strategies have nothing that keeps a gain:** 65 of the 99 trade "no target, held to the
  close", which the walk-forward choice (exits.py) picked for them because on the big days the
  trades held all day paid for everything else (2026-11-05).
- **A trade's stop stays where it started:** a trade up $100 at 11 AM still waits for the full
  1R loss or the close, while the option loses time value all day, fastest in the last hours.

Four days is far too few to judge any fix on. The years are where it's tested.

## What's already known

- **reward_risk.py** (prices estimated from SPY's candles, 960 days, 2023 to 2026-11-10): a 1R
  trailing stop helped the scalp-style strategies by $43 a day across them, beyond luck; for the
  day-style ones it made no clear difference. Since 2026-11-09 the exits leave trailing stops out
  (the owner's choice of reward : risk alone, 11-06 and 07).
- **real_prices.py** (real option prices, 2023 on): moving the stop to the entry once SPY had gone
  half the risk the trade's way was unclear (+$6 a day across every option buyer).
- **The cost of protecting a gain:** whatever exits a winner sooner also exits the ones that would
  have run. On 2026-11-05 the trades held all day made $33,900. A rule has to save more on the
  ordinary days than it costs on the big ones.

## The test: rules for keeping a gain, at real option prices

**The rules, fixed before any was tried.** Each is added on top of a strategy's exit as it
trades now (its stop at 1R, its target or none, the 3:45 PM close). "1R" is the trade's own risk
in SPY's terms, as the bot measures it.

| Rule | What it does |
|---|---|
| 1. Break-even at 1R | Once SPY has gone 1R the trade's way, the stop moves to the entry price. |
| 2. Trailing 1R | The stop follows SPY's best price since entry, 1R behind it (the shared `trail_r` 1). |
| 3. Trailing ½R after 1R | Once SPY has gone 1R its way, the stop follows SPY's best, half a risk behind it. |
| 4. Keep half of SPY's move | Once SPY has gone 1R its way, out if SPY gives back half its best gain since the entry. |
| 5. Keep half of the option's gain | Once the option's bid is 30% over what was paid, out if it falls back to what was paid plus half its best gain. |
| 6. Half off at 1R | Half the position out once SPY has gone 1R its way, the other half with its stop moved to the entry. |
| 7. Out at 3 PM | Whatever's still open at 3:00 PM closes then, not at 3:45 (the last hour's time decay). |

**Each against the same exit without it**, at each of the five exits the strategies trade (a
target of 1, 1.5, 2 or 3R, or none). A rule that can't change a 1:1 trade (1, 3, 4 and 6 all start
at 1R, where the 1:1 trade has already gone) isn't judged there: 31 comparisons in all (`TRIED`).

**What's replayed** (`giveback.py`): the option buyers the real-price replay can follow
(real_prices.replayable, less the spreads and the strategies that keep their own exits,
`exits.OWN_EXITS`), through the bot's own engine, limits, fills and fees, fed SPY's minute candles
and the options' real bid and ask by the minute (ThetaData's, as real_prices.py does).
- **Each day once, with no target**, recording every trade's minute by minute: SPY's price, the
  stop, and what selling would get.
- **Then each target and rule follows the same entries** to where it would have gone out: at that
  minute's bid, as the engine sells. A rule only ever exits sooner, at a real price.
- **What this leaves out:** a trade that's out sooner could let its strategy take another trade
  sooner. The fast test doesn't take those. Since the average trade loses, leaving them out
  flatters a rule. So every finalist is checked with the full engine, re-entries and all, before
  it's believed.
- **Checking the shortcut:** before the years are judged, the fast test is set against the full
  engine (each rule written as a strategy wrapper) on the days after 2026-11-04, which neither
  stage judges.

**The days**, as The One's (docs/THE-ONE.md):
- **Explore: 2023-2024.** Every comparison, judged by day: all option buyers' P&L that day with
  the rule, minus without it.
  - **A finalist:** the cautious end of the average day above zero, allowing for the 31 tried
    (reward_risk._judged), and both halves of the days better.
- **Check: 2025-01-01 to 2026-11-04, once,** for the finalists only, with the full engine. A
  finalist passes by the same rule there, allowing for the finalists checked. It's never run
  again, and a changed rule is a new one with its own check.
  - **This check isn't blind for every rule.** reward_risk.py's walk saw trailing stops (rules 2
    and 3's kind) over these years at estimated prices, and real_prices.py saw a break-even stop
    at half a risk.
- **2020-2022 aren't used.** They're spent for 58 of these strategies (docs/PAPER-WINNERS.md), so
  a rule that passes is judged going forward.
- **Described, not judged:** how each rule does on the biggest fifth of days by SPY's range
  against the rest (what it costs on the days the runners pay), and how much of the trades'
  give-back it kept.

## The shortcut against the full engine (2026-11-12, before any explore result was seen)

On the 6 days from 2026-11-05 (`fidelity`, data/research/giveback/fidelity.json):
- **The same trades come out the same.** With no target, the shortcut and the full engine made
  $25,767 and $25,764, and "out at 3 PM" $11,224 and $11,281.
- **The re-entries are many:** a rule that exits sooner frees its strategy to trade again. Trailing
  1R took 1,223 trades in the full engine against 687 in the shortcut.
- **They change results a lot, both ways:** with trailing 1R the change from no target was −$8,323 in
  the shortcut and −$3,245 in the full engine; at 2:1 it was −$45 and +$3,342. So the shortcut
  says what a rule does to the same trades (the owner's question), and the full engine says what
  it does in all.

**One step added, stricter, before the explore's results were looked at:** a finalist of the
shortcut also has to pass the same rule with the full engine on 2023-2024 before it goes to the
check.

## The exploring years, 2023-2024 (2026-11-12)

497 days, 74,198 trades by the 100 option buyers, at real option prices (data/research/giveback/
explore.json).

**What the owner saw happens on a huge scale.** With no target, 29,327 trades were $25 or more
ahead after fees at some moment, and 17,338 of them (59%) ended losing: $2.9 million given back.

**But keeping it doesn't pay, because the trades that run pay for everything else.**
- **Most of the money is a few trades:** the best 5% of trades made $1,146,820, and the other 95%
  lost $1,258,713.
- **Most of it is a few days:** with no target, the biggest fifth of days by SPY's range made
  $5,008 a day across the strategies, and the other days lost $1,627 a day.
- **The trades that were ahead still made money on average:** $134 ahead at their best, $35 at
  the end. 2,953 of them ended $200 or more up, $1,024,835 in all.
- **No target is already the least-bad exit:** −$1.96 a trade, against −$2.68 at 1:1, −$3.15 at
  1.5:1, −$3.06 at 2:1 and −$2.83 at 3:1.

**Every rule, the same trades, by day** (all buyers together; the range allows for the 31 tried):

| Rule | No target: a day | Range | Biggest fifth | Other days | 2:1: a day | Range |
|---|---|---|---|---|---|---|
| Break-even at 1R | +$61 | −$124 to +$247 | −$647 | +$240 | +$34 | −$18 to +$86 |
| Trailing 1R | −$103 | −$732 to +$526 | −$3,905 | +$854 | +$61 | −$30 to +$152 |
| Trailing ½R after 1R | −$156 | −$835 to +$523 | −$4,403 | +$914 | +$15 | −$80 to +$111 |
| Keep half of SPY's move | −$30 | −$544 to +$483 | −$2,797 | +$667 | +$33 | −$53 to +$118 |
| Keep half of the option's gain | −$166 | −$762 to +$431 | −$3,556 | +$688 | −$24 | −$127 to +$78 |
| Half off at 1R | −$23 | −$456 to +$410 | −$2,696 | +$650 | +$45 | −$35 to +$126 |
| Out at 3 PM | −$24 | −$309 to +$261 | −$554 | +$110 | +$21 | −$3 to +$46 |

- **Every rule gains on four days in five and gives it all back on the fifth.** On the biggest
  days the trades held all day are the ones that pay, and any rule that sells sooner sells those.
- **One finalist of 31:** out at 3 PM on 1.5:1 trades, +$17 a day (cautious end +$0.98, both
  halves better). As with every row here, that's all 100 buyers at 1.5:1; four trade it now.
- **At 2:1 and 1.5:1 the rules lean helpful** (break-even, trailing 1R, half off: +$23 to +$62 a
  day across 100 strategies), but none beyond luck.

**The 9:45 big-day flag doesn't tell the days apart well enough** (described, not judged: the
flag's years are spent for rules built on it, docs/BIG-DAYS.md). Its walk-forward flag caught 54
of the 100 biggest days. With each rule used only on days it didn't flag, the best of them, with
no target, was +$66 a day across the strategies (break-even at 1R), and +$59 at 2:1 (trailing 1R):
under a dollar a strategy a day, against the −$292 a day they lose as they are.

## The finalist with the full engine (2026-11-13)

Out at 3 PM on 1.5:1 trades, all 100 buyers through the bot's engine, re-entries and all, on the
same 497 days (`explore_full`, data/research/giveback/explore-full.json):
- **+$18 a day**, both halves better (+$10 and +$26), 299 days better and 187 worse.
- **Not beyond luck at the bar it was picked by:** allowing for the 31 tried, the range is −$1.06
  to +$37.78. These are the days it was chosen on, so the 31 are the bar. The run first judged it
  as if it were the only rule tried (+$7.55 to +$29.17), which would have let the luck of the pick
  through; the stricter reading stands.
- **It wouldn't have fixed anything if it had passed:** all 100 at 1.5:1 lost $312,021 over the
  two years as they are and $302,897 with it, $628 a day against $609.

**So no rule went to the check** (data/research/giveback/check.json, run with no finalists). The
checking days, 2025 to 2026-11-04, were never replayed for these rules.

## What it means (2026-11-13)

- **The give-back is real, and it's the price of the trades that run.** The trades held all day
  are the ones that make the money on the biggest days. Every rule that keeps a gain sells some of
  them, and over two years that cost as much as everything the rule saved.
- **No way of keeping a gain tried here makes the strategies pay.** The best moved a few dollars
  a day from the big days to the ordinary ones. With no target the buyers lost $292 a day across
  them as they are; the best rule cut that by about a fifth, not beyond luck, and five of the
  seven made it worse.
- **The loss is in the entries.** Every exit loses, from −$1.96 a trade (no target) to −$3.15
  (1.5:1). An exit only decides which days the losing falls on.
- **Nearest, and unproven:** break-even at 1R with no target, +$61 a day across the 100 (−$124 to
  +$247), the rule that cost least on the biggest days (−$647 a day there). Nothing passed.
- **What could still change it**, each a new idea with its own plan and test: a day forecast good
  enough to turn a rule on only on days that won't be big (the 9:45 flag catches 54 of 100, too
  few); or entries that are right more often than chance.

**Switching a rule on is the owner's call.** It's a trading-code change with its own forward
record; the strategies' own stops and targets stay as they are. Nothing changes until then.
