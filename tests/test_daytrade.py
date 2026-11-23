from dataclasses import replace
from datetime import timedelta

import pytest
from conftest import TRADING_DAY, at
from test_strategy import CALL_651, FAST, PUT_650, Harness

from spy0dte import indicators as ind
from spy0dte.backtest import BacktestResult, format_variant_comparison
from spy0dte.daytrade import first_candle_direction, holy_grail, intraday_momentum
from spy0dte.engine import Trade
from spy0dte.models import Bar, Quote, Side
from spy0dte.recorder import occ_symbol
from spy0dte.strategies import STRATEGIES, STYLES, make_strategy, style_of


def c(o, h, low, close, minute=0):
    return Bar("SPY", at(10, minute), at(10, minute + 1), o, h, low, close, 1000)


# --- trailing stops ---


def _enter(h, direction=1):
    h.warm_up(until_minute=59)
    h.option_quotes(at(9, 59, 30))
    h.spy(at(9, 59, 30), 650.40)
    h.signal_on_next_candle(minute=0, direction=direction)  # signal price 650.40
    h.option_quotes(at(10, 1, 1))  # the entry fills
    return h.strategy._pos


def test_trailing_stop_follows_spy_and_never_loosens():
    h = Harness(replace(FAST, trail_r=1.0, target_atr=20))
    pos = _enter(h)
    risk = pos.risk
    assert pos.stop == pytest.approx(650.40 - risk) and not pos.trailing

    h.spy(at(10, 2), 650.40 + 0.5 * risk)
    assert pos.stop == pytest.approx(650.40 - 0.5 * risk)  # follows 1x the risk behind
    h.spy(at(10, 3), 650.40 + 2 * risk)
    assert pos.trailing and pos.stop == pytest.approx(650.40 + risk)  # 1x profit locked in
    h.spy(at(10, 4), 650.40 + 1.5 * risk)  # a pullback that stays above the stop
    assert pos.stop == pytest.approx(650.40 + risk) and h.engine.working_orders == {}

    h.spy(at(10, 5), 650.40 + 0.9 * risk)  # back through the stop: sell, still in profit
    [order] = h.engine.working_orders.values()
    assert order.side is Side.SELL


def test_trailing_stop_on_a_put_follows_spy_down():
    h = Harness(replace(FAST, trail_r=1.0, target_atr=20))
    pos = _enter(h, direction=-1)
    assert pos.symbol == PUT_650
    risk = pos.risk
    h.spy(at(10, 2), 650.40 - 2 * risk)
    assert pos.stop == pytest.approx(650.40 - risk)
    h.spy(at(10, 3), 650.40 - 0.9 * risk)
    assert [o.side for o in h.engine.working_orders.values()] == [Side.SELL]


def test_without_trailing_the_stop_stays_put():
    h = Harness(replace(FAST, target_atr=20))
    pos = _enter(h)
    stop = pos.stop
    h.spy(at(10, 2), 650.40 + 2 * pos.risk)
    assert pos.stop == stop and not pos.trailing


def test_trailing_can_be_switched_for_any_strategy():
    assert make_strategy("vwap-trend").s.trail_r == 0
    assert make_strategy("vwap-trend", trail_r=1.0).s.trail_r == 1.0
    assert make_strategy("orb-day", trail_r=0).s.trail_r == 0


def test_every_strategy_has_a_style_and_day_trades_trail_their_stops():
    from spy0dte import exits
    from spy0dte.strategy import OptionScalper

    for name in STRATEGIES:
        assert style_of(name) in STYLES, name
        if style_of(name) == "day":
            strategy = make_strategy(name)
            moves_its_stop = type(strategy).manage is not OptionScalper.manage
            own = name in exits.OWN_EXITS  # Dean's Strategy: 1 : 2 in dollars, no trailing
            assert strategy.s.trail_r > 0 or moves_its_stop or own, name
    assert style_of("vwap-pullback") == "scalp"
    assert {"orb-day", "orb-30-day", "trend-pullback", "power-hour"} <= {
        n for n in STRATEGIES if style_of(n) == "day"
    }


def test_trail_comparison_shows_the_change():
    def result(*pnls):
        trades = [Trade("X", at(10, 0), at(10, 5), p) for p in pnls]
        return BacktestResult(sum(pnls), 0.0, trades, {}, [], 0.0)

    table = format_variant_comparison(
        {"a": result(-10, 5), "b": result(20)}, {"a": result(-4, 5), "b": result(12)}, "trailing 1R"
    )
    assert "trailing 1R" in table
    lines = table.splitlines()
    assert lines[4].startswith("a") and lines[4].endswith("+6.00")  # most improved first
    assert lines[-1].startswith("ALL") and lines[-1].endswith("-2.00")


# --- ADX ---


def test_adx_is_high_in_a_steady_trend_and_low_in_chop():
    trend, chop = ind.ADX(period=3), ind.ADX(period=3)
    values = []
    for i in range(10):
        up = 650 + i * 0.5
        values.append(trend.update(c(up, up + 0.6, up - 0.1, up + 0.5, i)))
        wiggle = 650 + (0.5 if i % 2 else 0)
        chop.update(c(wiggle, wiggle + 0.5, wiggle - 0.5, wiggle, i))
    assert values[:5] == [None] * 5  # ready after twice the period
    adx, plus_di, minus_di = trend.value
    assert adx > 50 and plus_di > minus_di
    assert chop.value[0] < 25


# --- entry rules ---


def test_first_candle_direction():
    assert first_candle_direction(650.0, 650.3) == 1
    assert first_candle_direction(650.0, 649.7) == -1
    assert first_candle_direction(650.0, 650.0) == 0


def test_holy_grail():
    pullback = c(651.0, 651.1, 650.45, 650.6)  # dipped to the 20 EMA at 650.5
    resume = c(650.6, 651.3, 650.55, 651.2, minute=5)  # closes past the pullback's high
    strong = {"ema": 650.5, "vwap": 650.0, "adx": 35, "plus_di": 30, "minus_di": 15}
    assert holy_grail(pullback, resume, **strong, min_adx=30) == 1
    assert holy_grail(pullback, resume, **{**strong, "adx": 20}, min_adx=30) == 0  # weak trend
    assert holy_grail(pullback, resume, **{**strong, "plus_di": 10}, min_adx=30) == 0
    weak_bounce = c(650.6, 651.05, 650.55, 651.0, minute=5)  # didn't clear the high
    assert holy_grail(pullback, weak_bounce, **strong, min_adx=30) == 0


def test_intraday_momentum():
    assert intraday_momentum(1.0, 0.3, min_move=0.65) == 1
    assert intraday_momentum(-1.0, -0.2, min_move=0.65) == -1
    assert intraday_momentum(0.5, 0.3, min_move=0.65) == 0  # quiet morning
    assert intraday_momentum(1.0, -0.3, min_move=0.65) == 0  # afternoon disagrees
    assert intraday_momentum(1.0, None, min_move=0.65) == 1  # agreement not required


# --- day trades through the real engine ---


def test_orb_day_trades_the_first_five_minutes_direction_at_9_35():
    h = Harness(strategy=make_strategy("orb-day"))
    h.option_quotes(at(9, 30, 5))
    h.spy(at(9, 30, 5), 650.0)
    h.warm_up(until_minute=35)  # rising 1-minute candles, 9:30-9:35
    entry = h.strategy._entry
    assert entry.sent == at(9, 35)  # as soon as the 9:34 candle closes the range
    assert entry.symbol == CALL_651 and entry.direction == 1
    assert entry.stop == pytest.approx(649.92)  # the bottom of the 5-minute range


def _power_hour_day(h, afternoon_step: float):
    """Up 0.9 in the first half hour, flat until 2:30, then `afternoon_step` a minute."""
    t, price = at(9, 30), 650.0
    while t < at(15, 0):
        if t < at(10, 0):
            step = 0.03
        elif t < at(14, 30):
            step = 0.05 if t.minute % 2 else -0.05
        else:
            step = afternoon_step
        if t == at(14, 59):
            for strike in (650, 651, 652):
                sym = occ_symbol(TRADING_DAY, "C", strike)
                h.engine.on_quote(Quote(sym, at(14, 58, 30), 1.00, 1.02))
            h.spy(at(14, 58, 30), price)
        end = t + timedelta(minutes=1)
        new = price + step
        bar = Bar("SPY", t, end, price, max(price, new) + 0.05, min(price, new) - 0.05, new, 1000)
        h.engine.on_bar(bar)
        t, price = end, new


def test_power_hour_follows_the_morning_into_the_close():
    h = Harness(strategy=make_strategy("power-hour"))
    _power_hour_day(h, afternoon_step=0.01)
    entry = h.strategy._entry
    assert entry is not None and entry.direction == 1
    assert entry.sent == at(15, 0)


def test_power_hour_skips_when_the_afternoon_disagrees():
    h = Harness(strategy=make_strategy("power-hour"))
    _power_hour_day(h, afternoon_step=-0.01)
    assert h.strategy._entry is None and h.engine.working_orders == {}
