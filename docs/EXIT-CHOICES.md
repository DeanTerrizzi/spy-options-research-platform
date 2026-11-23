# Targets, stops and time stops, strategy by strategy

The owner, 2026-11-13: "for each strategy, we should research these 3 things:

1. We should stop trying to capture the entire move maybe experiment with different pre
   determined gains, see what makes the most money, while mitigating large losses.
2. different Stop losses for each strategy
3. Timed stop loss if the trade is flat or isnt moving in our favor."

This is the plan, written and committed before any day is replayed. The code is
`src/spy0dte/exit_choices.py`. Like the other studies, it only measures: no trade changes.
If something passes, switching it on is the owner's call.

## What's known already

- Since 2026-11-09 each strategy exits on a reward : risk ratio chosen from its own past
  (`exits.py`): its stop at 1R, a target of 1, 1.5, 2 or 3 R or none, and the 3:45 PM close.
  That choice came from the minute history's estimates, not real option prices.
- Rules that keep a gain (docs/GIVEBACK.md) and break-even stops (docs/BREAKEVEN.md) were
  tested at real prices on 2023-2024, and none passed.
- The exit lab (`research.py`) tried targets, stop sizes and time limits, but only on the bot's
  own recorded days (since September 2026), too few to judge.

What's new here: targets in the option's own gain ("sell at +30%"), smaller targets in SPY's
terms, stops in the option's own loss, stops narrower and wider than the strategy's own, and a
stop on time for a trade that isn't working. All of these are priced at real option prices
over two years, and chosen for each strategy from its own past.

## The strategies

These are the 95 option buyers whose stop stays where it started (`breakeven.buyers()`), minus
`lotto-breakout`, which already exits on its option's price (+200% / −50%). That leaves 94.
Spreads, the baseline, Dean's Strategy, the forward tests and the strategies that move their
own stops are left out, as in the last two studies.

## The exits, fixed before any day is replayed

Each exit is one target, one stop and one time stop: 10 × 7 × 5 = 350 exits.

**Targets (10):**
- SPY gone ½, 1, 1½, 2 or 3 times the trade's risk its way. The risk is the strategy's own
  distance from the entry to its own stop, whichever stop is used.
- The option's bid up 20%, 30%, 50% or 100% over what was paid.
- None: the trade is held to the stop or the 3:45 PM close.

**Stops (7):**
- ½, ¾, 1 (the strategy's own), 1½ or 2 times the strategy's own stop distance, in SPY's
  price.
- The option's bid down 25% or 50% from what was paid, in place of a SPY stop.

**Time stops (5):** none; or, 15, 30, 60 or 120 minutes after the entry, out if the option's
bid then is no more than what was paid. In other words, the trade isn't making money. It's
looked at once, at the first quote that many minutes after the entry minute. A trade that's
ahead then is left to its target and stop.

"As traded now" is one of the 350 for each strategy: its target in force on 2026-11-13
(`exits.in_force`, from data/exits/), its own stop, and no time stop.

## How each exit is priced

At real option prices (ThetaData's minutes, else the bot's own recordings), through the bot's
own engine, fills and fees, as `real_prices.py` replays a day.

**The shortcut** (every exit, every trade). Each day is replayed once through the engine,
each strategy with no target and its own stop: the same entries giveback.py and breakeven.py
followed. A recorder notes each trade: when it was bought, the option, SPY's price at the
entry, the stop, and what was paid. Each trade is then followed through the day's own quotes
under each of the 350 exits, past its own exit if the exit says so, up to the latest of:

- the 3:45 PM close;
- the start of a news pause, where the engine flattens;
- the strategy's daily loss limit ($200 an account), where it stopped that day.

The checks run where the bot makes them:

- SPY's target and stop at each minute's SPY price.
- The option's target, stop and time stop at each of the option's quotes, including the one
  it was bought on.
- Each sale at the bid of the first quote at least 250 ms after the exit is decided, as the
  simulated broker fills it, less tastytrade's fees.

A trade whose own exit came from the engine (the close, a news pause, the loss limit) keeps
the engine's own result for any exit that wouldn't have gone out sooner.

**A self-check, every day.** The shortcut's "no target, own stop, no time stop" must make
what the engine made for every recorded trade. The days and trades where it doesn't are
counted and reported.

Before this plan was committed, one exploring day (2023-03-15) was replayed to time it and to
try the self-check: about 24 seconds a day on one core, and all 171 trades matched the engine.
Its totals were printed for six exits. Nothing in this plan changed after that.

**What the shortcut can't see:**

- Re-entries. An earlier exit lets a strategy buy again sooner, and a later one stops it. Its
  daily loss limit would also fall at a different time.
- Overlapping positions. With a wider stop, a trade followed past its own stop overlaps the
  strategy's next trade, which the bot wouldn't have taken while still holding it.

So a finalist must also pass **the full engine**: each strategy trading the exit itself,
re-entries, loss limit and all, on the same exploring days and against the same bar. The
time stop and the option stop (with no SPY stop) aren't settings the bot has. They're the
research's own wrappers, never added to the trading code to test them.

## The days

As giveback.py's and breakeven.py's:

- **Explore:** 2023-01-01 to 2024-12-31.
- **Check:** 2025-01-01 to 2026-11-04, once, with the full engine. It's refused once run.
- 2020-2022 are not used.

## What's judged

Every comparison is made against "as traded now", all 94 strategies together, by day: each
day's total difference, at real prices, after fees.

1. **Targets (10):** every strategy with that one target, its own stop, no time stop.
2. **Stops (6):** every strategy with its target as now, that stop, no time stop.
3. **Time stops (4):** every strategy as now, plus that time stop.
4. **Each strategy's own choice (4).** This is the owner's "for each strategy":
   - Every 21 trading days, each strategy's exit is chosen from its own trades on the days
     before only: the best total after fees.
   - It's chosen from among the targets alone, the stops alone, the time stops alone, or all
     350.
   - The first choice is made after 63 days. Before that, and for a strategy with fewer than
     20 trades before, it trades as now.
   - This is the way `reward_risk.walk` chose the ratios trading now, and it never sees the
     day it trades.

That's 24 comparisons. The bar allows for 98: these 24, plus the 74 asked before of the same
days with the same trades (giveback's 31, and break-even's 33 and 10). A comparison is a
**finalist** only if both of these hold:

- the cautious end of its average day is above zero, with the bar set for 98 tried
  (Bonferroni, `reward_risk._judged`);
- both halves of the days gained.

A finalist goes through the full engine on the exploring days against the same bar. Only the
finalists that pass it go to the check, which runs once, with the full engine. For a choice
made from each strategy's past, the check's choices come from the shortcut's record of every
day before (2023 on), traded by the full engine.

## Described, not judged

"While mitigating large losses" is described next to each comparison and next to "as traded
now":

- the worst day;
- the average of the worst 5% of days;
- the worst trade;
- how many trades lost more than $100.

For each strategy: as traded now, what its own choices were over time, and the exit that would
have done best over the two years. That last one is labeled hindsight, because it's chosen
after seeing the days it's scored on and proves nothing.

## The exploring years, 2023-2024 (2026-11-13)

All 497 days and 70,214 trades of the 94 strategies (data/research/exit-choices/explore.json).
The self-check was off on no day: every recorded trade made what the engine made.

**No exit passed: no finalist of the 24.** For none of them is the cautious end above zero at the
bar for 98 tried. So the full engine and the check had nothing to run (explore-full.json,
check.json), and 2025 to 2026-11-04 stay unspent for these exits.

**As traded now**, for comparison:
- the 94 lost $104,427 over the two years: −$210 a day, −$1.49 a trade;
- 22% of trades won;
- the worst day was −$7,608, and the worst 5% of days averaged −$6,001;
- the worst trade was −$222, and 545 trades lost more than $100.

The targets trading now were chosen from days that include these (from the minute history's
estimates, not these prices), which flatters "as now" a little against the fixed targets. The
choices in part 4 never see the day they trade.

How to read the tables:
- each row changes every strategy one way and leaves the rest as now;
- "a day against now" is the average day's difference, after fees;
- the range is how far luck could move that, allowing for the 98 tried;
- the halves are the first and second half of the days.

### 1. Set targets

| Target | A day against now | Range (98 tried) | Halves | Two years | Trades won | Worst day | Worst 5% of days | Trades lost over $100 |
|---|---|---|---|---|---|---|---|---|
| As traded now | | | | −$104,427 | 22% | −$7,608 | −$6,001 | 545 |
| SPY ½R | −$150 | −$866 to +$566 | −$34, −$265 | −$178,855 | 61% | −$3,060 | −$1,586 | 93 |
| SPY 1R | −$173 | −$862 to +$517 | −$51, −$294 | −$190,333 | 50% | −$2,927 | −$2,241 | 162 |
| SPY 1½R | −$240 | −$895 to +$415 | −$128, −$352 | −$223,792 | 41% | −$4,268 | −$3,008 | 254 |
| SPY 2R | −$230 | −$851 to +$391 | −$157, −$303 | −$218,751 | 35% | −$5,262 | −$3,588 | 298 |
| SPY 3R | −$196 | −$738 to +$345 | −$155, −$238 | −$202,005 | 28% | −$6,610 | −$4,669 | 381 |
| Option +20% | −$214 | −$920 to +$491 | −$104, −$325 | −$211,030 | 45% | −$3,357 | −$2,306 | 123 |
| Option +30% | −$246 | −$935 to +$442 | −$147, −$345 | −$226,903 | 38% | −$4,635 | −$2,799 | 172 |
| Option +50% | −$259 | −$910 to +$391 | −$185, −$334 | −$233,388 | 30% | −$6,145 | −$3,983 | 239 |
| Option +100% | −$178 | −$727 to +$372 | −$164, −$191 | −$192,825 | 21% | −$8,030 | −$5,559 | 421 |
| None | −$78 | −$190 to +$34 | −$82, −$74 | −$143,146 | 16% | −$8,569 | −$6,728 | 625 |

- **Every target made less than the strategies make now.**
- **The small targets do cut large losses.** At ½R:
  - 61% of trades won instead of 22%;
  - the worst day was −$3,060 instead of −$7,608, and the worst 5% of days −$1,586 instead of
    −$6,001;
  - 93 trades lost over $100 instead of 545;
  - it was better on 313 days of 497.
- **But they cost more than they save.** On the biggest fifth of days (by SPY's move) ½R lost
  $4,347 a day against now, and on the rest it gained $907. The strategies make their money on
  the days a trade held to the close runs, and a set target sells it early. Every target fell
  the same way, between −$2,934 and −$4,360 a day on the biggest fifth.
- **Targets in the option's own gain did no better than SPY's:** −$178 to −$259 a day.
- **No target for every strategy did worse than the ratios they trade now** (−$78 a day).

### 2. Stop sizes

| Stop | A day against now | Range (98 tried) | Halves | Two years | Trades won | Worst day | Worst 5% of days | Trades lost over $100 |
|---|---|---|---|---|---|---|---|---|
| ½ its own | +$39 | −$212 to +$290 | +$58, +$21 | −$84,887 | 16% | −$5,018 | −$4,020 | 121 |
| ¾ its own | +$48 | −$77 to +$172 | +$46, +$49 | −$80,812 | 19% | −$6,111 | −$5,020 | 278 |
| 1½ its own | −$57 | −$268 to +$155 | +$7, −$120 | −$132,605 | 27% | −$9,424 | −$7,506 | 1,304 |
| 2× its own | −$134 | −$451 to +$184 | −$33, −$234 | −$170,806 | 30% | −$11,035 | −$8,563 | 2,222 |
| Option −25% | −$4 | −$222 to +$214 | +$26, −$34 | −$106,474 | 22% | −$12,482 | −$6,554 | 120 |
| Option −50% | −$219 | −$666 to +$229 | −$92, −$345 | −$213,144 | 32% | −$23,516 | −$10,252 | 1,680 |

- **Narrower stops lost less, and wider ones lost more.**
  - At ¾ of the strategy's own distance: +$48 a day, better in both halves and on 338 days of
    497.
  - At ½: +$39 a day.
  - Both are within luck at this bar: the cautious ends are −$77 and −$212.
- **A narrower stop gives up a little on the biggest days:** at ¾, −$342 a day on the biggest
  fifth and +$146 on the rest.
- **Wider stops make the large losses larger.** At 2× the strategy's own distance it lost $134 a
  day more. Its worst day was −$11,035, and 2,222 trades lost over $100.
- **A stop on the option's own loss made the worst days worse.**
  - At −25% it was about even on average (−$4 a day), but its worst day was −$12,482.
  - At −50% it was −$219 a day, with a worst day of −$23,516.

### 3. Time stops (out if the option isn't ahead after so many minutes)

| Time stop | A day against now | Range (98 tried) | Halves | Two years | Trades won | Worst day | Worst 5% of days | Trades lost over $100 |
|---|---|---|---|---|---|---|---|---|
| 15 minutes | +$10 | −$170 to +$190 | +$7, +$12 | −$99,562 | 19% | −$6,887 | −$4,800 | 339 |
| 30 minutes | +$47 | −$60 to +$155 | +$47, +$48 | −$80,822 | 20% | −$6,736 | −$5,335 | 390 |
| 60 minutes | +$5 | −$96 to +$106 | +$16, −$5 | −$101,836 | 21% | −$7,299 | −$5,653 | 414 |
| 120 minutes | +$5 | −$65 to +$76 | −$4, +$15 | −$101,743 | 21% | −$7,484 | −$5,725 | 414 |

- **30 minutes came nearest:**
  - +$47 a day, with +$47 and +$48 in the two halves;
  - better on 342 days of 497;
  - only 9,289 trades of 70,214 changed;
  - but within luck at this bar: the cautious end is −$60.
- **15, 60 and 120 minutes did next to nothing:** +$5 to +$10 a day.
- **A time stop hardly touches the large losses:** the worst day at 30 minutes was −$6,736,
  against −$7,608.

### 4. Each strategy's own choice, from its own past

Every 21 trading days each strategy chose the exit that had made the most on its trades before,
from 63 days on. These are judged from the first choice: 434 days, on which the strategies as now
lost $74,032 (worst day −$7,521, worst 5% of days −$5,699, 369 trades lost over $100).

| Chosen from its past among | A day against now | Range (98 tried) | Halves | Those 434 days | Trades won | Worst day | Worst 5% of days | Trades lost over $100 |
|---|---|---|---|---|---|---|---|---|
| Targets alone | −$137 | −$454 to +$180 | −$85, −$189 | −$133,498 | 34% | −$6,345 | −$4,709 | 288 |
| Stops alone | −$47 | −$162 to +$67 | −$4, −$91 | −$94,624 | 22% | −$7,623 | −$5,362 | 344 |
| Time stops alone | +$26 | −$73 to +$124 | +$16, +$36 | −$62,852 | 20% | −$6,786 | −$5,060 | 266 |
| All 350 | −$131 | −$347 to +$84 | −$87, −$175 | −$130,949 | 26% | −$7,800 | −$5,078 | 358 |

- **Choosing from its own past did worse than leaving each strategy as it is.**
  - Among all 350 it lost $131 a day more. It hurt 62 strategies and helped 26.
  - Among the targets alone it hurt 59 and helped 17.
  - Only among the time stops did it come out ahead: +$26 a day, within luck. It helped 44
    strategies and hurt 44.
- **Why:** with 350 exits to choose from and a few hundred trades each, a strategy's best exit
  so far is mostly luck, and it doesn't last.
- **Hindsight shows the trap.** Each strategy's best exit over the whole two years would have
  turned −$104,427 into +$60,087, with 64 strategies of 94 ahead. But that's chosen after seeing
  the days it's scored on. Chosen beforehand, the same kind of choice lost more.

### Each strategy (described; the hindsight columns prove nothing)

"Its own choice" is the difference from as now on the 434 days after its first choice. "Best in
hindsight" is the exit that did best over all 497 days, chosen after seeing them.

<details>
<summary>All 94 strategies, best as now first</summary>

| Strategy | Target now | Trades | As now | Its own choice against now: targets / stops / time stops / all 350 | Best in hindsight | Its result |
|---|---|---|---|---|---|---|
| ema-cross | none | 989 | +$2,567 | 0 / −$901 / −$382 / −$659 | no target, SPY 0.75x stop, 30 min time stop | +$4,146 |
| trend-pullback | none | 353 | +$2,047 | −$1,077 / +$71 / −$109 / −$130 | no target, SPY 1.5x stop | +$3,592 |
| combo-chop-supertrend-macd | none | 1,215 | +$1,941 | −$1,149 / +$960 / −$1,127 / +$120 | no target, option -50% stop, 60 min time stop | +$5,287 |
| orb-5 | none | 542 | +$1,440 | 0 / −$880 / −$107 / −$1,467 | no target, option -50% stop, 60 min time stop | +$2,391 |
| combo-structure-vwap-volume | none | 1,235 | +$1,235 | 0 / −$2,198 / −$1,536 / −$2,538 | no target, own stop | +$1,235 |
| rolling-profile | 3:1 | 620 | +$1,045 | −$607 / +$269 / +$1,085 / +$946 | SPY 3R target, SPY 0.75x stop, 15 min time stop | +$2,867 |
| gap-fill | 3:1 | 205 | +$1,018 | −$527 / −$313 / −$73 / −$153 | no target, SPY 2x stop, 60 min time stop | +$1,900 |
| sr-break | none | 789 | +$989 | 0 / −$692 / −$204 / −$236 | no target, SPY 1.5x stop, 60 min time stop | +$1,450 |
| combo-heikin-supertrend | none | 1,600 | +$922 | −$2,136 / −$1,381 / +$893 / +$387 | no target, SPY 1.5x stop, 60 min time stop | +$5,040 |
| swing-poc-break | none | 310 | +$858 | 0 / +$19 / +$495 / +$548 | no target, SPY 1.5x stop, 15 min time stop | +$2,957 |
| orb-failure | 3:1 | 329 | +$811 | −$853 / −$574 / −$161 / −$996 | SPY 3R target, SPY 2x stop, 30 min time stop | +$1,992 |
| trend-day-rider | none | 70 | +$749 | −$640 / +$341 / −$19 / −$265 | no target, option -25% stop, 120 min time stop | +$1,394 |
| heikin-ashi | none | 238 | +$681 | −$119 / 0 / +$106 / −$550 | no target, SPY 2x stop, 15 min time stop | +$1,248 |
| structure-break | none | 541 | +$600 | −$1,358 / −$583 / −$148 / −$665 | no target, SPY 1.5x stop, 30 min time stop | +$1,710 |
| ema-clouds | none | 630 | +$571 | −$1,952 / −$1,383 / −$61 / −$3,137 | no target, SPY 0.75x stop, 120 min time stop | +$1,244 |
| turn-of-month-dip | none | 66 | +$425 | −$310 / −$194 / −$156 / +$41 | option +50% target, option -50% stop, 15 min time stop | +$921 |
| swing-poc-bounce | 1.5:1 | 227 | +$346 | +$533 / −$140 / −$146 / −$134 | no target, SPY 1.5x stop | +$2,105 |
| soldiers-crows | none | 730 | +$254 | −$385 / −$2,636 / +$679 / −$514 | no target, SPY 2x stop, 15 min time stop | +$2,355 |
| stoch-pullback | none | 111 | +$209 | −$252 / +$347 / −$140 / −$619 | no target, SPY 2x stop | +$891 |
| combo-psar-adx-ema | none | 1,310 | +$204 | 0 / +$257 / +$809 / −$1,426 | no target, SPY 0.75x stop, 60 min time stop | +$1,678 |
| gap-and-go | none | 61 | +$123 | −$10 / −$89 / −$369 / −$5 | SPY 3R target, SPY 0.5x stop, 60 min time stop | +$877 |
| keltner-breakout | none | 909 | +$71 | −$1,628 / −$1,191 / −$829 / −$3,191 | option +100% target, SPY 1.5x stop | +$834 |
| thermal-break | 3:1 | 385 | +$67 | +$699 / −$878 / −$266 / +$1,110 | no target, SPY 0.5x stop, 15 min time stop | +$3,270 |
| lux-ema-cross | none | 609 | +$50 | −$3,026 / +$334 / +$766 / −$200 | no target, option -50% stop, 120 min time stop | +$1,730 |
| turtle-soup | none | 167 | +$26 | −$567 / −$75 / +$484 / −$648 | no target, SPY 2x stop, 30 min time stop | +$1,366 |
| wyckoff | 2:1 | 2 | +$24 | 0 / 0 / 0 / 0 | option +50% target, own stop | +$76 |
| prev-day-breakout | 1:1 | 234 | +$11 | −$1,819 / +$364 / +$823 / −$577 | SPY 2R target, SPY 0.75x stop, 30 min time stop | +$2,037 |
| combo-vix-vwap-ema | 2:1 | 0 | 0 | 0 / 0 / 0 / 0 | SPY 0.5R target, SPY 0.5x stop | 0 |
| pre-fed-drift | 2:1 | 0 | 0 | 0 / 0 / 0 / 0 | SPY 0.5R target, SPY 0.5x stop | 0 |
| stressed-breakout | 2:1 | 0 | 0 | 0 / 0 / 0 / 0 | SPY 0.5R target, SPY 0.5x stop | 0 |
| triple-screen | none | 1,507 | −$39 | −$1,307 / −$1,118 / −$1,561 / −$1,025 | no target, SPY 1.5x stop, 15 min time stop | +$3,578 |
| bollinger-reversion-chop | 2:1 | 2 | −$40 | 0 / 0 / 0 / 0 | SPY 0.5R target, SPY 0.5x stop | +$18 |
| combo-supertrend-ichimoku-obv-adx | none | 1,125 | −$55 | −$3,575 / +$755 / −$325 / +$41 | no target, SPY 0.5x stop, 60 min time stop | +$1,474 |
| vwap-fade-chop | 2:1 | 4 | −$83 | 0 / 0 / 0 / 0 | no target, option -25% stop | +$139 |
| pivot-breakout | 3:1 | 167 | −$154 | −$373 / −$350 / +$594 / +$299 | option +100% target, SPY 2x stop, 30 min time stop | +$1,068 |
| value-area | none | 839 | −$172 | −$927 / −$1,787 / −$311 / −$1,383 | no target, own stop, 60 min time stop | +$111 |
| combo-htf-vwap-ema | none | 921 | −$174 | 0 / +$600 / −$528 / −$292 | no target, SPY 0.5x stop | +$2,560 |
| ten-am-reversal | 1:1 | 66 | −$321 | −$103 / +$82 / −$128 / −$394 | option +100% target, SPY 1.5x stop | +$351 |
| camarilla | none | 650 | −$345 | +$487 / −$813 / +$64 / −$1,335 | option +100% target, option -25% stop, 30 min time stop | +$1,298 |
| combo-vwap-ema-rsi-macd | none | 1,416 | −$392 | 0 / −$465 / +$855 / −$68 | no target, SPY 1.5x stop, 30 min time stop | +$4,344 |
| rsi2-pullback | none | 417 | −$495 | 0 / −$370 / −$121 / −$599 | no target, option -25% stop | +$318 |
| breakout-channels | none | 496 | −$530 | −$481 / −$239 / −$247 / +$2,176 | no target, option -50% stop, 120 min time stop | +$2,890 |
| williams-r | none | 536 | −$568 | −$1,015 / −$576 / +$47 / −$1,325 | no target, option -50% stop, 60 min time stop | +$622 |
| orb-30 | none | 396 | −$590 | −$1,396 / +$1,352 / +$991 / +$444 | SPY 3R target, SPY 0.5x stop, 30 min time stop | +$1,839 |
| orb-30-day | none | 396 | −$590 | −$1,396 / +$1,352 / +$991 / +$444 | SPY 3R target, SPY 0.5x stop, 30 min time stop | +$1,839 |
| vwap-trend-htf | none | 1,031 | −$711 | 0 / −$578 / +$169 / −$1,602 | no target, option -25% stop, 15 min time stop | −$455 |
| power-hour | 3:1 | 161 | −$723 | +$25 / +$73 / −$57 / +$55 | SPY 0.5R target, SPY 0.75x stop | −$150 |
| exhaustion-13 | none | 225 | −$788 | −$1,135 / +$456 / +$997 / −$570 | no target, SPY 0.5x stop, 15 min time stop | +$1,126 |
| combo-stoch-vwap-ema | none | 1,408 | −$797 | 0 / −$1,718 / +$326 / −$255 | no target, SPY 1.5x stop, 120 min time stop | +$446 |
| regression-channel | none | 1,394 | −$805 | −$2,555 / −$1,195 / +$36 / −$2,160 | no target, SPY 0.75x stop, 60 min time stop | +$152 |
| vwap-reclaim | 1.5:1 | 225 | −$878 | −$156 / +$149 / −$104 / −$926 | no target, option -50% stop | +$822 |
| exhaustion-13-strict | 1:1 | 177 | −$974 | +$8 / −$332 / −$34 / −$388 | SPY 0.5R target, SPY 2x stop, 120 min time stop | −$186 |
| ict-silver-bullet | 1:1 | 174 | −$1,004 | −$205 / −$230 / +$31 / −$453 | option +20% target, option -50% stop, 120 min time stop | −$165 |
| vwap-bounce | 1:1 | 503 | −$1,209 | −$961 / −$52 / −$66 / −$1,384 | no target, own stop, 60 min time stop | −$20 |
| flux-bias | none | 114 | −$1,236 | +$6 / −$167 / +$131 / +$526 | option +100% target, option -50% stop, 60 min time stop | +$286 |
| obv-breakout | none | 1,070 | −$1,255 | −$1,662 / −$2,793 / −$334 / −$1,072 | SPY 3R target, SPY 2x stop, 120 min time stop | +$390 |
| trix-cross | none | 755 | −$1,281 | −$1,598 / +$2,467 / −$139 / +$2,304 | no target, SPY 2x stop | +$2,104 |
| cci-reversal | 1:1 | 865 | −$1,282 | −$2,138 / −$151 / −$102 / −$2,834 | option +30% target, SPY 0.5x stop, 60 min time stop | +$141 |
| ichimoku-breakout | none | 1,055 | −$1,316 | −$166 / −$926 / −$1,204 / −$164 | option +100% target, SPY 1.5x stop, 30 min time stop | +$571 |
| orb-day | 1:1 | 359 | −$1,437 | −$821 / −$433 / −$374 / +$417 | no target, option -50% stop, 60 min time stop | +$1,341 |
| orb-htf | none | 214 | −$1,472 | −$1,250 / +$462 / −$482 / −$300 | SPY 3R target, option -25% stop, 30 min time stop | −$102 |
| combo-macd-rsi | none | 1,474 | −$1,517 | −$2,224 / −$1,500 / +$1,170 / −$1,096 | no target, own stop, 30 min time stop | +$146 |
| ultimate-oscillator | 1:1 | 498 | −$1,539 | −$1,447 / −$185 / −$112 / −$2,584 | no target, option -25% stop, 60 min time stop | −$985 |
| inside-bar | none | 1,219 | −$1,577 | −$397 / −$1,215 / −$391 / −$2,056 | option +100% target, option -25% stop | −$631 |
| cmf-trend | none | 1,403 | −$1,633 | −$583 / −$1,235 / −$435 / −$2,713 | no target, option -50% stop, 60 min time stop | −$947 |
| elder-impulse | none | 1,512 | −$1,650 | −$3,092 / +$1,136 / +$556 / −$930 | no target, SPY 0.5x stop, 60 min time stop | +$1,425 |
| macd-momentum | none | 1,083 | −$1,651 | −$2,352 / +$2,013 / +$1,073 / +$551 | no target, option -25% stop, 60 min time stop | +$2,158 |
| combo-cci-ema-volume | none | 1,356 | −$1,696 | −$1,740 / −$429 / −$939 / +$816 | no target, option -25% stop, 15 min time stop | +$1,955 |
| ema-ribbon | none | 1,488 | −$1,779 | −$1,448 / +$1,091 / +$191 / +$1,087 | no target, option -25% stop, 60 min time stop | +$1,690 |
| volume-spike | 1.5:1 | 515 | −$1,795 | +$475 / −$31 / +$283 / +$679 | no target, option -25% stop, 15 min time stop | +$764 |
| vwap-trend | none | 1,680 | −$1,902 | 0 / +$199 / +$795 / −$2,343 | no target, option -25% stop | −$758 |
| harami-reversal | 1:1 | 807 | −$1,977 | −$660 / −$197 / +$26 / −$1,359 | no target, SPY 0.75x stop, 30 min time stop | −$705 |
| fib-retracement | none | 260 | −$1,993 | +$194 / +$606 / +$263 / +$711 | SPY 3R target, SPY 1.5x stop, 60 min time stop | +$614 |
| star-reversal | 1:1 | 923 | −$2,039 | −$177 / +$213 / −$85 / −$1,919 | SPY 1R target, SPY 0.5x stop, 15 min time stop | −$1,451 |
| vwap-fade | 1:1 | 780 | −$2,091 | +$23 / −$85 / +$84 / −$1,355 | no target, option -50% stop | +$345 |
| thermal-bounce | 2:1 | 359 | −$2,172 | +$698 / −$742 / +$100 / −$407 | option +50% target, SPY 2x stop, 60 min time stop | −$16 |
| ichimoku-tk | none | 969 | −$2,461 | −$2,327 / −$303 / +$1,005 / −$359 | no target, option -25% stop, 120 min time stop | +$910 |
| hull-turn | none | 1,415 | −$2,464 | −$581 / +$650 / +$250 / −$559 | no target, SPY 0.5x stop, 30 min time stop | +$937 |
| aroon-trend | none | 976 | −$2,547 | −$1,498 / −$939 / +$2,329 / −$1,368 | option +100% target, option -50% stop, 15 min time stop | +$505 |
| pivot-bounce | 1:1 | 1,176 | −$2,902 | −$807 / −$925 / −$107 / −$5,214 | SPY 1R target, own stop, 60 min time stop | −$2,898 |
| fvg-retest | none | 1,680 | −$2,941 | −$1,791 / 0 / +$452 / −$2,081 | no target, own stop, 30 min time stop | −$1,867 |
| squeeze | 1:1 | 577 | −$2,997 | +$507 / −$77 / −$279 / +$216 | option +100% target, SPY 1.5x stop, 120 min time stop | −$99 |
| sr-bounce | 3:1 | 623 | −$3,242 | −$903 / −$973 / +$413 / −$2,123 | no target, own stop, 30 min time stop | −$1,836 |
| combo-htf-structure-pattern | none | 1,299 | −$3,563 | −$1,008 / +$711 / +$2,552 / −$1,283 | no target, SPY 0.75x stop, 15 min time stop | +$838 |
| kama-cross | none | 1,303 | −$4,011 | −$2,174 / −$2,238 / +$116 / −$2,953 | no target, own stop, 15 min time stop | −$2,430 |
| mfi-reversal | none | 1,263 | −$4,093 | +$387 / +$1,635 / −$2,157 / +$189 | no target, SPY 0.5x stop, 120 min time stop | −$686 |
| vortex-cross | none | 1,081 | −$4,215 | +$1,688 / −$225 / +$731 / −$2,315 | SPY 0.5R target, option -50% stop | −$716 |
| cci-breakout | none | 1,402 | −$4,283 | −$942 / +$1,598 / +$888 / +$451 | no target, SPY 0.5x stop, 30 min time stop | −$831 |
| bollinger-reversion | 1:1 | 1,319 | −$4,393 | +$668 / +$701 / −$12 / +$245 | SPY 0.5R target, SPY 1.5x stop | −$3,144 |
| combo-htf-macd-volume | none | 1,194 | −$4,431 | −$947 / −$310 / +$314 / −$1,296 | no target, SPY 0.5x stop, 15 min time stop | −$2,723 |
| exhaustion-9 | 1:1 | 485 | −$4,617 | +$1,149 / +$960 / +$1,462 / +$1,634 | option +20% target, option -25% stop, 15 min time stop | −$1,911 |
| fisher-turn | 1:1 | 1,914 | −$5,848 | −$475 / +$171 / +$184 / −$299 | SPY 0.5R target, SPY 0.5x stop, 30 min time stop | −$4,731 |
| combo-htf-fisher | none | 1,609 | −$7,817 | +$841 / −$1,969 / −$2 / −$207 | SPY 1R target, SPY 0.5x stop, 60 min time stop | −$3,898 |
| htf-pullback | none | 1,427 | −$8,157 | +$1,354 / −$1,007 / +$1,040 / +$104 | SPY 0.5R target, SPY 0.5x stop, 30 min time stop | −$4,278 |

</details>

### The best single exit for all of them, in hindsight

The best exit for all 94 together was no target, a stop at ¾ of each strategy's own distance, and
out after 30 minutes if not ahead. It still lost $95,486 over the two years. The worst was a
+100% option target with a −50% option stop: −$340,333.

## The two nearest, as the bot would trade them (2026-11-13, described, not judged)

The ¾ stop and the 30-minute time stop, each with every strategy otherwise as it trades now,
through the full engine: re-entries, loss limit and all, on the same 497 days
(data/research/exit-choices/described-full-nearest.json). Neither is a finalist, so this can't
send either to the check. It says what switching each on would have done.

As now, the full engine made 71,971 trades and lost $109,980.

| | A day against now | Range (98 tried) | Halves | Trades | Two years | Biggest fifth of days / the rest |
|---|---|---|---|---|---|---|
| Stop at ¾ its own | −$28 (the shortcut: +$48) | −$116 to +$59 | −$33, −$24 | 79,538 (+11%) | −$124,071 | +$138 / −$70 a day |
| Out after 30 minutes if not ahead | +$22 (the shortcut: +$47) | −$59 to +$102 | +$31, +$12 | 76,268 (+6%) | −$99,275 | −$225 / +$84 a day |

- **The narrower stop's gain went to re-entries, as break-even's did.** A trade stopped out
  sooner frees its strategy to trade again, and the extra trades lose like the rest.
- **The time stop kept about half its gain.** It was better on 322 days of 497 and in both
  halves, with each trade losing less (−$1.30 against −$1.53). But it's still within luck at
  this bar, and the strategies still lost $99,275 with it.

## What it means (2026-11-13)

- **No target, stop or time stop makes these strategies pay.** The best one for all of them,
  found in hindsight, still lost $95,486 over the two years.
- **Set targets do cut large losses, but they cost more than they save.** They turn many small
  losers into small winners on ordinary days, and give away the big days, where the bot makes its
  money.
- **A narrower stop (¾ of each strategy's own distance) and a 30-minute time stop came nearest.**
  Each was about +$47 a day before re-entries, but within luck. With them, in the full engine:
  - the stop lost $28 a day against now;
  - the time stop gained $22 a day, still within luck and still losing overall.
- **Choosing for each strategy from its own past did worse,** because there are too many exits for
  too few trades.
- **The same lesson as GIVEBACK.md and BREAKEVEN.md:** the loss is in the entries, and an exit
  only moves it between days.
- **2025 to 2026-11-04 stay unspent for these exits.** A changed or new exit would be a new test,
  with its own plan and check.

**Switching any of these on is the owner's call.** It's a trading-code change with its own
forward record. Nothing changes until then.
