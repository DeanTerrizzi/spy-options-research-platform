"""Credit spreads: sell same-day options instead of buying them, so time decay works for us.

A put credit spread sells a put below SPY's price and buys a cheaper put a few dollars
further below as protection; it keeps the money collected (the credit) if SPY stays above
the sold strike. A call credit spread is the mirror image above the price, and an iron
condor sells both, betting SPY stays between them. The bought option caps the loss at the
distance between the strikes minus the credit, so the risk is known up front; a sold
option without that protection is never allowed (see risk.py).

They win often and small, and lose rarely but bigger: each loss can take several wins to
make back. Research finds sellers of same-day options do earn a premium, but a small one
after trading costs (Bandi, Fusari & Renò, "0DTE Option Pricing"). The legs are filled
together as one order, each at its own bid or ask, as pessimistically as single options.

Exits follow common 0DTE practice: buy the spread back once half the credit is kept, or
once the loss equals the credit, or if SPY crosses a sold strike, and always by the 3:45 PM
flatten, which also avoids being assigned shares at expiry.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from datetime import datetime, time, timedelta

from spy0dte.engine import TradingEngine
from spy0dte.features import entry_features
from spy0dte.models import ET, Bar, Fill, Leg, Quote, Side, SpreadOrder
from spy0dte.momentum import trend_direction
from spy0dte.options import SECONDS_PER_YEAR, expected_daily_move, greeks, implied_vol
from spy0dte.strategy import (
    JournalEntry,
    OptionScalper,
    ScalperSettings,
    Setup,
    Snapshot,
    TradePlan,
    _PendingEntry,
    closing_order,
)

log = logging.getLogger("spy0dte.strategy")

BULLISH, BEARISH, NEUTRAL = 1, -1, 0  # sell a put spread, a call spread, or both


@dataclass(frozen=True, slots=True)
class SpreadSettings(ScalperSettings):
    style: str = "spread"
    # 5-minute candles, with indicator periods short enough to be ready by mid-morning.
    candle_minutes: int = 5
    ema_fast: int = 5
    ema_slow: int = 12
    rsi_period: int = 6
    atr_period: int = 6
    first_entry: time = time(10, 30)
    last_entry: time = time(13, 30)
    max_hold: timedelta = timedelta(hours=6)  # in practice, until the 3:45 PM flatten
    max_trades_per_day: int = 1
    cooldown_candles: int = 1
    short_delta: float = 0.15  # sell the option about this likely to end in the money
    width: float = 2.0  # dollars between the sold and the bought strike
    # Skip unless the total credit is at least this share of the width: the most that can
    # be lost is the width minus the credit (only one side of a condor can lose). Real
    # same-day SPY spreads $2 wide paid about 5% (sold option ~0.10 delta), 8% (~0.15),
    # and 12% (~0.20) on 2026-09-29 at 10 AM; a $4-wing butterfly paid 56%.
    min_credit_share: float = 0.04
    take_profit: float = 0.5  # buy back once this share of the credit is kept
    stop_loss: float = 1.0  # buy back once the loss is this many times the credit
    stop_at_short_strike: bool = True  # buy back if SPY crosses a sold strike
    at_the_money: bool = False  # sell the strike nearest SPY instead of choosing by delta


@dataclass(slots=True)
class _SpreadPosition:
    symbol: str  # the legs' symbols joined with "/", as the engine names the trade
    legs: tuple[Leg, ...]
    shorts: list[tuple[str, float]]  # each sold option's type and strike
    opened: datetime | None = None
    credit: float = 0.0  # net per share collected, from the fills
    filled: int = 0
    exit_id: str | None = None
    exit_reason: str = ""  # why the strategy closed it; empty if the engine did


class CreditSpread(OptionScalper):
    """What credit spread strategies share. Subclasses implement `find_setup`, returning a
    Setup whose direction says which side to sell (BULLISH, BEARISH, or NEUTRAL)."""

    s: SpreadSettings

    def __init__(self, settings: SpreadSettings, name: str) -> None:
        super().__init__(settings, name)
        self._pending_spread: _SpreadPosition | None = None

    def _setup_kind(self, setup: Setup) -> str:
        return {
            BULLISH: "PUT CREDIT SPREAD",
            BEARISH: "CALL CREDIT SPREAD",
            NEUTRAL: "IRON CONDOR",
        }[setup.direction]

    def _enter(self, setup: Setup, candle: Bar, snap: Snapshot, ctx: TradingEngine) -> None:
        spot = self._spot or candle.close
        rights = {BULLISH: ["P"], BEARISH: ["C"], NEUTRAL: ["P", "C"]}[setup.direction]
        legs: list[Leg] = []
        shorts: list[tuple[str, float]] = []
        credit = 0.0
        first_short: Quote | None = None
        for right in rights:
            picked = self._vertical(right, spot, ctx)
            if picked is None:
                log.info("  no %s spread with tight enough quotes; skipping", right)
                return
            short, long_, strike, net = picked
            legs += [Leg(short, Side.SELL, self.s.qty), Leg(long_, Side.BUY, self.s.qty)]
            shorts.append((right, strike))
            credit += net
            first_short = first_short or ctx.quote(short)
        if credit < self.s.min_credit_share * self.s.width:
            log.info("  credit $%.2f is too small for the risk; skipping", credit)
            return
        assert first_short is not None
        features = entry_features(
            setup.direction or 1,
            spot,
            spot,
            candle,
            self.recent,
            self._day_open or candle.open,
            snap.ema_fast,
            snap.ema_slow,
            snap.vwap,
            snap.rsi,
            snap.atr,
            first_short,
            ctx.now,
            ctx.news_today(),
            ctx.headlines,
        )
        if self.trade_filter:
            take, why = self.trade_filter.decide(self.name, features, ctx.now)
            if not take:
                log.info("  skipped by the ML filter: %s", why)
                return
        order = SpreadOrder(tuple(legs), max(round(credit - self.s.entry_slippage, 2), 0.01))
        order_id = ctx.submit_spread(order)
        if order_id is None:
            log.info("  blocked by risk limits: %s", ctx.rejections[-1].reason)
            return
        self._entry = _PendingEntry(
            order_id, order.symbol, ctx.now, setup.direction, spot, spot, 0.0, features
        )
        self._pending_spread = _SpreadPosition(order.symbol, order.legs, shorts)
        strikes = ", ".join(f"{k:g} {'put' if r == 'P' else 'call'}" for r, k in shorts)
        log.info("  selling %s (credit about $%.2f), buying protection", strikes, credit)

    def _chosen_strike(
        self, right: str, spot: float, strikes: list[float], ctx: TradingEngine
    ) -> float | None:
        """The strike to sell, for strategies that pick one directly; None picks by delta.
        `strikes` are the recorded strikes of that type."""
        if self.s.at_the_money and strikes:
            return min(strikes, key=lambda k: abs(k - spot))
        return None

    def _vertical(
        self, right: str, spot: float, ctx: TradingEngine
    ) -> tuple[str, str, float, float] | None:
        """The option to sell (by `_chosen_strike`, or else the one out of the money whose
        delta is nearest the target) and the one to buy `width` further out:
        (sold, bought, sold strike, net credit)."""
        now = ctx.now
        close_at = ctx.guard.close_at(now.astimezone(ET).date())
        years = max((close_at - now).total_seconds(), 60) / SECONDS_PER_YEAR
        by_strike = {k: sym for sym, (r, k) in self._options.items() if r == right}
        ranked = []
        chosen = self._chosen_strike(right, spot, sorted(by_strike), ctx)
        if chosen is not None:
            q = ctx.quote(by_strike[chosen]) if chosen in by_strike else None
            if self._quoted(q):
                ranked.append((0.0, chosen, by_strike[chosen], q))
        else:
            for strike, symbol in by_strike.items():
                if (strike >= spot) if right == "P" else (strike <= spot):
                    continue  # in the money
                q = ctx.quote(symbol)
                if not self._quoted(q):
                    continue
                vol = implied_vol(q.mid, spot, strike, years, right)
                if vol is None:
                    continue
                delta = abs(greeks(spot, strike, years, vol, right).delta)
                ranked.append((abs(delta - self.s.short_delta), strike, symbol, q))
        for _, strike, symbol, q in sorted(ranked)[:3]:
            protect = strike - self.s.width if right == "P" else strike + self.s.width
            long_symbol = by_strike.get(protect)
            lq = ctx.quote(long_symbol) if long_symbol else None
            if self._quoted(lq) and q.bid - lq.ask > 0:
                return symbol, long_symbol, strike, q.bid - lq.ask
        return None

    def _quoted(self, q: Quote | None) -> bool:
        return bool(q and q.is_tradeable and q.bid > 0 and q.ask - q.bid <= self.s.max_spread)

    def on_fill(self, fill: Fill, ctx: TradingEngine) -> None:
        pending = self._pending_spread
        if self._entry and pending and fill.order_id == self._entry.order_id:
            pending.opened = pending.opened or fill.ts
            pending.credit += fill.price if fill.side is Side.SELL else -fill.price
            pending.filled += 1
            if pending.filled == len(pending.legs):
                self._pos = pending
                self.journal.append(
                    JournalEntry(self.name, pending.symbol, pending.opened, self._entry.features)
                )
                self._entry = self._pending_spread = None
                self._trades_today += 1
        elif self._pos and all(ctx.position(leg.symbol) == 0 for leg in self._pos.legs):
            pos = self._pos
            if isinstance(pos, _SpreadPosition) and pos.opened is not None:
                reason = pos.exit_reason or "closed by the bot (the day's end or a news pause)"
                # A spread's exits aren't SPY prices: no target or stop to draw.
                self.plans.append(
                    TradePlan(self.name, pos.symbol, pos.opened, fill.ts, 0, 0.0, 0.0, 0.0, reason)
                )
            self._pos = None  # bought back, or closed by the engine's flatten
            self._cooldown = self.s.cooldown_candles

    def _check_exit(self, ctx: TradingEngine) -> None:
        pos, spot = self._pos, self._spot
        if not isinstance(pos, _SpreadPosition) or pos.exit_id is not None or spot is None:
            return
        cost = self._cost_to_close(pos, ctx)
        if cost is None:
            return
        credit = pos.credit
        if cost <= credit * (1 - self.s.take_profit):
            reason = f"kept {1 - cost / credit:.0%} of the credit"
        elif cost - credit >= self.s.stop_loss * credit:
            reason = f"loss reached {(cost - credit) / credit:.1f}x the credit"
        elif self.s.stop_at_short_strike and any(
            (spot < k) if r == "P" else (spot > k) for r, k in pos.shorts
        ):
            reason = "SPY crossed a sold strike"
        elif ctx.now - pos.opened >= self.s.max_hold:
            reason = "time limit"
        else:
            return
        log.info("Exit %s: %s (buying back for about $%.2f)", pos.symbol, reason, cost)
        pos.exit_reason = reason
        order = closing_order(pos.legs, ctx)
        if isinstance(order, SpreadOrder):
            pos.exit_id = ctx.submit_spread(order)
        elif order is not None:
            pos.exit_id = ctx.submit(order)

    def _check_premium_exit(self, quote: Quote, ctx: TradingEngine) -> None:
        pass  # a credit spread's exits are all in `_check_exit`

    @staticmethod
    def _cost_to_close(pos: _SpreadPosition, ctx: TradingEngine) -> float | None:
        """What buying the spread back costs now, per share: sold legs at the ask, bought
        legs at the bid."""
        total = 0.0
        for leg in pos.legs:
            q = ctx.quote(leg.symbol)
            if q is None or not q.is_tradeable:
                return None
            total += (q.ask if leg.side is Side.SELL else -q.bid) * leg.qty
        return total / pos.legs[0].qty


# --- the strategies ---


class TrendSpread(CreditSpread):
    """In a clear trend, sell the spread on the side the trend is moving away from: a put
    spread under an uptrend, a call spread over a downtrend. Being right about direction
    isn't needed, only that SPY doesn't reverse through the sold strike."""

    def __init__(self, settings: SpreadSettings | None = None, name: str = "trend-spread"):
        super().__init__(settings or SpreadSettings(short_delta=0.2), name)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        trend = trend_direction(
            snap.ema_fast, snap.ema_slow, candle.close, snap.vwap, snap.atr, 0.3
        )
        return Setup(trend, candle.close, candle.close) if trend else None


@dataclass(frozen=True, slots=True)
class CondorSettings(SpreadSettings):
    first_entry: time = time(10, 0)
    last_entry: time = time(11, 0)
    short_delta: float = 0.12
    min_credit_share: float = 0.08  # both sides together
    stop_loss: float = 1.5
    max_vwap_distance_atr: float = 0.5  # only when SPY is near VWAP: a balanced market


class IronCondor(CreditSpread):
    """The classic same-day iron condor: mid-morning, with SPY balanced near VWAP, sell a
    put spread below and a call spread above, each about 12% likely to be reached, and
    collect time decay while SPY stays between them."""

    s: CondorSettings

    def __init__(self, settings: CondorSettings | None = None, name: str = "iron-condor"):
        super().__init__(settings or CondorSettings(), name)

    def ready(self, snap: Snapshot) -> bool:
        return snap.vwap is not None and snap.atr is not None

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        if abs(candle.close - snap.vwap) > self.s.max_vwap_distance_atr * snap.atr:
            return None
        return Setup(NEUTRAL, candle.close, candle.close)


class AfternoonSpread(CreditSpread):
    """Same-day options lose value fastest in the last hours. After 2 PM, sell a spread
    far out on the side SPY is moving away from (by its side of VWAP) and let it decay."""

    def __init__(self, settings: SpreadSettings | None = None, name: str = "afternoon-spread"):
        super().__init__(
            settings
            or SpreadSettings(first_entry=time(14, 0), last_entry=time(14, 45), short_delta=0.15),
            name,
        )

    def ready(self, snap: Snapshot) -> bool:
        return snap.vwap is not None

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        side = BULLISH if candle.close > snap.vwap else BEARISH
        return Setup(side, candle.close, candle.close)


@dataclass(frozen=True, slots=True)
class FadeSpreadSettings(SpreadSettings):
    first_entry: time = time(11, 0)
    last_entry: time = time(14, 30)
    short_delta: float = 0.10
    min_move_used: float = 1.0  # SPY's range so far vs VIX1D's expected move for the day


class FadeSpread(CreditSpread):
    """After SPY has already moved as far as VIX1D said it would today, and sits at the
    day's extreme, sell a spread beyond it: a bet the move doesn't stretch much further.
    Needs the VIX1D level, which the recorder saves from 2026-09-29 on."""

    s: FadeSpreadSettings

    def __init__(self, settings: FadeSpreadSettings | None = None, name: str = "fade-spread"):
        super().__init__(settings or FadeSpreadSettings(), name)

    def ready(self, snap: Snapshot) -> bool:
        return snap.vwap is not None

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        vix1d = self.ctx.index_level("VIX1D") if self.ctx else None
        if not vix1d or self._day_high is None or self._day_low is None:
            return None
        move_used = (self._day_high - self._day_low) / expected_daily_move(candle.close, vix1d)
        if move_used < self.s.min_move_used:
            return None
        if candle.high >= self._day_high:  # at the top of the day's range: sell calls above
            return Setup(BEARISH, candle.close, candle.close)
        if candle.low <= self._day_low:  # at the bottom: sell puts below
            return Setup(BULLISH, candle.close, candle.close)
        return None


@dataclass(frozen=True, slots=True)
class ButterflySettings(SpreadSettings):
    first_entry: time = time(10, 30)
    last_entry: time = time(12, 30)
    at_the_money: bool = True
    width: float = 4.0
    min_credit_share: float = 0.4
    take_profit: float = 0.25  # butterflies usually aim for a quarter of the credit
    stop_loss: float = 0.5
    stop_at_short_strike: bool = False  # SPY sits on the sold strike by design
    max_vwap_distance_atr: float = 0.3


class IronButterfly(CreditSpread):
    """Sell the put and the call at the strike nearest SPY, and buy protection $4 out on
    each side. The credit is big, and it's kept in full if SPY closes right at the sold
    strike; the further SPY wanders, the less is kept. Entered late morning with SPY
    balanced near VWAP, and bought back once a quarter of the credit is kept."""

    s: ButterflySettings

    def __init__(self, settings: ButterflySettings | None = None, name: str = "iron-butterfly"):
        super().__init__(settings or ButterflySettings(), name)

    def ready(self, snap: Snapshot) -> bool:
        return snap.vwap is not None and snap.atr is not None

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        if abs(candle.close - snap.vwap) > self.s.max_vwap_distance_atr * snap.atr:
            return None
        return Setup(NEUTRAL, candle.close, candle.close)


# --- selling the variance risk premium ---


@dataclass(frozen=True, slots=True)
class VrpSettings(CondorSettings):
    last_entry: time = time(11, 30)
    move_multiple: float = 1.0  # sell at this many expected moves (for the rest of the day) away
    min_premium_ratio: float = 1.1  # VIX1D must be at least this times SPY's recent volatility
    realized_days: int = 10
    min_credit_share: float = 0.06


def realized_vol(closes: list[float]) -> float | None:
    """Annualized volatility, in percent, of daily close-to-close moves."""
    if len(closes) < 3:
        return None
    returns = [math.log(b / a) for a, b in zip(closes, closes[1:], strict=False)]
    mean = sum(returns) / len(returns)
    variance = sum((r - mean) ** 2 for r in returns) / (len(returns) - 1)
    return math.sqrt(variance * 252) * 100


class VrpCondor(CreditSpread):
    """Option sellers' edge is the "variance risk premium": options usually price in bigger
    moves than happen. This sells an iron condor only on days when it looks large: VIX1D
    (today's implied volatility) at least 10% above SPY's volatility over the last 10 days,
    with the sold strikes one expected move (by VIX1D, for the rest of the day) away."""

    s: VrpSettings

    def __init__(self, settings: VrpSettings | None = None, name: str = "vrp-condor"):
        super().__init__(settings or VrpSettings(), name)
        self._vix1d: float | None = None

    def ready(self, snap: Snapshot) -> bool:
        return snap.vwap is not None

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        if self.ctx is None or self._day is None:
            return None
        vix1d = self.ctx.index_level("VIX1D")
        past = self.ctx.daily.before(self._day, self.s.realized_days + 1)
        realized = realized_vol([b.close for b in past])
        if not vix1d or realized is None or vix1d < self.s.min_premium_ratio * realized:
            return None
        self._vix1d = vix1d
        return Setup(NEUTRAL, candle.close, candle.close)

    def _chosen_strike(self, right, spot, strikes, ctx) -> float | None:
        if not self._vix1d or not strikes:
            return None
        close_at = ctx.guard.close_at(ctx.now.astimezone(ET).date())
        left = max((close_at - ctx.now).total_seconds(), 60) / (390 * 60)
        move = self.s.move_multiple * expected_daily_move(spot, self._vix1d) * math.sqrt(left)
        if right == "P":
            below = [k for k in strikes if k <= spot - move]
            return max(below) if below else None
        above = [k for k in strikes if k >= spot + move]
        return min(above) if above else None


# --- selling after scheduled news ---


@dataclass(frozen=True, slots=True)
class PostNewsSettings(CondorSettings):
    first_entry: time = time(9, 45)
    last_entry: time = time(15, 0)
    wait_after: timedelta = timedelta(minutes=10)  # let the first reaction play out
    window: timedelta = timedelta(minutes=20)  # then enter within this long
    impacts: tuple[str, ...] = ("high", "medium")


class PostNewsCondor(CreditSpread):
    """Option prices swell ahead of a scheduled report and deflate once it's out (the "IV
    crush" around announcements). Ten minutes after a market-hours release, with the first
    reaction over, sell an iron condor into the deflating prices."""

    s: PostNewsSettings

    def __init__(self, settings: PostNewsSettings | None = None, name: str = "post-news-condor"):
        super().__init__(settings or PostNewsSettings(), name)

    def ready(self, snap: Snapshot) -> bool:
        return snap.vwap is not None

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        if self.ctx is None:
            return None
        now = candle.end
        for event in self.ctx.news_today():
            start = event.when + self.s.wait_after
            if (
                event.impact in self.s.impacts
                and event.during_market_hours
                and start <= now <= start + self.s.window
            ):
                return Setup(NEUTRAL, candle.close, candle.close)
        return None


# --- pinning at the most-held strike ---


@dataclass(frozen=True, slots=True)
class PinSettings(ButterflySettings):
    first_entry: time = time(14, 0)
    last_entry: time = time(14, 45)
    width: float = 3.0
    min_credit_share: float = 0.3
    take_profit: float = 0.3
    pin_within: float = 3.0  # look for the most-held strike this close to SPY


class PinButterfly(IronButterfly):
    """On expiration day prices tend to close at strikes with heavy open interest, as
    options dealers' hedging pulls toward them (Ni, Pearson & Poteshman, 2005). After 2 PM,
    sell an iron butterfly centered on the strike near SPY with the most open interest
    (from the recorder's option snapshots), and keep the most if SPY closes right there."""

    s: PinSettings

    def __init__(self, settings: PinSettings | None = None, name: str = "pin-butterfly"):
        super().__init__(settings or PinSettings(), name)
        self._pin: float | None = None

    def ready(self, snap: Snapshot) -> bool:
        return snap.vwap is not None

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        if self.ctx is None:
            return None
        self._pin = self.ctx.flows.pin_strike(candle.end, candle.close, self.s.pin_within)
        return Setup(NEUTRAL, candle.close, candle.close) if self._pin else None

    def _chosen_strike(self, right, spot, strikes, ctx) -> float | None:
        return self._pin if self._pin in strikes else None
