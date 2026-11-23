# TradingView indicators, one at a time

The owner (2026-11-09): new strategies "based on TradingView", built from popular and paid
indicators, "we're going to dissect one at a time." This file holds the rules, written before the
first one, and a section per indicator as each is done.

## How each one is built

1. **What the owner sends:** its name; whether it's open-source, protected or paid; the author's
   or vendor's description or guide; screenshots on SPY with the time and settings showing; and,
   where the owner has it, TradingView's "Export chart data" CSV with the indicator's plotted
   values (its real signals, not a guess).
2. **What it's built from:** the published code for an open-source script (with its author
   credited); for a protected or paid one, only what it publicly says and shows. Its hidden code is
   never extracted, and proprietary code isn't copied in even if the owner has it: a paid one is
   our own approximation, named as such, for the owner's use only, never presented or shared as
   the vendor's.
3. **Written down first:** its rule (what makes a buy, a sell, an exit) goes in its section here
   before any test, and isn't tuned afterwards; a changed rule is a new strategy.
4. **No repainting:** built from finished candles only (indicators.py, one candle at a time). If
   the original repaints (redraws past signals), its section says so, since its charts and any
   exported history then look better than it could trade.
5. **A day trade** (the owner's focus): SPY's same-day options, its stop at 1R and the exits by
   reward : risk as every strategy (exits.py), on 1- or 5-minute candles as the indicator suits.
6. **Tested** on the minute history and the real-price replay (2023 on, real bid and ask), graded
   by the report card, and judged on the days after it's added. An exported CSV, when there is
   one, is also checked against our version: how often their signals and ours agree.

## The indicators

(Each section: what was sent, the rule as written before testing, whether it repaints, then the
results with their date.)

### 1. DeMARK 9-13 (sent 2026-11-09)

**What it is:** DeMARK's own paid TradingView indicator ($29.99 a month), "a new streamlined
version of the Sequential and Combo family." Its code is hidden. The method it streamlines is
published: Tom DeMark's books (*The New Science of Technical Analysis*, 1994; *New Market Timing
Techniques*, 1997) and Jason Perl's *DeMark Indicators* (Bloomberg, 2008) give the rules of the
9-bar Setup, the 13-bar Countdown, the TDST lines and the risk levels: the marks in the owner's
screenshot (9s, 13s, the horizontal lines, the shaded zones after a 13). DeMARK, Sequential and
Combo are trademarks, so ours is named `nine-thirteen` and `setup-nine`. It follows the published
rules, not the subscription's own changes, which can't be seen.

**Does it repaint?** Done right, a 9 shows when its ninth candle closes and stays; but a countdown
that's later cancelled (by the rules below) is usually erased from the chart, and a deferred 13
moves, so its chart shows fewer failed counts than were live. Ours acts only on finished candles.

**The rule, written before any test:** 5-minute candles, counted afresh each morning (an overnight
gap breaks "a close against the close 4 candles before").
- **A buy setup:** a price flip (a candle closing above the close 4 before it, then one closing
  below the close 4 before it), then 9 candles in a row, that one first, each closing below the
  close 4 candles before it. **Perfected** when the low of the 8th or 9th is at or below the lows
  of the 6th and 7th. Its **TDST** is the highest high of its 9 candles. A **sell setup** is the
  mirror (closes above the close 4 before; perfected when the 8th's or 9th's high is at or above
  the 6th's and 7th's highs; TDST the lowest low).
- **A buy countdown** begins with a completed buy setup (its 9th candle can count): candles closing
  at or below the low 2 candles before them, not necessarily in a row. The 13th must also have its
  low at or below the 8th counted candle's close; until one does, the 13 waits ("deferred").
  It's **cancelled** when a sell setup completes or a candle closes above the buy setup's TDST;
  a new buy setup completing during it starts it again (Perl's "recycling", simplified). A **sell
  countdown** is the mirror.
- **The risk level:** for a buy countdown, the lowest low of its counted candles less that candle's
  range (high to low); for a buy setup, the lowest low of its 9 less that candle's range. Mirror
  for sells.
- **`nine-thirteen`:** at a completed buy countdown 13, a call; at a sell 13, a put; stop at the
  countdown's risk level.
- **`setup-nine`:** at a perfected buy setup 9, a call; at a perfected sell 9, a put; stop at the
  setup's risk level.
- Both: entries from 9:50 AM to 3:00 PM, at most 2 a day, a stop no more than 3 ATRs away (else no
  trade), the exits every strategy has (exits.py: the stop at 1R, a target by reward : risk; 2 : 1
  until its own history chooses).

**Results (2026-11-09):** replayed through the bot's own engine at real option prices (ThetaData's
bid and ask, tastytrade's fees), every day 2023-01-03 to 2026-11-06 (958), with the exits they'll
trade live (stop at 1R, target at 2R, else the close: exits.RR_FALLBACK). A 2 : 1 trade needs to
win about a third of the time just to break even before costs.

| | Trades | Won | Mean a trade | Total | By year (mean) |
|---|---|---|---|---|---|
| `nine-thirteen` | 171 (one about every 5 days) | 25% | -$10.37 (t -2.0) | -$1,774 | 2023 -$26.88, 2024 -$0.28, 2025 -$9.08, 2026 -$6.80 |
| `setup-nine` | 1,011 (on 761 days) | 27% | -$12.67 (t -5.6) | -$12,808 | 2023 -$12.84, 2024 -$12.90, 2025 -$14.50, 2026 -$9.87 |

Calls and puts lost alike (nine-thirteen: calls -$15.18, puts -$8.21; setup-nine: -$12.56,
-$12.74), at every hour. On SPY's 5-minute candles a 9 or a 13 didn't mark the end of a move often
enough: the move it called exhausted kept going, or the turn was too small to reach twice the risk
before the stop. Both paper trade from 2026-11-09 with every other strategy; their live record is
kept by the report card like the rest.

**What the vendor publishes (found 2026-11-09):** DeMARK's own description on its TradingView
listing (tradingview.com/script/gVMuxasg-DeMARK-9-13, a page TradingView's robots file allows;
its /scripts/ pages it doesn't, and they weren't read) and demark.com/tradingview give the
indicator's parts and every setting with its default: Setup (9 bars, a look back of 4, compared
"without equal"; perfection on); TDST from the setup's highest true high (buy) or lowest true low
(sell); the Sequential countdown (13, a look back of 2, the close "with equal", from setup bar 9,
the 13th taken on its open or close, the "last vs. 8" qualifier on, 8 vs. 5 off, intersection off);
the Combo countdown ("Standard", from setup bar 1); recycling on, at a setup count of 22;
cancelling an unfinished countdown by an opposite 9 or by a true low above a buy setup's TDST (a
true high below a sell's); risk levels for every 9 and 13; and it counts straight on through
whatever candles the chart has. Ours (the first two above) differed: no Combo, any new 9 restarted
a countdown, the TDST and risk levels from plain highs and lows, a close (not a true low) beyond
TDST cancelling, the 13th on its close alone, and counts started afresh each morning. So a second
version, with new names (a changed rule is a new strategy): `nine-thirteen` and `setup-nine`
retire before trading live; their results above stay.

### 1b. The 9-13 as DeMARK describes it (written 2026-11-09, before any test)

- **Counted straight on through the days,** as the indicator counts on a chart of regular-hours
  5-minute candles: each morning the count is rebuilt from the 400 5-minute candles before the
  open (about five days, from the minute history), then fed each new candle.
- **Setup:** as before (a price flip, then 9 closes in a row strictly below the close 4 before, for
  a buy), but it keeps counting past 9. **Perfected** when the 8th's or 9th's low is strictly below
  the lows of the 6th and 7th. **TDST:** the highest true high of the 9 (a true high: the high or
  the close before, whichever is higher), the lowest true low for a sell.
- **The Sequential countdown** (from the setup's 9th candle): closes at or below the low 2 candles
  before. The 13th counts on its open or its close, and only if its low is at or below the 8th
  counted candle's close; until then it waits ("+").
- **The Combo countdown** ("Standard", as published by others, since DeMARK doesn't say: Hahn-Tech's
  description of TD Combo): counted from the setup's 1st candle, once the setup completes. Counts 1
  to 10 each need a close at or below the low 2 before, a low below the candle before's low, a close
  below the candle before's close, and a close below the last counted close. Counts 11 to 13 need
  only a close below the last counted close.
- **Cancelled** by an opposite completed 9, or for a buy a candle whose true low is above the buy
  setup's TDST (a true low: the low or the close before, whichever is lower); mirror for a sell.
- **Recycled** when a setup the same way counts to 22 while a countdown waits: the countdown ends
  ("R") and both countdowns begin again from that candle.
- **Risk levels:** the candle with the lowest low among the setup's 9 (or the countdown's counted
  candles), less that candle's true range (true high less true low); mirror for a sell.
- **The strategies:** `exhaustion-9` (a perfected 9), `exhaustion-13` (a Sequential 13) and
  `exhaustion-13-strict` (a Combo 13): a call after a buy, a put after a sell, stop at that
  signal's risk level, entries 9:50 AM to 3:00 PM, at most 2 a day, a stop at most 3 ATRs away,
  the exits every strategy has.

**1b's results (2026-11-09):** the same replay (real option prices, 958 days 2023-01-03 to
2026-11-06, stop 1R and target 2R).

| | Trades | Won | Mean a trade | Total | By year (mean) |
|---|---|---|---|---|---|
| `exhaustion-9` (a perfected 9) | 1,001 | 27% | -$12.60 (t -5.5) | -$12,616 | -$13.00, -$12.88, -$14.66, -$9.16 |
| `exhaustion-13` (Sequential 13) | 454 | 27% | -$10.19 (t -2.9) | -$4,625 | -$17.01, -$9.48, -$10.95, -$3.05 |
| `exhaustion-13-strict` (Combo 13) | 346 | 33% | -$2.18 (t -0.6) | -$755 | -$7.24, -$6.30, -$3.21, +$9.88 |

- Counting on through the days gave the Sequential 13 nearly three times as many signals as the
  first version (454 against 171), as a chart would show; they lost about as much each.
- **The Combo 13 came closest to paying:** a third of its trades won, enough to about break even at
  2 : 1, and it lost $2.18 a trade over the four years (not different from nothing), better each
  year, ahead in 2026 (73 trades). DeMARK says Combo tends to mark a move's highest or lowest point
  and Sequential its retest; on SPY's 5-minute candles the first held up better. It's a lead to
  watch on the days to come, not an edge: four years of one strategy among a hundred.
- The 9 lost as before (its rule hardly changed).

### 2. Rolling Candle Profile with Buy/Sell Signals (Zeiierman) (sent 2026-11-09)

**What it is:** a free, open-source TradingView script (Editors' Pick, published 2026-10-19) by
Zeiierman, licensed CC BY-NC-SA 4.0 (credit the author, no commercial use, adaptations shared alike):
our port is credited to him and stays private and non-commercial. The owner pasted its source;
ours follows it line for line, with its default settings.

**What it does, by its code (defaults):** EMA(21) of the close is the "anchor"; no smaller candles
are read (its intrabar timeframe defaults to the chart's own). Each candle gets a "response" (0.55
of its move from the close before, 0.25 of its body's direction, 0.20 of where it closed in its
range, each in its range), weighted 1.45 when the move before went the same way and 0.55 when it
went the other. From it come buying and selling pressure, each placed at a price (the close mixed
with the high or the low), wick rejection on each side, and a "stall" share; each candle's total is
scaled down when it's over 20 times its 55-candle EMA. Between the anchor and the near edge of the
candle body, 12 bands each gather the last 60 candles' pressures by a smooth kernel around each
pressure's price, each candle counting half as much every 3 candles back. A band is "colored" when
its activity is at least 0.08 (its pressure against the 55-candle average, times 0.8) and it
leans 0.14 or more either way (the buy-sell difference over their sum, times 3).
- **BUY:** at least 7 colored bands; the colored bands' buying minus selling, over their sum, at
  least 0.25; more colored bands leaning buy than sell; the close above the anchor and the anchor
  rising; and it wasn't so on the candle before (a fresh alignment); at least 6 candles after the
  last BUY. **SELL:** the mirror.
- **Repainting:** none on finished candles (nothing looks ahead; only a still-forming candle's
  label can vanish, which the script itself says). TradingView computes it over the last 2,500
  candles; ours from 400 candles before each open, enough for its averages (21 and 55) to settle.

**The rule, written before any test:** `rolling-profile`, 5-minute candles counted on through the
days (rebuilt each morning from the 400 before the open, as the 9-13 is), its BUY and SELL as the
script makes them on finished candles: a call on a BUY, a put on a SELL. The script gives no stop,
so ours (fixed now): below the lower of the anchor and the last 5 candles' lowest low, by a tenth
of an ATR, for a call (above the higher of the anchor and their highest high, for a put). Entries
9:50 AM to 3:00 PM, at most 2 a day, a stop at most 3 ATRs away, the exits every strategy has (2 : 1
until its own history chooses).

**Results (2026-11-09):** the same replay (real option prices, 958 days 2023-01-03 to 2026-11-06,
stop 1R and target 2R).

| | Trades | Won | Mean a trade | Total | By year (mean, won) |
|---|---|---|---|---|---|
| `rolling-profile` | 1,278 (on 908 days) | 32% | -$4.84 (t -1.65; median -$36.24) | -$6,190 | 2023 +$0.11 (34%), 2024 -$0.26 (33%), 2025 -$9.83 (30%), 2026 -$10.91 (30%) |

- About break-even in 2023 and 2024, then losing about $10 a trade in 2025 and 2026, as it won less
  often. Calls lost more than puts (-$6.71 against -$2.32; each won 32%).
- By the hour it went in: 10 AM -$13.20 (244), 11 AM +$0.70 (383), noon -$3.90, 1 PM -$11.90,
  2 PM +$1.20, 3 PM +$9.50 (15): no steady pattern to choose from without hindsight.
- It loses less than the 9-13's Sequential and 9 (about -$10 to -$12 a trade) but more than its
  Combo 13 (-$2.18): a trend-following signal that wins about a third of its 2 : 1 trades, which
  after the spread and fees is a small loss. It paper trades from 2026-11-09 with the rest.

### 3. Buyers & Sellers Profile + Dynamic S/R (Zeiierman) (sent 2026-11-09)

**What it is:** a free, open-source TradingView script (Editors' Pick, 2026-09-25) by Zeiierman,
CC BY-NC-SA 4.0 like the last: credited, private, non-commercial. The owner pasted its source;
ours follows it line for line at its defaults. **It gives no buy or sell signals:** it finds
support and resistance levels (its alerts: a new support, a new resistance, a support broken, a
resistance broken), and its author's suggested use is a bounce off support or a rejection at
resistance when price comes back to it.

**What it does, by its code (defaults):** each confirmed swing low or high (5 candles each side)
is a candidate level. At it, a volume profile of the 600 candles up to the swing (72 rows; each
candle's volume spread over the rows it covers, its buying share by where it closed in its range)
is searched within 1.2 ATRs (or two rows) of the swing for the row with the best evidence: 0.50 its
volume against the profile's peak, 0.20 how much it stands above its neighbors, 0.20 how much of it
leans the level's way (buying for a support), 0.10 how near it is. A level needs that row's volume
at least 0.08 of the peak and evidence of at least 0.22; it's pulled from the swing toward the row
by 0.85 times its evidence over 0.65 (at most 0.85); and its score, 100 times (0.50 the evidence,
0.20 small-bodied heavy-volume "absorption" around the swing, 0.15 the swing candle's volume against
its 40-candle average, 0.15 its wick), must be at least 30. A level of the same side within 0.16 ATR
is the same level (the stronger kept); at most 20 are kept (the weakest dropped first); a level is
broken by a close more than 0.1 ATR beyond it.
- **Repainting:** the marker is drawn back at the swing candle, but the level exists only from the
  candle that confirms the swing, 5 later; on a chart it looks known before it was. Ours uses a
  level only from its confirming candle. (One detail Pine doesn't document: how a pivot ties with
  an equal high or low beside it; ours takes the swing if it's at least the 5 before it and above
  the 5 after.)

**The rules, written before any test:** 5-minute candles counted on through the days (rebuilt
each morning from the 1,000 candles before the open, about 13 days, so levels from earlier days
stand as they would on a chart). Entries 9:50 AM to 3:00 PM, at most 2 a day, a stop at most 3 ATRs
away, the exits every strategy has (2 : 1 until its own history chooses).
- **`sr-bounce`** (the author's use): a candle that closed above an active support the candle
  before, reaches it (its low at or below it) and closes back above it: a call, stop below the
  lower of its low and the level by a tenth of an ATR. The mirror at a resistance: a put. When
  several are touched, the strongest; a level trades once a day at most.
- **`sr-break`** (its "broken" alerts): a resistance broken by a close (more than 0.1 ATR above
  it): a call, stop below the level by a tenth of an ATR (back under it, the break failed). A
  support broken: a put, mirror.

**Results (2026-11-09):** the same replay (real option prices, 958 days 2023-01-03 to 2026-11-06,
stop 1R and target 2R).

| | Trades | Won | Mean a trade | Total | By year (mean, won) |
|---|---|---|---|---|---|
| `sr-bounce` | 1,306 (on 805 days) | 34% | -$4.77 (t -4.02; median -$14.24) | -$6,227 | 2023 -$3.15 (36%), 2024 -$8.15 (31%), 2025 -$2.77 (35%), 2026 -$5.54 (34%) |
| `sr-break` | 1,635 (on 901 days) | 38% | -$1.34 (t -1.29; median -$13.24) | -$2,198 | 2023 -$2.24 (36%), 2024 -$1.62 (37%), 2025 -$0.43 (39%), 2026 -$1.05 (39%) |

- Both lost in every year. The bounce lost about the same per trade as the Rolling Candle Profile
  but steadily (t -4), on calls and puts alike (-$5.21 and -$4.29): a support or resistance that
  price comes back to held less often than its 2 : 1 needs.
- The break lost least of every TradingView pick so far, about a dollar a trade, its calls
  (-$0.33, 40% won) less than its puts (-$2.45, 36%). By the hour it went in: 10 AM +$1.30, 11 AM
  -$2.10, noon +$0.90, 1 PM -$1.90, 2 PM -$6.70: no steady pattern to choose from without hindsight.
- Their stops are close (a tenth of an ATR past the level), so trades are small and short: an
  average win of about $40 against an average loss of $27 to $28, half of them over in about 10
  minutes. (Hold time is a result, described, not a setting to tune.)
- They paper trade from the next start with the rest.

**The TradingView picks so far, side by side** (before the regular-hours fix below; real option prices, 2023-01-03 to 2026-11-06, stop
1R and target 2R, mean a trade): `sr-break` -$1.34, `exhaustion-13-strict` -$2.18, `sr-bounce`
-$4.77, `rolling-profile` -$4.84, `exhaustion-13` -$10.19, `exhaustion-9` -$12.60. None made money;
the best two lose about the cost of the spread and fees. All these days are seen now: any of them
changed to look better is a new strategy, judged on the days to come.

### 4. Wyckoff (theUltimator5) (sent 2026-11-09)

**What it is:** a free, open-source TradingView script (Editors' Pick, updated 2026-09-18) by
theUltimator5. Its code states no license, so it's treated like the others: credited, private, for
the owner's use only. The owner saved its source (3,199 lines) in data/wyckoff.pine, which stays
off GitHub; ours follows its engine line for line at its defaults.

**What it does, by its code (defaults):** a state machine that follows one Wyckoff "campaign" at a
time through its phases, with swing points found by pivots whose width adapts to the ATR (2 to 10
candles, 4 at a usual ATR), and every candle's volume against its 50-candle average:
- **Phase A:** a selling climax (SC) is a new 30-candle low in a downtrend scored by its trend, its
  volume (1.8 times the average), its range (1.5 ATRs), and its close; at least 5 of 6. It must be
  absorbed (held and bounced from within 3 to 8 candles), followed by an automatic rally (AR) of at
  least 2 ATRs, then a secondary test (ST) of the low on less volume and range. A buying climax
  (BC) is the mirror.
- **Phase B:** the range between the low and the AR, tested at least twice on the climax's side and
  once on the other, crossed at least twice, for at least 30 to 60 candles.
- **Phase C:** a Spring (a dip 0.15 to 2.5 ATRs under the range that closes back in within a few
  candles) and its test on less effort, or a "terminal test" of the edge on less volume and range.
- **Phase D:** a Sign of Strength (SOS: a close high in the range on more volume and range, or
  through its top) and a Last Point of Support (LPS: a pullback holding near the top on less effort).
- **Phase E:** closes held above the range.
- A campaign resets when it breaks down, goes stale (no activity for 45 to 125 candles), or leaves
  its range unconfirmed. Distribution (UTAD, SOW, LPSY) is the mirror throughout.
- **Its entry:** once a campaign, at "Standard" strictness, on the candle that confirms its Phase C
  test (or, failing that, its LPS) when the campaign's confidence is at least 60, its validation
  score at least 50, and at least 6 of 9 readiness checks pass. Its alerts: "Wyckoff: long entry",
  "Wyckoff: short entry". The scores on its labels ("SOS 3/4") are the checks each event passed.
- **Repainting:** the event labels (SC, ST, Spring, test, LPS) are drawn at the swing candle, but
  each is known only when its pivot is confirmed, 2 to 10 candles later; the entry label sits on
  the candle that qualified. Its higher-timeframe override (on by default) only changes what's
  drawn: it reads the last closed higher-timeframe candle (safe), but draws that timeframe's events
  back at the higher candle's start, before they were known. Its entry alerts come from the chart's
  own timeframe only.

**The rule, written before any test:** `wyckoff`, the engine on 5-minute candles counted on through
the days (rebuilt each morning from the 1,500 candles before the open, about 19 days, since a
campaign and its context run that long), at its defaults, with no higher timeframes (as its alerts):
- A call on its long entry, a put on its short entry, at the close of the candle that qualified.
- The script gives no stop, so ours (fixed now): a tenth of an ATR (its own 14-candle ATR) beyond
  the low of the event that qualified it, the Phase C test's or the LPS's swing (above the high for
  a put).
- Entries 9:50 AM to 3:00 PM, at most 2 a day, a stop at most 3 ATRs away, the exits every strategy
  has (2 : 1 until its own history chooses).
- One detail Pine doesn't document (as in 3): a swing is a pivot if it's at least the candles before
  it and beyond the candles after.

**Results (2026-11-09):** the same replay (real option prices, 958 days 2023-01-03 to 2026-11-06,
stop 1R and target 2R): **3 trades in nearly four years**, too few to say anything (+$44.76,
-$21.24, -$18.24). Run continuously over those days, the engine confirmed about 430 climaxes, but
only 8 campaigns reached an entry; most died in Phase B (stale, or no range formed). 4 of the 8
fell outside 9:50 AM to 3:00 PM, and one at 10:10 AM came before the bot's own 5-minute ATR had the
day's 14 candles it needs, as every strategy does. At its defaults on 5-minute SPY it signals about
twice a year. It paper trades from the next start with the rest; any change to make it signal
more often (other candles, its "Aggressive" setting, trading its events rather than its entry) is
a new strategy, its rule written first.

**Every day we have (2026-11-09, at the owner's asking: "can you test wyckoff with our data?"):**
the same rule (with the regular-hours fix below), over SPY's minutes from 2016-01-04 to 2026-11-06
(2,701 days: the fresh years' Alpaca minutes for 2016-2022), by the candle test (the bot's engine
finds the entries; each is followed in SPY's own moves to its stop, its 2R target or the close, the
stop first within a minute), and at ThetaData's real option prices on the 479 days of 2020-2022
with same-day options. This spends 2016-2022 for Wyckoff: a later version of it is judged on the
days to come.
- Run straight through, the engine made 35 entries in those years (27 in 2016-2022, about 4 a
  year, then about 2); 23 came when the bot could take them.
- **In SPY's moves, 23 trades:** won 8, lost 15 (4 reached the target, 15 the stop, 4 the close),
  mean -0.11R (its standard error 0.27R). A 2 : 1 trade taken at random wins about a third of the
  time and averages about 0R before costs: these are no different. By years: 2016-2019 -0.16R (9),
  2020-2022 -0.10R (11), 2023-2026 0.00R (3).
- **At real option prices, 2020-2022: 7 trades**, won 4, +$13.76 a trade (+$96); with 2023-2026's
  3, 10 trades and about +$10 a trade, from two winners of $73 and $47. Ten trades can't tell that
  from luck: one more $54 loss like 2021-08-16 would take half of it.
- **What it says:** on 5-minute SPY at its defaults, the Wyckoff entries look like chance, and
  they're too rare to ever say otherwise in a year or two of paper trading (2 to 4 a year).

### A fix to every port: regular hours only (2026-11-09)

Testing the Wyckoff port showed the replays (and the live bot) build 5-minute candles from 9:20 AM,
ten minutes before the open, while a TradingView chart of SPY shows regular hours by default, and
each morning's rebuild read regular hours only. So every port counted two extra candles each
morning that the chart never shows: for Wyckoff, which follows its campaign candle by candle, it
erased three of the four entries it would have made in the entry hours. From now on the indicators
are fed candles from 9:30 on, and a candle they didn't see gives no signal. This brings the ports in
line with their rules as written ("counted as a chart counts them"); it wasn't chosen from results.
Every port replayed again, the same way:

| | Before: trades, mean a trade | After: trades, won, mean a trade (t) | After, by year (mean) |
|---|---|---|---|
| `exhaustion-9` | 1,001, -$12.60 | 998, 27%, -$14.21 (t -6.3) | -$12.76, -$12.94, -$17.55, -$13.22 |
| `exhaustion-13` | 454, -$10.19 | 452, 28%, -$7.74 (t -2.2) | -$11.20, -$9.71, -$5.63, -$4.32 |
| `exhaustion-13-strict` | 346, -$2.18 | 371, 32%, -$4.65 (t -1.3) | -$7.56, -$8.92, +$0.04, -$3.32 |
| `rolling-profile` | 1,278, -$4.84 | 1,252, 33%, -$4.45 (t -1.5) | +$1.99, -$0.81, -$12.82, -$6.77 |
| `sr-bounce` | 1,306, -$4.77 | 1,296, 35%, -$4.58 (t -3.8) | -$2.86, -$8.65, -$2.05, -$5.36 |
| `sr-break` | 1,635, -$1.34 | 1,632, 37%, -$1.95 (t -1.9) | -$2.37, -$2.57, -$1.46, -$1.33 |
| `wyckoff` | 1, +$14.76 | 3, 33%, +$1.76 | 2023 +$44.76, 2024 -$21.24, 2025 -$18.24 |

- The counts moved most: the Combo 13's 2026 gain (+$9.88) is gone (-$3.32), so it no longer looks
  like it's improving; the Sequential 13 lost less. The levels and the rolling profile hardly moved.
- **Side by side now** (mean a trade): `sr-break` -$1.95, `rolling-profile` -$4.45, `sr-bounce`
  -$4.58, `exhaustion-13-strict` -$4.65, `exhaustion-13` -$7.74, `exhaustion-9` -$14.21, and
  `wyckoff` too rare to rank. None made money; the best loses about the cost of the spread and fees.

### 5. Universal Signal Backtester (LuxAlgo) (sent 2026-11-09)

**What it is:** a free, open-source TradingView script (Editors' Pick, published July 31) by
LuxAlgo, licensed CC BY-NC-SA 4.0 (credit the author, no commercial use, adaptations shared alike):
our port is credited to LuxAlgo and stays private and non-commercial. The owner pasted its source;
ours follows it at its defaults.

**What it does, by its code (defaults):** it's a backtester more than an indicator: a signal, exits
measured in ATRs, and a dashboard of the results.
- **The signal:** the 9 EMA of the close crossing the 21 EMA (Pine's `ta.crossover`: above now,
  at or below on the candle before): a long on a cross up, a short on a cross down. The ribbon of
  EMAs between them is only drawn. Other modes read another indicator's plots instead; the ATR
  filter (trade only when ATR(14) is over its 50-candle average) is off by default.
- **The exits:** in from the signal candle's close. A third comes off at each of 1, 2 and 3
  ATRs (ATR(14), Wilder's) in its favour. The stops are 1.5, 2.5 and 3.5 ATRs away, but the
  first is always reached first and closes all that's left, so the other two never act. The
  stops are checked before the targets within a candle. An opposite cross closes what's left at
  that candle's close, and opens the other way at once. Costs are off by default.
- **Its own backtest** (the owner's screenshot: Nasdaq 100 futures, 15-minute candles): 1,740
  trades, 41.7% won, profit factor 1.0, +389 ticks in all, before any costs: break-even. The
  "TP1 55.7%" label on each signal is the share of past trades that reached the first target, not
  a forecast.
- **Repainting:** none. The crosses are on finished candles, and nothing looks ahead.
- The bot already has `ema-cross` (the same 9/21 cross on its own candles, only when the close
  agrees with VWAP, a stop past the 5-candle swing). This one differs in having no VWAP
  condition, its stop 1.5 ATRs away, and 5-minute candles counted on through the days.

**The rule, written before any test:** `lux-ema-cross`, on 5-minute candles, regular hours,
counted on through the days (the two EMAs and the ATR rebuilt each morning from the 400 candles
before the open).
- **Entries:** a call when the 9 EMA crosses above the 21, a put when it crosses below, at the
  candle's close.
- **The stop** is 1.5 of its own ATR(14) away: the script's first stop, which is 1R.
- **The exits:** every strategy's (2 : 1 until its own history chooses; 2R is 3 ATRs, the
  script's third target).
- **The house rules of every port:** entries 9:50 AM to 3:00 PM, at most 2 a day, one position at
  a time.

**Measured beside it, not traded: the script's own exits.** The same entries, with a third out at
1, 2 and 3 ATRs, the rest at the stop, and out on the opposite cross. Its stop never moves after a
target, so that is exactly three one-contract trades added together, with targets of 2/3, 4/3 and
2 R, each with the same stop and out on the opposite cross. Two differences remain:
- The bot holds one position at a time, so an opposite cross ends the trade but its new trade in
  the other direction isn't taken.
- Everything is out by 3:45 PM.

**Results (2026-11-09):** the same replay as the others (real option prices through the bot's
engine, 959 days, 2023-01-03 to 2026-11-09).

| | Trades | Won | Mean a trade | Total | By year (mean) |
|---|---|---|---|---|---|
| `lux-ema-cross` (its rule: stop 1R, target 2R) | 1,250 | 32% | -$4.61 (t -1.8; median -$37.24) | -$5,759 | 2023 -$3.00, 2024 -$1.33, 2025 -$6.61, 2026 -$8.22 |
| The script's own exits (a third at 1, 2, 3 ATRs, out on the opposite cross; a contract's worth) | 1,244 | 37% | -$3.20 (t -1.9; median -$20.24) | -$3,983 | -$1.17, -$2.04, -$3.46, -$6.81 |

- **The script's exits lose a little less than the 2 : 1 rule.** They take some profit early and
  leave on the opposite cross, so they win more often (37% against 32%) and lose less on a losing
  trade. Neither makes money in any year, and both lose more each year since 2023.
- **Calls lost, puts broke even,** both ways (the rule: calls -$9.27 a trade, puts -$0.13). Over
  years in which SPY mostly rose, the cross up came late and bought near short-term tops.
- **By the hour it went in** (the rule): no hour made money but the first (9:50 to 10:00, 44 trades,
  +$1.44); 2 PM was worst (-$9.64, 195 trades).
- **Beside the bot's own `ema-cross`** (the same cross with VWAP agreeing, its own exits; 3,246
  trades, -$2.57 a trade over the same days), it's no better. Wrapping the cross in the script's
  ATR exits doesn't give it an edge after the spread and fees: the same answer as the script's own
  dashboard, which was break-even before any costs.
- It paper trades from 2026-11-10 with the rest, on the 2 : 1 exits until its history chooses.
  Its script's exits were measured once and aren't traded.

### 6. Liquidity Thermal Map (BigBeluga) (sent 2026-11-09)

**What it is:** a free, open-source TradingView script (Editors' Pick, published March 9) by
BigBeluga, licensed CC BY-NC-SA 4.0: our port is credited to BigBeluga and stays private and
non-commercial. The owner pasted its source; ours follows it at its defaults.

**What it does, by its code (defaults, "Balanced Profile"):** a volume profile drawn as a heat map.
- **The bands:** on each candle, the range from the lowest low to the highest high of the last 300
  candles (this one included) is cut into 31 equal bands.
- **Each band's volume:** every one of those 300 candles adds its volume to each band whose middle
  is less than one band's height from its close. So a close counts in the band it's in and, near
  an edge, in the next one too.
- **What it shows:** the bands colored by their share of the busiest band's volume, red above the
  close and green below. The busiest band is drawn solid, with its volume written on it; the
  screenshot circles price turning there. It also writes the volume below the close ("BUY LIQ"),
  above it ("SELL LIQ") and their difference ("Imbalance").
- **No signals, no alerts.** A band's color uses only that candle and the 299 before it, so
  nothing looks ahead and nothing repaints.

**The rules, written before any test:** the busiest band (the lowest one, if two tie), worked out
again on every 5-minute candle.
- **Candles:** regular hours, counted on through the days (rebuilt each morning from the 300
  candles before the open).
- **Stops:** worked out with its own ATR(14) counted the same way. A stop more than 3 of those ATRs
  away is no trade.
- **House rules:** entries 9:50 AM to 3:00 PM, at most 2 a day, one position at a time, the exits
  every strategy has (2 : 1 until its own history chooses).
- **`thermal-bounce`** (the screenshot's use):
  - **A call:** the candle before closed above the busiest band's top, this one reaches it (its
    low at or below the top) and closes back above the top. The stop goes below the lower of its
    low and the band's bottom, by a tenth of an ATR.
  - **A put:** the mirror, at the band's bottom from below.
- **`thermal-break`** (the band giving way):
  - **A put:** the candle before closed at or above the busiest band's bottom, and this one closes
    more than a tenth of an ATR below it. The stop goes a tenth of an ATR above the band's top: if
    price is back above the whole band, the break failed.
  - **A call:** the mirror, through the band's top.
- **The imbalance isn't traded:** it mostly says where the close sits in the range.
- **A caveat for live trading only:** the morning's rebuild reads the past days' candles from
  Alpaca, which counts every exchange's volume. The live candles of the day carry the bot's own
  feed's volume, about half that. Live, the day's own candles weigh less in the profile than in
  the replay; Zeiierman's levels have the same gap.

**Results (2026-11-09):** the same replay (real option prices through the bot's engine, 959 days,
2023-01-03 to 2026-11-09, stop 1R and target 2R).

| | Trades | Won | Mean a trade | Total | By year (mean) |
|---|---|---|---|---|---|
| `thermal-bounce` | 704 (on 459 days) | 34% | -$4.35 (t -1.6; median -$28.24) | -$3,065 | 2023 -$5.44, 2024 -$7.04, 2025 +$0.49, 2026 -$5.68 |
| `thermal-break` | 759 (on 471 days) | 34% | -$3.92 (t -1.4; median -$30.24) | -$2,974 | -$5.79, +$0.71, -$8.45, -$1.88 |

- **Neither makes money,** and each made a little in only one year, a different one each, as
  luck would.
- **The bounce and the break lose about the same,** so the busiest band isn't a level SPY respects
  more than it breaks. It's the same answer as Zeiierman's levels (`sr-bounce` -$4.58, `sr-break`
  -$1.95 a trade).
- **By the hour:** the only hour with a gain is 2 PM, small for both (+$0.69 and +$3.83 a trade,
  84 trades each), which is luck-sized. Noon to 2 PM was worst for the break (-$13.83 at noon).
- Both paper trade from 2026-11-10 with the rest, on the 2 : 1 exits until their history chooses.

### 7. Swing Profile (BigBeluga) (sent 2026-11-09)

**What it is:** a free, open-source TradingView script (Editors' Pick, updated March 2) by BigBeluga,
licensed CC BY-NC-SA 4.0: credited, private, non-commercial. The owner pasted its source; ours
follows it at its defaults.

**What it does, by its code (defaults):** it splits the chart into swings and draws each finished
swing's volume profile.
- **The swings:** a candle whose high is the highest of the last 50 candles (itself included)
  turns the direction to "down"; one whose low is the lowest of 50 turns it to "up" (the low is
  checked second). The swing high is the latest candle that was the 50-candle high, once the next
  candle doesn't go higher. The swing low is the mirror.
- **A finished swing:** when the direction changes, the leg between the latest swing high and
  swing low is finished. Its range is cut into bands half of ATR(200) tall (the range divided by
  the whole number of such bands). Each band gathers the volume of every candle from the leg's
  first swing point to its last whose close is less than a band's height from the band's middle.
- **The point of control (POC):** the busiest band's middle, drawn as the red line. We take the
  lowest band if two tie, which the script would draw as two lines. It also writes each leg's
  volume of up and down candles; that isn't used here.
- **The forming swing's profile** is redrawn on the last candle only, for display. The finished
  ones use only candles that have closed, so nothing looks ahead and nothing repaints.

**The rules, written before any test:** the latest finished swing's POC, on 5-minute candles,
regular hours, counted on through the days. The swings, the ATR(200) and the volumes are rebuilt
each morning from the 1,500 candles before the open (about 19 days; a leg older than that is cut
off there).
- **Which POC:** the one standing before the candle, so a candle that finishes a swing doesn't
  trade the POC it made.
- **Stops:** with its own ATR(14) counted the same way. A stop more than 3 of those away is no
  trade.
- **House rules:** entries 9:50 AM to 3:00 PM, at most 2 a day, one position at a time, the exits
  every strategy has (2 : 1 until its own history chooses).
- **`swing-poc-bounce`** (the screenshot's arrows):
  - **A call:** the candle before closed above the POC, this one reaches it (its low at or below
    it) and closes back above it. The stop goes below the lower of its low and the POC, by a tenth
    of an ATR.
  - **A put:** the mirror, from below.
  - Each POC is traded at most once a day.
- **`swing-poc-break`:**
  - **A put:** the candle before closed at or above the POC, and this one closes more than a tenth
    of an ATR below it. The stop goes a tenth of an ATR above the POC.
  - **A call:** the mirror.
- **The same live-only caveat as the thermal map:** past days' volume comes from Alpaca, the day's
  own from the bot's feed.

**Results (2026-11-09):** the same replay (real option prices through the bot's engine, 959 days,
2023-01-03 to 2026-11-09, stop 1R and target 2R).

| | Trades | Won | Mean a trade | Total | By year (mean) |
|---|---|---|---|---|---|
| `swing-poc-bounce` | 444 (on 378 days) | 40% | **+$2.97** (t +1.0; median -$15.24) | +$1,318 | 2023 -$0.92, 2024 +$3.57, 2025 -$0.29, 2026 +$10.28 |
| `swing-poc-break` | 607 (on 361 days) | 36% | -$2.50 (t -1.2; median -$15.24) | -$1,520 | -$1.39, -$4.20, -$10.56, +$8.30 |

- **The bounce is the first port to come out ahead:** up in both halves of the days (+$1.34 and
  +$4.68 a trade), calls and puts alike (+$2.49 and +$3.53).
- **It's not beyond luck.** At t +1.0, a result this good comes about one time in six by chance.
  Eleven rules from TradingView indicators have now been tested on these days, so the best of
  them should look about this good even if none had an edge. Two of its four years were slightly
  down, and 2026's +$10.28 carries most of it.
- **The break lost,** most in 2025 (-$10.56 a trade).
- **Against the earlier levels:** here the bounce did better than the break, the opposite of
  Zeiierman's levels and the thermal map.
- **What would tell more:** days it hasn't seen. 2020 to 2022 haven't been replayed for it (the
  days with ThetaData's prices, as the paired test's holdout would be), and there are the days from
  2026-11-10 on. A check there needs its bar written before it's run.
- Both paper trade from 2026-11-10 with the rest, on the 2 : 1 exits until their history chooses.

### 8. Market Structure Dashboard (Flux Charts) (sent 2026-11-09)

**What it is:** a free, open-source TradingView script (Editors' Pick, updated February 10) by Flux
Charts, under the Mozilla Public License 2.0, which allows porting with credit. The owner saved its
source (1,749 lines) in data/flux-dashboard.pine, which stays off GitHub; ours follows its "Trend
Bias" at its defaults.

**What it does, by its code (defaults):** a table of market structure on seven timeframes (1, 5,
15 minutes, 1 and 4 hours, the day, the week), plus the session, the "killzone", volume and
volatility, and one summary, the **Trend Bias**. A timeframe below the chart's own is left out,
so on our 5-minute candles six count.
- **For each timeframe, on its own candles:**
  - **Swings:** 5-candle pivots (Pine's `ta.pivothigh`/`pivotlow(5, 5)`, known 5 candles after
    them).
  - **Structure:** up (+1) when the latest swing high is a higher high and the latest swing low a
    higher low; down (−1) for lower and lower; else 0. A close above the swing high before the
    latest counts as a higher high at once, and one below the swing low before the latest as a
    lower low.
  - **Order blocks:** when a close crosses above the latest swing high, the candle with the lowest
    low since that swing (up to 50 back) is a bullish block (its high to its low), unless it
    overlaps one already kept. The mirror makes a bearish one. The last 6 are kept; a bullish one
    is gone once a close is below it, a bearish one once a close is above it.
  - **Fair value gaps:** three candles where the third's low is above the first's high (the middle
    one rising), or the mirror. The last 6 are kept until price trades back through them.
  - The direction of the **nearest** order block and the nearest fair value gap to the close: +1,
    −1 or 0 if none.
- **Each timeframe's score** (a weight of 1 for 5 minutes, 2 for 15 minutes, 1 hour and 4 hours,
  3 for the day, 4 for the week) is its weight times the sum of four readings:
  - its structure;
  - its nearest order block's direction;
  - its nearest fair value gap's direction;
  - where the chart's close sits between its latest swing low and swing high: +1 above the high or
    in the bottom 30% of the range, −1 below the low or in the top 30%, else 0 (as the script has
    it: a breakout counts with the move, a position inside the range against it).

  The EMA reading is off by default. The bias is the total over the most it could be (56 here):
  above 50% **BULLISH**, above 20% lean bull, the mirrors below, else neutral.
- **Repainting:** the other timeframes are read with `request.security` without look-ahead, so
  on past candles a chart shows each higher timeframe's last *finished* candle. Live, TradingView
  shows the still-forming one, which changes. Ours uses finished candles only, as its history
  shows, so it never repaints.

**The rule, written before any test:** `flux-bias`, the bias on SPY's 5-minute candles,
regular hours.
- **The timeframes:**
  - 15 minutes, 1 hour and 4 hours are built from the 5-minute candles from 9:30, as TradingView
    builds them; the 4-hour candles are 9:30 to 1:30 and 1:30 to 4:00.
  - The day and the week come from SPY's finished regular-hours days. In the replays those are
    built from the minute history; live and in the nightly backtest they come from the bot's daily
    file, which starts 2026-06-30, so there the weekly reading has less behind it.
  - Each 5-minute morning starts from the 2,000 candles before the open, about 26 days.
- **Entries:**
  - **A call** when the bias becomes BULLISH (above 50%) on a 5-minute close, after a candle when
    it wasn't. **A put** when it becomes BEARISH.
  - **The stop** goes a tenth of an ATR(14) past the 5-minute timeframe's latest swing low (for a
    call; swing high for a put). No trade if the close is already past it, or if it's more than 3
    ATRs away.
- **House rules:** entries 9:50 AM to 3:00 PM, at most 2 a day, one position at a time, the exits
  every strategy has (2 : 1 until its own history chooses).

**Results (2026-11-09):** the same replay (real option prices through the bot's engine, 959 days,
2023-01-03 to 2026-11-09, stop 1R and target 2R).

| | Trades | Won | Mean a trade | Total | By year (mean, trades) |
|---|---|---|---|---|---|
| `flux-bias` | 198 (on 154 days) | 34% | -$2.53 (t -0.5; median -$21.24) | -$501 | 2023 -$0.67 (30), 2024 -$11.31 (86), 2025 +$9.92 (49), 2026 +$0.18 (33) |

- **It loses a little, and trades rarely:** about one day in six.
  - The bias turns BULLISH or BEARISH often enough. But at those moments the 5-minute swing it
    puts the stop past is usually more than 3 ATRs away, or already on the wrong side of the
    close, so no trade.
- **It's nearly all calls** (194 of 198). The day and the week carry half the weight (7 of 14),
  and over these mostly rising years they rarely pointed down, so the bias seldom reached
  BEARISH.
  - 2024, a steady rise, lost most (-$11.31 a trade).
  - 2025 made money (+$9.92) on fewer trades.
  - The two halves disagree (-$7.75 against +$4.00).
- Like the others, nothing here an edge could be told from. It paper trades from 2026-11-10 with
  the rest, on the 2 : 1 exits until its history chooses.

### 9. Smart Money Breakout Channels (AlgoAlpha) (sent 2026-11-09)

**What it is:** a free, open-source TradingView script (Editors' Pick, updated August 4, 2025) by
AlgoAlpha, under the Mozilla Public License 2.0: ported with credit. The owner pasted its source;
ours follows it at its defaults.

**What it does, by its code (defaults):**
- **The volatility reading:** the close is placed in the last 100 candles' range (0 at its lowest
  low, 1 at its highest high). The reading is the 14-candle standard deviation of that number
  (Pine's `ta.stdev`, the population's).
- **Two timing lines** over the last 15 candles:
  - "upper" is where in them its highest reading was, 0 for 14 candles ago up to 1 for now;
  - "lower" is the same for its lowest reading.
- **When a channel forms:**
  - "lower" crossing above "upper" marks the start of a quiet spell (the quietest moment is more
    recent than the busiest).
  - "upper" crossing back above "lower" ends it. If that's more than 10 candles after the start,
    the highest high and lowest low of those candles make a channel. With "Nested Channels" off,
    the default, it isn't made if it overlaps one still open.
- **The signal:** a candle's middle (half way between its open and close: "Strong Closes Only",
  on by default) above a channel's top is a **bullish breakout** (▲), below its bottom a **bearish
  breakout** (▼). The channel is then gone. The script checks its channels in a loop that skips
  the one after a broken one until the next candle; ours does the same.
- **The volume bars and the gauge** are only drawn, never used for the signal.
- **Repainting:** none. Everything is on finished candles, and nothing looks ahead.

**The rule, written before any test:** `breakout-channels`, on 5-minute candles, regular hours,
counted on through the days (rebuilt each morning from the 1,000 candles before the open).
- **Entries:** a call on a bullish breakout, a put on a bearish one, at the candle's close.
- **The stop:** the script gives none. Ours goes a tenth of an ATR(14) (its own, counted the same
  way) back inside the channel's broken edge: back in the channel, the breakout failed. No trade
  with a stop more than 3 ATRs away.
- **House rules:** entries 9:50 AM to 3:00 PM, at most 2 a day, one position at a time, the exits
  every strategy has (2 : 1 until its own history chooses).

**Results (2026-11-09):** the same replay (real option prices through the bot's engine, 959 days,
2023-01-03 to 2026-11-09, stop 1R and target 2R).

| | Trades | Won | Mean a trade | Total | By year (mean) |
|---|---|---|---|---|---|
| `breakout-channels` | 966 (on 729 days) | 37% | -$1.82 (t -1.1; median -$13.24) | -$1,760 | 2023 -$0.34, 2024 -$3.74, 2025 -$2.12, 2026 -$1.07 |

- **A small loss, every year and both halves** (-$1.65 and -$2.00 a trade). Calls lost more than
  puts (-$2.64 against -$0.69).
- **Most of its trades come after noon** (705 of 966). A quiet spell long enough for a channel
  (over 10 candles, nearly an hour) is mostly the late morning. The breakouts between 10 AM and
  noon did worst (about -$7 a trade); the afternoon's were close to even.
- **Beside the others,** it's about where `sr-break` is (-$1.95): breakouts of a range lose about
  the spread and fees, however the range is drawn.
- It paper trades from 2026-11-10 with the rest, on the 2 : 1 exits until its history chooses.
