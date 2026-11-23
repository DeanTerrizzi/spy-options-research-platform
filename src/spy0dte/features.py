"""What the market looked like when a strategy decided to trade: the facts machine learning
learns from.

Every value is known at the moment of entry, never after, so a model trained on them can't
cheat by peeking at the future. Directional values are flipped for puts, so "with the
trend" reads the same for calls and puts, and one model can learn from both.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, time, timedelta

from spy0dte.flows import OptionFlows
from spy0dte.headlines import HeadlineStore
from spy0dte.market import DailyHistory
from spy0dte.markets import Markets
from spy0dte.models import ET, Bar, Quote, parse_option_symbol
from spy0dte.news import EconomicEvent
from spy0dte.options import (
    SECONDS_PER_YEAR,
    expected_daily_move,
    greeks,
    implied_vol,
    intrinsic,
)
from spy0dte.overnight import Briefing
from spy0dte.seasonality import is_fed_day, monthly_expiration, turn_of_month

RECENT_NEWS = timedelta(minutes=30)

# Each feature, with the plain-English phrase used to explain what a model learned.
FEATURES = {
    "minutes_since_open": "later in the day",
    "volatility": "SPY moving more per candle (ATR as % of price)",
    "trend_strength": "the EMAs pointing further in the trade's direction",
    "vwap_distance": "price further from VWAP in the trade's direction",
    "rsi_momentum": "RSI further toward the trade's direction",
    "volume_ratio": "heavier volume on the entry candle",
    "candle_strength": "the entry candle's body pointing more in the trade's direction",
    "day_move": "SPY having already moved further today in the trade's direction",
    "recent_move": "SPY having moved further in the trade's direction over 5 candles",
    "risk_atr": "a wider stop",
    "reward_risk": "a bigger target relative to the stop",
    "spread_cents": "a wider bid/ask spread on the option",
    "option_price": "a pricier option",
    "is_call": "calls rather than puts",
    "news_day": "a day with high-impact economic news",
    "news_recent": "medium- or high-impact news in the last 30 minutes",
    "premarket_mood": "pre-market headlines leaning the trade's way",
    "recent_mood": "the last hour's headlines leaning the trade's way",
    "news_flow": "more market headlines in the last hour",
    "iv": "higher implied volatility on the option",
    "delta": "an option that moves more with SPY (higher delta)",
    "theta_share": "the option losing more of its price per hour to time decay",
    "extrinsic_share": "more of the option's price being time value",
    "minutes_to_close": "more time left before the options expire",
    "vix1d": "a bigger expected move today (VIX1D)",
    "vix_ratio": "today's expected move being big next to the month's (VIX1D / VIX)",
    "move_used": "SPY having already used more of today's expected move",
    "gap": "SPY opening further in the trade's direction from yesterday's close",
    "prev_day": "SPY having moved further in the trade's direction yesterday",
    "trend_5d": "SPY further above its 5-day average, in the trade's direction",
    "trend_20d": "SPY further above its 20-day average, in the trade's direction",
    "prev_range": "price further through yesterday's range in the trade's direction",
    "overnight_sentiment": "the morning briefing's overnight sentiment leaning the trade's way",
    "futures_overnight": "S&P 500 futures having moved overnight in the trade's direction",
    "vix_change": "VIX higher than yesterday's close",
    "put_call_volume": "more puts than calls traded today",
    "pin_distance": "the most-held strike further in the trade's direction",
    "vix_term": "today's expected move high next to the next nine days' (VIX1D / VIX9D)",
    "fed_day": "a Fed decision day",
    "turn_of_month": "the turn of the month (its last trading day or the next month's first 3)",
    "monthly_expiration": "monthly options expiration (the third Friday)",
    # Related markets and SPY's order flow (markets.py), recorded from 9/30/2026
    "breadth": "the average stock (RSP) moving further today in the trade's direction",
    "tech_move": "big tech (QQQ) moving further today in the trade's direction",
    "bonds_mood": "the bond market leaning the trade's way (riskier bonds against Treasuries)",
    "order_flow": "more of the last 15 minutes' volume traded the trade's way",
    # The bigger picture and the market's mood (indicators.py)
    "htf_trend": "the 30-minute trend pointing the trade's way",
    "choppiness": "a choppier market (the Choppiness Index; trending markets score low)",
    # VIX during the day (the options market's fear gauge)
    "vix_move": "VIX moving the trade's way over 15 minutes (falling for calls, rising for puts)",
    "vix_divergence": "SPY and VIX moving the same way over 15 minutes (a warning sign)",
}


@dataclass(frozen=True, slots=True)
class MarketState:
    """What else the bot knew at entry, beyond the day's chart."""

    daily: DailyHistory | None = None  # SPY's daily history
    vix: float | None = None
    vix1d: float | None = None
    day_high: float | None = None  # SPY's range so far today
    day_low: float | None = None
    close_at: datetime | None = None  # when today's options expire
    briefing: Briefing | None = None  # the morning briefing, if made by now
    flows: OptionFlows | None = None  # option volume and open interest by strike
    vix9d: float | None = None
    markets: Markets | None = None  # related markets and SPY's order flow
    htf_trend: int = 0  # the 30-minute trend: +1 up, -1 down, 0 unclear
    choppiness: float | None = None  # the Choppiness Index of the strategy's candles
    vix_15m: float | None = None  # VIX's move over the last 15 minutes, as a fraction
    spy_15m: float | None = None  # SPY's


def entry_features(
    direction: int,
    stop: float,
    target: float,
    candle: Bar,
    recent: Sequence[Bar],
    day_open: float,
    ema_fast: float | None,
    ema_slow: float | None,
    vwap: float | None,
    rsi: float | None,
    atr: float | None,
    quote: Quote,
    now: datetime,
    news: Sequence[EconomicEvent] = (),
    headlines: HeadlineStore | None = None,
    market: MarketState | None = None,
) -> dict[str, float]:
    """The facts about one entry, keyed like `FEATURES`."""
    close = candle.close
    atr = atr or 0.0
    per_atr = 1 / atr if atr > 0 else 0.0
    local = now.astimezone(ET)
    earlier = [c.volume for c in list(recent)[-21:-1]]
    rng = candle.high - candle.low
    five_ago = list(recent)[-6].close if len(recent) >= 6 else recent[0].open
    risk = abs(close - stop)
    headlines = headlines or HeadlineStore()
    premarket, recent_mood = headlines.premarket_mood(now), headlines.recent_mood(now)
    return {
        "minutes_since_open": (local.hour * 60 + local.minute) - (9 * 60 + 30),
        "volatility": atr / close * 100 if close else 0.0,
        "trend_strength": (ema_fast - ema_slow) * per_atr * direction
        if ema_fast is not None and ema_slow is not None
        else 0.0,
        "vwap_distance": (close - vwap) * per_atr * direction if vwap is not None else 0.0,
        "rsi_momentum": (rsi - 50) * direction if rsi is not None else 0.0,
        "volume_ratio": candle.volume / (sum(earlier) / len(earlier)) if earlier else 1.0,
        "candle_strength": (close - candle.open) / rng * direction if rng > 0 else 0.0,
        "day_move": (close - day_open) * per_atr * direction,
        "recent_move": (close - five_ago) * per_atr * direction,
        "risk_atr": risk * per_atr,
        "reward_risk": abs(target - close) / risk if risk > 0 else 0.0,
        "spread_cents": (quote.ask - quote.bid) * 100,
        "option_price": quote.mid,
        "is_call": 1.0 if direction > 0 else 0.0,
        "news_day": float(any(e.impact == "high" for e in news)),
        "news_recent": float(
            any(e.impact != "low" and now - RECENT_NEWS <= e.when <= now for e in news)
        ),
        "premarket_mood": premarket.score * direction if premarket else 0.0,
        "recent_mood": recent_mood.score * direction if recent_mood else 0.0,
        "news_flow": float(headlines.flow(now)),
        **_option_features(quote, close, now, market or MarketState()),
        **_regime_features(close, market or MarketState()),
        **_trend_features(direction, close, day_open, now, market or MarketState()),
        **_overnight_features(direction, (market or MarketState()).briefing),
        **_flow_features(direction, close, now, (market or MarketState()).flows),
        **_calendar_features(now, news, market or MarketState()),
        **_markets_features(direction, now, (market or MarketState()).markets),
        "htf_trend": float((market or MarketState()).htf_trend * direction),
        "choppiness": (market or MarketState()).choppiness or 50.0,
        **_vix_features(direction, market or MarketState()),
    }


def _vix_features(direction: int, m: MarketState) -> dict:
    vix, spy = m.vix_15m, m.spy_15m
    together = (
        vix is not None and spy is not None and abs(vix) > 0.005 and abs(spy) > 0.0005
        and (vix > 0) == (spy > 0)
    )  # fmt: skip
    return {
        "vix_move": -vix * 100 * direction if vix is not None else 0.0,
        "vix_divergence": 1.0 if together else 0.0,
    }


def _markets_features(direction: int, now: datetime, markets: Markets | None) -> dict:
    """Related markets and order flow as known at `now`, in percent, flipped for puts; 0
    when not recorded (before 9/30/2026)."""
    m = markets or Markets()
    breadth, tech = m.change("RSP", now), m.change("QQQ", now)
    credit, treasuries = m.change("HYG", now, 30), m.change("TLT", now, 30)
    share = m.buying_share(now, 15)
    return {
        "breadth": breadth * 100 * direction if breadth is not None else 0.0,
        "tech_move": tech * 100 * direction if tech is not None else 0.0,
        "bonds_mood": (credit - treasuries) * 100 * direction
        if credit is not None and treasuries is not None
        else 0.0,
        "order_flow": (share - 0.5) * direction if share is not None else 0.0,
    }


def _calendar_features(now: datetime, news: Sequence[EconomicEvent], m: MarketState) -> dict:
    day = now.astimezone(ET).date()
    return {
        "vix_term": m.vix1d / m.vix9d if m.vix1d and m.vix9d else 0.0,
        "fed_day": float(is_fed_day(day, news)),
        "turn_of_month": float(turn_of_month(day)),
        "monthly_expiration": float(monthly_expiration(day)),
    }


def _flow_features(direction: int, spot: float, now: datetime, flows: OptionFlows | None):
    if flows is None:
        return {"put_call_volume": 0.0, "pin_distance": 0.0}
    ratio = flows.put_call_volume(now)
    pin = flows.pin_strike(now, spot)
    return {
        "put_call_volume": ratio or 0.0,
        "pin_distance": (pin - spot) / spot * 100 * direction if pin else 0.0,
    }


def _overnight_features(direction: int, b: Briefing | None) -> dict:
    if b is None:
        return {"overnight_sentiment": 0.0, "futures_overnight": 0.0, "vix_change": 0.0}
    return {
        "overnight_sentiment": (b.score or 0.0) * direction,
        "futures_overnight": (b.futures or 0.0) * direction,
        "vix_change": b.vix_change or 0.0,
    }


def _option_features(quote: Quote, spot: float, now: datetime, m: MarketState) -> dict:
    local = now.astimezone(ET)
    close_at = m.close_at or datetime.combine(local.date(), time(16, 0), tzinfo=ET)
    seconds = max((close_at - now).total_seconds(), 60.0)
    parsed = parse_option_symbol(quote.symbol)
    price = quote.mid
    features = {
        "iv": 0.0,
        "delta": 0.0,
        "theta_share": 0.0,
        "extrinsic_share": 0.0,
        "minutes_to_close": seconds / 60,
    }
    if parsed is None or price <= 0:
        return features
    _, right, strike = parsed
    features["extrinsic_share"] = max(price - intrinsic(spot, strike, right), 0.0) / price
    years = seconds / SECONDS_PER_YEAR
    vol = implied_vol(price, spot, strike, years, right)
    if vol is not None:
        g = greeks(spot, strike, years, vol, right)
        features |= {"iv": vol, "delta": abs(g.delta), "theta_share": -g.theta_per_hour / price}
    return features


def _regime_features(spot: float, m: MarketState) -> dict:
    move_used = 0.0
    if m.vix1d and m.day_high is not None and m.day_low is not None:
        move_used = (m.day_high - m.day_low) / expected_daily_move(spot, m.vix1d)
    return {
        "vix1d": m.vix1d or 0.0,
        "vix_ratio": m.vix1d / m.vix if m.vix1d and m.vix else 0.0,
        "move_used": move_used,
    }


def _trend_features(
    direction: int, close: float, day_open: float, now: datetime, m: MarketState
) -> dict:
    past = m.daily.before(now.astimezone(ET).date(), 20) if m.daily else []
    if not past:
        return {k: 0.0 for k in ("gap", "prev_day", "trend_5d", "trend_20d", "prev_range")}
    prev = past[-1]

    def pct(a: float, b: float) -> float:
        return (a / b - 1) * 100 * direction if b else 0.0

    def average(bars) -> float:
        return sum(b.close for b in bars) / len(bars)

    span = prev.high - prev.low
    through = (close - prev.low) / span if span > 0 else 0.5
    return {
        "gap": pct(day_open, prev.close),
        "prev_day": pct(prev.close, prev.open),
        "trend_5d": pct(prev.close, average(past[-5:])),
        "trend_20d": pct(prev.close, average(past)),
        "prev_range": through if direction > 0 else 1 - through,
    }
