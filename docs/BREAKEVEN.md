# Moving the stop to break-even (2026-11-13)

The owner (2026-11-13): "can we do some research on the strategies with fixed stop losses and see
how implementing a trailing stop to where we'd break even would hold up?"

This plan was written that morning, before any of the tests below was run. Results are added
below it with their date.

## What's already known

- **docs/GIVEBACK.md (2026-11-12) tried one version:** the stop moves to SPY's entry price once
  SPY has gone 1R the trade's way, on all 100 option buyers, at real option prices, 2023-2024.
  - With no target it made +$61 a day across them (−$124 to +$247, allowing for the 31 tried).
  - At 2:1 it made +$34 a day (−$18 to +$86).
  - It cost $647 a day on the biggest fifth of days and saved $240 a day on the rest.
  - Neither result is beyond luck.
- **real_prices.py tried another:** the stop to the entry at half a risk, with the strategies'
  own exits, 2023 on. It made +$6 a day across every option buyer, which is unclear.
- **Break-even on SPY isn't break-even on the option.** The option has lost time value, and the
  spread and fees were paid, so when SPY comes back to the entry price the option's bid is under
  what was paid. A stop at SPY's entry price loses a little each time it's hit. A stop on the
  option's own price can get out at what was paid.

## The rules, fixed before any was tried

Each is added on top of a strategy's exit as it trades now: its stop at 1R, its target or none,
and the 3:45 PM close. "1R" is the trade's own risk in SPY's terms, as the bot measures it.

| Rule | What it does |
|---|---|
| 1. Break-even at ½R | Once SPY has gone half a risk the trade's way, the stop moves to SPY's entry price. |
| 2. Break-even at 1R | The same at 1R (GIVEBACK.md's rule 1, here for the fixed-stop strategies alone). |
| 3. Break-even at 2R | The same at 2R. |
| 4. Option break-even after +25% | Once the option's bid has been 25% over what was paid, out if the bid falls back to what was paid plus the fees in and out: a real break-even, whatever SPY's price. |
| 5. Option break-even after +50% | The same once it has been 50% over. |
| 6. Option break-even after +100% | The same once it has doubled. |
| 7. Trailing up to break-even | The stop follows SPY's best price since entry, 1R behind it, and stops rising at SPY's entry price, which it reaches once SPY has gone 1R. |

**Each against the same exit without it**, at each of the five exits the strategies trade (a
target of 1, 1.5, 2 or 3R, or none). Rules 2 and 3 can't change a 1:1 trade, which is out at 1R,
so they aren't judged there. That's 33 comparisons in all.

**The bar allows for 64 tried:** these 33, plus GIVEBACK.md's 31, which asked the same question
of the same days.

**The strategies** are the 100 option buyers GIVEBACK.md follows, less the 5 that move their own
stops (donchian-breakout, noise-area, psar-flip, supertrend, vwap-trend-day): 95, all with a
stop that stays where it started.

## How it's tested (`breakeven.py`)

The same machinery as GIVEBACK.md:
- **Each day is replayed once with no target** through the bot's own engine, limits, fills and
  fees. It's fed SPY's minute candles and the options' real bid and ask by the minute
  (ThetaData's). Every trade is recorded minute by minute: SPY's price, the stop, SPY's best,
  and what selling would get.
- **Each target and rule then follows the same trades** to where it would have gone out, at that
  minute's bid less fees. A rule only ever exits sooner, at a real price.
- **A finalist must also pass with the full engine,** re-entries and all, on the same days and
  against the same bar of 64. A trade that's out sooner lets its strategy trade again, and on
  2026-11-12 those re-entries changed results a lot (GIVEBACK.md).
- A test holds the shortcut to the full engine trading each rule itself, on a made-up day.

## The days

- **Explore: 2023-2024.** Every comparison is judged by day: all 95 strategies' P&L that day with
  the rule, minus without it.
  - **A finalist:** the cautious end of the average day is above zero, allowing for the 64 tried,
    and both halves of the days are better.
- **Check: 2025-01-01 to 2026-11-04, once,** for the finalists that passed the full engine, run
  with the full engine. A finalist passes by the same rule there, allowing for the finalists
  checked. The check is never run again, and a changed rule is a new one.
  - **This check isn't blind for two rules.** real_prices.py saw rule 1's kind (break-even at
    half a risk, with the strategies' own exits) over these years. reward_risk.py's walk saw
    trailing stops (rule 7's kind) over them at estimated prices.
- **2020-2022 aren't used.** They're spent for 58 of these strategies (docs/PAPER-WINNERS.md).

**Described, not judged:**
- how each rule does on the biggest fifth of days by SPY's range, against the rest;
- how many trades each rule took out sooner, and what those trades made with it and without it.

## The exploring years, 2023-2024 (2026-11-13)

497 days, 70,418 trades by the 95 strategies, at real option prices (data/research/breakeven/
explore.json).

**No rule passed: no finalist of the 33.** Each row is all 95 strategies trading that exit; the
range allows for the 64 tried.

| Rule, with no target | A day | Range | Biggest fifth | Other days | A trade |
|---|---|---|---|---|---|
| As it is | | | | | −$2.04 |
| Break-even at ½R | +$53 | −$259 to +$365 | −$1,486 | +$441 | −$1.67 |
| Break-even at 1R | +$59 | −$140 to +$257 | −$650 | +$238 | −$1.63 |
| Break-even at 2R | +$31 | −$78 to +$140 | −$151 | +$77 | −$1.82 |
| Option break-even after +25% | −$17 | −$358 to +$325 | −$1,569 | +$374 | −$2.16 |
| Option break-even after +50% | −$47 | −$292 to +$198 | −$837 | +$152 | −$2.37 |
| Option break-even after +100% | +$21 | −$115 to +$157 | −$46 | +$38 | −$1.89 |
| Trailing up to break-even | +$93 | −$187 to +$373 | −$1,208 | +$421 | −$1.39 |

- **Trailing up to break-even was the best rule at every target,** and both halves of the days
  were better at each: +$23 a day at 1:1, +$61 at 1.5:1, +$69 at 2:1, +$86 at 3:1 and +$93 with
  no target. The nearest to passing was 1.5:1, whose range was −$1.36 to +$122.40. None is beyond
  luck, and these five aren't five separate pieces of evidence: they're the same trades.
- **Every rule gains on four days in five and gives most of it back on the biggest fifth,** as in
  GIVEBACK.md. The trades held all day on the biggest days are the ones that pay.
- **A stop at SPY's entry price isn't break-even.** The trades break-even at 1R took out sooner
  made −$17.08 on average with it (−$18.28 without). Time decay, the spread and the fees mean SPY
  back at the entry is the option well under what was paid.
- **The option's own break-even does get out at about nothing** (−$4.59 a trade it took out,
  at the minute's bid), **but it costs more:** an option that has been up 25% or 50% and comes back
  to what was paid is often a trade that runs later. On the biggest days it cost $837 to $1,569 a
  day.
- **The trailing rule mostly makes losing trades lose a little less.** It changed 40,638 of the
  70,418 trades with no target, because the stop starts creeping up as soon as SPY makes a new best.
  Those trades made −$18.77 on average as they were and −$17.63 with it.
- **The plan's count had two comparisons that couldn't change anything:** break-even at 2R on a
  1.5:1 trade, whose target comes first, and on a 2:1 trade, out at the same moment. They were
  counted in the 64, which makes the bar a little stricter, not looser.

**As the strategies trade now** (described, not judged: each at the exit it trades today, from
data/exits/2026-11-12.json; one strategy without an entry there at the fallback 2:1):

| Rule | A day across them | Days better / worse | Two years, as they are → with it | A trade |
|---|---|---|---|---|
| Break-even at ½R | −$6 | 311 / 185 | −$104,649 → −$107,701 | −$1.49 → −$1.53 |
| Break-even at 1R | +$23 | 308 / 189 | −$104,649 → −$93,242 | −$1.49 → −$1.32 |
| Break-even at 2R | +$19 | 312 / 185 | −$104,649 → −$95,268 | −$1.49 → −$1.35 |
| Option break-even after +25% | −$47 | 300 / 197 | −$104,649 → −$128,216 | −$1.49 → −$1.82 |
| Option break-even after +50% | −$53 | 289 / 199 | −$104,649 → −$131,187 | −$1.49 → −$1.86 |
| Option break-even after +100% | +$10 | 213 / 156 | −$104,649 → −$99,893 | −$1.49 → −$1.42 |
| Trailing up to break-even | +$40 | 308 / 189 | −$104,649 → −$84,701 | −$1.49 → −$1.20 |

**So the full engine and the check had nothing to run** (data/research/breakeven/explore-full.json
and check.json, run with no finalists). The checking days, 2025 to 2026-11-04, were never replayed
for these rules.

## The nearest, as the bot would trade it (2026-11-13, described, not judged)

Trailing up to break-even, with each strategy at the exit it trades today, through the full
engine, re-entries and all, on the same 497 days (data/research/breakeven/
described-full-as-traded.json). It isn't a finalist, so this can't send it to the check. It says
what switching it on would have done.

- **−$3.50 a day across the 95** (−$190 to +$183), not the +$40 the shortcut found. It was better
  on 294 days and worse on 203, and worse in the first half (−$11) and better in the second (+$4).
- **Why the gain went:** a trade that's out sooner frees its strategy to trade again. There were
  86,886 trades against 72,189 as they are, 20% more. Each trade lost less (−$1.29 against
  −$1.53), but the extra trades lose like the rest. Over the two years the strategies lost
  $111,984 with it and $110,245 as they are.
- **The days fall the same way:** −$506 a day on the biggest fifth, +$123 on the rest.

## What it means (2026-11-13)

- **Moving the stop to break-even doesn't make these strategies pay.** The best way of doing it,
  trailing up to break-even, cut the loss per trade by about a fifth in the shortcut. With the
  re-entries it allows, it made no difference at all.
- **A stop at SPY's entry price still loses** about $17 a trade when it's hit, because of time
  decay, the spread and fees. A stop at the option's own break-even gets out near $0, but it
  sells too many of the trades that would have run.
- **The same lesson as GIVEBACK.md:** an exit only decides which days the losing falls on. The
  loss is in the entries.
- **The checking years are still unspent for these rules.** A changed rule would be a new one,
  with its own plan and check.

**Switching a rule on is the owner's call.** It's a trading-code change with its own forward
record. Nothing changes until then.

## Sooner: a quarter and a tenth of a risk (the plan, 2026-11-13, before it ran)

The owner, after the results above: "what if we moved the stop when the entry is ahead of anything
less than half?"

**Two rules, fixed before either was tried:**

| Rule | What it does |
|---|---|
| 8. Break-even at ¼R | Once SPY has gone a quarter of a risk the trade's way, the stop moves to SPY's entry price. |
| 9. Break-even at ⅒R | The same at a tenth: about as soon as the trade is ahead at all. |

**What the first round suggests, before these are run:** as the strategies trade now, the later
the stop moved the better: +$19 a day at 2R, +$23 at 1R, −$6 at ½R. So sooner is expected to do
worse. It's tested anyway, the same way:
- the same 95 strategies, machinery and days (`breakeven.SOONER`, its files in
  data/research/breakeven/sooner/);
- each rule against the same exit without it, at all five exits: 10 comparisons;
- **the bar allows for 74 tried:** these 10 and the 64 before them, the same question of the same
  days;
- a finalist by the same rule, then the full engine on 2023-2024 at the same bar, then one check
  of this round's own on 2025-01-01 to 2026-11-04;
- **described:** both as the strategies trade now, and the better of the two (by that) through
  the full engine as they trade now.

## Sooner: the results (2026-11-13)

The same 497 days and 70,418 trades (data/research/breakeven/sooner/explore.json).

**Neither passed: no finalist of the 10.** All 95 strategies at each exit; the range allows for
the 74 tried:

| Exit | Break-even at ¼R: a day | Range | Break-even at ⅒R: a day | Range |
|---|---|---|---|---|
| 1:1 | +$5 | −$52 to +$62 | +$10 | −$62 to +$82 |
| 1.5:1 | +$63 | −$25 to +$152 | +$68 | −$37 to +$173 |
| 2:1 | +$59 | −$56 to +$175 | +$56 | −$81 to +$192 |
| 3:1 | +$47 | −$126 to +$220 | +$36 | −$166 to +$239 |
| No target | +$32 | −$357 to +$420 | +$15 | −$434 to +$465 |

- **Sooner costs more on the biggest days.** With no target, the biggest fifth of days lost
  $1,977 a day at ¼R and $2,416 at ⅒R, against $1,486 at ½R and $650 at 1R. A trade that's
  stopped at the entry on an early wobble isn't there for the move.
- **The stop is hit at a loss, not at break-even:** −$11.66 a trade it took out at ¼R and −$10.54
  at ⅒R, with no target.

**As the strategies trade now** (described, each at the exit it trades today):

| When the stop moves to the entry | A day across them | Two years, as they are → with it | A trade |
|---|---|---|---|
| Once ahead 2R | +$19 | −$104,649 → −$95,268 | −$1.35 |
| Once ahead 1R | +$23 | −$104,649 → −$93,242 | −$1.32 |
| Once ahead ½R | −$6 | −$104,649 → −$107,701 | −$1.53 |
| Once ahead ¼R | −$32 | −$104,649 → −$120,411 | −$1.71 |
| Once ahead ⅒R | −$47 | −$104,649 → −$128,228 | −$1.82 |

**The sooner the stop moves, the worse:** below half a risk it only loses more. The check ran
with no finalists (data/research/breakeven/sooner/check.json), so 2025 to 2026-11-04 stay unspent
for these rules too.

**The better of the two, ¼R, as the bot would trade it** (described, not judged; the full engine,
re-entries and all, each strategy at the exit it trades today, on the same 497 days:
data/research/breakeven/sooner/described-full-as-traded.json):

- **−$99 a day across the 95** (−$362 to +$165), against −$32 in the shortcut. It was better on
  290 days and worse on 207, and worse in both halves (−$91 and −$106).
- **Re-entries again:** 92,551 trades against 72,189 as they are, 28% more. Each lost more, too
  (−$1.72 against −$1.53). Over the two years the strategies lost $159,227 with it and $110,245
  as they are.
- **The days fall the same way, only more so:** −$1,224 a day on the biggest fifth, +$185 on the
  rest.

Moving the stop to the entry after a small gain trades much more and loses more on the days
that matter.
