"""The early-move twins (shocks.py, docs/EARLY-MOVES.md): the same rule, one deciding on every
5-second bar, one at each 1-minute candle's close."""

from datetime import timedelta

from conftest import TRADING_DAY, at

from spy0dte.backtest import FreshEachDay, run_many
from spy0dte.models import Bar, Quote
from spy0dte.recorder import occ_symbol
from spy0dte.strategies import STRATEGIES


def _morning(rise_bars: int = 17):
    """5-second bars from 9:30: flat at 650 until 10:00, then up $0.08 a bar for `rise_bars`
    bars (17: $1.36, about 0.21%, ending just past the 0.20% the rule needs), then flat; SPY and
    the near options quoted each bar."""
    events, price, t = [], 650.0, at(9, 30)
    while t < at(10, 30):
        rising = at(10, 0) <= t < at(10, 0) + timedelta(seconds=5 * rise_bars)
        opened = price
        price += 0.08 if rising else 0.0
        end = t + timedelta(seconds=5)
        quote_time = end - timedelta(milliseconds=500)  # quotes stream in before the bar closes
        events.append(Quote("SPY", quote_time, round(price - 0.01, 2), round(price + 0.01, 2)))
        for strike in range(648, 656):
            for right, value in (("C", price - strike), ("P", strike - price)):
                bid = round(max(value, 0) + 0.49, 2)
                sym = occ_symbol(TRADING_DAY, right, strike)
                events.append(Quote(sym, quote_time + timedelta(milliseconds=100), bid, bid + 0.02))
        events.append(Bar("SPY", t, end, opened, max(opened, price) + 0.01,
                          min(opened, price) - 0.01, price, 1000.0))  # fmt: skip
        t = end
    return events


def test_the_five_second_twin_gets_in_sooner_on_the_same_move():
    names = ["early-move", "early-move-candle"]
    early, candle = run_many(_morning(), [FreshEachDay(STRATEGIES[n]) for n in names])
    assert early.trades and candle.trades
    first, later = early.trades[0], candle.trades[0]
    assert first.symbol.startswith("SPY") and "C" in first.symbol  # with the rise: a call
    assert first.opened < later.opened
    # 0.20% of 650 is $1.30: crossed on the 17th rising bar, 85 seconds in
    assert at(10, 1, 25) <= first.opened <= at(10, 1, 32)
    assert later.opened >= at(10, 2)


def test_chasing_a_move_still_running_can_go_unfilled():
    """The bot bids the ask plus $0.02 and cancels after 10 seconds: if the option keeps rising
    with SPY, the 5-second twin's order isn't filled (live as in the backtest), while the candle
    twin, deciding after the move stopped, gets in."""
    names = ["early-move", "early-move-candle"]
    early, candle = run_many(_morning(rise_bars=24), [FreshEachDay(STRATEGIES[n]) for n in names])
    assert not early.trades and candle.trades


def test_the_stop_is_where_half_the_move_is_given_back():
    s = STRATEGIES["early-move"]()

    class Move:
        from_price, to_price, change = 650.0, 651.4, 1.4

    setup = s._setup(Move())
    assert setup.direction == 1 and setup.stop == 650.7
    assert abs(setup.target - (651.4 + 0.7)) < 1e-9
