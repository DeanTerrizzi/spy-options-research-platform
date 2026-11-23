# The TradingView indicators, combined

The owner (2026-11-09, late): "let's try doing what we did yesterday and do some extensive research
on combining the tradingview indicators with other indicators to find a profitable combination.
That includes maybe combining them with each other as well."

This plan was written on 2026-11-09, before any version here was tried, and is kept as written.
Results are added below it with their date. `tv_combos.py` does it on the paired search's tester:
`tv_pairs.py` and `tv_tuning.py`, the exploring years' real option quotes, bought at the ask at a
candle's end and sold at the bid, the stop first within a minute, tastytrade's fees. It only
measures until a version passes.

## What's new against the paired search (docs/TRADINGVIEW-PAIRS.md)

The same search, extended mechanically in two ways:
1. **All nine TradingView ports' signals**, not four.
2. **The TradingView indicators as readings,** so each can confirm or contradict another's signal.

Nothing in this plan is chosen from the paired search's check, which was run on 2025-2026 and is
known (none passed; the bounce scalp came nearest). The exits, entries, hours and strikes are that
search's, unchanged.

## The signals: 15 kinds, at their published settings and the bot's rules for them

Each on SPY's 1, 3, 5 and 15-minute candles, regular hours, counted on through the days:
- **DeMARK:** the perfected 9, the Sequential 13 and the Combo 13 (as before).
- **Rolling Candle Profile:** BUY and SELL (as before).
- **Zeiierman's profile levels:** the bounce and the break (as before).
- **Wyckoff:** its entry, and its events (as before).
- **LuxAlgo's 9/21 EMA cross** (`lux-ema-cross`): the stop 1.5 of its ATR(14).
- **BigBeluga's thermal map:** the bounce and the break of the busiest band (`thermal-bounce`,
  `thermal-break`).
- **BigBeluga's swing profile:** the bounce and the break of the latest swing's POC
  (`swing-poc-bounce` once a POC a day, `swing-poc-break`).
- **Flux Charts' trend bias:** turning BULLISH or BEARISH (`flux-bias`). Its timeframes from the
  chart's own up to the week, each as the script weighs it. The day and the week come from SPY's
  finished days (the minute history's), as the real-price replays build them. The stop is past the
  chart candles' latest swing.
- **AlgoAlpha's breakout channels** (`breakout-channels`).

The stops are the strategies' own, with the ATR(14) counted on the same candles.

## The readings: 14 families, two states each, judged against the trade's side

**The paired search's seven:** ADX, RSI, the EMA (20), VWAP, MACD, the day and choppiness, as
before.

**Seven TradingView readings,** each on the same candles, "with" the trade (a call's up) or
"against" it:
- **LuxAlgo's EMAs:** the 9 EMA above the 21 / below it.
- **Flux Charts' bias:** at least +20% (lean bull or more) / at most -20%.
- **The thermal map:** the close above the busiest band's top / below its bottom.
- **The swing profile:** the close above the latest finished swing's POC / below it.
- **The Rolling Candle Profile:** its latest signal a BUY / a SELL.
- **The breakout channels:** the latest breakout up / down.
- **DeMARK:** the latest 9 setup (perfected or not) a buy / a sell.

For a put, each is the mirror.

**The filters (393):**
- no reading;
- any one reading in either state (28);
- two readings of different families, each in either state (364).

A signal may be filtered by its own indicator's reading: the search keeps what it keeps.

## Entries and exits, as in the paired search

- **Entry:** at the signal candle's close, or confirmed (the first of the next 3 candles to close
  beyond the signal candle).
- **Direction:** as meant or reversed.
- **Hours:** 9:50 AM to 3:00 PM or 9:50 to 11:30.
- **Trades:** at most 1 or 3 a day, one position at a time.
- **Strike:** the strike nearest SPY or $1 in the money.
- **Exits:** 12 scalps (stop 0.5 or 1 times, target 0.5 or 1 R, out after 5, 15 or 30 minutes);
  8 day trades by R : R (stop 1 or 1.5 times, target 1, 2, 3 R or none, out at 3:45 PM); 10 day
  trades out when a reading fades.

That's 377,280 versions around each of 60 signal sets (15 kinds on 4 candle sizes), about 22.6
million in all.

## The days, finalists and the bar

- **Explore: 2023-01-03 to 2024-12-31**, as often as needed.
- **Finalists:** for each indicator (9) and style (scalp, day trade), the qualifying version (100
  or more trades, both halves of the days making money) with the highest cautious end of its mean
  day (the mean less 1.645 standard errors, every exploring day counted). That's at most 18.
- **Built and replayed:** each finalist is built as a strategy and replayed through the bot's
  engine on the exploring days before its check. A test holds it to the tester's signals.
- **Check: 2025-01-02 to 2026-11-06**, once each, through the bot's engine at real prices, by The
  One's rule (`the_one.judged`):
  - the cautious end of the mean day above zero, allowing for every version judged on these days:
    the 16 before, the 7 new ports measured there tonight, and these finalists;
  - both halves making money;
  - at least 100 trades.
- **Holdout: 2020-2022**, once, for a finalist that passes; then forward, in paper trading.
- The rules don't change after a result is in. A changed version is a new one, judged on days it
  hasn't seen.

The search runs at the lowest priority (`nice`) so the live bot always comes first.

## The search (2026-11-09)

60 signal sets, 377,280 versions around each (`research/tv-combos/explore-*.json`).

| | Scalps: traded, made money, qualify | Day trades: traded, made money, qualify |
|---|---|---|
| DeMARK 9-13 | 1,281,192, 282,345, 2,534 | 1,801,296, 585,547, 36,285 |
| Rolling Candle Profile | 484,800, 79,101, 2,547 | 698,760, 163,931, 16,831 |
| Profile levels | 1,110,816, 170,211, 2,783 | 1,659,312, 459,027, 49,471 |
| Wyckoff | 451,680, 154,403, 0 | 597,096, 162,332, 0 |
| LuxAlgo EMA cross | 494,448, 79,223, 3,756 | 731,052, 222,662, 30,017 |
| Thermal map | 1,097,664, 215,545, 3,082 | 1,636,560, 535,880, 32,038 |
| Swing profile | 1,112,472, 224,495, 1,177 | 1,662,372, 579,880, 30,084 |
| Flux bias | 517,320, 132,921, 306 | 749,880, 201,603, 463 |
| Breakout channels | 446,664, 78,208, 110 | 665,820, 211,161, 15,895 |

**The finalists** (mean a day over the 497 exploring days, its cautious end, and a trade):

| | Signal, candles | Readings | Entry | Exit | Exploring days |
|---|---|---|---|---|---|
| DeMARK 9-13, scalp | perfected-9, 1-min | flux against it + swingpoc against it | confirmed, as meant, morning, 3 a day, $1 in | scalp: stop x1.0, target 1.0R, out after 15 min | 117 trades, +1.87 a day (+0.54), +7.95 a trade |
| DeMARK 9-13, day | perfected-9, 5-min | macd with it + channels against it | at once, reversed, all, 3 a day, $1 in | day: stop x1.0, target 3.0R | 157 trades, +10.14 a day (+5.38), +32.09 a trade |
| Rolling Candle Profile, scalp | signal, 5-min | chop trending + flux against it | at once, as meant, all, 3 a day, $1 in | scalp: stop x1.0, target 1.0R, out after 15 min | 150 trades, +2.28 a day (+0.66), +7.55 a trade |
| Rolling Candle Profile, day | signal, 3-min | adx strong with it + chop trending | at once, as meant, all, 3 a day, $1 in | day: stop x1.0, target 3.0R | 378 trades, +11.84 a day (+4.12), +15.57 a trade |
| Profile levels, scalp | break, 5-min | chop trending + thermal with it | confirmed, as meant, morning, 3 a day, $1 in | scalp: stop x0.5, target 0.5R, out after 30 min | 136 trades, +1.40 a day (+0.51), +5.12 a trade |
| Profile levels, day | break, 5-min | lux with it | confirmed, as meant, morning, 1 a day, $1 in | day: stop x1.5, target 3.0R | 150 trades, +11.03 a day (+4.99), +36.54 a trade |
| LuxAlgo EMA cross, scalp | cross, 15-min | none | confirmed, as meant, morning, 1 a day, $1 in | scalp: stop x1.0, target 1.0R, out after 15 min | 100 trades, +2.22 a day (+0.67), +11.06 a trade |
| LuxAlgo EMA cross, day | cross, 3-min | chop trending + channels against it | at once, as meant, morning, 1 a day, $1 in | day: stop x1.5, out when the vwap turns against it | 127 trades, +11.05 a day (+4.09), +43.25 a trade |
| Thermal map, scalp | bounce, 3-min | rolling against it + demark against it | at once, reversed, all, 1 a day, $1 in | scalp: stop x1.0, target 1.0R, out after 30 min | 123 trades, +2.44 a day (+1.15), +9.86 a trade |
| Thermal map, day | bounce, 1-min | adx strong with it + rolling with it | at once, reversed, all, 3 a day, $1 in | day: stop x1.5, target none | 204 trades, +8.62 a day (+2.34), +21.00 a trade |
| Swing profile, scalp | break, 15-min | rsi with it | at once, as meant, all, 3 a day, $1 in | scalp: stop x1.0, target 0.5R, out after 5 min | 114 trades, +0.98 a day (+0.24), +4.26 a trade |
| Swing profile, day | break, 1-min | macd against it + demark against it | confirmed, reversed, all, 1 a day, $1 in | day: stop x1.5, target none | 108 trades, +10.33 a day (+3.07), +47.55 a trade |
| Flux bias, scalp | bias, 1-min | rolling with it + channels with it | at once, as meant, all, 1 a day, nearest | scalp: stop x0.5, target 1.0R, out after 30 min | 105 trades, +0.40 a day (+0.01), +1.91 a trade |
| Flux bias, day | bias, 1-min | ema with it + swingpoc against it | at once, reversed, all, 3 a day, nearest | day: stop x1.0, target 2.0R | 111 trades, +1.06 a day (+0.22), +4.77 a trade |
| Breakout channels, scalp | breakout, 1-min | thermal with it + rolling against it | confirmed, as meant, all, 1 a day, nearest | scalp: stop x1.0, target 1.0R, out after 5 min | 142 trades, +0.53 a day (-0.11), +1.87 a trade |
| Breakout channels, day | breakout, 1-min | lux with it + thermal against it | confirmed, as meant, all, 3 a day, nearest | day: stop x1.0, target none | 373 trades, +11.34 a day (+3.58), +15.10 a trade |

- **Wyckoff has no finalist** (never 100 trades).
- **The Rolling Candle Profile's day trade is yesterday's `rolling-profile-pairs-day`,** the same
  version. Its check is kept (`research/tv-pairs/check.json`: +$0.48 a trade, failed) and isn't
  run again. It isn't counted twice in the bar either: it's among the 16 already judged.
- **That leaves 15 finalists to check.** The bar allows for 38 versions judged on the check days:
  the 16 before, the 7 new ports' defaults, and these 15.
- **What the finalists have in common:**
  - Ten of the 15 lean on a TradingView reading, so pairing the indicators with each other is
    what the search found best.
  - The best day trades again follow SPY's move and hold for hours, as on 2023-2024 before.
  - Thousands of qualifying versions out of millions are what luck alone gives. The check is
    what tells.

## Through the engine on the exploring days (2026-11-10)

Each finalist built as a strategy (`tradingview.COMBOS`) and replayed through the bot's engine at
real prices on the 497 exploring days, against the tester's result for it:

| | Engine: trades, a trade, a day | Tester: trades, a trade, a day |
|---|---|---|
| `exhaustion-9-combo-scalp` | 112, +$8.20, +$1.85 | 117, +$7.95, +$1.87 |
| `exhaustion-9-combo-day` | 148, +$31.58, +$9.40 | 157, +$32.09, +$10.14 |
| `rolling-profile-combo-scalp` | 133, +$9.11, +$2.44 | 150, +$7.55, +$2.28 |
| `sr-break-combo-scalp` | 183, +$3.18, +$1.17 | 136, +$5.12, +$1.40 |
| `sr-break-combo-day` | 190, +$26.43, +$10.10 | 150, +$36.54, +$11.03 |
| `lux-ema-cross-combo-scalp` | 93, +$9.68, +$1.81 | 100, +$11.06, +$2.22 |
| `lux-ema-cross-combo-day` | 122, +$39.09, +$9.60 | 127, +$43.25, +$11.05 |
| `thermal-combo-scalp` | 116, +$9.23, +$2.15 | 123, +$9.86, +$2.44 |
| `thermal-combo-day` | 182, +$19.30, +$7.07 | 204, +$21.00, +$8.62 |
| `swing-poc-combo-scalp` | 102, +$3.11, +$0.64 | 114, +$4.26, +$0.98 |
| `swing-poc-combo-day` | 104, +$47.04, +$9.84 | 108, +$47.55, +$10.33 |
| `flux-bias-combo-scalp` | 98, -$1.19, -$0.23 | 105, +$1.91, +$0.40 |
| `flux-bias-combo-day` | 106, +$3.03, +$0.65 | 111, +$4.77, +$1.06 |
| `breakout-channels-combo-scalp` | 142, +$1.45, +$0.41 | 142, +$1.87, +$0.53 |
| `breakout-channels-combo-day` | 371, +$15.05, +$11.24 | 373, +$15.10, +$11.34 |

The engine kept each one's result, a little lower as a rule, and not rosier. The profile levels
trade more there, from the morning's rebuild, as before. Replaying them found a fault in building
Flux Charts' hour and 4-hour candles after a half day or a gap in the minutes (a candle was lost,
and in the new gauge it crashed). It was fixed before the check, and a test holds it. The
registered `flux-bias` was replayed again with the fix: the same 198 trades and -$501.

## The check (2026-11-10)

Each of the 15 once, through the bot's engine at real prices on the 461 check days, 2025-01-02 to
2026-11-06, judged by The One's rule allowing for 38 versions. Kept in
`research/tv-combos/check.json`, never redone.

| | Trades | A trade | A day | Halves (a day) | By year (a trade) | Cautious end |
|---|---|---|---|---|---|---|
| `exhaustion-9-combo-day` | 137 | +$8.88 | +$2.64 | +$5.30, -$0.00 | 2025 +$16.88, 2026 -$1.68 | -$8.87 |
| `breakout-channels-combo-day` | 393 | +$2.75 | +$2.34 | +$9.58, -$4.86 | +$9.10, -$4.33 | -$20.24 |
| `thermal-combo-day` | 153 | +$4.98 | +$1.65 | +$6.69, -$3.37 | +$16.71, -$9.70 | -$11.68 |
| `sr-break-combo-day` | 211 | +$2.50 | +$1.15 | -$1.49, +$3.77 | -$5.27, +$10.06 | -$14.60 |
| `flux-bias-combo-day` | 91 | +$0.96 | +$0.19 | +$1.09, -$0.70 | +$4.99, -$4.66 | -$2.50 |
| `thermal-combo-scalp` | 102 | -$0.73 | -$0.16 | +$1.22, -$1.53 | +$6.00, -$8.60 | -$4.13 |
| `swing-poc-combo-scalp` | 120 | -$1.00 | -$0.26 | +$0.66, -$1.18 | +$4.07, -$6.79 | -$3.10 |
| `sr-break-combo-scalp` | 197 | -$0.79 | -$0.34 | -$0.38, -$0.30 | -$1.62, -$0.07 | -$4.27 |
| `flux-bias-combo-scalp` | 74 | -$2.88 | -$0.46 | -$0.71, -$0.21 | -$4.87, -$0.39 | -$1.37 |
| `exhaustion-9-combo-scalp` | 82 | -$3.53 | -$0.63 | -$1.36, +$0.10 | -$9.24, +$3.41 | -$3.30 |
| `breakout-channels-combo-scalp` | 109 | -$4.69 | -$1.11 | -$0.14, -$2.07 | -$1.82, -$8.47 | -$2.85 |
| `rolling-profile-combo-scalp` | 116 | -$5.86 | -$1.47 | -$1.08, -$1.87 | -$6.42, -$5.14 | -$5.92 |
| `lux-ema-cross-combo-scalp` | 91 | -$10.19 | -$2.01 | -$3.51, -$0.51 | -$17.84, -$4.18 | -$6.44 |
| `swing-poc-combo-day` | 86 | -$16.14 | -$3.01 | -$2.49, -$3.53 | -$18.94, -$12.92 | -$8.93 |
| `lux-ema-cross-combo-day` | 104 | -$21.51 | -$4.85 | -$5.67, -$4.04 | -$24.55, -$17.19 | -$13.94 |

**None passes**, so the holdout isn't run and none trades.
- No cautious end is above zero.
- Only one (the DeMARK day trade) made money in both halves, and only just ($0.00 in the second).
- Seven of the 15 didn't reach 100 trades on these days.

On the exploring days every one made money (+$0.41 to +$11.24 a day in the engine). On these days
9 of the 15 lost. The five that made a little were day trades held to 3:45 PM that did well in
2025 and gave it back in 2026: what the trend of a given year pays, not an edge.

**What it says:** combining the TradingView indicators with each other, and with the usual
readings of strength, gave the search what it was asked for on 2023-2024: about 15 versions that
made $1 to $11 a day there. Then they did no better than chance on the next two years. This is
the third search of these indicators (tuning, pairing, combining), and none found anything that
holds outside the years it was chosen on.

The only days none of these versions has seen are 2020-2022 and every day from 2026-11-10 on. A
version passing a check is what earns a holdout, and none did here. The paired search's six,
paper trading from today as a forward test, are the live record still running.
