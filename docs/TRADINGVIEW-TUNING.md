# Tuning the TradingView indicators

The owner (2026-11-09): "these tradingview indicators are still just indicators. I want you to
research them and optimize them based on our data we've collected. Do extensive testing now."

This plan was written on 2026-11-09, before any tuned version was tried, and is kept as written;
results are added below it with their date. `tv_tuning.py` does it. It only measures until a
version passes; a version that passes is built as a strategy and paper trades.

## The four indicators

The ports in docs/TRADINGVIEW.md, each as `indicators.py` runs it (settings changed by subclassing,
never by editing the class the bot trades):
1. **DeMARK's 9-13** (`ExhaustionCount`): the signal (a perfected 9, any 9, a Sequential 13, a
   Combo 13) and the setup's look-back (2, 3, 4 or 5 candles; DeMARK's is 4). Stop: the signal's
   risk level.
2. **Zeiierman's Rolling Candle Profile** (`RollingCandleProfile`): its anchor EMA (9, 21, 50), the
   candles its bands read (30, 60, 120), the dominance it needs (0.15, 0.25, 0.40) and the colored
   bands (5, 7, 9). Stop: past the lower (higher) of the anchor and the last 5 candles' extreme.
3. **Zeiierman's Buyers & Sellers Profile levels** (`ProfileLevels`): the swing width (3, 5, 8),
   the profile's look-back (300, 600), the score a level needs (30, 50, 70), the break buffer (0.05,
   0.10, 0.25 ATR); traded as the bounce or the break (sr-bounce's and sr-break's rules). Stop: as
   those rules, a buffer past the level.
4. **theUltimator5's Wyckoff** (`Wyckoff`): the pivot width (2, 4, 6), the entry strictness
   (Conservative, Standard, Aggressive), and the trigger, as the script offers it: its own entry, or
   every Phase C test, SOS/SOW, LPS/LPSY, or Phase E as each is confirmed. Stops: a test's or LPS's
   swing by a tenth of an ATR; for an SOS/SOW or Phase E, the range's middle (where the script
   itself gives a campaign up).

Each indicator runs on SPY's 1, 2, 3, 5, 10 and 15-minute candles, regular hours only, counted on
through the days. Around every signal:
- **Direction:** as the indicator means it, or the reverse (the stop then the same distance the
  other way).
- **Hours:** 9:50 AM to 3:00 PM, 9:50 to 11:30, or 1:00 to 3:00 (the candle's end).
- **At most** 1, 2 or 4 entries a day, one position at a time.
- **The option:** the strike nearest SPY, or $1 or $2 in the money; bought at the ask of the quote
  at the candle's end, sold at the bid.
- **Exits (the owner's R : R, 2026-11-06):** the indicator's stop scaled 0.5, 1 or 1.5 (that is
  1R), a target of 1, 1.5, 2 or 3 R or none, and out at 3:45 PM. Checked on SPY's minutes, the
  stop first when both are reached in one minute, sold at the bid at that minute's end.
- A stop more than 3 ATRs away (the candles' own 14-candle ATR, counted across days) is no trade.
- tastytrade's fees on every fill (`the_one.fee`); one contract.

That's about 1.2 million versions in all.

## The days, split before any was looked at

- **Explore: 2023-01-03 to 2024-12-31** (497 days, The One's exploring arrays: SPY's minutes and
  every same-day option's real bid and ask by the minute from ThetaData). The search runs here, as
  often as needed.
- **Check: 2025-01-02 to 2026-11-06**, once for each indicator's finalist, through the bot's own
  engine at real prices (`real_prices.day_events`, as the TradingView replays), the finalist built
  as a strategy first. These days were seen for the default versions (all lost); no tuned version
  has been seen there.
- **Holdout: 2020-2022** (the days with same-day options, ThetaData's prices), once, only for a
  finalist that passes the check, through the bot's engine. Wyckoff's 2016-2022 are spent (its ten
  years' test), so its holdout is the days to come.
- **Forward:** from 2026-11-09, paper trading, for whatever passes.

## Choosing each finalist (on the exploring days only)

Every version is scored by day, every exploring day counted ($0 a day it didn't trade). A version
qualifies with at least 100 trades and both halves of the days making money. Each indicator's
finalist is its qualifying version with the highest cautious end of the mean day (the mean less
1.645 standard errors). An indicator with no qualifying version has no finalist and isn't checked.

Before the search, the tester is set against the bot's engine: the seven default ports through
the tester (with the bot's own readiness and limits) against their real-price replays on the
exploring days, trade counts and mean a trade side by side. Before its check, each finalist built as
a strategy is replayed through the engine on the exploring days too; the check is the engine's
regardless.

## The bar

**Check:** The One's rule (`the_one.judged`): by day over every check day, the cautious end of the
mean day above zero allowing for 11 versions judged on these days (the 7 default ports measured
there, and the 4 finalists), both halves making money, and at least 100 trades. **Holdout:** the
same rule, allowing for the finalists sent there. The rules don't change after a result is in: a
changed version is a new one, judged on days it hasn't seen.

## The tester against the engine (2026-11-09)

The seven default ports' settings through the tester (5-minute candles, 2 a day, the nearest
strike, 2 : 1, from when the bot's own ATR is ready) against their real-price replays through the
engine on the exploring days (`research/tv-tuning/fidelity.json`):

| | Tester: trades, mean a trade | Engine: trades, mean a trade |
|---|---|---|
| `exhaustion-9` | 520, -$11.63 | 516, -$12.85 |
| `exhaustion-13` | 227, -$10.64 | 225, -$10.45 |
| `exhaustion-13-strict` | 176, -$11.38 | 177, -$8.19 |
| `rolling-profile` | 676, +$2.03 | 664, +$0.57 |
| `sr-bounce` | 493, -$5.67 | 683, -$5.57 |
| `sr-break` | 653, -$1.45 | 841, -$2.47 |

Within a few trades and a few dollars, and not rosier overall, but the level strategies trade about
30% less in the tester: counted straight through two years it keeps old strong levels that a
morning's rebuild from 1,000 candles doesn't, and they crowd newer ones out of its 20.

## The search (2026-11-09)

The exploring days, every version (`research/tv-tuning/explore-*.json`):

| | Versions that traded | Made money | Qualify (100+ trades, both halves up) |
|---|---|---|---|
| DeMARK 9-13 | 77,760 | 16,036 | 4,068 |
| Rolling Candle Profile | 393,660 | 53,223 | 9,137 |
| Buyers & Sellers levels | 524,880 | 82,198 | 18,146 |
| Wyckoff | 59,940 | 20,831 | 0 (18 trades at most in two years) |

Thousands qualifying is what a million tries give by luck alone; the check says which, if any, is
more. **The finalists** (mean a day over all 497 exploring days, its cautious end, and a trade):
- **DeMARK** (`exhaustion-9-tuned`): a 3-candle look-back on 5-minute candles, any 9, traded the
  other way (nine lower closes: a put), 9:50 to 11:30, once a day, $2 in the money, the stop 1.5
  times its risk level's distance, target 1.5 R: 148 trades, +$9.03 a day (cautious end +$3.82),
  halves +$5.03 and +$13.02, +$30.3 a trade. Its neighbours (other strikes, entries a day) nearly
  as good.
- **Rolling Candle Profile** (`rolling-profile-tuned`): a 9-candle anchor, 0.40 dominance, 7 bands
  (120 candles; 30 and 60 nearly the same) on 1-minute candles, the other way, 9:50 to 11:30, once
  a day, $1 in the money, the stop 1.5 times, no target: 421 trades, +$12.95 a day (+$3.47), halves
  +$7.17 and +$18.71, +$15.3 a trade.
- **Buyers & Sellers levels** (`sr-break-tuned`): 3-candle swings, a 300-candle profile, a 0.25 ATR
  buffer on 2-minute candles, the break as meant, 1:00 to 3:00 PM, once a day, $1 in the money,
  the stop 1.5 times, no target: 423 trades, +$11.31 a day (+$2.74), halves +$14.91 and +$7.71,
  +$13.3 a trade. Its runners-up are a different kind (15-minute candles, mornings).
- **Wyckoff:** no finalist; it isn't checked.

Two of three trade their indicator the other way, and the best ones hold to 3:45 PM: on 2023-2024,
when SPY mostly rose, what worked was following a move, not betting on its turn. Whether that's an
edge or those two years is what the check is for.

## The finalists through the engine, and the check (2026-11-09)

Each finalist built as a strategy (`tradingview.TunedNine`, `TunedRolling`, `TunedBreak`; a test
holds each to read its indicator exactly as the tester did), replayed through the bot's engine at
real prices. Kept in `research/tv-tuning/check.json`, never redone.

| | Exploring days, engine | **Check, 2025-01-02 to 2026-11-06** | Check: halves (a day) | By year (a trade) |
|---|---|---|---|---|
| `exhaustion-9-tuned` | 113 trades, +$35.96 a trade | 167 trades, **-$16.25 a trade**, -$5.89 a day | +$0.30, -$12.05 | 2025 -$0.74, 2026 -$33.53 |
| `rolling-profile-tuned` | 416 trades, +$13.31 a trade | 339 trades, **-$7.96 a trade**, -$5.85 a day | -$16.20, +$4.45 | 2025 -$22.14, 2026 +$12.20 |
| `sr-break-tuned` | 486 trades, +$4.62 a trade | 451 trades, **-$10.44 a trade**, -$10.22 a day | -$8.51, -$11.91 | 2025 -$8.85, 2026 -$12.30 |

On the exploring days the engine kept the DeMARK and rolling finalists' results (the DeMARK one
traded less: its $2-in-the-money options often had spreads over the bot's $0.05) and about a third
of the levels finalist's (its morning rebuild trades more levels, as the default's did).

**All three fail the check** (none near the bar: each lost money over the check days, and its
cautious end allowing for 11 versions was -$17 to -$26 a day). The holdout isn't run, and none of
them trades. What did best on 2023-2024 out of a million versions was the luck of those two years
(mostly: following SPY's moves through a rising market), and it lost when the market changed.

**What it says:** tuned every way a trader would tune them, on two years of real option prices,
these four indicators still give no edge on SPY's same-day options. Searching the same two years
again would only find new luck; a new idea needs days it hasn't seen: 2020-2022 are still unseen by
the six non-Wyckoff ports and their tuned versions, and every day from 2026-11-09 on.
