# spy-0dte-bot

An automated bot that trades same-day-expiry (0DTE) SPY options. Its scalping strategies
hold each trade for seconds to minutes; its day-trading strategies hold for up to hours.
It reads SPY's chart with common indicators, buys a call or put when a setup appears, and
exits on a target, a stop (optionally trailing), or a time limit.

**It trades with fake money only.** Orders go to a simulated broker; nothing is ever sent
to your tastytrade account. Real trading comes later, and only if backtests and paper
trading show the strategy makes money after spreads and fees.

The same strategy code runs everywhere: in **backtests** on recorded data, in **paper
trading** on live data, and later in **live trading**. Paper results only mean something
because they run the same code the live bot will.

## How a day works

1. At 9:20 AM ET a macOS background service starts the paper trader (see
   [Running automatically](#running-automatically)).
2. The paper trader connects to tastytrade's live data: SPY quotes and candles, plus quotes
   for the 30 nearest same-day strikes of calls and puts. It saves all of it to `data/`.
3. At every 1-minute candle it updates the indicators, and when the strategy sees a setup
   it buys an option through the simulated broker. Each trade shows up as a Mac notification.
4. At the close it prints and notifies the day's results. Every recorded day becomes more
   history to backtest.

## The strategies

A hundred and eight strategies are built in, in three styles:

- **Scalps** (80) take quick moves on 1- to 3-minute candles and are out within minutes,
  at a nearby target, a stop, or a 10-45 minute time limit.
- **Day trades** (20) wait for one of the day's bigger moves, on 5-minute candles, and hold
  for up to hours behind a trailing stop (see [Trailing stops](#trailing-stops)).
- **Credit spreads** (8) *sell* options instead of buying them, with protection bought
  further out, so time decay works for us (see [Credit spreads](#credit-spreads)).

`uv run spy0dte-compare` backtests all of them on the same recorded days, each with its
own simulated account, and shows each style in its own table, so the numbers decide which
work. The paper trader runs **vwap-trend** unless told otherwise
(`--strategy`).

None of these is a proven edge. They're setups traders commonly use, with sensible
starting settings, to be judged on data and tuned. Settings live in
`src/spy0dte/strategies.py`. Every strategy buys the nearest call for an up move or the
nearest put for a down move (or, with `strike_offset`, one or more strikes in or out of
the money: `spy0dte-compare --strike 1` tests that), skips options with spreads over 5
cents, and never holds past the safety cutoffs.

### Scalps

| Strategy | Style | The setup |
|---|---|---|
| **vwap-trend** | Trend pullback | In a clear trend, price dips to the 9 EMA and turns back with the trend on a confirming candle, RSI 50-70 (30-50 for puts). Stop past the candle, target 2x risk, entries until 2 PM. |
| **vwap-pullback** | Trend pullback | The first strategy, unchanged, as the baseline to beat: accepts any trend however faint, 1-ATR stop, 1.5-ATR target. |
| **orb-5** | Breakout | SPY's range over the first 5 minutes; a close beyond it on above-average volume, on VWAP's side. Stop mid-range, target one range-height. Until 11:30. |
| **orb-30** | Breakout | The same with the first 30 minutes' range. (The 15-minute version, **orb**, was taken off on 10/17/2026: it made mostly the same trades as orb-5; its 30-minute-trend version, **orb-htf**, stays.) |
| **orb-failure** | Failed breakout | A break out of the 9:30-9:45 range that closes back inside within 5 candles traps the breakout buyers: trade back toward the range's middle, stop past the breakout's extreme. |
| **vwap-bounce** | Momentum | In a clear trend, price comes back to VWAP itself, holds it, and turns back with the trend. |
| **ema-cross** | Momentum | The 9 EMA crosses the 21 EMA on a candle moving that way, on the same side of VWAP. |
| **macd-momentum** | Momentum | MACD crosses its signal line on the trend's side of zero, with price on VWAP's side. |
| **squeeze** | Momentum | Bollinger Bands stay inside Keltner Channels (unusually quiet trading) for 5+ candles, then pop out: trade the breakout side. |
| **rsi2-pullback** | Mean reversion | Larry Connors' 2-period RSI rule (long record on daily index charts), on 5-minute candles: in an uptrend, a dip sending RSI(2) under 10 tends to bounce. The mirror image in a downtrend. |
| **shock-fade** | News-aware | A sudden 5-minute move (0.25%+ and 2+ ATRs) with no market headline behind it: trade the snap-back toward where it began, if the next candle stops extending. See [Sudden moves](#sudden-moves-and-their-reasons). |
| **lotto-breakout** | High risk | After 2:30 PM, a new high or low of the day on heavy volume, above (below) VWAP. Buys the option two strikes out of the money, cheap and fast-moving this late; sells at 3x or when half is lost. Wins rarely and big. |
| **inside-bar** | Momentum | A candle inside the previous one (a pause), then a close beyond the bigger candle, in the trend's direction. |
| **vwap-fade** | Mean reversion | Price pokes 2 standard deviations from VWAP with RSI at an extreme, then closes back inside on a reversal candle. Target the 1-deviation band. |
| **bollinger-reversion** | Mean reversion | A close outside a Bollinger Band, then a close back inside, turning, with RSI at an extreme. Target the middle band. |

### One classic indicator each

Every well-known indicator has a strategy built on its best-known rule (the indicators
themselves are in `src/spy0dte/indicators.py`). They're scalps, with the momentum
strategies' stops and targets unless noted; the reversal ones trade 10 AM-2:30 PM, and
several only on days ADX says are trending (or aren't).

| Strategy | Indicator | The setup |
|---|---|---|
| **stoch-pullback** | Stochastic (George Lane) | In a trend, %K crosses back over %D out of oversold (uptrend) or overbought (downtrend). |
| **cci-breakout** | CCI (Donald Lambert) | CCI through +100 (or -100) on the EMAs' and VWAP's side: a strong move starting. |
| **cci-reversal** | CCI | On a day without a trend (ADX under 25), CCI back inside ±100 soon after a stretch past ±200: the snap-back. |
| **williams-r** | Williams %R | In a trend, %R leaving oversold (up through -80) or overbought (down through -20). |
| **mfi-reversal** | Money Flow Index | The volume-weighted RSI turning back from 20 (or 80) while price is a standard deviation past VWAP. |
| **ultimate-oscillator** | Ultimate Oscillator (Larry Williams) | Back up through 30 (or down through 70) on a confirmation candle, on a day without a strong trend. |
| **trix-cross** | TRIX (Jack Hutson) | TRIX crossing its signal line on the trend's side of zero. |
| **psar-flip** | Parabolic SAR (Welles Wilder) | On 3-minute candles, the SAR flips with ADX above 20; the SAR then trails as the stop. |
| **ichimoku-tk** | Ichimoku | The conversion line crosses the base line beyond the cloud, with the lagging span agreeing; stop past the base line. Ready around 10:40 (the cloud needs 78 candles). |
| **ichimoku-breakout** | Ichimoku | A close out of the cloud in the lines' direction. |
| **keltner-breakout** | Keltner Channels | A close outside the channel while ADX (20+) is rising. |
| **hull-turn** | Hull moving average | The Hull average turns, with price beyond it on VWAP's side. |
| **kama-cross** | Kaufman's adaptive average | Price crosses KAMA while it rises (falls) and price moves efficiently. |
| **aroon-trend** | Aroon (Tushar Chande) | Aroon up rises past 70 with Aroon down under 30, or the mirror image. |
| **vortex-cross** | Vortex | VI+ crosses VI- with ADX above 20, on VWAP's side. |
| **heikin-ashi** | Heikin-Ashi candles | On 3-minute candles, after a pullback of opposite-color candles, the first strong one with no wick against the trend. |
| **ema-ribbon** | EMA ribbon (8/13/21/34/55) | The five EMAs fan out in order, with price beyond the fastest. |
| **regression-channel** | Linear regression | A dip to the lower edge (2 standard deviations) of a rising 30-candle regression channel that turns back up, or the mirror image. |
| **elder-impulse** | Elder's impulse system | The first candle on which the 13 EMA and the MACD histogram both rise (or both fall). |
| **triple-screen** | Elder's triple screen | The slow trend (a 65-candle EMA's slope), a pullback when the 2-candle force index goes against it, and a close past the previous candle. |
| **obv-breakout** | On-balance volume (Joe Granville) | Price and OBV both at new 30-candle highs (or lows): volume confirming the breakout. |
| **cmf-trend** | Chaikin Money Flow | CMF through +0.1 (or -0.1) with the EMAs and VWAP agreeing. |
| **vwap-reclaim** | VWAP | After half an hour below VWAP, a heavy-volume close back above it (or the mirror image); stop past the candle. |
| **value-area** | Volume profile | From 11 AM, price that leaves the day's value area (70% of its volume) and closes back inside, traded toward the point of control: Market Profile's "80% rule". |
| **volume-spike** | Volume | A candle on 3x the recent volume, mostly body, closing near its extreme, on VWAP's side. |
| **pivot-bounce** | Floor-trader pivots | From yesterday's high, low, and close: a dip to a pivot level that holds on a confirmation candle, aimed at the next level (a rally that fails, the mirror image). |
| **pivot-breakout** | Floor-trader pivots | A heavy-volume close through R1 (S1) on VWAP's side, aimed at R2 (S2). |
| **camarilla** | Camarilla levels | Fade a move to H3 or L3 that turns back (on days opening between them), aimed at yesterday's close; trade a close through H4 or L4. |
| **fib-retracement** | Fibonacci | After 10:30, a pullback into the "golden pocket" (50-61.8% back) of the first hour's move that turns on a confirmation candle; stop past 78.6%, aimed at the move's extreme. Once a day. |
| **star-reversal** | Candle patterns | A morning star at a 20-candle low, or an evening star at a high. |
| **soldiers-crows** | Candle patterns | Three white soldiers above VWAP with the EMAs up (or three black crows below with them down). |
| **harami-reversal** | Candle patterns | A harami after RSI reached oversold (under 30) or overbought (over 70). |
| **gamma-fade** | Dealer gamma | When options dealers are long gamma (their hedging leans against moves), fade a stretch 1.5 standard deviations from VWAP that turns back, aimed at VWAP. |
| **gamma-walls** | Dealer gamma | Bounces off the put wall below SPY or the call wall above: the strikes with the most put and call gamma (gamma x open interest), which traders watch as support and resistance. |
| **expected-move-fade** | The expected move | The at-the-money straddle's price at 9:45 is the move the options market expects today. A reach to the open plus or minus 90% of it that turns back is faded toward VWAP. |
| **tech-leads** | Related markets | QQQ (big tech, most of SPY's weight) makes a new 15-minute high or low while SPY lags; when SPY turns to follow, trade the catch-up to its own high (low). |
| **risk-divergence** | Related markets | SPY at the day's high while the bond market turns cautious (HYG falling, TLT rising over the last half hour), and SPY turns down: a put. The mirror image at the day's low: a call. |
| **absorption-fade** | Order flow | A 30-minute high while most of the half hour's volume traded at the bid (sellers soaking up the buying), on a candle closing weak: fade it, toward VWAP. The mirror image at a low. |
| **flow-vwap-break** | Order flow | A close across VWAP with at least 60% of the last 5 minutes' volume going its way (bought at the ask for a break up). |
| **option-volume-surge** | Pan & Poteshman (2006), "The Information in Option Volume for Future Stock Prices" | The last 10 minutes' volume in calls up to $3 above SPY at least 2.5 times the day's pace, and twice the puts' own burst, with SPY breaking the last candle's high above VWAP: someone is buying the move; trade with it (the mirror for puts). Rare: 6 trades in the first 15 recorded days. |
| **put-call-fade** | Simon & Wiggins (2001), the put/call ratio as a contrary sign | From 10:30, today's put volume at least 1.4 times the call volume (a fearful crowd) while SPY holds above VWAP and turns up: trade up. At 0.65 or less (a complacent crowd) with SPY below VWAP turning down: a put. |
| **fvg-retest** | Fair value gaps (price action) | A fair value gap is three candles where the first's high is below the third's low: a gap the middle candle ran through. With the 30-minute trend, price dips back into a gap it left and closes back out of it: the gap held. Stop past its far side. |
| **structure-break** | Market structure | With the 30-minute trend and SPY making higher highs and higher lows (swings confirmed 3 candles later), a close through the last swing high; stop past the last swing low. The mirror image down. |
| **htf-pullback** | Multiple time frames | The classic: with the 30-minute trend up, a 1-minute dip to the 21 EMA that turns back up on a confirmation candle. |
| **fisher-turn** | Ehlers' Fisher Transform | The Fisher Transform turning back from a stretch beyond 1.5, aimed at VWAP. |
| **vwap-trend-htf**, **orb-htf** | Filtered versions | vwap-trend, and the break out of the first 15 minutes' range, only with the 30-minute trend (skipping trades against it or when it's unclear). |
| **bollinger-reversion-chop**, **vwap-fade-chop** | Filtered versions | Fading only in a choppy, sideways market (Choppiness Index at least 61.8). |

**Options positioning** (`src/spy0dte/gamma.py`): dealers take the other side of
customers' option trades and hedge by trading SPY. By the usual convention (long the
calls customers sell, short the puts they buy), their net gamma says whether their
hedging leans against moves (positive: prices tend to revert and pin) or adds to them
(negative: moves run). It's computed each minute from the recorded Greeks and open
interest of the 33 strikes nearest SPY, where same-day gamma is concentrated, along with
the gamma flip (the price where it changes sign) and the put and call walls. Barbon &
Buraschi (2021, "Gamma Fragility") found intraday momentum when dealers are short gamma
and reversals when they're long. The chart's Dealer gamma study draws the flip and walls.

**Related markets and order flow** (`src/spy0dte/markets.py`, `cross_market.py`,
`order_flow.py`): from 9/30/2026 the bot records 1-minute candles of markets related to
SPY (QQQ, IWM, DIA, RSP, TLT, HYG, XLK, XLF, SMH, GLD, UUP) and SPY's order flow: its
volume every 5 seconds, split into what traded at the ask (buyers in a hurry) and at the
bid (sellers), estimated from the feed's trade updates. Strategies see each candle and
each 5 seconds of flow a minute after it ends, in backtests as live. These strategies
have no track record until enough days are recorded.

Any strategy can also skip trades against the average stock with the shared
`breadth_filter` setting: no calls while RSP is down on the day, no puts while it's up.
Once a few weeks are recorded, `uv run spy0dte-compare --breadth` shows every strategy
with and without it (and the backtest lab has a "With the average stock" switch).

**The bigger picture and the market's mood.** Every strategy also keeps the 30-minute
trend (the 30-minute candles' 9 and 21 EMAs, started each morning from earlier days'
30-minute candles, so it's ready from the open) and the Choppiness Index (how much price
wandered compared with how far it got: above 61.8 is sideways chop, below 38.2 a trend).
Three shared settings, off by default, use them, plus one that protects green days:

| Setting | What it does | Test it on every strategy |
|---|---|---|
| `htf_filter` | Trades only with the 30-minute trend; skips trades against it or when it's unclear | `spy0dte-compare --htf` |
| `max_chop` | Skips setups when the market is choppier than this (breakouts fail in chop) | `spy0dte-compare --chop 61.8` |
| `min_chop` | Skips setups when the market is trending harder than this (fades fail in trends) | |
| `lock_profit_at` | Once the strategy's day has been up this many dollars, no new trades if it gives back half (`lock_keep`) | `spy0dte-compare --lock 50` |
| `vix_filter` | Skips calls while VIX rose this much over the last 15 minutes (0.02 is 2%), puts while it fell that much: the options market paying up for protection against the trade | `spy0dte-compare --vix 0.02` |

VIX (the options market's "fear gauge") is recorded all day, and the engine keeps its level
and SPY's through the day for these. VIX usually moves against SPY; both rising together is
a classic warning. Beyond the filter, it's a combo vote (`vix`), two machine-learning facts
(VIX's move the trade's way, and SPY and VIX moving together), two groups on the Conditions
page, a VIX line below the chart, and **vix-divergence** (SPY at a half-hour high while VIX
rose 2% over it, turning down: a put; the mirror image at a low), with **combo-vix-vwap-ema**
to compare.

**Confluence (combo-...)** strategies enter only when several indicators agree. Each
indicator votes up, down, or no opinion at every candle, and the strategy enters at the
moment all its indicators start agreeing, not on every candle while they do. After
agreement breaks, it must stay broken for 3 candles before a new start counts, so an
indicator flickering around a threshold can't trigger entry after entry. Stops, targets,
and hours are the momentum strategies'.

| Indicator | Votes up when | Votes down when |
|---|---|---|
| vwap | price is above VWAP | price is below VWAP |
| ema | the 9 EMA is clearly above the 21 EMA | ...clearly below it |
| rsi | RSI is 50-70 (healthy momentum) | RSI is 30-50 |
| macd | MACD is above its signal line | ...below it |
| bollinger | price is above the middle Bollinger Band | ...below it |
| volume | an up candle on heavy volume | a down candle on heavy volume |
| pattern | a bullish confirmation candle | a bearish confirmation candle |
| stoch | Stochastic %K above %D, under 80 | %K below %D, over 20 |
| cci | CCI above +50 | CCI below -50 |
| supertrend | the Supertrend points up | ...down |
| psar | the Parabolic SAR is under price | ...over it |
| adx | ADX is 20+ with +DI above -DI | ADX 20+ with -DI above +DI |
| obv | on-balance volume is above its 20-candle average | ...below it |
| ichimoku | price is above the cloud | ...below it |
| heikin | a green Heikin-Ashi candle | a red one |
| cmf | Chaikin Money Flow above +0.05 | below -0.05 |

The combinations, named after their indicators: **combo-macd-rsi**,
**combo-heikin-supertrend** (two); **combo-psar-adx-ema**, **combo-stoch-vwap-ema**,
**combo-cci-ema-volume** (three); and **combo-vwap-ema-rsi-macd**,
**combo-supertrend-ichimoku-obv-adx** (four), plus the ones with the newer votes below. On
10/17/2026, 13 combinations were taken off the list because each made mostly the same trades
as another (the overlap map, below): combo-vwap-ema-rsi-macd now stands for six of them and
combo-cci-ema-volume for four. Add more in `COMBOS` in `src/spy0dte/strategies.py`.

More indicators doesn't always mean fewer trades. Steady indicators (VWAP, the EMAs)
agree for long stretches and rarely start agreeing anew; ones that swing (RSI, volume,
candle patterns) act as timing triggers within a trend, so combos including them can
trade more often.

The momentum strategies need a clear trend (9 and 21 EMAs at least 0.3 ATR apart, price
on VWAP's side), put the stop past the latest swing, target twice the risk, and stop
entering at 2 PM, since same-day options lose value to the clock fastest in the afternoon.
The mean-reversion ones trade 10 AM-2:30 PM with the stop just past the extreme. Most skip
trades whose target wouldn't cover the spread and fees 3 times over.

Each strategy starts every day fresh, warming up its indicators on that day's candles, in
backtests exactly as in live paper trading. Indicators with long warm-ups (the 21 EMA,
MACD) aren't ready until roughly 9:50-10:05.

### Day trades

Each is based on published research or a long-standing trading rule; `src/spy0dte/daytrade.py`
cites the source for each. At most 1-2 trades a day, held until the trailing stop, a
far-off target, or the 3:45 PM flatten.

| Strategy | Based on | The setup |
|---|---|---|
| **orb-day** | Zarattini & Aziz (2023), "Can Day Trading Really Be Profitable?" | If the first 5 minutes closed up, buy a call at 9:35 (down: a put). Stop at the other end of the 5-minute range, target 10x the risk, trailing 2x the risk behind. |
| **orb-30-day** | Toby Crabel's opening range breakout (1990) | A high-volume break out of the first 30 minutes' range, on VWAP's side. Stop mid-range, target 3 range-heights, trailing 1x the risk behind. |
| **trend-pullback** | Linda Raschke's "Holy Grail" (Street Smarts, 1995) | When ADX says the trend is strong (30+), a pullback to the 20 EMA, then a close past the pullback candle's high (low, for puts). Trailing 1.5x the risk behind. |
| **power-hour** | Gao, Han, Li & Zhou (2018), "Market Intraday Momentum" | SPY's 9:30-10:00 direction tends to repeat into the close. At 3 PM, if the morning moved at least 0.1% and 2:30-3:00 moved the same way, trade that direction until the flatten. |
| **news-mood** | This bot's own, after Tetlock (2007) on media pessimism | If the pre-market news headlines lean clearly one way and SPY agrees between 9:45 and 10:30 (on that side of VWAP and the open), trade that way. Stop past the day's low (high) so far. See [News headlines](#news-headlines). |

The research traded shares, not same-day options, and mostly ignored spreads: an
independent replication of the opening-range paper found its profit disappeared once
realistic costs were included. Treat these as ideas to test, like the scalps. Another
idea, the SPY "noise area" strategy (Zarattini, Aziz & Barbon, 2024), needs 14 days of
intraday history, so it waits until that much is recorded.

Three more day trades use yesterday's prices, from the daily history the bot records
(`src/spy0dte/levels.py`):

| Strategy | The setup |
|---|---|
| **gap-fill** | A modest overnight gap (0.15-0.6% from yesterday's close) that starts closing: SPY back past its open and VWAP. Trade toward yesterday's close, which is the target. |
| **gap-and-go** | A big gap (over 0.6%), and SPY breaks beyond the first 5 minutes' range in the gap's direction, on VWAP's side. Trade with it. |
| **prev-day-breakout** | A 5-minute close beyond yesterday's high (or low), on VWAP's side. Trade the breakout, each direction once a day. |
| **trend-day-rider** | A first hour at least 1.3 times wider than SPY's usual first hour (from its 30-minute history), closing near one end of it, often marks a trend day: at 10:30, ride it with a trailing stop. |
| **noise-area** | Zarattini, Aziz & Barbon (2024), "Beat the Market", tested on SPY: each day's "noise area" is as wide as SPY usually strays from its open by that time of day (averaged over 14 days, from its 30-minute history). A break out of it, checked on the hour and half hour, tends to keep going; the stop trails at the band's edge or VWAP. |

Gap fills and continuations are long-standing trader rules of thumb with mixed evidence.

Two more:

| Strategy | Based on | The setup |
|---|---|---|
| **vwap-trend-day** | Zarattini & Aziz (2023), "VWAP: The Holy Grail for Day Trading Systems" | Hold calls while SPY is above VWAP and puts while below, switching on a clear 5-minute cross. Needs trend days: each switch pays the spread and fees. |
| **pre-fed-drift** | Lucca & Moench (2015), "The Pre-FOMC Announcement Drift" | Stocks have tended to rise in the hours before a scheduled Fed decision (weaker since 2015). On those days, buy a call at 10 AM; the news pause closes it at 1:55 PM, before the 2 PM announcement. |
| **turn-of-month-dip** | McConnell & Xu (2008), "Equity Returns at the Turn of the Month" | The last trading day of a month and the first three of the next carry much of the market's gains. On those days, calls only, on dips to VWAP that hold. |
| **stressed-breakout** | VIX term structure | The 30-minute opening range breakout, only when VIX1D is at least 1.1 times VIX9D: the market expects an unusually big day. |
| **shock-follow** | Chan (2003), news vs. no-news price moves | A sudden move with market news behind it tends to keep going: trade with it if the next candle holds at least half of it. |
| **supertrend** | Olivier Seban's Supertrend | A flip of the Supertrend (10, 3) on VWAP's side; the line itself trails as the stop. |
| **donchian-breakout** | Richard Donchian; the Turtles | A close beyond the last 20 candles' range, on VWAP's side; out when price crosses the 10-candle channel the other way. |
| **expected-move-breakout** | The options market's own forecast | A 5-minute close beyond the open plus or minus the day's expected move (the at-the-money straddle at 9:45), on VWAP's side: a bigger day than priced. |
| **breadth-breakout** | Market breadth | A break out of the first 30 minutes' range only when the average stock is moving with SPY: RSP (the S&P 500 equally weighted) and IWM (smaller companies) up on the day for a break up, down for a break down. A rally carried by a few giants alone is the kind that fades. |
| **skew-shift** | Xing, Zhang & Zhao (2010), the volatility smirk | Over half an hour, the put $3 under SPY grows dearer against the call $3 over it by 3 points of implied volatility while SPY hardly moves: protection is being bought. On the first turn down below VWAP, a put, trailed (calls when protection cheapens). Rare by design. |

### Credit spreads

Every other strategy *buys* options, and time decay works against it. Credit spreads *sell*
them. A **put credit spread** sells a put below SPY's price and buys a cheaper put $2
further below as protection; it keeps the money collected (the credit) if SPY stays above
the sold strike. A **call credit spread** is the mirror image above the price, and an **iron
condor** sells both, betting SPY stays between them. The bought option caps the loss at the
$2 width minus the credit.

| Strategy | The setup |
|---|---|
| **trend-spread** | In a clear trend, sell the spread on the side SPY is moving away from: a put spread under an uptrend, a call spread over a downtrend. Sold option ~0.20 delta. |
| **afternoon-spread** | 2-2:45 PM, when time decay is fastest, sell a ~0.15-delta spread on the side SPY is moving away from. |
| **fade-spread** | Once SPY has already moved as far as VIX1D expected for the day and sits at the day's extreme, sell a spread beyond it. |
| **vrp-condor** | Option sellers' edge, the "variance risk premium", is options pricing in bigger moves than happen. This sells an iron condor one expected move out (by VIX1D) only when VIX1D is at least 10% above SPY's volatility over the last 10 days. |
| **post-news-condor** | Option prices swell before a scheduled report and deflate once it's out. Ten minutes after a market-hours release (e.g. 10 AM ISM), sell an iron condor into the deflating prices. |
| **calm-condor** | 10 AM to noon, with SPY balanced near VWAP, sell a put spread below and a call spread above, each ~0.12 delta: an iron condor, only when VIX1D is under 0.85 times VIX9D (the market expects a calmer day than the days ahead). The plain **iron-condor** was taken off on 10/17/2026: it made mostly the same trades. |
| **pin-butterfly** | On expiration day, prices tend to close at strikes with heavy open interest (Ni, Pearson & Poteshman, 2005). After 2 PM, sell a butterfly centered on the most-held strike within $3 of SPY, from the recorder's option snapshots. |
| **iron-butterfly** | 10:30-12:30, with SPY balanced near VWAP, sell the put and the call at the strike nearest SPY and buy protection $4 out on each side. A big credit (a real one paid $2.24 on 2026-09-29), kept in full only if SPY closes right at the strike; bought back once a quarter is kept. |

Delta is roughly the chance the sold option ends up in the money: 0.15 means about 15%.
Exits follow common same-day practice: buy the spread back once half the credit is kept,
once the loss equals the credit, or if SPY crosses a sold strike, and always by the 3:45
PM flatten, which also avoids being assigned shares at expiry. A protective option
worth nothing by then can't be sold (nobody bids for it); it simply expires worthless,
and the bot accounts for it that way.

What to expect: they win often and small, and lose rarely but bigger. On 2026-09-29 at 10
AM, a $2-wide spread selling a ~0.10-delta option paid about $0.10 (5% of the width);
~0.20 delta paid about $0.25. After fees (about $2.40 for a two-leg spread in and out),
the margin is thin. Research finds same-day option sellers do earn a premium, but a small
one after trading costs (Bandi, Fusari & Renò). The simulator fills a spread's legs
together, each at its own bid or ask, and the risk limits never allow selling an option
without protection bought in the same order.

### From the internet: what Reddit trades

On October 28, 2026 the owner asked for the strategies traders on Reddit talk about
(r/Daytrading, r/options, r/thetagang, r/wallstreetbets), and for what they were
thinking. Reddit doesn't let Claude's research tools read it, so the rules come from the
places that describe and test what's traded there (Option Alpha, tastylive, LuxAlgo,
TradingView's community scripts, Day Trading Toolkit, Street Smarts), not from any one
post. Most of the favorites were here already: opening range breakouts (`orb-*`), the 9
EMA pullback above VWAP (`vwap-trend`), VWAP bounces and reclaims, the end-of-day lotto
(`lotto-breakout`), fair value gaps (`fvg-retest`), gamma levels (`gamma-walls`), the iron
condor and the butterfly. Six weren't, and are in `src/spy0dte/internet.py`, each as its
most common description has it, written down before any was tested:

| Strategy | Where it's from | What they're thinking | The rule here |
|---|---|---|---|
| **ict-silver-bullet** | The Inner Circle Trader (ICT), all over r/Daytrading | Big players push price through obvious highs and lows to fill their orders against the stops resting there ("liquidity"), and only then does the real move start, most often 10-11 AM | From 10 to 11 AM, a run past the opening half hour's high or low that turns hard enough to leave a fair value gap; enter as price comes back into the gap and holds, stop past the run, aim for the range's other side (a scalp) |
| **ten-am-reversal** | Day-trading lore, on every forum | The first half hour runs on overnight orders; when they're done and the 10 o'clock reports land, the move turns | A run of 0.25% or more from the open, peaking from 9:45, then a 5-minute candle closing back through the last one (10:00 to 10:20): trade back toward the open |
| **turtle-soup** | Raschke & Connors, Street Smarts (1995); ICT's "liquidity sweep" | Breakouts fail more often than not, and the breakout buyers' stops are fuel for the turn | A poke past yesterday's high or low that closes back inside within half an hour: fade it, stop past the poke, aim for twice the risk |
| **ema-clouds** | Ripster's EMA clouds, a fixture of r/Daytrading | Keep it simple: trade with the trend and buy its dips | The 34-50 EMA cloud on 30-minute candles as the trend, the 5-12 cloud on 5-minute candles; a dip into the fast cloud that closes back out, ridden behind a trailing stop |
| **daily-put-spread** | r/thetagang's everyday trade | Be the casino: options are priced for bigger moves than come, and SPY rises more often than it falls | At 10:30, a put credit spread about 12-delta below SPY, $2 wide; out at half the credit kept or twice it lost |
| **breakeven-condor** | John Sandvand's "breakeven iron condor" | Make a losing day about even by design, so the winning days add up | From 9:45, an iron condor bought back once either side is worth the whole credit at the midpoints, as a stop order on it would watch (that side's loss is then the other side's credit); otherwise held to the 3:45 PM flatten |

What the posts don't show:

- **Only winners post.** A trader whose rule lost rarely writes about it, so a setup's
  popularity says little about its results. Retail buyers of same-day options lost about
  $358,000 a day in 2023, more than half of it to costs (Beckmeyer, Branger & Gayda), and
  r/wallstreetbets' research stopped predicting anything once it became about attention
  (Bradley, Hanousek, Jame & Xiao, 2024).
- **A high win rate isn't a profit.** The spreads win most days and give it back on a few.
- **SPX isn't SPY.** Most premium-selling posts trade SPX, ten times SPY's size for about
  the same fees a contract. On SPY those fees take ten times the share of the credit: the
  four-leg breakeven condor paid $4.74 in fees a trade on the recorded days, against a
  credit of $34 on October 27.
- **Rough edges in the rules.** ICT's and Ripster's rules vary by teacher, and Sandvand
  trades five condors a morning held to expiry. The versions here are the plainest common
  ones, and they stay as written: a version tuned until it looks good would be a new
  strategy, judged on the days after.

**What they did (October 28, 2026): none of the six made money here.** On the 22 recorded
days, with real option prices: ict-silver-bullet −$66 (9 trades), ten-am-reversal −$134
(3), turtle-soup −$75 (8), ema-clouds −$3 (30), daily-put-spread −$105 (18 trades, 12 of
them winners), breakeven-condor −$159 (21 trades: its stop fired on most mornings, since
SPY's usual first-hour swing doubles one side's price). The four that buy single options
were also replayed on the minute history, and on 2016 to 2022 (`fresh_years.py`):

| Strategy | 2023-2026: SPY its way, a trade | After costs | 2016-2022: SPY its way | After costs | Years ahead, of 7 |
|---|---|---|---|---|---|
| ict-silver-bullet | −3.8¢ | −$4.14 | −0.4¢ | −$2.44 | 0 |
| ten-am-reversal | +3.1¢ | −$0.68 | −1.4¢ | −$2.93 | 4 |
| turtle-soup | −6.2¢ | −$5.33 | −1.3¢ | −$2.91 | 2 |
| ema-clouds | +4.9¢ | +$0.21 | +1.2¢ | −$1.65 | 1 |

An option needs SPY to go its way by about 4.5¢ a trade to pay its costs. The fades did
worst: after a poke past yesterday's high or low, or a run past the opening range, SPY more
often kept going than turned back. They trade on paper with the rest from October 28,
building their own record.

### Risk profiles: high risk, high reward, and low risk, low reward

Every strategy, scalp or day trade, can be run in a lower- or higher-risk way, and
`spy0dte-compare --risk low` (or `--risk high`) shows each next to how it is now:

| Profile | What changes | What to expect |
|---|---|---|
| `low` | In-the-money options (they track SPY more steadily and lose less of their price to time decay), targets 60% as far away, a trailing stop that locks in profit early, out if the option loses 25% | Wins often, wins small |
| `high` | Options two strikes out of the money (cheap; they multiply when SPY moves, and often expire worthless), targets twice as far away, out if the option loses 60% | Wins rarely, wins big |

With one contract, a high-risk trade usually risks *fewer* dollars (the option is cheaper)
but is much more likely to lose all of it; its risk is in the odds, not the amount. The
profiles are built from risk controls every strategy shares, which can also be set one at
a time in `src/spy0dte/strategies.py`:

- `target_scale`, `stop_scale`: stretch or shrink every target and stop distance.
- `premium_target`, `premium_stop`: exit on the option's own price, e.g. take +50% or
  cut at -30%, the way many 0DTE traders set exits.
- `strike_offset`: strikes in (positive) or out of (negative) the money.
- `entry_at_mid`: enter with a limit order at the midpoint between bid and ask instead of
  paying the ask. Research on retail 0DTE traders found most of their losses were trading
  costs (Beckmeyer, Branger & Gayda, 2023), so paying less to get in matters; the catch is
  that it fills only if a seller comes down to that price. `spy0dte-compare --mid` tests it.

- `debit_width`: buy a **debit spread** instead of a single option: buy the option and
  sell one further out (e.g. buy the 765 call, sell the 767 call). It costs less and loses
  less to time decay, but the profit is capped at the width. `spy0dte-compare --debit 2`
  tests every directional strategy that way.

- `vix_term_range`: enter only on days in a VIX regime: VIX1D (today's expected move) over
  VIX9D (the next nine days'). Below about 0.85 the market expects a calm day; above 1.1 a
  stressed one. `spy0dte-compare --regime calm` (or `stressed`) tests every strategy that way.

The comparison table's **W/L** column shows the average win's size next to the average
loss's, the reward to risk as it actually turned out.

### Trailing stops

A normal stop stays where it was placed. A trailing stop follows SPY's best price since
entry, a set distance behind it, and only ever tightens: when a trade works, the stop
moves up behind it (down, for a put) and locks in profit; when SPY turns around, the stop
ends the trade. The distance is a multiple of the trade's original risk (the entry-to-stop
distance), set by `trail_r`. With `trail_r=1`, the stop reaches break-even once SPY is up
1x the risk, and trails 1x behind from then on.

Day trades all use one: it's what lets them hold a winner for hours. Scalps don't by
default, though since October 28, 2026 one may trade one chosen from its own past (see
"Trading the choice" under the exit lab). A trailing stop doesn't shrink the loss on a trade that goes straight against you
(the original stop does that), and it can cut winners short of their target, so whether it
helps is for the data to decide:

```sh
uv run spy0dte-compare --trail 1     # every strategy as it is, side by side with trailing 1R
uv run spy0dte-compare --trail 0     # ...or with trailing turned off, to see what it adds
uv run spy0dte-backtest --strategy vwap-trend --trail 1   # one strategy, with trailing
```

## Trading hours

SPY usually moves most in the first hour after the open and the last hour before the
close, and least over lunch. Whether a strategy does better in the busy hours is for the
data to show, so there are two tools:

```sh
uv run spy0dte-hours                   # when SPY moves, and when strategies make or lose money
uv run spy0dte-compare --hours morning # every strategy limited to the morning, side by side
```

`spy0dte-hours` charts SPY's average movement in each half hour over the recorded days,
then backtests the strategies and groups their trades by the half hour they were entered
in. If, say, trades entered over lunch keep losing, `spy0dte-compare --hours no-lunch`
tests every strategy with lunch skipped, next to how it does now.

| Hours | Entries allowed |
|---|---|
| `open` | 9:30-10:30, the first hour |
| `morning` | 9:30-11:30 |
| `no-lunch` | 9:30-11:30 and 1:30-4:00, skipping the midday lull |
| `afternoon` | 1:30-4:00 |

Each strategy's own hours still apply on top (most don't enter before 9:45, since the first
15 minutes are the most erratic and indicators need time to warm up). To make a change
stick, set `entry_windows` on a strategy in `src/spy0dte/strategies.py`.

The recorded days are only a few weeks, so `uv run spy0dte-hours --years` asks the same of
SPY's minute history since 2023 (the evening run does it nightly, for the Conditions page's
"Times of day over the years" card). Every entry the strategies made there is priced as the
same-day option nearest SPY, as the exit research prices a trade (so each hour's time decay
and option prices count), after costs, with the strategies' own exits and again held all
day, and grouped by the half hour it went in. Each half hour's trades are set against the
other trades of the same days, trade by trade but judged by day, with the bar raised for every
half hour, style and exit compared, and must point the same way in the earlier and the later
half of the days.

What it found on November 4, 2026, over 954 days: no half hour made money after costs. The
strategies' calls on SPY's direction were no better at one hour than another (within about a
cent a trade from 9:30 to 2:00, where nearly all the trades are). Trades entered from 1:00 to 1:30 PM did about $2 a trade better than the rest of
their days, mostly from how same-day options are priced then rather than from better signals;
a first count that weighed each day alike found 12:30 worse instead, and the paper trades'
best hours were 11:00 to 12:00. A difference that moves with how it's counted is too small to
trade on, and it changes no trade.

## Economic news

Scheduled US reports, like inflation (CPI), the monthly jobs report, and Federal Reserve
rate decisions, can move SPY sharply within seconds. The bot keeps an economic calendar:

- **Each morning** it downloads the week's US events, with their time, impact rating
  (high, medium, or low), the forecast, and the previous value, from ForexFactory's free
  calendar feed, and saves them in `data/events.csv`. It logs the day's news and sends a
  notification on days with high-impact releases.
- **Around high-impact news during market hours** (such as a 2 PM Fed decision), it opens
  no new trades from 5 minutes before until 10 minutes after the release, and closes any
  open position as the pause begins. Two pauses less than 30 minutes apart are one: on a
  Fed day the 2 PM decision and the chair's 2:30 press conference pause it from 1:55 to
  2:40, since a trade opened between them would be closed at 2:25 (on 10/28/2026 six
  were). Most big reports come out at 8:30 AM, before the open, so they don't pause
  anything but can make the open jumpy.
- **Machine learning** knows whether each trade was on a big-news day, or within 30
  minutes of a release, so it can learn whether those trades do better or worse.
- **Backtests** use the saved calendar, so they pause exactly as the live bot did.

```sh
uv run spy0dte-events                  # this week's news, what each report means, and SPY's reaction
uv run spy0dte-events --all            # ...including low-impact events like Fed officials' speeches
uv run spy0dte-compare --no-news-pause # backtest without the pause, to see what it changes
```

`spy0dte-events` also measures how much SPY moved after each medium- or high-impact event
on recorded days: in the 15 minutes after a release during market hours, or in the first
30 minutes for releases before the open, compared with the same time on days without news.
The pause's timing and which impacts trigger it are settings in `RiskLimits`
(`src/spy0dte/risk.py`). The feed is unofficial; if it can't be reached, the bot carries
on with the events it saved earlier.

## News headlines

Besides the scheduled reports, the bot reads the news itself. The background service
collects market headlines from free news feeds (CNBC's top news, markets, and economy
feeds, Google News searches for "stock market" and "stock futures", and Investing.com)
every 5 minutes from 4 AM on weekdays, so the overnight and pre-market news is in before
the open, and every 30 minutes at other times. They're saved in
`data/headlines/YYYY-MM-DD.csv`.

Only headlines about the market as a whole count (stocks, the Fed, interest rates,
inflation, jobs, oil, tariffs...), not single-company news. Each is scored from -1
(bearish) to +1 (bullish) with a finance word list that knows, for example, that "oil
prices jump" and "yields surge" are bad for stocks while "inflation cools" is good. The
scores average into a **news mood**:

- the **pre-market mood**: headlines from the previous close (Friday's, on a Monday) up to
  the 9:30 open, and
- the **recent mood**: the last hour's headlines.

What the bot does with it:

- **A morning briefing.** When the paper trader starts, it logs the mood and the latest
  headlines, and sends a notification with the pre-market mood.
- **news-mood**, a day-trading strategy: if the pre-market headlines lean clearly one way
  and, between 9:45 and 10:30, SPY agrees (it's on that side of VWAP and the day's open),
  it trades that direction behind a trailing stop.
- **A mood filter** any strategy can use (`mood_filter`), to skip trades against the
  morning's news. Test it on every strategy with `spy0dte-compare --mood 0.3`.
- **Machine learning** gets three more facts per trade: whether the pre-market and recent
  moods leaned the trade's way, and how busy the news was.

```sh
uv run spy0dte-headlines              # the news mood now, and the latest scored headlines
uv run spy0dte-headlines --history    # each recorded day's pre-market mood vs. what SPY did
uv run spy0dte-compare --mood 0.3     # every strategy, with and without the mood filter
```

To keep backtests honest, a headline counts only from a minute after the bot saw it, not
from when it was published, so a backtest never knows news before the live bot did. That
means headlines only help on days the bot collected them live.

Be realistic about it: word-list scoring misses sarcasm and context ("stocks fall less
than feared"), and free feeds report news minutes after professional ones, by which time
SPY has often moved. Research finds that pessimistic news predicts small, short-lived
market moves (Tetlock, 2007), not dependable intraday signals. Whether the mood helps here
is for `--history`, `--mood`, and the machine learning to show.

## Before the open: the morning briefing

When the paper trader starts (about 9:20 AM), it reads how the market spent the night:

- **SPY after hours** (4-8 PM yesterday) and **pre-market** (from 4 AM), against
  yesterday's close
- **S&P 500 futures** (/ES), which trade nearly around the clock: their move since
  yesterday's 4 PM close is the market's overnight verdict
- **VIX and VIX1D** against yesterday's close: fear rising or falling
- the **headlines' mood** since the close, with the top headlines, and **today's economic
  calendar**

It combines them into an **overnight sentiment** from -1 (bearish) to +1 (bullish), logs
the briefing, sends a notification, and saves it in `data/briefings/`. Machine learning
sees the sentiment, the futures' overnight move, and the VIX change for every trade.
Building the briefing also refreshes the daily and 30-minute history files.

```sh
uv run spy0dte-briefing     # a briefing any time (it also refreshes the history files)
```

The bot doesn't need to run overnight for this: the futures and SPY's after-hours and
pre-market prices come from tastytrade's history in the morning, and headlines are
collected through the night whenever the Mac is awake (and the Google News searches cover
the last 24 hours anyway).

Earlier, from 7:00 to 9:10 AM, the service takes the same reading every 15 minutes (a
**pre-market snapshot**, in `data/briefings/early/`), so the app's game plan shows the
futures, SPY's pre-market, and the VIX before the bot starts. The snapshots are for you
only: trading and backtests use the briefing the paper trader makes at 9:20.

## Sudden moves and their reasons

During market hours, the paper trader watches for SPY moving at least 0.25% within 5
minutes. When it does, the bot fetches fresh headlines right away and lists possible
reasons: market headlines published from 15 minutes before the move, and any scheduled
economic release near it. It logs them, sends a notification, saves the move in
`data/moves/`, and looks again 5 minutes later, since free news feeds lag.

```sh
uv run spy0dte-moves                    # sharp moves on recorded days, with possible reasons
uv run spy0dte-moves --day 2026-09-28
```

Headlines only suggest a reason; a move with no matching headline may have had news the
free feeds didn't carry, or none at all (a big order, options hedging, a chart level). The
**shock-follow** and **shock-fade** strategies trade the difference: moves with news tend
to continue and moves without tend to reverse (Chan, 2003).

## Machine learning: learning from past trades

The strategies find setups; a machine-learning model can decide which of them to take.
Every entry is saved with 49 facts about that moment:

| Group | Facts |
|---|---|
| The chart | time of day, volatility (ATR), trend strength (EMAs), distance from VWAP, RSI, volume, candle strength, SPY's move today and over the last 5 candles |
| The trade | the stop's distance, the target versus the stop (risk to reward), call or put |
| The option | price, bid/ask spread, implied volatility, delta, theta (share of its price lost per hour to time decay), time value share, minutes to expiry |
| Volatility | VIX1D (the expected move today), VIX1D versus VIX, how much of today's expected move SPY has already made |
| Past trend | the gap from yesterday's close, yesterday's move, SPY versus its 5- and 20-day averages, where price sits in yesterday's range |
| News | big economic news today or in the last 30 minutes, the pre-market and last-hour headline moods, how busy the news is |
| Overnight | the morning briefing's overnight sentiment, the futures' overnight move, the VIX change |
| Option flows | today's put/call volume ratio, and the distance to the most-held strike near SPY |
| Calendar and regime | VIX1D against VIX9D, a Fed decision day, the turn of the month, monthly options expiration |
| Other markets and order flow | how far RSP (the average stock) and QQQ (big tech) have moved today, riskier bonds against Treasuries over the last half hour, and the share of SPY's last 15 minutes of volume traded the trade's way (from 9/30/2026) |
| The bigger picture | the 30-minute trend in the trade's direction, and the Choppiness Index |
| VIX during the day | VIX's move over the last 15 minutes the trade's way, and whether SPY and VIX moved the same way |

Directional facts are flipped for puts, so "with the trend" means the same for both.
Once each trade closes, its facts are labeled with its profit or loss after fees.

`uv run spy0dte-learn` replays every recorded day through all the strategies, pools their
trades, and trains a logistic regression to estimate each setup's chance of winning. The
filter takes a trade only when the expected profit (the chance of winning times that
strategy's typical win, plus the chance of losing times its typical loss) is positive. One
model learns from all strategies at once, so each benefits from the others' mistakes.

It's tested walk-forward: for each day, a model trained only on earlier days vets that
day's setups, and the strategies are re-run with it, exactly as it would have gone live.
The report compares every strategy with and without it, then lists what it learned in
plain English (for example, "More likely to lose with later in the day"). It refuses to
train until there are at least 200 trades over 5 days; with less, a model weighing 32
facts memorizes noise.

It all runs by itself:

1. **Collect.** Each night's scoring (the scoreboard) saves every strategy's trades with
   their facts at entry (`data/ml/records/`), so every strategy's trades on every recorded
   day are training data, at no extra cost.
2. **Train.** Once there are 200 trades over 5 days, the nightly update trains the model
   on everything and saves it (`data/models/trade_filter.pkl`).
3. **Prove it.** Each new day is tested walk-forward, once, with a model trained only on
   the days before it (`data/ml/walkforward/`). While the average trade loses, skipping
   any trades loses less, so "lost less with it" proves nothing. The test is whether it
   picks better than chance: each test day, what the trades it would take made, against
   what as many of that day's trades picked at random would have made on average.
4. **Shadow mode.** The paper trader asks the model about every live entry and saves its
   answer (`data/ml/shadow/`), but takes every trade, so its opinions can be judged
   against real results before it's trusted with anything.
5. **Use it.** You turn it on in the app (Machine learning, **On**); it then skips the
   entries it expects to lose, from the bot's next start. Turn it on only once the
   walk-forward test says it helps: over at least 10 test days, its picks beat random
   picks by more than luck would explain (judged by day, as the report card judges
   strategies). The page also says whether the trades it takes make money or only lose
   less.

Three more things keep it honest:

- **Each bet counts once.** Many strategies make the same trade: on the first days, 4,724
  trades were only about 1,977 separate bets. When it learns, the copies of a bet (the same
  option bought in the same minute) share one vote, so a trade copied by ten strategies
  isn't taken for ten confirmations.
- **Every version is counted.** Each version of its facts and model is a *recipe*. A new
  recipe is tested again from the start, its live record is kept apart, and every recipe
  tried raises the bar for calling it helpful, so trying versions until one looks good
  can't pass for a finding.
- **Its live opinions are checked.** Each night its opinions on the day's live entries are
  set against how those trades went (`uv run python -m spy0dte.opinions`): how often the
  trades it gave each chance really won, and its picks against as many at random. On
  October 16, after 10 live days, the first recipe's chances told nothing: the trades it
  gave a 7% chance won about as often (41%) as those it gave 89% (40%).
- **It has to earn its say.** From the third recipe (October 25, 2026): the second's
  chances told nothing over 15 test days either (trades it gave 10% won 37%, those it gave
  86% won 38%), and its picks did worse than chance. So now, before a model is used, it's
  fitted to all but its latest training days (the last 30%, at least 3) and checked on
  those: its chances have to forecast their wins better than the plain win rate, by more
  than luck, by day, as the search for an edge on the years is judged. Only then is it
  kept; otherwise it steps aside and takes every trade, so it can't do harm. It also looks
  at each trade's style (scalp, day trade, spread) rather than a column for every strategy,
  which on a couple of thousand separate bets it only memorized, and it chooses how hard to
  hold itself back on those held-out days too.

The app's **Machine learning** page shows where it is: days and trades collected, when it
will first train and be tested, the walk-forward test (every trade, the trades it would
take, and as many picked at random; then the strategies re-run with it, by strategy), how
its live opinions have held up, what it learned in plain English, the 49 facts it looks
at, and its opinion on each of the day's trades next to how the trade went.

```sh
uv run spy0dte-learn                   # the nightly update now, with a report
uv run spy0dte-paper --ml-shadow       # paper trade with its opinions saved (the service's way)
uv run spy0dte-paper --ml-filter       # paper trade with the model vetting each entry
```

## The app

**SPY Bot**, a dashboard for all of this in its own Mac window. Install it once:

```sh
uv run spy0dte-app --install    # puts "SPY Bot" in your Applications folder
```

Then open it like any app: Launchpad, Spotlight (Command-Space, "SPY Bot"), or the
Applications folder in your home folder; drag it to the Dock to keep it there. It runs this
folder's code, so it stays current as the bot changes. (`uv run spy0dte-app` opens it from
the terminal too, and `--browser` in a web browser.)

Smaller things worth knowing: under the plan's title, Today says what the app is waiting
for next and when ("the report card starts grading, after Wednesday's close"); a strategy's
own page names the strategies that make much the same trades, with the share in common; the
Data page's evening-run card shows its last runs as a row of dots; and the window always
asks the server for the newest copy of its own files, so after the code changes, reopening
the app is enough to see it.

**Swing trades** (under Strategies in the sidebar) is the swing rules' page: the swing
desk's paper trades at real recorded option prices (each rule's record, and every trade with
what it paid and got), the shares desk and the wider desk in shares, the seven rules over
SPY's years against holding as long at random, and how the estimate's option prices compare
with the recorded ones. Nothing on it trades.

**Performance** has a switch above its numbers, **Every day / This run**. Results from
before the trading code last changed aren't the same experiment, so *This run* counts only
the days since (the app knows them from the code's fingerprint, noted each morning). On the
**Strategies** scoreboard, a strategy that makes much the same trades as others says so
before its description: `≈ combo-vwap-ema` is another name for that idea, and `+4 like it`
is the one that stands for a group of five. The table fits the window at any size: as the
window narrows, the P&L bar, then the family, then the green days step aside, so the name
keeps its room. The foot of the sidebar says when the bot's code last changed and opens
What's new. And the app remembers your choices (the chart's studies, each page's switches)
from one opening to the next; it had been starting fresh every time.

The **Glossary** page defines every term the app uses (about ninety: midpoint, drawdown,
walk-forward, "promising"...), in plain words and as this bot means them: its fills, its
limits, its grades. Type in its search box to find one. Labels across the app that have an
entry (card titles, the tiles' names) show their meaning when you hover over them, and a
click opens the glossary at that term. The definitions live in
`src/spy0dte/app/glossary.py`.

The **Help** page ("What to do when…", Command-?) is the other half of every message the
bot sends. Each alert on your phone, each warning on the morning checklist, the email
GitHub sends when a check fails, the triangle in the menu bar: what it means, how soon it
matters, and the steps to take, in plain words. Type a word from the message you got to
find it. A checklist line that needs attention has a **What to do** link straight to its
entry. The entries live in `src/spy0dte/app/guide.py`, and a test reads every alert out of
the code and fails if one has no entry, so the page can't fall behind.

The **Messages** page keeps every notification the bot sends, to this Mac and to your
phone, the backup recorder's included: one swiped away on the phone is still here, with
the time it was sent. The ones that asked something of you are marked and link to their
Help entry; **Needed you** shows only those. They're kept in `data/messages/`, a file a
day, and go into the nightly safe copy with the rest.

**The week on a page.** On Performance, the week card's **On a page** button opens the
week as one sheet: the result, each trading day (its trades, what they made at the
midpoint, the spread and fees paid, the data's grade, whether this Mac recorded it all),
the strategies that made and lost the most, live against the backtest, the report card,
what changed in the bot's code, and where each line of the real-money bar stands.
**Print or save as PDF** opens the Mac's print window, where the PDF button at the bottom
left saves it as a file. The arrows step to earlier weeks.

**The tour.** A small panel that takes you through the app a page at a time, with a
sentence or two on what each is for: nine steps, about two minutes. It's offered once on
Today, and it's always on the Help page (**Take the tour**) and under Command-K. Escape
ends it.

For a glance without opening it, put the bot in the **menu bar**:

```sh
uv run spy0dte-menubar install    # there from now on, and after every login
```

At the top right of the screen it shows `SPY`, a mark for the bot's state (● running, ○ off,
▲ needs you), and, on a day with trades, the day's paper result so far (`SPY ● +$41`).
Click it for the same in words: the bot's state, the day's trades, the first thing on the
morning checklist that needs attention, the backup recorder, and **Open SPY Bot**. It reads
the same numbers as the app (`src/spy0dte/app/menubar.py`), every 30 seconds, and never
your login. **Quit** in its menu puts it away until you next open SPY Bot (or log in);
`uv run spy0dte-menubar uninstall` removes it for good.

- **The day's review**, on Today under the day's result: after the evening run, the day from
  every side, in plain words. It covers SPY's day and the straddle, the night before, what the
  morning said and what came, and the paper trades sorted every way (with the Greeks). Then live
  against the backtest, the strategies' own exits replayed like for like, a few hindsight checks,
  and the live days so far. Each part folds away. `uv run python -m spy0dte.day_review DAY --print`
  makes one by hand.
- **Today's game plan**, at the top of Today: before the open it's the day's plan, during
  the session a one-line summary (click **Show plan** for all of it), and after the close
  the next trading day's. It has:
  - **Ready to trade**: a check of everything the bot needs (the service, the tastytrade
    login from the pre-market snapshot, the strategies picked for the day, this week's
    news calendar, fresh headlines, whether the Mac is plugged in, and disk space), and,
    during the session, whether prices are still arriving.
  - **Overnight**: the futures, SPY's pre-market move, the VIX, whether VIX1D prices a
    calm or stressed day, the headlines' mood, and the latest scored headlines.
  - **Levels to watch**: a price ladder with SPY's place on it: yesterday's high, low, and
    close, the pre-market high and low, the pivots, the options market's expected move
    (estimated from VIX1D before the open, then the at-the-money straddle's price at 9:45,
    as the expected-move strategies measure it), and dealers' gamma flip and walls from
    9:20. The key ones are also drawn on the chart (**Studies → Key levels**); all are known
    by the open, except the straddle's expected move, set at 9:45.
  - **The day's calendar**: each release, what it is, and when the bot pauses around it;
    and calendar effects (Fed days, the end of a quarter, the turn of the month, monthly
    options expiration).
  - **Set to trade**: the strategies the bot will trade, their recent backtests, and the
    risk limits each trades under.
- **Today**: the day's P&L (with its curve through the day), trades, and win rate; SPY's
  1-, 5-, or 15-minute candles with volume, VWAP, and a marker at every paper fill; each
  strategy's result and every trade. Click a trade to **replay** it: what closing it at
  each moment would have made (after fees), its best and worst while open, what holding on
  would have made 5, 15 and 30 minutes later and until the close, the option's bid and ask
  (a spread's price to close), and SPY, from 5 minutes before the entry to 30 after the
  exit, all from the recorded quotes (`app/replay.py`). Step back a day
  at a time with the arrows, or pick any earlier day. **Studies** draws indicators on the
  chart (EMAs, VWAP bands, Bollinger Bands, Keltner and Donchian Channels, Supertrend,
  Parabolic SAR, Ichimoku, dealer gamma's flip and walls, the 30-minute trend, and swing
  highs and lows) or below it (RSI, MACD, Stochastic, ADX, CCI, on-balance volume, order
  flow, the Choppiness Index, the Fisher Transform), computed by the same code the
  strategies use,
  so the chart shows exactly what they saw. Before the open the chart shows the pre-market
  so far, and the price change is against the last close. **Open positions** lists what
  each strategy holds right now, valued at what closing it would get (the bid for an
  option held, the ask to buy back one sold).
- **Performance**: the paper trading record, as a trading journal: net P&L, win rate,
  profit factor (dollars won per dollar lost), worst drawdown, per-trade average, Sharpe
  ratio, the equity curve, a calendar of each day's P&L, and P&L by time of day, how
  long trades were held, weekday, calls vs puts, and strategy, plus the recent trades,
  and where the money goes (the trades at the midpoint, the spread, and fees). For every
  strategy or one, over every day or only the run since the trading code last changed.
- **Strategies**: what's trading next and the scoreboard of every strategy, with a
  one-line description of each (sortable, filtered by style or by typing). Check
  strategies to trade them by hand from the next start, **Trade every strategy** (each in
  its own paper account, including ones added later), or go back to the automatic picks.
  Click one to open its page.
- **Machine learning**: the model's progress, its walk-forward test, what it learned, and
  its opinion on each of the day's trades; switch it between shadow mode and on. See
  [Machine learning](#machine-learning-learning-from-past-trades).
- **Build your own** (New strategy, on the Strategies page): pick which indicators must
  all agree to enter, the candle size, calls only, puts only, or both, the hours, the
  VIX regime, and the exits (reward : risk target, stop size, longest hold, trailing
  stop), backtest it on every recorded day, and save it. See
  [Your own strategies](#your-own-strategies).
- **A strategy's page**: what it does, its scoreboard numbers, its settings, its
  day-by-day results, a "Trading next" switch, and the
  **backtest lab**: rerun it over every recorded day with a different risk profile,
  trailing stop, hours, VIX regime, debit spreads, or midpoint entries, and see the net
  P&L, win rate, reward to risk, worst drawdown, the P&L curve, and every trade. The
  previous run's result stays on screen to compare.
- **Conditions**: when trades have worked, by every fact at entry (see Conditions below).
- **Exit lab**: for every strategy that buys options, how its entries would have done
  with other exits: 840 combinations of target (reward : risk from 0.5 : 1 to 5 : 1, or
  none), stop size (half to twice its own), longest hold (5 minutes to all day), and
  trailing stop. A heatmap of target against stop, P&L by how long trades were held, how
  far each entry went for and against it, when it reached its best price, and the best
  exits, each with a **Test** button that runs a full backtest with it. See
  [The exit lab](#the-exit-lab).
- **News**: the morning briefing, the week's economic calendar, the day's sharp moves and
  their possible reasons, and the latest market headlines with their scores.
- **Data & service**: whether the background service is running (with buttons to stop it
  for the day or let it resume), what's been recorded today, each day's data quality, the
  backup recorder and the safe copy, disk space, and the day's log. Its **Track record**
  is the last 30 trading days at a glance, a mark a day on four counts: did this Mac record
  the market from open to close, did the backup recorder, did the evening run finish, and
  how the day's data was graded. A circle is all there, a triangle part missing, a square
  missing or failed; point at a mark for what happened.

The sidebar shows whether the market is open (and how long until it opens or closes) and
whether the bot is running. It knows the market's holidays (`src/spy0dte/holidays.py`, by
the exchange's standing rules), so on Thanksgiving it says so and when the market next
opens, and the plan shown is the next trading day's. It refreshes every 15 seconds and follows the Mac's light or
dark mode. Keyboard: Command-K goes to anything (a page, a strategy, its exit lab, or
a command, by typing part of its name), Command-1 to 8 switch views, Command-R refreshes, Command-[ and
Command-] (or the arrow keys) step through days, and Command-F filters strategies; the
Go menu lists them; Command-9 opens the Glossary, Command-0 What's new, and Command-? Help.
Command-K also finds a glossary term by its name or another name for it (type "drawdown"),
and a Help entry by a word of it (type "battery"). The long pages
have a **Jump to** list in their header, made from their cards' titles. The window
remembers its size and place. Closing it never affects
trading. Under the hood, a small local server (`src/spy0dte/app/server.py`,
reachable only from this Mac, and answering only when asked for by this Mac's own name)
serves the data and the page at the app's own address (port 48620), and pywebview shows it
in a window; buttons that change something only work from the app's own page. Charts use
TradingView's Lightweight Charts (Apache 2.0).

The window is the Mac's own built-in browser engine (WebKit), which on macOS 12 is a few
years older than Chrome or a current Safari: it quietly ignores newer styling and lays a
few things out its own way, so a page that looks right in a browser can be off in the app.
After changing the app's page, check it in that engine:

```sh
uv run spy0dte-app --check                 # every page, at the window's usual and smallest size
uv run spy0dte-app --check --only Today    # only the pages so named in the sidebar
```

It opens no window and captures nothing of the screen. It lists anything wider than its
page or its card, any title that takes two lines, every rule of the stylesheet that engine
doesn't understand, and every script error or failed request (`src/spy0dte/app/check.py`).
Charts aren't drawn in a page that's never shown, so it checks how pages are laid out and
whether their scripts run, not how the charts look.

## Your own strategies

The app's strategy builder makes strategies without code. Each is a confluence strategy
(see Confluence above): it enters the moment all the indicators you chose start agreeing,
with its stop past the latest swing, and exits at your reward : risk target, time limit,
or trailing stop. Filters: 1-, 3-, or 5-minute candles, calls only or puts only, the hours
(`HOURS`), and the VIX regime (`REGIMES`). Held more than an hour, it counts as a day
trade.

They're saved in `data/custom/strategies.json` (`src/spy0dte/custom.py`), named `my-...`,
and run like the built-in ones: scored every night, in the exit lab, pickable, and paper
traded when picked. Changing one rescores the recorded days. The natural way to use it:
find entries and exits that hold up (the scoreboard, the exit lab's walk-forward check),
combine them, backtest, and let the scoreboard judge the result on days that come after.

## The exit lab

How far to set the target, how tight the stop, how long to hold, and whether to trail
the stop often decide whether a strategy makes money, separately from its entries. The
exit lab (`src/spy0dte/research.py`, the app's Exit lab page) tests them on every recorded
day, after each close:

1. **Signals**: each day is replayed through each strategy that buys options, without
   trading, noting every entry it would have made (when the news pause and cutoffs
   allow).
2. **Exits**: for each entry, it buys the option the bot would have (at the ask, a
   quarter second later) and follows SPY's quotes, selling at the bid when each exit
   rule says: 7 targets x 5 stop sizes x 6 longest holds x 4 trailing stops, 840 in all,
   plus the strategy's own. Fees as in backtests. Entries are taken one at a time, so a
   longer hold misses the signals that come during it.

Targets are reward : risk ratios against the stop actually used: a 2 : 1 target with a
half-size stop is as far as the strategy's own stop distance.

It's an estimate, checked against full backtests: trade counts matched for 82 of 86
strategies and total P&L was within about 5% (slightly worse). It doesn't know a
strategy's own stop management (Supertrend and Donchian trail their stops along their
indicators) or option-price exits. A promising exit is worth confirming with **Test**,
which runs the full backtest with `fixed_target_r` (reward : risk), `stop_scale`,
`max_hold`, and `trail_r`, all shared settings.

With 840 exits to choose from, one will always look good by luck. The **walk-forward**
check guards against that: each day, it uses the exit that did best on the days before
it, and compares what that made with the strategies' own exits. Trust a pattern once it
holds for about 20 days and in that check.

```sh
uv run spy0dte-research            # research the finished days not done yet (the service does it nightly)
uv run spy0dte-research --redo     # all of them again
```

### Targets, trailing stops and time limits over the years

The recorded days are few weeks, too few trades a strategy to say which reward : risk suits
it, when a trailing stop helps, or how long to hold. So each night the evening run also asks
the years of minute candles (`src/spy0dte/reward_risk.py`, `uv run python -m
spy0dte.reward_risk`): every entry the candle test found for each strategy since 2023 is
followed again to a small family of exits fixed before looking:

- a target 1, 1.5, 2 or 3 times the risk away, or none, each with no trailing stop, one 1R
  behind SPY's best price since the entry, and one 1.5R behind (the day trades' own), at the
  strategy's own stop and time limit;
- a time limit of 30 minutes, an hour, two hours, or none (all day, to the 3:45 PM
  flatten), at its own target or none, and no target at its own time limit, with its own
  stop and trailing stop. (Added the same day, after the exit lab's recorded days had held
  "no target, all day" among their best.)

Its own exits are followed beside them. Entries are taken one at a time, the stop before the
target within a candle, as the candle test does.

Each trade is priced as the 0DTE option nearest SPY by Black and Scholes, so the time decay
a long hold pays counts. Its volatility is VIX1D's open times what real at-the-money 0DTE
options were priced at, against it, at that time of day on the recorded days: they cheapen
from about 0.9 of VIX1D at 9:45 to about 0.75 in the early afternoon, then grow dear into
the close (1.3 by 3:45), so one figure for the whole day would charge a long hold the wrong
decay. Checked against the recorded days' real trades, the estimate of the strategies' own
exits came to −$1.52 a scalp trade against −$1.55 real, and −$7.04 a day trade against
−$4.58 real (185 trades, within their noise).

It's judged as everything else here: choosing each strategy's exit from the months before
only, then trading it (does choosing exits work on days they weren't chosen from?), and,
since fewer trades lose less while the average trade loses, that choice set against as many
of the strategy's own trades too; trailing stops against none at the same targets, and each
time limit against the strategy's own exits, by style and by family, each set against as
many trades without it as it took, with the bar raised for every comparison; and the best exit over all the years shown for each strategy but
marked as hindsight. Beside it, the same exits at real option prices on the recorded days,
where the exit lab's grid has them. The Exit lab page's **Targets, trailing stops and time
limits over the years** card shows it.

On October 25, 2026, over 948 days and about 219,000 trades: no exit turns these entries
profitable.

- **Targets:** for the scalps the target barely mattered (about −$3 a trade from 1:1 to
  none). For the day trades, no target at their own time limit came out best (+$0.44 a
  trade against −$1.03 as they are), within luck strategy by strategy.
- **Trailing stops:** a tight 1R one helped the scalps a little (about +$0.25 a trade),
  beyond luck, most for the quick reversal kinds (mean reversion and the oscillators, where
  a 1.5R one helped beyond luck too). For the day trades neither made a clear difference.
- **Time limits:** the scalps lost much less a trade held all day with no target (−$2.32
  against −$2.99), but the days swing so widely that it's within luck, by style and by
  strategy; most scalps' best exit over the years was that one. For the day trades, whose
  own limit is the whole day, shorter ones did no better.
- **Choosing each strategy's exits from its past** beat their own exits by about $269 a day
  across the 82 strategies, beyond luck, in every year; with 27% fewer trades, and still
  beyond luck against as many of their own trades. But the chosen exits lost too (about
  −$2.20 a trade against −$2.77): it loses less, it doesn't make money.

On October 26 the trailing stops and time limits began to be judged trade for trade too, as
the choosing already was: a day's total alone had called holding the scalps all day $328 a
day better than their own exits, when trade for trade it was 68 cents (−$2.21 against
−$2.89), within luck. Judged that way the scalps' 1.5R trailing stop helps beyond luck as
the 1R one does (each about 10 to 20 cents a trade). The evening run's sentence now says
what both ways lose, so "beat its own exits" can't be read as making money.

#### Trading the choice: exits chosen from each strategy's past

On October 27, 2026 the owner asked for the strategies' reward : risk and trailing stops to
keep being changed until the losing ones win. Changing them by looking at the results is how
a backtest fools its maker: of the 82 strategies the minute history can follow, 9 made money
over the years with their own exits, 23 would with each one's best exit picked in hindsight,
and 14 with exits picked only from the days before, the way they'd really have to be picked,
none of them by more than luck could explain.
So the bot does the last of those, the one tested over the years first (`src/spy0dte/exits.py`):
every 21 trading days the evening run picks each strategy's best of the 24 exits over all the
days before, and from the next day it trades them, live and in every backtest of that day.
Over the years that lost about 40% less than the strategies' own exits (−$345 a day across
them, against −$611), beyond luck, and it made none of them a winner beyond luck. On October
28, 42 of the 65 scalps it can follow trade with no target, held until their stop or the
3:45 PM flatten, and 7 more with no target for up to two hours, so they trade less and pay
their costs less often.

Left with their own exits: the credit spreads, the strategies built in the app,
vwap-pullback (the baseline the others are measured against, kept unchanged), and the five
that move their own stops as a trade goes (supertrend, donchian-breakout, psar-flip,
noise-area, vwap-trend-day), since the minute history follows only the shared trailing stop.
A strategy's page shows the exits it trades, and its own results there and with its own
exits. The choices are kept in `data/exits/`, each from the first day it traded, never
changed once that day began.

#### Every strategy a day trade, exiting on its reward : risk (from November 9, 2026)

On November 6, 2026 the owner asked to focus less on scalping and more on day trading, and the
next day not on how long a trade is held but on reaching its exit by reward : risk. From
November 9 every strategy keeps its entry signals and trades as a day trade with three ways out
and no others: its own stop (1R), a target at a multiple of that, or the 3:45 PM flatten. No
time limit, no trailing stop. The common ratios are 1:1, 1.5:1, 2:1 and 3:1 (to break even
before costs they need to win 50%, 40%, 33% and 25% of trades); each strategy the minute history
can follow trades the one of those, or no target, that did best on its own past days, chosen
walk-forward every 21 trading days (`reward_risk.CHOSEN_AMONG`, the walk choosing the same way
over the years). The others trade 2:1 (`exits.RR_FALLBACK`), fixed before looking; those that
move their own stops keep doing so, under the target. Left as they were: the credit spreads
and vwap-pullback, the baseline. Research looks for day trades too: same-day SPY options held
for hours.

On the minute history (2023 to November 4, 2026), before this was chosen: the 18 day-trade
strategies, stop at 1R and held to the close, lost $2.11 a trade at 1:1, $2.39 at 1.5:1, $1.94
at 2:1 and $1.43 at 3:1, and made $0.73 with no target (their own exits: −$0.98). The scalps,
closed by their own 10 to 45 minutes, lost about $2.84 a trade whatever the ratio: the clock
ended most trades before either the stop or the target.

## Setup

You need [uv](https://docs.astral.sh/uv/), which installs Python and this project's
packages:

```sh
cd ~/Projects/spy-0dte-bot
uv sync          # creates .venv with Python 3.12 and every package this project needs
uv run pytest    # runs the tests
```

In VS Code, use **File → Open Folder…** and pick this folder. Install the recommended
extensions when VS Code offers them. Tests then appear under the beaker icon in the sidebar.

The tests also run by themselves on GitHub every time code is pushed
(`.github/workflows/tests.yml`): on a Linux machine of GitHub's, from a clean copy of the
repository, it installs exactly what `uv.lock` says and runs the formatting check, the
lint, and every test. On github.com each commit then shows a green tick or a red cross
(click it for the details, or see the repository's **Actions** tab), and GitHub emails you
if a push fails. Nothing private is involved: `data/` and `.env` aren't in the repository,
and the tests don't need them.

### tastytrade login

The bot signs in to tastytrade with OAuth. On my.tastytrade.com, go to
**Manage → My Profile → API → OAuth Applications**, create an application, and create a
grant for it. Copy `.env.example` to `.env` and paste in the client secret and refresh
token. `.env` stays out of git; never share its contents or paste them into a chat.

## Choosing strategies: the scoreboard and the picker

With dozens of strategies, a few will look good on any given week by luck. The picker
chooses which to paper trade from how they've actually been doing, and tests itself
honestly:

- **The scoreboard.** After each close, every strategy is backtested on the day just
  recorded, and the results are saved in `data/scoreboard/`, so each day is computed once
  (and again only if the bot's code changes).
- **Recent winners.** Rank the strategies by net P&L over the last 10 recorded days, keep
  those with at least 3 trades and a positive total, and take the top 3. Until there are 5
  days of results, or if nothing made money, it runs **vwap-trend**.
- **Similar days.** Describe each day by what its morning briefing knew (the futures'
  overnight move, SPY's pre-market gap, VIX1D, VIX1D against VIX9D, the overnight
  sentiment, and whether big economic news is due), find the 7 past days most like today,
  and take the 3 strategies that did best on those: iron condors on calm days, breakouts
  on wild ones, if that's how it plays out. It needs 10 past days with a briefing.
- **The walk-forward test.** For each past day, each method's picks are made from the days
  before it only, then compared with running every strategy and with vwap-trend alone.
  Similar days replaces recent winners only after beating it over at least 10 test days;
  then the paper trader redoes the pick each morning once the briefing is in.

The background service does all of this by itself: after the close it scores the day, picks
the next day's strategies (saved in `data/picks.json`), and sends a notification; the next
morning it paper trades those picks, each in its own simulated account with its own fills
in `data/paper/<strategy>/`.

```sh
uv run spy0dte-scoreboard    # every strategy's results, day by day and in total
uv run spy0dte-pick          # the walk-forward test, and the picks for the next day
uv run spy0dte-report-card   # every strategy's grade, and the check on skipping losers
uv run spy0dte-paper --strategy orb-5 calm-condor # paper trade chosen strategies by hand
```

### Live against the backtest

Everything above judges strategies by backtests, so the backtests must be honest. Each
night, for a day the paper trader ran the same trading code as the backtest (it notes its
code's fingerprint when it starts), each strategy's live paper trades are matched one to
one with the backtest's trades opened within two minutes of them, and the day is saved in
`data/reconcile/`. The Performance page's **Live against the backtest** card (and
`uv run spy0dte-reconcile`) shows live against backtest for each strategy, the trades found
in only one of them, and flags any strategy doing at least $25 worse live over 3 or more
days: something the backtest doesn't capture (the live bot's delays, a restart, a data gap)
is costing it, so its backtest results are too rosy by that much. A day the live bot's
candles came late isn't compared (see the data-quality check), since its trades decided on
prices the backtest never saw.

### One account

Every strategy paper trades in its own account, so their results add up to more than one
real account could trade: at 9:55 on 9/30 a dozen strategies bought the same call. The
Performance page's **One account** card (and `uv run spy0dte-portfolio`) replays the
strategies' backtested trades through a single account: taken in the order they open, each
option only once, at most 1, 2, or 4 positions at a time, and nothing more once the day's
closed trades have lost $200. It follows every strategy, every one but the report card's
losers, or the picker's automatic picks, each chosen for a day from the days before it only.
That's the number to judge before ever trading real money.

### The weekly review

Each night after the scoring, the service writes up the week so far, and after Friday's
close it sends it as a notification. The Performance page's **The week** card (and `uv run
spy0dte-weekly`) shows it, with arrows to earlier weeks: the weekdays recorded and anything
missing from them, the week's paper trading with its best and worst strategies, the one
account's result, report-card grades that changed, Conditions findings that are new, live
against the backtest, the warnings the service sent, and machine learning's progress.

### Conditions: when trades have worked

The **Conditions** page (and `uv run spy0dte-conditions`, with `--strategy NAME` or
`--style day`) takes every backtested trade with the facts at its entry and groups the
trades by each: the time of day, the 30-minute trend, choppiness, the EMAs, VWAP, RSI,
volume, SPY's move so far and the expected move used, economic news and the headlines, the
overnight futures and the gap, VIX, the average stock, big tech, the bond market, order flow,
calls or puts, the weekday and the calendar, the option's price and spread, and the target
against the stop. Each group is compared with the other trades on the same days (so a good
day doesn't flatter one group), judged by days rather than trades, allowing for luck across
every comparison at once, and a finding must point the same way in the earlier and the later
half of the days. A finding is a lead: its card names the backtest that tests it as a
filter (for example `spy0dte-compare --htf`).

### Where the money goes: trading costs

Each night every finished day's paper fills are set against the option's recorded quote
at that moment (`src/spy0dte/costs.py`, `uv run spy0dte-costs`), splitting each
strategy's result three ways: what its trades made at the **midpoint** between bid and ask
(the idea itself, before any cost), what crossing the **spread** cost (buying at the ask,
selling at the bid), and the **fees**. A strategy green at the midpoint but red after costs
has an edge too small to pay for trading it; one red at the midpoint has none to speak of.
It only measures the fills, never changes how they're priced, and doubles as a check that
every simulated fill matched the recorded quote. The Performance page's **Where the money
goes** card shows it, for every strategy or the one chosen.

Costs are much the same for every trade (about $2.36), so they weigh most where a trade
moves least. The card therefore also shows a trade's averages two ways, building up night by
night: **by the option's price** going in (under $1, $1 to $2, $2 to $4, over $4, and
spreads apart), and **by the time it was held**. "Costs take" sets the spread and fees
against how far a trade's result at the midpoint was from zero. The two tables aren't the
same kind of evidence: an option's price is known going in, so it's a setting that can be
tested (`spy0dte-compare --strike 1`, or the strike in the backtest lab); how long a trade
was held is a result, not a choice, since a trade stopped out within a minute is a loser by
definition. That table describes; exits are tested in the exit lab.

**By the Greeks** (from October 27, 2026): each trade's result at the midpoint is split
further, minute by minute from its option's and SPY's recorded prices, into what SPY's move
the trade's way made at the option's delta (**direction**), what the option's curve added on
bigger moves (**gamma**), what time took (**theta**, time decay), and what changes in the
option's implied volatility did (**vega**); the parts add up to the result at the midpoint,
and the spread and fees take it to the net. Over the paper trades to then, a trade:

| | Scalps | Day trades | Spreads |
|---|---:|---:|---:|
| Direction (delta) | +$1.37 | +$1.91 | −$2.63 |
| Size of the moves (gamma) | +$1.79 | +$14.56 | −$8.88 |
| Time decay (theta) | −$1.64 | −$18.03 | +$8.16 |
| Volatility (vega) | −$0.26 | +$3.85 | +$1.07 |
| At the midpoint | +$1.25 | +$2.23 | −$2.23 |
| Spread and fees | −$2.25 | −$2.28 | −$7.10 |
| Net | −$1.00 | −$0.05 | −$9.32 |

What time takes from a bought option, the size of SPY's moves about pays back (and what a
spread's sold options earn from time, the moves take back): the options are priced about
fairly. What's left is the direction, which these weeks came out ahead (over the years of
minutes it's about zero), and the costs, which are more.

**What another broker would charge** (December 23, 2026, docs/BROKER-FEES.md). tastytrade's fees come
to $1.24 a round trip. In the replay of January 2023 to November 13, 2026, that's about half of what the
option buyers' average trade lost at their own exits ($2.60), and all of it at the exits they trade now
($0.98), which were chosen partly from those same days. At a broker with no commission (Alpaca, about
$0.08 a round trip) the same trades would have lost $1.44, or about broken even (+$0.18, nothing you
could tell from luck). At Interactive Brokers, whose smallest charge is $1 an order, they'd have lost
$3.45 or $1.83. So cheaper fees aren't an edge, but they're the largest saving found here, if the other
broker fills orders as well. Paper trades go on paying tastytrade's fees, the harder test.

### Cheaper ways to trade the day trades

Two ways to pay less were tried by hand on the recorded days (October 17 and 25, 2026):
buying at the **midpoint** between bid and ask instead of at the ask (a limit order that
fills only if a seller comes down to it, so some entries are missed, often the winners),
and buying the option **one strike in the money** (it costs more, but moves more with SPY
against the same fees). Both came out ahead, both within luck, and the second's hint went
the other way on the days after it was first seen. So rather than look again by hand, the
evening run re-tests both every night (`src/spy0dte/cost_ideas.py`, `uv run python -m
spy0dte.cost_ideas`): the day trades backtested each way on every scored day, set against
the scoreboard's own result for them that day, paired by day. The rule that judges them was
fixed before the days it judges: once 40 days are in, a way **helps** only if even the
cautious end of its average day's difference is a gain, allowing for both ways tried, and
**hurts** if even the optimistic end is a loss. Days from October 26, 2026, which no one had
seen when the ideas were chosen, are reported apart. The Performance page's **Cheaper ways
to trade the day trades** card shows where they stand.

Switching a way on is your call, and on October 29, 2026 you made it ahead of the verdict
for buying at the midpoint: the first evening it's judged (40 days in), if it helps, the day
trades buy at the midpoint from the next trading day, live and in every backtest of those
days; if not, it stays off. It's judged that once only, since a verdict looked at again every
evening would say "helps" by luck sooner or later. A "SPY bot: cheaper fills" message says
which. One strike in the money stays a measurement.

### The report card

When trading every strategy, the question is which ones are earning their place. The
report card (`src/spy0dte/report_card.py`, on the Strategies page and nightly after the
picks) grades each from its scoreboard days, carefully:

- **By days, not trades.** Trades on the same day win or lose together, so counting trades
  overstates what's known. Each strategy's sample is its P&L on every scored day (a day
  without trades counts as $0), and its average day comes with a range: how far the true
  average could be from the one seen, given how much its days vary and how few there are.
- **Losing**: even the optimistic end of the range is a loss. **Promising**: even the
  cautious end is a gain after allowing for how many strategies are graded (with 124
  strategies, about 6 would pass an ordinary test by luck). **Unclear**: in between.
  **Too early**: under 20 trades or 8 days.
- **Skipping the losers** (Auto, On, or Off on the Strategies page; Auto by default): the
  strategies graded losing are left out when trading every strategy. On Auto that happens
  only once a walk-forward check has earned it: each past day is graded from the days
  before it only. While most strategies lose, skipping any of them saves money, so the
  check is whether the ones graded losing went on to do worse than the other graded
  strategies (what skipping as many of those at random would have saved), by more than
  luck would explain, over at least 10 test days with something to skip.
  Skipped strategies are still backtested and graded every night, so one that improves
  comes back.

### How many separate ideas? The overlap map

Over a hundred strategies trade, but many read the same candles the same way and end up in
the same trade: in the first week, 1,360 backtested trades were only 553 different ones,
and 21 strategies once bought the same option in the same minute. Each near-copy is one
more thing tried, which raises the bar every strategy has to clear to stand out from luck,
without adding a new idea. So each night every strategy's backtested trades are set against
every other's (`src/spy0dte/overlap.py`, `uv run spy0dte-overlap`):

- Two trades are the same trade when they face the same way on the same day (both calls,
  both puts, or the same kind of spread) and are held together for at least half of the
  shorter one.
- Two strategies are as alike as the share of their trades that had such a counterpart in
  the other.
- Strategies that share at least half their trades on average form a group: one idea under
  several names. The member that stands for a group is the one most like the rest, chosen
  without looking at what any of them made (picking a group's best performer would be
  picking by luck).

The Strategies page's **How many separate ideas?** card shows the count and, on demand, the
groups. It only measures: nothing is pruned and no grade changes. When the list is next
gone through, there's little point keeping more than one of a group.

### More days from minute candles: testing entries

A strategy trades about three times a day, so a few weeks of recordings say little about
any one of them. But whether its *entries* are right about where SPY goes next doesn't
need option prices: it needs SPY's candles, and tastytrade's feed gives those by the
minute for free: 8,000 candles a request, about 21 trading days back (5-minute candles
reach 3 months; years of minutes would take another source, such as a free Alpaca
account). Saved every night, they add up. So each night (`src/spy0dte/history.py`, and
`uv run spy0dte-history`):

1. **Fetch.** SPY's minute candles (and VIX, VIX1D, VIX9D) not saved yet go into
   `data/history/`: the first time as far back as the feed keeps them, then each new day.
2. **Replay.** Each of those days is replayed, without trading, through every strategy that
   decides from candles alone (about 100 of them). Each entry is followed, a minute at a
   time, to the strategy's own exit: its target, its stop (first, when a candle holds
   both), its time limit, or the 3:45 PM flatten; one trade at a time, as the bot trades.
3. **Grade.** What SPY did for each strategy's entries is turned into an estimate of the
   option's result (its delta times SPY's move its way, less the costs) and graded as the
   report card grades: by day, with a range, allowing for how many strategies are tried.

An entry has to be right by about 7 cents of SPY on average just to pay for itself:
$2.24 of spread and fees at a delta of 0.5 (4.5 cents), plus what candles can't see.

**What candles can't see, and how it's kept honest:**

- Strategies that sell spreads, or read option prices, option flows, other markets, order
  flow, or headlines, are left out. So is any strategy whose entries on a recorded day
  differ when replayed from the bot's own candles alone (on the first recorded days those
  reproduced 1,855 of 1,860 real entries; the one strategy that differed is left out).
- The feed's saved candles are revised a little after the fact (late trades), so a few
  entries move: they reproduced 98.7% of the real entries on those days.
- Which entries' limit orders would have filled. The ones that don't are mostly the ones
  SPY ran away with: on the first recorded days, the entries that didn't fill went 11.5
  cents the trade's way on average, and the ones that did went 6.2 cents against it.
- Each option's own pricing: its spread at that moment, and time decay against the move.
  The longer a trade is held, the rougher the estimate: for the day trades, held an hour
  or more, treat it as a first look.
- Another source's candles aren't quite the bot's. Alpaca (below) counts every exchange's
  trades and tastytrade's feed about half of them, so the volume differs minute by minute,
  and a price is a cent off here and there. On the 20 days both cover, the two gave the
  same average result (−$3.04 a trade from each, before the correction below), but only
  about 4 entries in 5 came in the same minute. So each strategy's row says how alike its
  entries are on the days that have both (**Alike**), and one with under half in common
  is marked: its result is about a near relative of the strategy, not quite the one the
  bot trades. At the first count that was the six that lean hardest on volume.

On the recorded days both are known, so the estimate is set beside the exit lab's result
from real option quotes there, and what it overstates per trade is taken off every
trade's estimate (about $1.30 on the first days; the two moved together, correlation 0.7
from Alpaca's candles and 0.9 from the bot's own feed's). It's still an estimate: it can
rule entries out, but a strategy graded promising here has earned a closer look with real
option data, not real money.

The Strategies page shows each strategy's result beside its report-card grade (the
**Candles** column; hover for the numbers, each year's average day, and how alike the
entries are; an outlined grade is a near relative's), and a line under the report card
sums it up. `uv run spy0dte-history --all` prints every row, and the ones not graded
losing year by year: an edge that's real shows in most years, not one.

**Years instead of weeks, still free: Alpaca.** A paper-trading account at
[alpaca.markets](https://alpaca.markets) needs only an email address (no money, no ID),
and gives SPY's minute candles from every exchange back to 2016: all but the latest 15
minutes. To set it up, once:

1. Sign up at <https://app.alpaca.markets/signup> and confirm your email. If it offers to
   open a live account, skip that: the paper account is all this needs.
2. In Alpaca's dashboard, make sure the account switcher (top left) says **Paper**, find
   **API Keys** on the right of the home page, and click **Generate New Keys**. Leave the
   page open: it shows the secret only once.
3. In Terminal, in the bot's folder, run `uv run spy0dte-history --alpaca-keys`. Paste the
   key ID, then the secret (it stays hidden as you paste). It tries them on a few candles
   and, if they work, saves them in `.env` (as `APCA_API_KEY_ID` and
   `APCA_API_SECRET_KEY`).

From then on the nightly run also fetches from Alpaca: the first time everything since
January 2023 (when SPY's options had begun expiring every day), then each new day. Its
candles go in `data/history/alpaca/` (not in the safe copy: they can be fetched again),
and a day is replayed from them when it has them, else from tastytrade's, else from the
bot's own recording. Before taking them, the bot checks that Alpaca's candles of a day
tastytrade also gave are stamped alike, minute for minute: a minute's shift would show
the strategies each candle early. The keys can't move money: they belong to a paper
account, and the bot only reads past prices with them. Days before the bot's own calendar
have no news pauses, and none of the VIX family's levels, so the few strategies that read
those are tested only on the days that have them. The half days (the day after
Thanksgiving, Christmas Eve, July 3) count in the daily history but aren't tested.

**What the first run over the years found (October 2, 2026).** 932 days, January 2023 to
October 1, 2026; 291,234 entries followed. On average SPY went the trade's way by −0.1
cents: as a group the entries are a coin flip, and a coin flip loses its costs. Of the
102 strategies, 83 graded losing, 15 unclear, 4 too early, and none promising.

- The scalps (87 of them, held 8 minutes on average) averaged −0.2 cents, and within a
  cent of nothing in each of the four years. What the first recorded days showed wasn't
  bad luck, and no change of exits rescues an entry that's right half the time.
- The day trades (15, held about 80 minutes) averaged +4.4 cents, longs and shorts alike
  once the market's own drift is taken out; by year +6, +9, +3, then −4 cents in 2026. A
  lean the right way in three years of four, still short of the 7 cents an option needs.
  The best of them, `donchian-breakout`, went +14.6 cents a trade over 1,096 trades and
  was ahead in each of the four years, but its range still runs from −$11 to +$12 a day:
  it can't yet be told from luck.
- Not tested, because candles can't: the strategies that sell spreads, and the ones that
  read option flows, other markets, order flow, or headlines.

#### Years none of them was built on: 2016 to 2022

Every strategy was built, tuned or kept by looking at some days, and a strategy can look
good on the days it was chosen on by luck alone. On days nobody looked at, luck shows as
luck. Alpaca's free minutes go back to 2016, and nothing was built from the seven years
before 2023, so `src/spy0dte/fresh_years.py` (`uv run spy0dte-fresh-years`) gives those
years the same test, unchanged: 1,762 days fetched into `data/history/fresh/` (apart from
the nightly test, and not in the safe copy), 1,743 of them whole enough to test. The VIX
family isn't on Alpaca, so the one strategy that reads it during the day sits them out.

The rule was written down on October 28, 2026, before any of those days was tested. A
strategy holds up only if the report card grades it promising there (the four leads named
beforehand, the trend followers ahead over 2023 on, each as one of 8; every strategy as
one of twice as many as there are), its average day was a gain in at least 5 of the 7
years, and it was ahead over 2023 on too.

**What it found (October 28, 2026): none holds up.** Of 81 strategies, 67 graded losing,
11 unclear, 3 too early. The scalps lost about their costs in every year again: SPY went
their way by a cent or two at most, against the 4.5 cents an option needs. Only the trend
followers knew where SPY was going (`noise-area` +9.7 cents a trade, `donchian-breakout`
+6.5, `gap-and-go` +25 on fewer trades), and only in trending years: both leads made $8 to
$12 a day in 2018 and 2022 and lost in the calm years (2017, 2019) and the whipsaw of 2020.
As options, that's a gain in 2 or 3 of the 7 years.

A look afterwards, not part of the test: the trend followers' moves are bigger than SPY's
own costs. SPY's bid-ask on the recorded days averages 2.2 cents, with no fees and no time
decay, against the option's 4.5 cents a trade at a delta of 0.5. In 100 shares,
`noise-area` would have made +$7.34 a day over the seven years (a gain in 5 of them) and
+$5.43 a day since 2023; `donchian-breakout` +$4.92 and +$15.04. Since that was worked out
after seeing the moves, it's a lead for a forward record, not a result. The years are a
holdout: nothing is tuned on them, and a strategy changed after seeing its result there is
judged on the days after.

### Do past winners keep winning?

The bot can choose each day's strategies from how they've been doing: the 3 that made the
most over the last 10 recorded days, among those that made money (`picker.py`). Whether
that works is more than a few recorded weeks can say, and the minute history has years.
So each night (`src/spy0dte/winners.py`, and `uv run spy0dte-winners`) the picker's own
rule is replayed over every tested day of it: each day's picks made from the days before
it only, with the picker's 10-day memory and with longer ones. It asks two things, each
judged by day:

1. **Did the picks make money?** Their days are graded as the report card grades a
   strategy's, allowing for the five memories tried.
2. **Did the past tell it anything?** Past winners are mostly the strategies that trade
   least (the day trades), and what trades less loses less to costs. So the picks beat 3
   strategies picked at random without knowing a thing about entries. The fair comparison
   is *trade for trade*: the picks against as many trades of the same kind (scalp or day
   trade) picked at random that day.

The first run (October 2, 2026, over the 932 days):

| Looking back | Test days | Its picks, a day | 3 at random | Trade for trade |
|---|---|---|---|---|
| 10 days (the picker's) | 922 | −$12.60 (losing) | −$34.03 | +$8.37 |
| 20 days | 912 | −$14.71 (losing) | −$33.99 | +$2.82 |
| 60 days | 872 | −$3.78 (unclear) | −$33.33 | +$2.31 |
| 120 days | 812 | −$11.79 (losing) | −$33.26 | −$7.47 |
| 250 days | 682 | −$3.32 (unclear) | −$33.17 | −$1.71 |

No memory made money. The picks lost far less than strategies picked at random, but that
is the day trades trading less: trade for trade against their own kind, none of the leads
is more than luck allows. The 10-day one comes closest, about $1.40 a trade, against costs
of $3.56. So a strategy's last few weeks are no reason to trust it; the report card's long
view and the candle test are what to go by.

The Strategies page gives the verdict under the report card, with the numbers a click
away. It only judges: no pick is changed by it.

### Would swing trades work?

The bot's trades last minutes or hours, and a fixed cost of about $2.24 each eats most of
their moves. A trade held for days pays the same costs out of bigger moves, but pays time
decay overnight. Before building anything to trade that way, `uv run python -m
spy0dte.swing` (`--fetch` first saves Cboe's free daily VIX history; the evening run does
that itself) asks SPY's minute history about seven well-known swing rules, each fixed
before looking (the first four on October 22, 2026, the last three on October 25):

- **rsi2-dip** (Connors & Alvarez, 2008): with SPY above its 200-day average and its 2-day
  RSI under 10, buy; out once it closes above its 5-day average, or after 10 days.
- **breakout-20** (Donchian, the Turtles): a close beyond the last 20 days' closes, held
  until a close beyond the last 10 the other way. It trades both ways.
- **turn-of-month** (McConnell & Xu, 2008): the month's last two trading days and the next
  month's first three.
- **fear-spike** (Connors): VIX at least 15% over its 10-day average with SPY under its
  5-day average: buy; out as for rsi2-dip.
- **double-7s** (Connors & Alvarez, 2008): with SPY above its 200-day average, a close at its
  lowest of the last 7 days: buy; out at a close at its highest of the last 7.
- **pre-holiday** (Ariel, 1990): hold the last trading day before a market holiday. A later
  study (Ko & Yang, 2024) found it had faded for large companies; tested as published.
- **opex-week** (Stivers & Sun, 2013): hold the week of the monthly options expiration.

Every decision is made at 3:55 PM from what was known then, and traded at that price.
SPY nearly quadrupled over these years, so a rule that only buys looks good just by
holding: each trade is set against every hold of the same length the same way ("against
chance"), and the bar allows for every judgment made (seven rules, each judged two ways:
14). As an estimate it also prices the trade as the at-the-money option about a month out
(Black and Scholes at VIX's level), less the spread measured on the recorded month-out
options and the fees. The recorded month-out options calibrate that estimate: each day,
their own implied volatility near the money against VIX's close the day before. Once 20
days stand behind the ratio, the estimate prices at VIX times it (on the first 5 days, the
options cost 0.81 times VIX's volatility: VIX overprices them).

For the years before the minute history, `--fetch-older` saves SPY's 3:55 PM price and close
for each day from 2016 (Alpaca's five-minute candles, free with your keys), checked against
the minute history on the days both have, in a file of their own.

On October 25, 2026, over 2,713 days (2016 to now, SPY up 279%, through the falls of 2018,
2020 and 2022), none of the seven beat chance on SPY's moves by more than luck explains.
rsi2-dip came closest: 90 trades, 79% of them winners, +0.33% a trade beyond holding as long
at random, the cautious end just under zero, ahead in 8 of the 11 years. As month-out
options (the estimate, priced at VIX), two came out ahead of chance by more than luck:
rsi2-dip (+$198 a contract beyond the same option bought at random, cautious end +$108) and
pre-holiday (+$43, cautious end +$3), but that estimate is still uncalibrated. double-7s
was close behind (+$102, cautious end −$28); breakout-20 and opex-week did worse than
random, turn-of-month and fear-spike no better. With costs that small against a month-out
option's moves, direction is what decides swing trades.

So every rule is kept on paper, the **swing desk**: rsi2-dip from October 23, 2026, the
rest from October 26, the first session after the desk took them on. Whenever a rule would
trade, the trade is booked at the real recorded 3:55 PM price of the option about a month
out nearest SPY's price (a call to buy, a put to sell short), paying the ask, and sold at the
recorded bid when the rule says, less fees. One still held a week before it expires is sold
then, as an options trader would. A trade still open is valued at the latest bid. Between
them the rules trade a few times a month, so the record builds slowly, but it's real prices,
which no backtest can flatter. The app's Swing trades page shows the desk, each trade, the
rules over the years, and the calibration; the evening run's record says where it stands.
From December 23, 2026 the service also keeps, at 3:55 PM, the bid and ask of every option
the desk holds: the recorder keeps only the strikes near SPY each day, so three trades sold
after big moves (November 20 and 23, December 21) had gone unpriced.

In shares a round trip costs a few cents, so the same kind of rule is also kept there. The
**shares desk** (from November 23, 2026, docs/SHARES-DESK.md) keeps nine published rules that
buy SPY after a fall, $10,000 of its shares each, judged once at its 100th trade. The **wider
desk** (from December 23, 2026, docs/WIDER-DESK.md, `src/spy0dte/wider_desk.py`) gives them
more room: those nine and the swing desk's other four rules, in SPY, QQQ, IWM and DIA
(the other three funds' prices from Alpaca, refused unless they line up minute for minute with
the bot's own recording of them). The rules that buy after a fall and the rules that buy on
fixed dates are each judged once, at 120 bets or on December 20, 2030, against the same money
held as long at random, at a bar of 0.05/3 each. A bet is the trades open on the same days or
bought in the same week, whatever the fund or rule, so the dips have only about 12.5 bets a
year. Its plan says plainly that the likely verdict is "unclear": the dips would need to come
out about 0.6% to 0.9% a bet ahead, against the decades' 0.3%. Nothing trades on either desk.

**Treasuries at the month's end** (from December 28, 2026, docs/MONTH-END.md,
`src/spy0dte/month_end.py`) is a third record on the same page: $10,000 of IEF, a fund of 7- to
10-year Treasuries, bought on paper three trading days before each month's last and sold on the last.
The rule's authors put it down to bond funds and insurers buying then. It's the one published rule to
pass its check here after costs, on the years after its paper's data (docs/FORCED-FLOWS.md): 0.146% a
month more than Treasury bills over 95 months, about half of it in 2019 and 2020, and within luck since
2021. On $10,000 that's $5 to $15 a month, while a single month swings by about $66. It's judged once,
at its 60th month (November 2031).

**The switching account** (from January 4, 2027, docs/SWITCHING.md, `src/spy0dte/switching.py`) tests
strategies that change with the market. Before each month it switches to the ten strategies that made
the most over the last 120 trading days replayed at real option prices, one contract a trade, counted
from the bot's own paper fills. One version opens nothing after the 9:45 flag on days it calls quiet;
the other trades every day. Each is set against ten average strategies trading the same hours, as they
are and sized up to swing as much, and judged once, at the 500th day (about the end of 2028), each at
one-sided 0.0125. The plan says going in that "unclear" is the likeliest answer: on 2024 to 2026 following recent winners didn't beat luck. The
Strategies page shows it. Nothing trades on it.

### Do option sellers get paid?

The candle test covers the strategies that buy options. The ones that sell them (the nine
spread strategies) can't be replayed from candles, but their premise can be checked over
the same years: a seller wins when SPY moves less than the options' prices implied. Cboe
publishes what SPX's one-day options imply for the next day (VIX1D: each day's open and
close since May 2022, free), and the minute history has what SPY then did. So each night
(`src/spy0dte/premium.py`, and `uv run spy0dte-premium`):

1. **Fetch.** Cboe's file goes into `data/history/cboe/`.
2. **Compare,** day by day, the movement priced with the movement that came: during the
   day (VIX1D at the open against SPY's open to close), and with the night before (VIX1D
   at the previous close against close to close). What sellers kept is the share of what
   they were paid that the movement didn't take back, with a cautious end that allows for
   the three measures tried.
3. **Price a real trade.** VIX1D prices every strike at once, crash insurance included,
   so an at-the-money option costs less than its formula says. On the recorded days the
   real at-the-money straddle (a call and a put at SPY's price) at 9:35 is measured against
   the formula: 93% of it on the first four. That straddle is then priced on every day of
   the history, sold at 9:35 and held to the close. Until ten recorded days stand behind
   the pricing, the estimate is shown but not judged.

The first run (October 4, 2026, over 932 days):

| | Priced in | Happened | Sellers kept | Cautious end | By year, 2023 to 2026 |
|---|---|---|---|---|---|
| During the day | ±0.81% | ±0.77% | 10% | −19% | +33%, +15%, −20%, +29% |
| With the night before | ±1.01% | ±0.93% | 16% | −3% | +29%, +14%, +3%, +27% |

On average sellers were paid a little more than they paid out, in three years of four;
April 2025 took a year's worth back in a few days. By the strict test it could be luck.
The straddle made about $17 a day before costs on $302 collected, winning 62% of days;
its worst day lost $3,341.

So where buying on signals showed no edge before costs, selling shows a thin one: not
proven, and paid for with rare large losses. A covered spread, which is all the bot
sells, keeps less of it: its wings are bought at the same rich prices, and its costs come
out of a small credit. This measures the market, not a strategy. The Strategies page has
its verdict in a card of its own.

### The search for an edge: machine learning on the years

The candle test says the average entry is a coin flip. That leaves one question for a
machine: are some entries better than others in a way that could be known when they're
made? Every night (`src/spy0dte/edge.py`, and `uv run spy0dte-edge`) it's asked of every
entry on every day of the minute history, about 580,000 of them:

1. **Keep the facts.** As each day is replayed, every entry is saved with what was known
   at that moment (31 facts: the time, the trend, the distance from VWAP, the gap, what
   options priced for the day, how entries had been going lately, which strategy it was)
   and with how it went, counted in stops.
2. **Learn from the past only.** Every 21 trading days a model learns again from all the
   days before: what an entry like this one went on to make. The last of those days are
   held out, and what it learned is kept only if it forecasts them better than the plain
   average does, by more than luck. Otherwise it keeps to the average, and trades nothing.
3. **Forecast, then score.** Each new day is forecast by a model that never saw it, then
   traded two ways, one entry at a time as the bot trades: every entry the model expected
   a profit on after costs, and its best 5%. Each is graded as the report card grades a
   strategy, and set against as many trades of the same kind picked at random that day.

The bar rises with every recipe tried on the same days (this is the second), and the days
after the recipe was last changed are reported apart: nothing could have been tuned to
them.

The first run (October 4, 2026): 683 test days, from January 2024. The model learned 33
times, and only once did what it learned hold up on the days held out from it. In that one
month its picks lost money. So far, then, no: nothing knowable from candles when an entry
is made says which entries will work. It keeps learning every month, and every new day is
another test.

This doesn't use what the recordings add (option prices, option flows, order flow, the
other markets, headlines): those exist only since the bot started recording, and the model
on the Machine learning page's first card learns from them as days accumulate. The search's
verdict is in a card of its own on that page.

### What changed, and when

Results before and after a change to how the bot trades aren't one run: read together
without knowing the code changed in between, a lucky edit looks like an edge. So the app
keeps the two apart (`src/spy0dte/changes.py`, `uv run spy0dte-changes`):

- The **What's new** page (Command-0) lists every change to the bot, newest first, each in
  the plain English it was written up in, and marks the ones that touched the code that
  decides trades ("changes how it trades") as against analysis and the app. Its first line
  says when how the bot trades last changed.
- The Performance page's **equity curve** has a small square on each day that began with
  different trading code from the trading day before: by the fingerprint each morning's
  start is stamped with where both days have one, else by whether such a change was made
  between the two opens.
- The Today page's checklist has a **Trading code** line: whether the bot will start with
  the same trading code as the last session ran.

A **freeze** makes "don't change how it trades" a rule rather than a promise. `freeze.json`,
at the top of the project, names the trading code's fingerprint and the day until which it
must stay that. While it's on, any change to trading code fails the tests, here and on
GitHub, and the checklist says so. Ending a freeze early, or extending it, is a deliberate
edit of that one file. (One is on until October 14, 2026, so the first weeks of recorded
days can be compared with each other.)

### Ready for real money? The bar

The bot paper trades. Whether it ever trades real money should rest on evidence, and the
honest way to weigh evidence is to say what would count before seeing it: after a lucky
fortnight, any bar looks met. So the bar is fixed in code (`src/spy0dte/readiness.py`,
`uv run spy0dte-ready`), dated the day it was set, and every line of it must hold:

- **Enough days recorded:** 40, each recorded well enough to test on.
- **A strategy passes the strict test:** graded "promising" by the report card.
- **It keeps working after it passes:** it made money over at least 10 further days. The
  strict test allows for picking the best of many; this guards against a run that ended as
  it was noticed.
- **The years of candles don't contradict it:** the candle test doesn't grade it losing.
- **Paper trading matches the backtest:** over 10 compared days, a live trade came out no
  more than $1 worse than the same trade in the backtest.
- **One account stays within your limit:** one account following those strategies would
  have made money, and never been down more than you'd accept.
- **The bot runs the whole trading day:** no gap in this Mac's own recording between
  9:30 AM and 3:45 PM (while the bot can hold positions) on each of the last 10 days. A
  backup recorder filling a gap doesn't excuse it: with real money, a sleeping Mac leaves
  real positions unwatched.
- **Your own limits are set:** how much you'd start with, and the most you'd accept losing
  before stopping for good. These two numbers are the only ones you choose.
- **The bot can place real orders:** it can't. No such code exists, on purpose; it's the
  last step, built only when you ask.

The Performance page's **Ready for real money?** card shows each line and where it stands.
It only measures; it may say "not ready" for a long time, and that is its job.

Under it, **What happens when** reads the same counts forwards: the date each thing the
app is waiting for should come, soonest first (the report card's first grades, enough days
compared with the backtest, the machine-learning filter's first verdict worth trusting, the
end of the code's freeze, the bar's 40 days), if every trading day from now is recorded.
A date that slips means a day was missed. `uv run spy0dte-ready` prints both.

## Running automatically

```sh
uv run spy0dte-daily install     # set it up once
```

After that, on weekdays from 9:20 AM to the close, whenever the Mac is on and you're logged
in, the paper trader runs by itself. It starts within a minute of the Mac starting up,
waking from sleep, or the lid opening; keeps the Mac awake (from 7:00 AM on a trading day,
if it's awake then, so it's up to start the bot at 9:20); reconnects if the internet
drops; restarts if it crashes, picking up the day's earlier trades; follows early closes
and skips holidays using tastytrade's market calendar; and sends a notification if it
needs your attention. While it trades it also warns you (once a day each) if the Mac is on
battery, if the battery falls to 25%, or if no live prices have arrived for 3 minutes
(usually the Wi-Fi). A closed laptop lid still sleeps the Mac, so keep the lid open.

A sleeping Mac doesn't wake for the bot by itself, but macOS can be told to: Apple menu →
System Preferences → Battery → Schedule → **Start up or wake**, **Weekdays**, 8:00 AM. With
that set, a Mac put to sleep at night (lid open, not shut down) wakes at 8:00, the service
holds it awake until 9:20, and the bot runs the day. It works on battery too, but a full
trading day takes most of a charge, so keep the charger in.

That alarm can leave the Mac only half awake (a "dark wake": up for under a minute with
its screen off, then asleep again), as it did on October 12, when the bot ran in such
slices until the Mac was opened at 10:53. So each time the service starts between 8:00 and
the close on a trading day, it wakes a half-awake Mac the whole way, as a key press would.
`uv run spy0dte-daily wake-test` tries exactly that at any hour: run it, put the Mac to
sleep, and the screen should come back on by itself within about 20 minutes. The surest
way of all is not to sleep the Mac on a trading night: on the charger it stays awake. And
if the Mac still isn't up at 8:15 AM, the backup recorder tells your phone, with an hour in
hand before the bot is due (see The backup recorder).

A sleeping Mac has a second way of looking awake: a notification lights its screen for a
few seconds (Siri thinking it was spoken to is enough), and then it sleeps again. So the
service also wakes fully a Mac that has only just woken, whatever it looks like, and it
tells the backup recorder the Mac is up only once it has stayed awake a few minutes. At
that moment your phone hears it too, once a morning: "Your Mac is up", with whether it's on
the charger. If it's on battery, the message says to plug it in.

Every strategy it trades runs in the same process, each in its own paper account. If one
hits an error, only that one stops for the day (closing what it holds, logged in the day's
log); the others and the recording carry on. With more than three strategies, fills
aren't each a notification: the close brings one summary (totals, the best and the worst).
It also says how far SPY moved from its low to its high against the minute history's days
since 2023 (`history.how_quiet`), since that's mostly what decides a day here: the
strategies that buy options need SPY to move. On the quietest fifth of those days (under
about 0.6%), the 76 strategies with chosen exits made money together on 3 or 4 in 100,
either way they exited; on the busiest fifth, on more than half (measured 2026-10-29).

```sh
uv run spy0dte-daily status      # running? today's results and latest log lines
tail -f data/logs/2026-10-01.log # watch today's log live (use today's date)
uv run spy0dte-daily stop        # stop for the rest of today
uv run spy0dte-daily uninstall   # remove the service
```

### The evening run, and its record

After the close the service scores the day, picks tomorrow's strategies, and works through
the analyses and the housekeeping: about 45 steps, in 45 minutes or so. Each is fenced off,
so one failing never stops the rest; only the scoring and the picks, which the rest are built
on, stop the run if they fail. The run keeps a record of itself (`src/spy0dte/nightly.py`,
`data/nightly/DAY.json`, `uv run spy0dte-nightly`): each step, how long it took, a few
words on what it did, and what went wrong if it failed. It's saved after every step, so a
run cut short shows where it stopped.

- If a step **fails**, you're told (a notification, and your phone through ntfy), the Today
  page's checklist says so in its **Evening run** line, and the Data page's **The evening
  run** card lists it with the reason.
- A step that **couldn't do its job tonight** for a reason it deals with itself (the safe
  copy's drive unreachable, the backup recorder switched off) is listed too, without an
  alarm: each of those has its own warning when it lasts.

## A backup recorder (Raspberry Pi)

A second always-on machine can record the market alongside the Mac, so a day the Mac sleeps
through (a closed lid, a flat battery) isn't lost: `spy0dte-daily install --record-only`
on it records in market hours and collects headlines, snapshots, and the calendar around
the clock, and never trades or scores. Its data syncs one way into the Mac's
`data/backup/pi/` (Syncthing). Each night, before the scoring, the Mac compares the two
recordings and fills only what it's missing, its own data always first
(`src/spy0dte/backup.py`, `uv run spy0dte-backup`); the Data page's **Backup recorder**
card shows each day. Step-by-step setup: [docs/raspberry-pi.md](docs/raspberry-pi.md).
Warnings can reach your phone through ntfy (`NTFY_TOPIC` in `.env`).

The evening run also looks after the recorder. When the Mac slept through the close, it
waits up to five minutes for the rest of the Pi's day to arrive, so the gaps are filled
before the scoring. If that day is still missing or cut short when the run ends, it tells
you once. (A file neither machine has isn't held against the recorder: on October 12 the
feed sent no order flow to either, which the day's quality check reports instead.) And it
sends the Pi any code that changed, so both machines run the same program
(`uv run spy0dte-backup sync --host pi@spybot-pi.local` once, to say where the Pi is): new
code is staged beside the old and swapped in only if it starts there, never while the Pi is
recording. Your login (`.env`) is never sent. The **Today** page's checklist has a **Backup
recorder** line from its last sign of life. The Pi itself restarts if it freezes and updates
its system early on Sundays (`docs/pi-looks-after-itself.sh`).

Each evening the run also asks the Pi how the machine itself is: how hot it is, whether its
power has dipped or it has slowed itself down (the Pi keeps count of both), the room left
on its card, its free memory, and its clock against the Mac's. A weak power supply or a
clock adrift spoils a recording quietly, long before anything stops. The Data page's card
shows the latest answer, the morning checklist gains a line when something is wrong, and
you're told once when a new trouble appears. `uv run spy0dte-backup health` asks it now.

And the recorder looks after the Mac. On a trading day the Mac tells the recorder it's up
every minute: from 8:00 AM, the hour it's set to wake itself, and for as long as the bot
runs. If there's been no word by 8:15 AM, the recorder tells your phone the Mac hasn't
woken, an hour before the bot is due; if the bot hasn't started by 9:25 AM, or goes quiet
before 3:45 PM, it tells your phone to open the laptop and plug it in. A Mac that's asleep
can't say so itself.

## A safe copy of the data

The code is on GitHub, but `data/` isn't, and a recorded day can't be recorded again. Each
night, after the scoring, the bot zips each finished day's recordings, paper trades,
headlines, and briefings (about 6 MB a day), plus the settings, to a place of your choice
off this Mac's disk: a folder (a USB stick, an external drive, a cloud drive's folder) or a
cloud drive reached through [rclone](https://rclone.org), which works where the cloud's own
app doesn't (`src/spy0dte/safe_copy.py`). Scores, research, models, and logs aren't
copied: the nightly run rebuilds them. A day whose files change later (filled from the
backup recorder) is copied again.

A copy nobody has tried to bring back isn't known to work, so once a week the nightly run
runs a **restore test**: it fetches two of the day zips back from the destination (the
newest, and an older one that changes each week) and sets them against the files they were
made from. Each must open, every file in it must be intact, and each must be the same, byte
for byte, as the one on this Mac. The Data page's Safe copy card shows the last result; a
failed test is a failed step of the evening run, so you're told.
`uv run spy0dte-safe-copy verify` runs it now.

To use Google Drive (its own app no longer runs on macOS 12), install rclone (from
rclone.org; on this Mac it's in `~/.local/bin`) and connect it once; a browser opens to sign
in to Google. `scope=drive.file` lets it see only the files
it makes, never the rest of your Drive:

```sh
rclone config create gdrive drive scope=drive.file
uv run spy0dte-safe-copy --to gdrive:            # copies into "SPY bot data" in your Drive
```

Other places:

```sh
uv run spy0dte-safe-copy --to "/Volumes/MY USB"   # choose where, and copy now
uv run spy0dte-safe-copy                          # where it goes, and the last copy
uv run spy0dte-safe-copy restore --from gdrive:  # bring back missing files (or a folder)
uv run spy0dte-safe-copy stop                     # stop copying (the copies stay)
```

If the place isn't connected, the copy waits for the next night; after 3 days without
one you get a notification. The Data page's **Safe copy** card shows the last copy. A
restore only adds files missing from `data/`, never overwriting one. Time Machine on an
external drive backs up everything (code and data included) and is the better long-term
answer; this copy works alongside it.

## Commands

```sh
uv run spy0dte-learn                   # train and test the machine-learning trade filter
uv run spy0dte-events                  # this week's economic news and how SPY reacted
uv run spy0dte-hours                   # SPY's movement and strategy results by time of day
uv run spy0dte-hours --years           # ...every entry since 2023 by half hour, judged
uv run spy0dte-headlines               # the news mood and the latest market headlines
uv run spy0dte-report                  # paper trading results, day by day
uv run spy0dte-report --trades         # ...plus every buy and sell, money spent, and P&L
uv run spy0dte-compare                 # backtest every strategy and rank them
uv run spy0dte-compare --style day     # ...only day trades (or: --style scalp)
uv run spy0dte-compare --trail 1       # ...side by side with a 1R trailing stop
uv run spy0dte-compare --strike 1      # ...side by side buying one strike in the money
uv run spy0dte-compare --risk low      # ...side by side with the low-risk profile (or high)
uv run spy0dte-compare --mid           # ...side by side entering at the midpoint price
uv run spy0dte-compare --debit 2       # ...side by side trading $2-wide debit spreads
uv run spy0dte-briefing                # how the market spent the night
uv run spy0dte-moves                   # sudden sharp moves and their possible reasons
uv run spy0dte-scoreboard              # every strategy's results on each recorded day
uv run spy0dte-pick                    # which strategies to paper trade next, tested walk-forward
uv run spy0dte-nightly                 # the evening run's record: each step, how long it took, what failed
uv run spy0dte-changes                 # what's new: every change to the bot, and which changed how it trades
uv run spy0dte-report-card             # every strategy's grade, allowing for luck
uv run spy0dte-overlap                 # how many separate ideas the strategies are: who makes the same trades
uv run spy0dte-conditions              # when trades have worked, by every fact at entry
uv run spy0dte-reconcile               # live paper trading against the backtest of the same days
uv run spy0dte-portfolio               # what one real account following the bot would have made
uv run spy0dte-weekly                  # the week in review
uv run spy0dte-ready                   # ready for real money? The bar, and where each line stands
uv run spy0dte-safe-copy               # the nightly safe copy of the data, off this disk
uv run spy0dte-quality                 # each recorded day's data quality: gaps, bad prices
uv run spy0dte-costs                   # paper trading split into the idea, the spread, fees
uv run spy0dte-app                     # the dashboard app
uv run spy0dte-app --check             # every page laid out in the window's own engine, unseen: what doesn't fit or fails
uv run spy0dte-menubar install         # the bot's state and the day's result in the menu bar, from every login
uv run spy0dte-research                # the exit lab: other targets, stops, holds
uv run spy0dte-history                 # fetch the minute candles not saved yet and test every entry on them
uv run spy0dte-history --alpaca-keys   # set up years of minute candles from a free Alpaca account
uv run spy0dte-winners                 # whether picking past winners would have worked, over that history
uv run spy0dte-premium                 # whether option sellers were paid: what was priced for SPY's day against what came
uv run spy0dte-edge                    # the search for an edge: a model of every entry, tested on days it hasn't seen
uv run spy0dte-backtest                # backtest every recorded day in data/
uv run spy0dte-backtest --trades       # ...and list every trade
uv run spy0dte-backtest --strategy orb-5 # a specific strategy
uv run spy0dte-backtest --start 2026-10-01 --end 2026-10-31 --fees ibkr
uv run spy0dte-paper                   # paper trade by hand (the service does this for you)
uv run spy0dte-record                  # only record data, without trading
uv run spy0dte-synth --days 5          # fake days in data/synthetic/, for testing only
uv run spy0dte-backtest --data data/synthetic
```

## Where the data goes

The bot records more than today's strategies use, since data not recorded on the day is
gone for good, and future strategies and machine learning will want it. Everything lives
in `data/`, which git ignores because it's large:

| Path | What it holds |
|---|---|
| `data/quotes/YYYY-MM-DD.csv` | Bid/ask quotes for SPY and same-day calls and puts, whenever they change, plus the VIX, VIX1D, and VIX9D levels: the 30 strikes nearest SPY at the start and, from 11/9/2026, 15 more each side of it whenever SPY comes within 5 strikes of the edge of those streamed |
| `data/bars/YYYY-MM-DD.csv` | SPY 5-second candles with volume: the chart the strategy reads |
| `data/options/YYYY-MM-DD.csv` | Once a minute, each recorded option's Greeks, implied volatility, volume, and open interest (tastytrade's figures) |
| `data/premarket/YYYY-MM-DD.csv` | SPY's 1-minute candles from 4:00 to 9:30 AM |
| `data/flow/YYYY-MM-DD.csv` | SPY's order flow: every 5 seconds, the volume traded at the ask (buyers in a hurry), at the bid (sellers), and in between, estimated from the feed's trade updates |
| `data/book/YYYY-MM-DD.csv` | SPY's top of the order book: once a second, the best bid and ask and the shares waiting at each (from November 24, 2026; tastytrade's feed has no deeper levels) |
| `data/underlying/YYYY-MM-DD.csv` | Once a minute, SPY's option market: implied volatility, and the day's call and put volume and their ratio (if tastytrade sends them) |
| `data/context/YYYY-MM-DD.csv` | 1-minute candles for related markets: QQQ, IWM, DIA, RSP (equal-weight S&P), TLT, HYG, XLK, XLF, SMH, GLD, UUP |
| `data/near/YYYY-MM-DD.csv` | From 11/9/2026, every minute, the bid and ask of SPY's options expiring 1 to 7 days out (15 strikes each side of SPY), for research on day trades in them (docs/DAYS-TO-EXPIRY.md). Nothing trades on them yet |
| `data/swing/YYYY-MM-DD.csv` | From 10/19/2026, every 5 minutes, longer-dated options for research on swing trades held for days: from 10/23 the next Friday expiry at least 5 days out and the next two monthly expirations (15 strikes each side of SPY), the same contracts day after day; before that, the expiries about a week and a month out. Bid, ask, Greeks, volume and open interest. Nothing trades on them yet |
| `data/daily/<SYMBOL>.csv` | Daily history for SPY, VIX, and VIX1D, refreshed each morning |
| `data/paper/<strategy>/YYYY-MM-DD.csv` | Every simulated fill, per strategy |
| `data/models/trade_filter.pkl` | The trained machine-learning model |
| `data/ml/records/YYYY-MM-DD.json` | Every strategy's trades that day, with their facts at entry: what the model learns from |
| `data/ml/walkforward/YYYY-MM-DD.json` | The model's walk-forward test of that day: each strategy's trades with and without it |
| `data/ml/shadow/YYYY-MM-DD.csv` | The model's opinion on each live entry in shadow mode |
| `data/ml/status.json`, `data/ml/mode.json` | The machine learning summary the app shows, and whether it's on |
| `data/picks-manual.json` | Strategies chosen in the app (or `"all": true` for every strategy) |
| `data/sessions.csv` | Each day's open and close, so backtests know about early closes |
| `data/events.csv` | The economic calendar: each US release's time, impact, forecast, and previous value |
| `data/headlines/YYYY-MM-DD.csv` | News headlines: when the bot saw each, when it was published, the source, and the title |
| `data/briefings/YYYY-MM-DD.json` | The morning briefing: the night's moves, VIX, headlines, and the overnight sentiment |
| `data/briefings/early/YYYY-MM-DD.json` | The latest pre-market snapshot, for the app, and how the latest try went |
| `data/moves/YYYY-MM-DD.csv` | Sudden sharp moves, with the possible reasons found |
| `data/scoreboard/YYYY-MM-DD.json` | Every strategy's backtested result on that day |
| `data/custom/strategies.json` | The strategies you built in the app |
| `data/research/YYYY-MM-DD.npz` | The exit lab: every strategy's result with each of 840 exits that day, and each entry's path |
| `data/history/SPY/YYYY-MM-DD.csv` (and `VIX`, `VIX1D`, `VIX9D`) | Minute candles from before and since the recordings, from tastytrade's feed |
| `data/history/alpaca/SPY/YYYY-MM-DD.csv` | SPY's minute candles since 2023 from Alpaca, once its keys are set up |
| `data/history/signals/YYYY-MM-DD.json` | Each strategy's entries on that day, replayed from candles, and how SPY went for them |
| `data/history/summary.json` | What those add up to, as last worked out (the app shows it without working it out again) |
| `data/history/winners.json` | Whether picking past winners would have worked over those days, as last worked out |
| `data/history/cboe/VIX1D.csv` | Cboe's daily history of VIX1D (what one-day options priced), fetched nightly |
| `data/history/premium.json` | Whether option sellers were paid over those days, as last worked out |
| `data/history/learn/YYYY-MM-DD.npz` | That day's entries from the candle test: the facts each was made with, and how it went |
| `data/history/edge/` | The search for an edge: the latest model, and each test day's forecasts |
| `data/history/edge.json` | What the search has found, as last worked out |
| `data/picks.json` | The strategies the paper trader runs next |
| `data/daily/SPY-30m.csv` | SPY's 30-minute candles, for the noise-area strategy |
| `data/logs/YYYY-MM-DD.log` | The day's log |
| `data/safe-copy.json` | Where the nightly safe copy goes, and what's been copied |
| `data/quality/YYYY-MM-DD.json` | The day's data-quality check: coverage, gaps, bad prices, its grade |
| `data/costs/YYYY-MM-DD.json` | Each strategy's paper trades that day at the midpoint, the spread paid, and fees |

Times in the CSV files are UTC, which is 4 hours ahead of New York in summer and 5 in winter.

Each night every finished day also gets a closer check (`src/spy0dte/quality.py`,
`uv run spy0dte-quality`, or `uv run spy0dte-quality 2026-10-01` for one day): minutes of
the session with no SPY quote, how often the call and put nearest SPY's price had a fresh
quote (the options the strategies buy), missing or impossible 5-second candles, candles far
from the quotes, prices that jump or cross, and gaps in VIX, option snapshots, order flow,
and the related markets. Each day is graded **good**, **usable** (gaps worth knowing), or
**poor** (too little to judge a strategy on: set it aside when tuning), on the Data page's
**Data quality** card.

It also measures something no file shows: how late each minute's candle reached the live
bot, from the bot's own log (normally about 5 seconds after the minute ends). On October 12
and 13 the account had no live data and every candle came 15 minutes late, so the paper
trades decided on old prices. The recordings were whole (each candle is saved with its true
time), so the backtests and grades are unaffected, but such a day is left out of the live
against the backtest check and the machine learning's live record.

`uv run spy0dte-daily status` shows what was recorded today, and the end-of-day
notification says "Data complete" or lists what's missing (such as quotes that started
late), so gaps get fixed the same day.

## Keeping backtests honest

A backtest is only useful if it can't do things the live bot can't. So the simulator is
pessimistic on purpose:

- Buys fill at the ask and sells at the bid, never at the midpoint. A spread's legs fill
  together, each at its own bid or ask.
- An option still held after the close (only possible when nobody bids for it) expires at
  what it's worth: nothing, out of the money.
- Orders reach the market only after a 250 ms delay.
- A limit order fills only when the market reaches its price.
- Every fill pays commission and exchange fees (tastytrade's by default).
- Each candle reaches the strategy 6 seconds after it ends, as it does live.

## Built-in safety limits

These apply whatever the strategy wants:

- New positions stop 30 minutes before the close, and every position is closed 15
  minutes before it. On early-close days the cutoffs move earlier.
- Reaching the daily loss limit ($200 by default) stops trading until the next day.
- At most 4 contracts are open at once (a one-lot iron condor has four legs), and orders
  are capped at 300 a day, well under the 390-a-day level that gets an account
  reclassified as a "professional" customer. A spread's legs each count.
- An option may be sold only as part of a spread that buys protection further out in the
  same order. Selling one on its own ("naked"), which can lose without limit, is refused.
- No new positions from 5 minutes before until 10 minutes after high-impact economic news
  during market hours, and open positions are closed as that pause begins. Two pauses less
  than 30 minutes apart are one.
- Orders that close a position are always allowed.

## Code layout

| Path | What it is |
|---|---|
| `src/spy0dte/models.py` | Core types: quotes, bars, orders, fills |
| `src/spy0dte/fees.py` | Commission and fee models: tastytrade, IBKR, Tradier |
| `src/spy0dte/sim_broker.py` | The pessimistic simulated broker |
| `src/spy0dte/risk.py` | The safety limits above |
| `src/spy0dte/engine.py` | Connects a strategy to the broker through the risk limits |
| `src/spy0dte/indicators.py` | Candles and every indicator, one candle at a time: moving averages (EMA, SMA, WMA, Hull, KAMA), VWAP and its bands, RSI, ATR, ADX, MACD, Bollinger, Keltner, Donchian, Stochastic, Stochastic RSI, CCI, Williams %R, MFI, Ultimate and Awesome oscillators, ROC, TRIX, Parabolic SAR, Supertrend, Ichimoku, Aroon, Vortex, Heikin-Ashi, OBV, Chaikin money flow, force index, Elder-ray, volume profile, linear regression, pivots, Camarilla, Fibonacci, candlestick patterns |
| `src/spy0dte/strategy.py` | What strategies share (including trailing stops), and the VWAP pullback strategy |
| `src/spy0dte/orb.py` | Opening range breakouts |
| `src/spy0dte/momentum.py` | Momentum strategies |
| `src/spy0dte/reversion.py` | Mean-reversion strategies |
| `src/spy0dte/confluence.py` | Confluence strategies: several indicators voting |
| `src/spy0dte/oscillators.py` | Oscillator strategies, and `IndicatorStrategy`, the base for strategies built around one indicator |
| `src/spy0dte/trend_following.py` | Trend-following strategies (Supertrend, Donchian, Parabolic SAR, Ichimoku, ...) |
| `src/spy0dte/volume_flow.py` | Volume strategies (OBV, Chaikin money flow, VWAP reclaim, value area, volume spikes) |
| `src/spy0dte/pivots.py` | Pivot points, Camarilla levels, Fibonacci retracements |
| `src/spy0dte/patterns.py` | Candlestick-pattern strategies |
| `src/spy0dte/gamma.py` | Options positioning: dealer gamma and the expected move |
| `src/spy0dte/research.py` | The exit lab |
| `src/spy0dte/history.py` | Years of minute candles, and each strategy's entries tested on them |
| `src/spy0dte/custom.py` | Strategies built in the app |
| `src/spy0dte/daytrade.py` | Day-trading strategies, with the research behind each |
| `src/spy0dte/levels.py` | Day trades around yesterday's prices: gaps, yesterday's high and low |
| `src/spy0dte/spreads.py` | Credit spread strategies: selling options with protection |
| `src/spy0dte/shocks.py` | Strategies trading sudden moves by whether news explains them |
| `src/spy0dte/flows.py` | Option volume and open interest by strike, from the recorder's snapshots |
| `src/spy0dte/overnight.py` | The morning briefing: the night's moves and the overnight sentiment |
| `src/spy0dte/moves.py` | Spotting sudden sharp moves and their possible reasons |
| `src/spy0dte/scoreboard.py` | Every strategy's result on each recorded day, saved |
| `src/spy0dte/picker.py` | Choosing the strategies to paper trade, tested walk-forward |
| `src/spy0dte/winners.py` | Whether picking past winners works: the picker's rule walked forward over the minute history |
| `src/spy0dte/premium.py` | Whether option sellers get paid: what VIX1D priced for SPY's day against what SPY did |
| `src/spy0dte/edge.py` | The search for an edge: a model of every entry on the minute history, walked forward |
| `src/spy0dte/readiness.py` | Ready for real money? The bar, fixed before the results, and where each line stands |
| `src/spy0dte/overlap.py` | The overlap map: which strategies end up in the same trades, grouped into separate ideas |
| `src/spy0dte/nightly.py` | The evening run's own record: each step's outcome and time, and an alert when one fails |
| `src/spy0dte/changes.py` | What changed and when: the project's history in plain English, and the days that ran different trading code |
| `src/spy0dte/holidays.py` | The days the market is closed, by the exchange's rules, for anything that counts trading days ahead |
| `src/spy0dte/seasonality.py` | Calendar effects: Fed days, the turn of the month, monthly expiration |
| `src/spy0dte/calendar_trades.py` | Day trades on calendar effects |
| `src/spy0dte/app/` | The app: the local server and the dashboard (HTML, CSS, JavaScript); `plan.py` makes the game plan, `replay.py` replays a trade, `guide.py` is the Help page's advice, `check.py` tries every page in the window's own engine |
| `src/spy0dte/features.py` | The facts saved about each entry, for machine learning |
| `src/spy0dte/ml.py` | The machine-learning trade filter and its walk-forward test |
| `src/spy0dte/news.py` | The economic calendar and how SPY reacted to news |
| `src/spy0dte/headlines.py` | News headlines: collecting, scoring, and the news mood |
| `src/spy0dte/options.py` | Option math: value, implied volatility, and Greeks |
| `src/spy0dte/market.py` | Daily history for SPY and the volatility indexes |
| `src/spy0dte/coverage.py` | Checks each day's recorded data is complete |
| `src/spy0dte/timeofday.py` | SPY's movement and strategy results by time of day; every entry since 2023 by the half hour it went in, judged (nightly, the Conditions page) |
| `src/spy0dte/strategies.py` | The strategies to choose from, and their settings |
| `src/spy0dte/recorder.py` | The tastytrade live feed and the daily CSV files |
| `src/spy0dte/paper.py` | Live paper trading |
| `src/spy0dte/daily.py` | The background service |
| `src/spy0dte/backtest.py` | Backtests over recorded days |
| `src/spy0dte/report.py` | Paper trading results |
| `src/spy0dte/notify.py` | Mac notifications |
| `src/spy0dte/synthetic.py` | Fake trading days for testing |
| `src/spy0dte/thetadata.py` | ThetaData's option prices: checked against the recordings, then every day's same-day options by the minute since 2020 kept in `data/thetadata/minutes/` (roadmap step 1) |
| `src/spy0dte/real_prices.py` | The strategies replayed since 2023 through the bot's own engine at the options' real prices by the minute, with two ways to cut losses (the Performance page's "The years at real option prices") |
| `src/spy0dte/the_one.py` | The One: the search for one strategy that makes money after fees at real prices, with ideas written down before a single look at the checking years (docs/THE-ONE.md) |
| `src/spy0dte/in_play.py` | The One's stocks-in-play lead: the published opening-range breakout on each day's most unusually busy stocks, with every US stock's candles from Alpaca (it failed on the exploring years) |
| `src/spy0dte/far_options.py` | The One's options lead: ThetaData's end-of-day prices of SPY's monthly expirations, and selling month-out puts and spreads every day at those prices (none beat holding SPY on 2023-2024) |
| `src/spy0dte/forced_flows.py` | Trades somebody has to make: funds rebalancing, and Treasuries at the month's end, tested on the years after their papers (docs/FORCED-FLOWS.md) |
| `src/spy0dte/month_end.py` | The month-end Treasuries' paper record, kept by the evening run and judged once |
| `src/spy0dte/switching.py` | The switching account: each month's ten best strategies lately, on paper from January 2027 and judged once |
| `src/spy0dte/night_and_day.py` | Overnight and daytime patterns in the 1,000 most traded stocks, at real auction prices (docs/NIGHT-AND-DAY.md), and the list of stocks a new study should take |
| `src/spy0dte/auction_fade.py` | Taking the other side in the opening and closing auctions (docs/AUCTION-FADE.md) |
| `src/spy0dte/published_patterns.py` | Which of 207 published stock patterns went on working after their papers came out (docs/PUBLISHED-PATTERNS.md) |
| `src/spy0dte/indicator_search.py` | The One's indicator search: 67,248 versions of common indicator rules, setups and exits, traded with same-day options at the real bid and ask by the minute, on the exploring years |
| `tests/` | Tests for all of the above |

## Roadmap

1. **Now: collect data.** Let the service record and paper trade every day.
2. **After 2-4 weeks: evaluate and tune.** Run `spy0dte-compare` on the recorded days,
   check the winner against the paper results, and adjust the settings. Be wary of tuning until the past looks perfect;
   check any change on days it wasn't tuned on.
3. **Only if results hold up: live trading.** "Hold up" is spelled out in advance: every
   line of the bar in "Ready for real money?" above. Then send real orders to tastytrade,
   starting with one contract, keeping the same risk limits.
