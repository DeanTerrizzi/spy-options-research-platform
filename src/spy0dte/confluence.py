"""Confluence: trade only when several indicators agree on the direction.

Each indicator votes up (+1), down (-1), or no opinion (0) at every completed candle. A
strategy picks which indicators to consult, and enters at the moment they all start
agreeing: on the first candle of agreement, not on every candle while it lasts. Like the
momentum strategies, the stop goes past the latest swing, the target is twice the risk,
and entries stop at 2 PM.

More indicators means fewer trades, each better confirmed, but often later into the move.
Whether that's better is for the data to say.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from spy0dte import indicators as ind
from spy0dte.models import Bar
from spy0dte.momentum import MomentumSettings, MomentumStrategy
from spy0dte.strategy import Setup, Snapshot

# --- the votes: each returns +1, -1, 0, or None while its indicator isn't ready ---


def vote_vwap(close: float, vwap: float | None, atr: float, min_distance_atr: float) -> int | None:
    """Which side of VWAP price is on, if clearly."""
    if vwap is None:
        return None
    if close - vwap >= min_distance_atr * atr:
        return 1
    if vwap - close >= min_distance_atr * atr:
        return -1
    return 0


def vote_ema(
    fast: float | None, slow: float | None, atr: float, min_trend_atr: float
) -> int | None:
    """The direction the 9 EMA and 21 EMA point, if they're clearly apart."""
    if fast is None or slow is None:
        return None
    if fast - slow >= min_trend_atr * atr:
        return 1
    if slow - fast >= min_trend_atr * atr:
        return -1
    return 0


def vote_rsi(rsi: float | None) -> int | None:
    """Healthy momentum: RSI 50-70 is up, 30-50 is down. Beyond that it's stretched: no vote."""
    if rsi is None:
        return None
    if 50 < rsi < 70:
        return 1
    if 30 < rsi < 50:
        return -1
    return 0


def vote_macd(histogram: float | None) -> int | None:
    """MACD above its signal line is up, below is down."""
    if histogram is None:
        return None
    return 1 if histogram > 0 else -1 if histogram < 0 else 0


def vote_bollinger(close: float, middle: float | None) -> int | None:
    """Price above the middle Bollinger Band (the 20-candle average) is up, below is down."""
    if middle is None:
        return None
    return 1 if close > middle else -1 if close < middle else 0


def vote_volume(candle: Bar, average_volume: float | None, factor: float) -> int | None:
    """Heavy volume confirms the candle's own direction."""
    if average_volume is None:
        return None
    if candle.volume < factor * average_volume:
        return 0
    return 1 if candle.close > candle.open else -1 if candle.close < candle.open else 0


def vote_pattern(prev: Bar | None, cur: Bar) -> int | None:
    """A confirmation candle: engulfing, hammer or shooting star, or a close past prev."""
    if prev is None:
        return None
    up, down = ind.bullish_confirmation(prev, cur), ind.bearish_confirmation(prev, cur)
    return 1 if up and not down else -1 if down and not up else 0


def vote_stoch(value: tuple[float, float] | None) -> int | None:
    """%K above %D and not yet overbought is up; below it and not oversold is down."""
    if value is None:
        return None
    k, d = value
    return 1 if k > d and k < 80 else -1 if k < d and k > 20 else 0


def vote_level(value: float | None, threshold: float) -> int | None:
    """Beyond +`threshold` is up, beyond -`threshold` down (CCI, Chaikin money flow)."""
    if value is None:
        return None
    return 1 if value > threshold else -1 if value < -threshold else 0


def vote_direction(value: tuple[float, int] | None) -> int | None:
    """A trend line's own direction (Supertrend, Parabolic SAR)."""
    return None if value is None else value[1]


def vote_adx(value: tuple[float, float, float] | None, min_adx: float = 20) -> int | None:
    """A trend strong enough to count (ADX), in the direction of the stronger DI line."""
    if value is None:
        return None
    adx, plus, minus = value
    if adx < min_adx:
        return 0
    return 1 if plus > minus else -1 if minus > plus else 0


def vote_obv(obv: float | None, average: float | None) -> int | None:
    """On-balance volume above its average is up, below is down."""
    if obv is None or average is None:
        return None
    return 1 if obv > average else -1 if obv < average else 0


def vote_cloud(close: float, value: tuple | None) -> int | None:
    """Above the Ichimoku cloud is up, below it is down, inside it is no opinion."""
    if value is None:
        return None
    top, bottom = max(value[2], value[3]), min(value[2], value[3])
    return 1 if close > top else -1 if close < bottom else 0


def vote_heikin(candle: Bar | None) -> int | None:
    """A Heikin-Ashi candle's color."""
    if candle is None:
        return None
    return 1 if candle.close > candle.open else -1 if candle.close < candle.open else 0


def vote_fisher(value: tuple[float, float] | None) -> int | None:
    """The Fisher Transform rising (up) or falling (down), unless already stretched past 2."""
    if value is None:
        return None
    fisher, before = value
    if fisher > before and fisher < 2:
        return 1
    if fisher < before and fisher > -2:
        return -1
    return 0


def vote_trending(fast: float | None, slow: float | None, chop: float | None) -> int | None:
    """The EMAs' direction, only in a trending market (Choppiness under 50)."""
    if fast is None or slow is None or chop is None:
        return None
    if chop >= 50:
        return 0
    return 1 if fast > slow else -1 if fast < slow else 0


def vote_share(share: float | None, lean: float = 0.05) -> int | None:
    """Order flow: over 55% of the volume bought at the ask is up, under 45% down."""
    if share is None:
        return None
    return 1 if share >= 0.5 + lean else -1 if share <= 0.5 - lean else 0


def vote_vix(change: float | None, threshold: float = 0.005) -> int | None:
    """VIX falling over 15 minutes (more than 0.5%) is up for SPY, rising is down."""
    if change is None:
        return None
    return -1 if change > threshold else 1 if change < -threshold else 0


def vote_move(move: float | None, threshold: float = 0.0005) -> int | None:
    """A market up (down) more than 0.05% on the day."""
    if move is None:
        return None
    return 1 if move > threshold else -1 if move < -threshold else 0


INDICATORS = (
    "vwap", "ema", "rsi", "macd", "bollinger", "volume", "pattern",
    "stoch", "cci", "supertrend", "psar", "adx", "obv", "ichimoku", "heikin", "cmf",
    "htf", "structure", "fisher", "chop", "flow", "breadth", "vix",
)  # fmt: skip


def agreement(votes: list[int]) -> int:
    """+1 if every vote is up, -1 if every vote is down, otherwise 0."""
    if votes and all(v == 1 for v in votes):
        return 1
    if votes and all(v == -1 for v in votes):
        return -1
    return 0


# --- the strategy ---


@dataclass(frozen=True, slots=True)
class ConfluenceSettings(MomentumSettings):
    indicators: tuple[str, ...] = ("vwap", "ema")
    min_vwap_distance_atr: float = 0.1
    volume_factor: float = 1.2  # "heavy" volume, vs the average of recent candles
    volume_lookback: int = 20
    # After agreement breaks, it must stay broken this many candles before a new start
    # counts, so an indicator flickering at a threshold doesn't re-trigger entries.
    rearm_candles: int = 3


class Confluence(MomentumStrategy):
    s: ConfluenceSettings

    def __init__(self, settings: ConfluenceSettings, name: str) -> None:
        unknown = set(settings.indicators) - set(INDICATORS)
        if unknown:
            raise ValueError(f"unknown indicators {unknown}; choose from {INDICATORS}")
        super().__init__(settings, name)
        self.macd = ind.MACD()
        self.bands = ind.Bollinger()
        self.stoch, self.cci, self.adx = ind.Stochastic(), ind.CCI(), ind.ADX()
        self.supertrend, self.psar = ind.Supertrend(), ind.ParabolicSAR()
        self.obv, self.obv_average = ind.OBV(), ind.EMA(20)
        self.ichimoku, self.heikin, self.cmf = (
            ind.Ichimoku(),
            ind.HeikinAshi(),
            ind.ChaikinMoneyFlow(),
        )
        self.swings, self.fisher = ind.SwingStructure(3), ind.FisherTransform(9)
        self._volumes: deque[float] = deque(maxlen=settings.volume_lookback)
        self._was_ready = False
        self._agreed_before = 0
        self._quiet = 0  # consecutive candles without agreement
        self._trigger = 0

    def votes(self, candle: Bar, snap: Snapshot) -> dict[str, int | None]:
        """Every chosen indicator's vote on this candle."""
        atr = snap.atr or 0.0
        prev = self.recent[-2] if len(self.recent) >= 2 else None
        average = sum(self._volumes) / len(self._volumes) if self._volumes else None
        all_votes = {
            "vwap": lambda: vote_vwap(candle.close, snap.vwap, atr, self.s.min_vwap_distance_atr),
            "ema": lambda: vote_ema(snap.ema_fast, snap.ema_slow, atr, self.s.min_trend_atr),
            "rsi": lambda: vote_rsi(snap.rsi),
            "macd": lambda: vote_macd(self.macd.value[2] if self.macd.value else None),
            "bollinger": lambda: vote_bollinger(
                candle.close, self.bands.value[0] if self.bands.value else None
            ),
            "volume": lambda: vote_volume(candle, average, self.s.volume_factor),
            "pattern": lambda: vote_pattern(prev, candle),
            "stoch": lambda: vote_stoch(self.stoch.value),
            "cci": lambda: vote_level(self.cci.value, 50),
            "supertrend": lambda: vote_direction(self.supertrend.value),
            "psar": lambda: vote_direction(self.psar.value),
            "adx": lambda: vote_adx(self.adx.value),
            "obv": lambda: vote_obv(self.obv.value, self.obv_average.value),
            "ichimoku": lambda: vote_cloud(candle.close, self.ichimoku.value),
            "heikin": lambda: vote_heikin(self.heikin.value),
            "cmf": lambda: vote_level(self.cmf.value, 0.05),
            "htf": lambda: self.htf.trend(candle.close) if self.htf.emas else None,
            "structure": lambda: self.swings.trend,
            "fisher": lambda: vote_fisher(self.fisher.value),
            "chop": lambda: vote_trending(snap.ema_fast, snap.ema_slow, self.chop.value),
            "flow": lambda: vote_share(
                self.ctx.markets.buying_share(candle.end, 5) if self.ctx else None
            ),
            "breadth": lambda: vote_move(
                self.ctx.markets.change("RSP", candle.end) if self.ctx else None
            ),
            "vix": lambda: vote_vix(
                self.ctx.change("VIX", 15) if self.ctx and hasattr(self.ctx, "change") else None
            ),
        }
        return {name: all_votes[name]() for name in self.s.indicators}

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        self.macd.update(candle.close)
        self.bands.update(candle.close)
        for indicator in (self.stoch, self.cci, self.adx, self.supertrend, self.psar,
                          self.ichimoku, self.heikin, self.cmf, self.swings,
                          self.fisher):  # fmt: skip
            indicator.update(candle)
        if (obv := self.obv.update(candle)) is not None:
            self.obv_average.update(obv)
        votes = self.votes(candle, snap)
        self._volumes.append(candle.volume)  # after voting, so the average excludes it
        ready = snap.atr is not None and None not in votes.values()
        direction = agreement(list(votes.values())) if ready else 0
        # Trigger when agreement starts: straight from the opposite direction, or after
        # enough candles without agreement. Never on the first candle we can tell at all.
        flipped = direction == -self._agreed_before != 0
        rearmed = self._agreed_before == 0 and self._quiet >= self.s.rearm_candles
        fresh = self._was_ready and direction != 0 and (flipped or rearmed)
        self._trigger = direction if fresh else 0
        self._quiet = self._quiet + 1 if direction == 0 else 0
        self._was_ready, self._agreed_before = ready, direction

    def ready(self, snap: Snapshot) -> bool:
        return snap.atr is not None and self._was_ready

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        if not self._trigger:
            return None
        stop = self._swing_stop(self._trigger, snap.atr)
        return self.reward_multiple(self._trigger, candle.close, stop, self.s.target_r)


def combo_name(indicators: tuple[str, ...]) -> str:
    """A confluence strategy's name, e.g. combo-vwap-ema-rsi."""
    return "combo-" + "-".join(indicators)


def combo(*indicators: str) -> Confluence:
    return Confluence(ConfluenceSettings(indicators=indicators), combo_name(indicators))
