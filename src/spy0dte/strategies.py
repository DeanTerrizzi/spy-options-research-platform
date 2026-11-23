"""The strategies to choose from, by name. `spy0dte-compare` backtests all of them.

There are three styles. Scalps take quick moves and are out within minutes. Day trades
(daytrade.py) take fewer, bigger moves, held for up to hours behind a trailing stop. Credit
spreads (spreads.py) sell options instead of buying them.

None of these is a proven edge: they're setups traders commonly use, with sensible
starting settings, to be judged on recorded data and tuned. Change a strategy's settings
here; the rules themselves live in strategy.py, orb.py, momentum.py, reversion.py,
confluence.py, daytrade.py, and spreads.py.

SCALPS

Trend pullbacks (strategy.py):
- vwap-trend: in a clear trend, a pullback to the 9 EMA that turns back with the trend.
- vwap-pullback: the first strategy, unchanged, as the baseline to beat.

Breakouts (orb.py):
- orb-5, orb-30: a high-volume break out of the first 5 or 30 minutes' range.
- orb-failure: a break out of the opening range that fails; trade back toward its middle.

Momentum (momentum.py):
- vwap-bounce: in a clear trend, price comes back to VWAP itself and bounces.
- ema-cross: the 9 EMA crosses the 21 EMA, agreeing with VWAP.
- macd-momentum: MACD crosses its signal line in the trend's direction.
- squeeze: unusually quiet trading (Bollinger Bands inside Keltner Channels) breaks out.
- inside-bar: a pause candle inside the previous one, then a breakout with the trend.
- lotto-breakout: after 2:30 PM, a new high or low of the day on heavy volume; buys cheap
  options two strikes out of the money and sells at 3x or at half lost. High risk.

Shocks (shocks.py):
- shock-fade: a sudden 5-minute move with no news behind it; trade the snap-back.

Mean reversion (reversion.py):
- vwap-fade: price stretches 2 standard deviations from VWAP, then turns back.
- bollinger-reversion: price closes outside a Bollinger Band, then snaps back inside.
- rsi2-pullback: Connors' 2-period RSI dip in a trend, on 5-minute candles.

Confluence (confluence.py): enter the moment 2, 3, or 4 indicators all start agreeing.
- combo-<indicators>, named after the indicators it combines, e.g. combo-vwap-ema-rsi.

Oscillators (oscillators.py), each with its best-known rule:
- stoch-pullback: in a trend, the Stochastic's %K crosses back over %D out of oversold
  (uptrend) or overbought (downtrend).
- cci-breakout: CCI crosses +100 (or -100) on the trend's side: a strong move starting.
- cci-reversal: on a day without a trend, CCI back inside +-100 after a stretch past
  +-200.
- williams-r: in a trend, Williams %R leaving oversold or overbought.
- mfi-reversal: the volume-weighted RSI turning back from 20 or 80 while price is a
  standard deviation past VWAP.
- ultimate-oscillator: back up through 30 (or down through 70), with a confirmation
  candle, on a day without a strong trend.
- trix-cross: TRIX crossing its signal line on the trend's side of zero.

Trend following (trend_following.py):
- psar-flip: the Parabolic SAR flips with ADX showing a trend, and trails as the stop.
- ichimoku-tk: the Ichimoku conversion line crosses the base line above (or below) the
  cloud, with the lagging span agreeing.
- ichimoku-breakout: a close out of the Ichimoku cloud in the lines' direction.
- keltner-breakout: a close outside the Keltner Channel as ADX rises.
- hull-turn: the Hull moving average turns, on VWAP's side.
- kama-cross: price crosses Kaufman's adaptive average while moving efficiently.
- aroon-trend: Aroon up rises past 70 with Aroon down under 30 (or the mirror image).
- vortex-cross: the Vortex lines cross with ADX above 20.
- heikin-ashi: after a pullback, the first strong Heikin-Ashi candle back with the trend.
- ema-ribbon: the 8/13/21/34/55 EMAs fan out in order, with price beyond the fastest.
- regression-channel: a dip to the lower edge of a rising regression channel that turns
  back up (or the mirror image).
- elder-impulse: Elder's impulse system: the 13 EMA and the MACD histogram start rising
  (or falling) together.
- triple-screen: Elder's triple screen: the slow trend, a force-index pullback against
  it, and a break back past the previous candle.

Volume (volume_flow.py):
- obv-breakout: price and on-balance volume both break to new 30-candle highs (or lows).
- cmf-trend: Chaikin Money Flow crosses +0.1 (or -0.1) with the trend.
- vwap-reclaim: after half an hour below VWAP, a heavy-volume close back above it (or
  the mirror image).
- value-area: price that leaves the day's value area and closes back inside, traded
  toward the point of control (Market Profile's "80% rule").
- volume-spike: a candle on three times the usual volume, closing near its extreme.

Price levels worked out before the open (pivots.py):
- pivot-bounce: a dip to a floor-trader pivot level that holds (or a rally to one that
  fails), aimed at the next level.
- pivot-breakout: a heavy-volume break through R1 (or S1), aimed at R2 (or S2).
- camarilla: fade Camarilla H3/L3, and trade breaks through H4/L4.
- fib-retracement: a pullback into the golden pocket (50-61.8%) of the first hour's move
  that turns back, aimed at the move's extreme.

Options positioning (gamma.py), from the recorded Greeks, open interest, and quotes:
- gamma-fade: when options dealers are long gamma (their hedging leans against moves),
  fade a stretch 1.5 standard deviations from VWAP back toward it.
- gamma-walls: bounces off the put wall below SPY or the call wall above (the strikes
  with the most put and call gamma).
- expected-move-fade: a reach to the open plus or minus the at-the-money straddle's price
  (the move the options market expects today) that turns back, faded toward VWAP.

The options market's own activity (option_activity.py), from the recorded volume and prices:
- option-volume-surge: a sudden burst of buying in calls just above SPY (or puts just
  below it), with SPY breaking the same way: trade with the buyers.
- put-call-fade: puts outtrading calls 1.4 to 1 while SPY holds above VWAP and turns up:
  the crowd's fear isn't in the price; trade up (the mirror for a complacent crowd).

Candle patterns (patterns.py):
- star-reversal: a morning star at a 20-candle low, or an evening star at a high.
- soldiers-crows: three white soldiers with the trend up, or three black crows with it
  down.
- harami-reversal: a harami while RSI is oversold or overbought.

Other markets beside SPY (cross_market.py), recorded from 9/30/2026:
- tech-leads: QQQ reaches a new 15-minute high or low before SPY does; trade SPY's
  catch-up.
- risk-divergence: SPY at the day's high while riskier bonds fall and Treasuries rise, and
  SPY turns down: a put (the mirror image at the day's low: a call).
- vix-divergence: SPY at a half-hour high while VIX has risen 2% over it, turning down: a
  put (the mirror image at a low while VIX falls).

Order flow (order_flow.py), SPY's volume at the ask and at the bid, from 9/30/2026:
- absorption-fade: SPY at a 30-minute high while most of the half hour's volume traded at
  the bid, closing weak: fade it (the mirror image at a low).
- flow-vwap-break: a close across VWAP with at least 60% of the last 5 minutes' volume
  going its way.

Price action with the bigger picture (price_action.py): the 30-minute trend is the 30-minute
candles' 9 and 21 EMAs, started each morning from earlier days' candles:
- fvg-retest: with the 30-minute trend, a dip back into a fair value gap that holds.
- structure-break: with the 30-minute trend and higher highs and lows, a close through the
  last swing high (the mirror image for lows).
- htf-pullback: with the 30-minute trend, a dip to the 21 EMA that turns back.
- fisher-turn: the Fisher Transform turning back from a stretch, aimed at VWAP.

Filtered versions, to compare live with the originals (shared settings in strategy.py):
- vwap-trend-htf, orb-htf: vwap-trend, and the break out of the first 15 minutes' range,
  only with the 30-minute trend.
- bollinger-reversion-chop, vwap-fade-chop: fading only in a choppy, sideways market
  (Choppiness Index at least 61.8).

DAY TRADES (daytrade.py, which cites the research behind each)
- orb-day: the first 5 minutes' direction, held for the day.
- orb-30-day: a break out of the first 30 minutes' range, held for the day.
- trend-pullback: in a strong trend by ADX, the pullback to the 20 EMA ("Holy Grail").
- power-hour: at 3 PM, trade the direction of the first half hour into the close.
- news-mood: trade the pre-market headlines' direction once SPY agrees (headlines.py).
- vwap-trend-day: calls above VWAP, puts below, switching on a cross (daytrade.py).
- shock-follow: a sudden move with news behind it; trade with it (shocks.py).
- early-move: SPY moving 0.20% within 3 minutes, caught on the 5-second bar it happens: trade
  with it, stop where half the move is given back, 1 : 1, out after 10 minutes (a scalp).
- early-move-candle: the same rule decided only at each 1-minute candle's close, beside
  early-move to show what reacting sooner is worth (a scalp).
- noise-area: a break out of SPY's usual range from the open for the time of day
  (levels.py).
- trend-day-rider: a first hour much wider than usual, closing near one end: ride it
  (levels.py).
- pre-fed-drift: on a Fed decision day, a call held until just before the announcement
  (calendar_trades.py).
- turn-of-month-dip: at the turn of the month, calls only, on dips to VWAP
  (calendar_trades.py).
- stressed-breakout: the 30-minute opening range breakout, only on days VIX1D is well
  above VIX9D (the market expects a big day).
- supertrend: the Supertrend flips on 5-minute candles; its line trails as the stop
  (trend_following.py).
- donchian-breakout: the Turtles' rule on 5-minute candles: a close beyond the last 20
  candles' range, out on a cross of the 10-candle channel (trend_following.py).
- expected-move-breakout: a 5-minute close beyond the open plus or minus the day's
  expected move (the at-the-money straddle's price at 9:45): a bigger day than priced
  (gamma.py).
- breadth-breakout: a break out of the first 30 minutes' range, only when the average
  stock (RSP, IWM) is moving SPY's way too (cross_market.py).
- skew-shift: protection (puts under SPY) growing dearer against calls over it while SPY
  stands still: a put on the first turn down, trailed (calls when protection cheapens)
  (option_activity.py).

Day trades around yesterday's prices (levels.py):
- gap-fill: a modest overnight gap starting to close; trade toward yesterday's close.
- gap-and-go: a big gap breaking out of the first 5 minutes' range; trade with it.
- prev-day-breakout: a clean break beyond yesterday's high or low, on VWAP's side.

CREDIT SPREADS (spreads.py): sell options with protection bought further out, so time
decay works for us; win often and small, lose rarely and bigger.
- trend-spread: in a clear trend, a put spread under an uptrend (a call spread over a
  downtrend).
- afternoon-spread: after 2 PM, a far-out spread on the side SPY is moving away from.
- fade-spread: once SPY has moved as far as VIX1D expected today, a spread beyond it.
- iron-butterfly: late morning, sell the put and call nearest SPY with protection $4 out.
- vrp-condor: an iron condor one expected move out, only when VIX1D is well above SPY's
  recent volatility.
- post-news-condor: an iron condor 10 minutes after a scheduled release, as option prices
  deflate.
- pin-butterfly: after 2 PM, a butterfly centered on the most-held strike near SPY.
- calm-condor: an iron condor (mid-morning, SPY balanced near VWAP: a put spread below and
  a call spread above), only on days VIX1D is well below VIX9D (a calm day expected).

FROM THE INTERNET (internet.py): the setups traders on Reddit and the sites around it talk
about most, that weren't here yet, each as its most common description has it.
- ict-silver-bullet: the Inner Circle Trader's Silver Bullet: from 10 to 11 AM, a run past
  the opening half hour's high or low that turns, leaving a fair value gap; enter as price
  comes back into the gap and holds, aimed at the range's other side (a scalp).
- ten-am-reversal: a run of 0.25% or more from the open that turns around 10 AM; trade back
  toward the open (a day trade).
- turtle-soup: a poke past yesterday's high or low that closes back inside within half an
  hour; fade it (Raschke & Connors' Turtle Soup; a day trade).
- ema-clouds: Ripster's EMA clouds: with the 34-50 EMA cloud's trend, a dip into the 5-12
  cloud on 5-minute candles that closes back out; ride it (a day trade).
- daily-put-spread: the everyday trade on Reddit's r/thetagang: at 10:30, a put credit
  spread about 12-delta below SPY, out at half the credit kept or twice it lost (a spread).
- breakeven-condor: John Sandvand's breakeven iron condor: from 9:45, both sides, bought
  back once a side is worth the whole credit, so a loss is about break-even (a spread).

DEAN'S STRATEGY (deans.py): the owner's design, chosen by a search of 2023-2024 (one trade a
day, 9:45 to 11 AM, the same risk every day at 1 : 2).
- deans-strategy: the stochastic (14) crossing on 1-minute candles, with the 20 EMA on the
  50's side and RSI (7) on 50's side on 5-minute candles agreeing; one contract $1 in the
  money, out at $1.00 lost or $2.00 made, else at 3:45 PM (a day trade).

FROM TRADINGVIEW (tradingview.py): the owner's TradingView picks, one at a time, each rule
written down before it was tested (docs/TRADINGVIEW.md).
- exhaustion-9: after DeMARK's paid 9-13, as DeMARK describes it: a perfected 9 Setup on
  5-minute candles counted on through the days; trade the turn, stop at its risk level
  (a day trade).
- exhaustion-13: the same count's Sequential 13 Countdown; trade the turn, stop at its risk
  level (a day trade).
- exhaustion-13-strict: the same count's Combo 13, its stricter countdown; trade the turn, stop
  at its risk level (a day trade).
- rolling-profile: Zeiierman's open-source Rolling Candle Profile (buying and selling pressure
  spread into 12 bands between its EMA and the candle): its BUY and SELL on 5-minute candles,
  stop past its EMA or the last 5 candles' extreme (a day trade).
- sr-bounce: Zeiierman's open-source Buyers & Sellers Profile + Dynamic S/R (swing highs and
  lows moved to the strongest nearby volume and scored): a call when a 5-minute candle dips to
  an active support and closes back above it, a put at a resistance, stop just past (a day
  trade).
- sr-break: the same levels: a call when a close breaks through a resistance, a put through a
  support, stop just back past the level (a day trade).
- wyckoff: theUltimator5's open-source Wyckoff (a climax, its range, a Spring or test, a sign of
  strength): a call on its long entry, a put on its short entry, on 5-minute candles, stop just
  past the test or last point of support that qualified it (a day trade).
- lux-ema-cross: LuxAlgo's open-source Universal Signal Backtester at its defaults: the 9 EMA
  crossing the 21 on 5-minute candles, a call on a cross up, a put on a cross down, the stop 1.5
  ATRs away (a day trade).
- thermal-bounce: BigBeluga's open-source Liquidity Thermal Map: SPY dips to the busiest volume
  band of the last 300 5-minute candles and closes back above it: a call (or the mirror from
  below: a put), stop past the band (a day trade).
- thermal-break: the same band given way: a close through it, a put below it or a call above,
  stop back past its far side (a day trade).
- swing-poc-bounce: BigBeluga's open-source Swing Profile: SPY comes back to the busiest price of
  the last finished swing and turns there: a call off it from above, a put from below (a day
  trade).
- swing-poc-break: the same price given way: a close through it, a put below or a call above,
  stop just back past it (a day trade).
- flux-bias: Flux Charts' open-source Market Structure Dashboard's Trend Bias (structure, order
  blocks, fair value gaps and swings from 5 minutes to the week, weighted): a call as it turns
  BULLISH, a put as it turns BEARISH, stop past the 5-minute swing (a day trade).
- breakout-channels: AlgoAlpha's open-source Smart Money Breakout Channels: a quiet spell's range
  broken by a candle's middle: a call above it, a put below, stop just back inside (a day trade).
- exhaustion-9-pairs-scalp: a forward test (docs/TRADINGVIEW-PAIRS.md): DeMARK's perfected 9 on
  5-minute candles traded the other way once the next candles confirm it, only with SPY above VWAP
  and MACD rising its way (or the mirror); out at half its risk or after 30 minutes (a scalp).
- exhaustion-9-pairs-day: the same on 3-minute candles, once a day; out at 3 times its risk or
  the close (a day trade).
- rolling-profile-pairs-scalp: a forward test: the Rolling Candle Profile's BUY and SELL on
  5-minute candles only when ADX shows a strong trend its way and MACD agrees; out at 1 times its
  risk or after 30 minutes (a scalp).
- rolling-profile-pairs-day: its BUY and SELL on 3-minute candles only in a strong, trending
  market its way; out at 3 times its risk or the close (a day trade).
- sr-bounce-pairs-scalp: a forward test: a bounce off a profile-guided level traded the other way
  (betting the level gives way) only on a strong trend that way with MACD agreeing; out at 1
  times its risk or after 30 minutes (a scalp).
- sr-break-pairs-day: a close through a profile-guided level confirmed by the next candles,
  mornings, once a day; out at 3 times its risk (the stop 1.5 times as far) or the close (a day
  trade).
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from datetime import time, timedelta

from spy0dte import (
    cross_market,
    deans,
    gamma,
    internet,
    option_activity,
    order_flow,
    oscillators,
    patterns,
    pivots,
    price_action,
    tradingview,
    trend_following,
    volume_flow,
)
from spy0dte.calendar_trades import PreFedDrift, TurnOfMonthDip
from spy0dte.confluence import combo, combo_name
from spy0dte.daytrade import NewsMood, OrbDay, PowerHour, TrendPullback, VwapTrendDay
from spy0dte.levels import GapAndGo, GapFill, NoiseArea, PrevDayBreakout, TrendDayRider
from spy0dte.momentum import (
    EmaCross,
    InsideBar,
    LateDayBreakout,
    MacdMomentum,
    Squeeze,
    VwapBounce,
)
from spy0dte.orb import OpeningRangeBreakout, OrbFailure, OrbSettings
from spy0dte.reversion import BollingerReversion, Rsi2Pullback, VwapFade
from spy0dte.shocks import EarlyMove, EarlyMoveCandle, ShockFade, ShockFollow
from spy0dte.spreads import (
    AfternoonSpread,
    CondorSettings,
    FadeSpread,
    IronButterfly,
    IronCondor,
    PinButterfly,
    PostNewsCondor,
    TrendSpread,
    VrpCondor,
)
from spy0dte.strategy import OptionScalper, VwapPullback, VwapPullbackSettings

# The first strategy, fixed for what its first live day showed: it needs a clear trend
# instead of any faint one, puts the stop just past the pullback candle rather than inside
# normal noise, aims for twice the risk, stops entering at 2 PM before same-day options
# decay fastest, and skips trades whose target wouldn't cover the spread and fees 3 times.
VWAP_TREND = VwapPullbackSettings(
    min_trend_atr=0.3,
    min_vwap_distance_atr=0.5,
    stop_mode="candle",
    stop_buffer_atr=0.25,
    target_r=2.0,
    last_entry=time(14, 0),
    min_reward_to_cost=3.0,
)

STRATEGIES: dict[str, Callable[[], OptionScalper]] = {
    "vwap-trend": lambda: VwapPullback(VWAP_TREND, name="vwap-trend"),
    "vwap-pullback": lambda: VwapPullback(),
    "orb-5": lambda: OpeningRangeBreakout(
        OrbSettings(range_minutes=5, first_entry=time(9, 35)), name="orb-5"
    ),
    "orb-30": lambda: OpeningRangeBreakout(
        OrbSettings(range_minutes=30, first_entry=time(10, 0), last_entry=time(12, 0)),
        name="orb-30",
    ),
    "vwap-bounce": lambda: VwapBounce(),
    "ema-cross": lambda: EmaCross(),
    "macd-momentum": lambda: MacdMomentum(),
    "squeeze": lambda: Squeeze(),
    "inside-bar": lambda: InsideBar(),
    "lotto-breakout": lambda: LateDayBreakout(),
    "shock-fade": lambda: ShockFade(),
    "vwap-fade": lambda: VwapFade(),
    "bollinger-reversion": lambda: BollingerReversion(),
    "rsi2-pullback": lambda: Rsi2Pullback(),
    "orb-failure": lambda: OrbFailure(),
    # oscillators
    "stoch-pullback": lambda: oscillators.StochPullback(),
    "cci-breakout": lambda: oscillators.CciBreakout(),
    "cci-reversal": lambda: oscillators.CciReversal(),
    "williams-r": lambda: oscillators.WilliamsRTurn(),
    "mfi-reversal": lambda: oscillators.MfiReversal(),
    "ultimate-oscillator": lambda: oscillators.UltimateReversal(),
    "trix-cross": lambda: oscillators.TrixCross(),
    # trend following
    "psar-flip": lambda: trend_following.PsarFlip(),
    "ichimoku-tk": lambda: trend_following.IchimokuTK(),
    "ichimoku-breakout": lambda: trend_following.IchimokuBreakout(),
    "keltner-breakout": lambda: trend_following.KeltnerBreakout(),
    "hull-turn": lambda: trend_following.HullTurn(),
    "kama-cross": lambda: trend_following.KamaCross(),
    "aroon-trend": lambda: trend_following.AroonTrend(),
    "vortex-cross": lambda: trend_following.VortexCross(),
    "heikin-ashi": lambda: trend_following.HeikinAshiTrend(),
    "ema-ribbon": lambda: trend_following.EmaRibbon(),
    "regression-channel": lambda: trend_following.RegressionChannel(),
    "elder-impulse": lambda: trend_following.ElderImpulse(),
    "triple-screen": lambda: trend_following.TripleScreen(),
    # volume
    "obv-breakout": lambda: volume_flow.ObvBreakout(),
    "cmf-trend": lambda: volume_flow.CmfTrend(),
    "vwap-reclaim": lambda: volume_flow.VwapReclaim(),
    "value-area": lambda: volume_flow.ValueArea(),
    "volume-spike": lambda: volume_flow.VolumeSpike(),
    # price levels
    "pivot-bounce": lambda: pivots.PivotBounce(),
    "pivot-breakout": lambda: pivots.PivotBreakout(),
    "camarilla": lambda: pivots.Camarilla(),
    "fib-retracement": lambda: pivots.FibRetracement(),
    # candle patterns
    "star-reversal": lambda: patterns.StarReversal(),
    "soldiers-crows": lambda: patterns.SoldiersCrows(),
    "harami-reversal": lambda: patterns.HaramiReversal(),
    # options dealers' positioning and the expected move
    "gamma-fade": lambda: gamma.GammaFade(),
    "gamma-walls": lambda: gamma.GammaWalls(),
    "expected-move-fade": lambda: gamma.ExpectedMoveFade(),
}

# Confluence strategies: which indicators must agree before entering.
# On 2026-10-17, 22 look-alikes were taken off this list, among them 13 combinations: each
# made mostly the same trades as another (overlap.py), and the one that stands for its group
# was kept, chosen by likeness, not results: combo-vwap-ema-rsi-macd for its six,
# combo-cci-ema-volume for four, and so on; also orb, stoch-rsi, awesome-oscillator,
# gamma-breakout, iron-condor, ema-cross-htf, macd-momentum-htf, keltner-breakout-trend and
# vwap-trend-vix. Their classes are still here, so any can come back.
COMBOS = [
    # two indicators
    ("macd", "rsi"),  # momentum: MACD's direction with RSI in its healthy range
    # three indicators
    # four indicators
    ("vwap", "ema", "rsi", "macd"),  # trend and momentum, all four lined up
    # with the newer indicators
    ("psar", "adx", "ema"),
    ("stoch", "vwap", "ema"),  # the Stochastic turning with the trend
    ("heikin", "supertrend"),
    ("cci", "ema", "volume"),
    ("supertrend", "ichimoku", "obv", "adx"),  # four trend readings lined up
    # the bigger picture, market structure, order flow, and breadth
    ("htf", "vwap", "ema"),  # the 30-minute trend, VWAP's side, and the EMAs agreeing
    ("htf", "macd", "volume"),  # momentum turning the bigger trend's way, on heavy volume
    ("htf", "structure", "pattern"),  # higher highs and lows, timed by a confirmation candle
    ("htf", "fisher"),  # a Fisher turn in the 30-minute trend's direction
    ("chop", "supertrend", "macd"),  # the Supertrend and MACD, only in a trending market
    ("breadth", "htf", "vwap"),  # the average stock, the 30-minute trend, and VWAP
    ("structure", "vwap", "volume"),
]
for _indicators in COMBOS:
    STRATEGIES[combo_name(_indicators)] = lambda i=_indicators: combo(*i)

# VIX term structure regimes: VIX1D / VIX9D, today's expected move against the next nine
# days'. Used with `vix_term_range`, or `spy0dte-compare --regime NAME`.
REGIMES: dict[str, tuple[float, float]] = {
    "calm": (0.0, 0.85),  # the market expects a quieter day than usual
    "stressed": (1.1, 99.0),  # it expects a bigger one
}

# Day trades.
STRATEGIES |= {
    "orb-day": lambda: OrbDay(),
    "orb-30-day": lambda: OpeningRangeBreakout(
        OrbSettings(
            style="day",
            range_minutes=30,
            first_entry=time(10, 0),
            last_entry=time(12, 0),
            max_hold=timedelta(hours=6),
            target_ranges=3.0,
            trail_r=1.0,
        ),
        name="orb-30-day",
    ),
    "trend-pullback": lambda: TrendPullback(),
    "power-hour": lambda: PowerHour(),
    "news-mood": lambda: NewsMood(),
    "gap-fill": lambda: GapFill(),
    "gap-and-go": lambda: GapAndGo(),
    "prev-day-breakout": lambda: PrevDayBreakout(),
    "noise-area": lambda: NoiseArea(),
    "vwap-trend-day": lambda: VwapTrendDay(),
    "shock-follow": lambda: ShockFollow(),
    "early-move": lambda: EarlyMove(),
    "early-move-candle": lambda: EarlyMoveCandle(),
    "supertrend": lambda: trend_following.SupertrendFlip(),
    "donchian-breakout": lambda: trend_following.DonchianBreakout(),
    "expected-move-breakout": lambda: gamma.ExpectedMoveBreakout(),
    "trend-day-rider": lambda: TrendDayRider(),
    "pre-fed-drift": lambda: PreFedDrift(),
    "turn-of-month-dip": lambda: TurnOfMonthDip(),
    "stressed-breakout": lambda: OpeningRangeBreakout(
        OrbSettings(
            style="day",
            range_minutes=30,
            first_entry=time(10, 0),
            last_entry=time(12, 0),
            max_hold=timedelta(hours=6),
            target_ranges=3.0,
            trail_r=1.0,
            vix_term_range=REGIMES["stressed"],
        ),
        name="stressed-breakout",
    ),
}

# Credit spreads.
STRATEGIES |= {
    "trend-spread": lambda: TrendSpread(),
    "afternoon-spread": lambda: AfternoonSpread(),
    "fade-spread": lambda: FadeSpread(),
    "iron-butterfly": lambda: IronButterfly(),
    "vrp-condor": lambda: VrpCondor(),
    "post-news-condor": lambda: PostNewsCondor(),
    "pin-butterfly": lambda: PinButterfly(),
    "calm-condor": lambda: IronCondor(
        CondorSettings(last_entry=time(12, 0), vix_term_range=REGIMES["calm"]), "calm-condor"
    ),
}

# Other markets and SPY's order flow (markets.py), recorded from 9/30/2026.
STRATEGIES |= {
    "tech-leads": lambda: cross_market.TechLeads(),
    "risk-divergence": lambda: cross_market.RiskDivergence(),
    "absorption-fade": lambda: order_flow.AbsorptionFade(),
    "flow-vwap-break": lambda: order_flow.FlowVwapBreak(),
    "breadth-breakout": lambda: cross_market.BreadthBreakout(),
    "vix-divergence": lambda: cross_market.VixDivergence(),
}

# The options market's own activity (option_activity.py), from the recorded snapshots.
STRATEGIES |= {
    "option-volume-surge": lambda: option_activity.OptionVolumeSurge(),
    "put-call-fade": lambda: option_activity.PutCallFade(),
    "skew-shift": lambda: option_activity.SkewShift(),
}

# Price action with the bigger picture (price_action.py).
STRATEGIES |= {
    "fvg-retest": lambda: price_action.FvgRetest(),
    "structure-break": lambda: price_action.StructureBreak(),
    "htf-pullback": lambda: price_action.HtfPullback(),
    "fisher-turn": lambda: price_action.FisherTurn(),
}

# From the internet: the most talked-about setups that weren't here (internet.py, 10/28/2026).
STRATEGIES |= {
    "ict-silver-bullet": lambda: internet.SilverBullet(),
    "ten-am-reversal": lambda: internet.TenAmReversal(),
    "turtle-soup": lambda: internet.TurtleSoup(),
    "ema-clouds": lambda: internet.EmaClouds(),
    "daily-put-spread": lambda: internet.DailyPutSpread(),
    "breakeven-condor": lambda: internet.BreakevenCondor(),
}

# From TradingView: the owner's picks, one at a time (tradingview.py, docs/TRADINGVIEW.md).
STRATEGIES |= {
    "exhaustion-9": lambda: tradingview.ExhaustionNine(),
    "exhaustion-13": lambda: tradingview.ExhaustionThirteen(),
    "exhaustion-13-strict": lambda: tradingview.ExhaustionThirteenStrict(),
    "rolling-profile": lambda: tradingview.RollingProfile(),
    "sr-bounce": lambda: tradingview.ProfileBounce(),
    "sr-break": lambda: tradingview.ProfileBreak(),
    "wyckoff": lambda: tradingview.WyckoffEntry(),
    "lux-ema-cross": lambda: tradingview.LuxEmaCross(),
    "thermal-bounce": lambda: tradingview.ThermalBounce(),
    "thermal-break": lambda: tradingview.ThermalBreak(),
    "swing-poc-bounce": lambda: tradingview.SwingPocBounce(),
    "swing-poc-break": lambda: tradingview.SwingPocBreak(),
    "flux-bias": lambda: tradingview.FluxBias(),
    "breakout-channels": lambda: tradingview.BreakoutChannelsEntry(),
    # The paired finalists' forward test (docs/TRADINGVIEW-PAIRS.md), from 2026-11-10.
    "exhaustion-9-pairs-scalp": lambda: tradingview.PairedNineScalp(),
    "exhaustion-9-pairs-day": lambda: tradingview.PairedNineDay(),
    "rolling-profile-pairs-scalp": lambda: tradingview.PairedRollingScalp(),
    "rolling-profile-pairs-day": lambda: tradingview.PairedRollingDay(),
    "sr-bounce-pairs-scalp": lambda: tradingview.PairedBounceScalp(),
    "sr-break-pairs-day": lambda: tradingview.PairedBreakDay(),
}

# Dean's Strategy (deans.py, 11/7/2026): the owner's design, its rule chosen by deans_search.py.
STRATEGIES["deans-strategy"] = deans.deans_strategy


def filtered(base, name: str, **settings) -> Callable[[], OptionScalper]:
    """The strategy called `base` (or made by it, when it's a class), renamed `name`, with
    some shared settings changed."""

    def make() -> OptionScalper:
        strategy = STRATEGIES[base]() if isinstance(base, str) else base()
        strategy.s = dataclasses.replace(strategy.s, **settings)
        strategy.name = name
        return strategy

    return make


# Filtered versions of a few strategies, traded beside the originals to compare.
STRATEGIES |= {
    "vwap-trend-htf": filtered("vwap-trend", "vwap-trend-htf", htf_filter=True),
    "orb-htf": filtered(OpeningRangeBreakout, "orb-htf", htf_filter=True),
    "bollinger-reversion-chop": filtered(
        "bollinger-reversion", "bollinger-reversion-chop", min_chop=61.8
    ),
    "vwap-fade-chop": filtered("vwap-fade", "vwap-fade-chop", min_chop=61.8),
    "combo-vix-vwap-ema": lambda: combo("vix", "vwap", "ema"),
}

# Strategies built in the app (custom.py), saved in data/custom/strategies.json.
_CUSTOM: set[str] = set()


def reload_custom(data_dir=None) -> None:
    """(Re)load the saved custom strategies into STRATEGIES, e.g. after one is saved."""
    from spy0dte import custom

    for name in _CUSTOM:
        STRATEGIES.pop(name, None)
    folder = data_dir if data_dir is not None else custom.data_dir()
    made = {n: f for n, f in custom.factories(folder).items() if n not in STRATEGIES}
    STRATEGIES.update(made)
    _CUSTOM.clear()
    _CUSTOM.update(made)


reload_custom()

STYLES = {
    "scalp": "Scalps: quick trades, out within minutes",
    "day": "Day trades: held up to hours",
    "spread": "Credit spreads: selling options, time decay on our side",
}

# Risk profiles to test on every strategy (`spy0dte-compare --risk NAME`), from the
# risk controls every strategy shares (strategy.py).
RISK_PROFILES: dict[str, dict] = {
    # Win often, win small: in-the-money options (they move more steadily with SPY and lose
    # less of their price to time), targets 60% as far away, a trailing stop that locks in
    # profit early, and out if the option loses a quarter of its price.
    "low": {"strike_offset": 1, "target_scale": 0.6, "trail_r": 1.0, "premium_stop": 0.25},
    # Win rarely, win big: options two strikes out of the money (cheap, and they multiply
    # when SPY moves), targets twice as far away, and out if the option loses 60%.
    "high": {"strike_offset": -2, "target_scale": 2.0, "premium_stop": 0.6},
}

# Parts of the day to test strategies in (`spy0dte-compare --hours NAME`), New York time.
# SPY typically moves most in the first hour and the last, and least over lunch; whether
# a strategy does better in the busy hours is for backtests to show.
HOURS: dict[str, tuple[tuple[time, time], ...]] = {
    "open": ((time(9, 30), time(10, 30)),),  # the first hour
    "morning": ((time(9, 30), time(11, 30)),),
    "no-lunch": ((time(9, 30), time(11, 30)), (time(13, 30), time(16, 0))),
    "afternoon": ((time(13, 30), time(16, 0)),),
}

# The one the paper trader runs unless told otherwise.
DEFAULT_STRATEGY = "vwap-trend"


def make_strategy(
    name: str,
    hours: str | None = None,
    risk: str | None = None,
    regime: str | None = None,
    **settings,
) -> OptionScalper:
    """The strategy called `name`, with any of its settings replaced, e.g. `trail_r=1.0`
    (0 turns trailing off) or `strike_offset=1`. `hours`, a name from HOURS, limits when
    it may enter; `risk`, a name from RISK_PROFILES, applies that profile's settings
    (settings given here win). Settings given as None stay as they are."""
    strategy = STRATEGIES[name]()
    changes = dict(RISK_PROFILES[risk]) if risk else {}
    changes |= {key: value for key, value in settings.items() if value is not None}
    if hours is not None:
        changes["entry_windows"] = HOURS[hours]
    if regime is not None:
        changes["vix_term_range"] = REGIMES[regime]
    if changes:
        strategy.s = dataclasses.replace(strategy.s, **changes)
    return strategy


def style_of(name: str) -> str:
    """ "scalp" or "day"."""
    return STRATEGIES[name]().s.style
