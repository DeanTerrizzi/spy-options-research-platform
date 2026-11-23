# Every pair of indicators

The owner, 2026-11-14: "I want you to do some extensive research, combine a 2 indicator
combination for every combination possible and run it from 2023 to 2026 and see if we can find
anything that makes any decent money."

This is the plan, written and committed before any day was replayed. The code is
`src/spy0dte/pair_combos.py`. It only measures: no trade changes.

## What's known already

- **Combinations of indicators have been tried before.** The app's confluence strategies
  (combo-macd-rsi, combo-vwap-ema-rsi-macd and 12 more) trade now. None made money beyond luck at
  real prices (docs/REPORT-2023-2026.md). The TradingView combos search (docs/TRADINGVIEW-COMBOS.md)
  filtered nine indicators by each other's readings, 22.6 million versions: all 15 finalists
  failed their check.
- **What decides a day is how far SPY moves.** Trend-following entries lose on ordinary days and
  win on big ones (the Big & ordinary days page).

What's new here is every pair, each traded the same way, side by side.

## The pairs

- **The indicators:** the 20 votes of confluence.py the years of minutes can feed: VWAP, the EMAs,
  RSI, MACD, Bollinger Bands, volume, a candle pattern, the Stochastic, CCI, the Supertrend, the
  Parabolic SAR, ADX, on-balance volume, the Ichimoku cloud, Heikin-Ashi, Chaikin money flow, the
  30-minute trend, market structure, the Fisher Transform and the Choppiness Index. Order flow,
  breadth and VIX are left out: the minute history doesn't have their data (VIX's levels are there
  on 41 of 963 days).
- **190 pairs.** Each is a confluence strategy as confluence.py has it, unchanged: a call the
  moment both start agreeing up, a put when both start agreeing down, the stop past the latest
  swing, entries until 2 PM.
- **Two exits each, 380 versions:**
  - **2:1:** the target twice the risk, held to the close otherwise. It's what the bot trades for
    a strategy with no ratio of its own (exits.RR_FALLBACK).
  - **No target:** held to the stop or the close.

## How it's priced

Every day is replayed through the bot's own engine, limits, fees and fills at the options' real
prices (real_prices.py's day), each version in its own account, one contract a trade.

## How it's judged

- **Makes money**, as real_prices.py judges a strategy: by day, the cautious end of its average
  day above zero, and both halves of the days up.
- **The bar** allows for 930 tried: these 380 and the 550 strategies and versions already judged
  on the same days (once_a_day.py's count).
- **Explore:** 2023 and 2024. A version that makes money there is a finalist.
- **The check, once:** 2025-01-01 to 2026-11-04, the finalists judged by the same rule at the bar
  for their number. Refused once run. Those days are weaker evidence than a check usually is: the
  report card looked at them for the strategies that trade now, among them three of these pairs
  (MACD with RSI, Heikin-Ashi with the Supertrend, the 30-minute trend with the Fisher Transform).
- **Every version is described on 2025-2026 as well**, because the owner asked for 2023 to 2026,
  and on the days after the check (2026-11-05 to 11-13). So after this, 2025-2026 are spent for
  every pair: a pair or a changed version chosen from these results is judged on days to come.
- **A version that passes the check** goes to 2020-2022 once (the fresh years), as real_prices.py
  does for a strategy that passes, before anything is said about trading it. Switching one on is
  the owner's call.

## Described for each version (not judged)

Trades, net and a trade, how often it won, its worst day, its best five days, each year, and its
results on SPY's biggest fifth of days and on the rest (day_kinds.py's line).

## Results (2026-11-15)

**Nothing makes money.** No version was a finalist on 2023-2024, so the check judged none, and
every version was then described on 2025-01-01 to 2026-11-13 as the owner asked. At one contract
a trade, after fees and at real option prices (data/research/pair-combos/):

| | 2023-2024 (497 days) | 2025-2026-11-04 (459 days) | every day, 2023-2026-11-13 (963) |
|---|---|---|---|
| 2:1 versions up | 0 of 190 | 0 of 190 | 0 of 190 |
| no-target versions up | 42 of 190 | 62 of 190 | 55 of 190 |
| beyond luck | none | none | none |
| best | macd+adx no target, +$3,896 | pattern+heikin no target, +$6,818 | pattern+heikin no target, +$6,503 ($2.22 a trade) |

- **The 2:1 target is what loses.** All 190 2:1 versions lost on every stretch (−$2.72 million
  together over the four years); the same pairs held with no target lost −$462 thousand. A 2:1
  target sells the trades that would have run.
- **Every gain is the big days'.** On SPY's biggest fifth of days the no-target versions made
  +$4.33 million together and lost −$4.79 million on the rest. Not one version made money on
  both kinds of day over the four years. The leaders made their whole total in their best five
  days (pattern+heikin: +$8,127 in five days, +$6,503 in all).
- **2023-2024's leaders didn't carry on.** Of the 42 no-target versions up on 2023-2024, 14 were
  up on 2025-2026; their order between the two stretches was no better than chance (Spearman
  0.10, p 0.16). macd+adx, first on 2023-2024, lost $350 on 2025-2026.
- **One was up every year:** adx+ichimoku no target (+$112, +$498, +$2,054, +$851): +$3,515 over
  2,062 trades, $1.70 a trade, 18% won, within luck (−$19.76 to +$27.06 a day), its first half
  of days down. It was found by looking at all 380 over all the days, so it's a lead for days to
  come at most.
- **The three pairs that trade now** lost over the four years: MACD with RSI −$12,768 at 2:1 and
  −$2,970 with no target; Heikin-Ashi with the Supertrend −$14,196 and −$1,040; the 30-minute
  trend with the Fisher Transform −$18,622 and −$4,009.
- **The days after the check** (2026-11-05 to 11-13, seven days, two of them big sell-offs):
  most versions were up (118 of 190 at 2:1, 152 with no target), the big days' +$226 thousand
  against −$71 thousand on the ordinary days: the same pattern, seven days.

So 2023-2026 are spent for every pair: a pair chosen from these results, or a changed version,
is judged on days to come.
