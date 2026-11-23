from datetime import timedelta

import pytest
from conftest import at

from spy0dte import research as r
from spy0dte.backtest import FEE_MODELS
from spy0dte.models import Side
from spy0dte.recorder import occ_symbol
from spy0dte.strategy import Setup

CALL = occ_symbol(at(10, 0).date(), "C", 650)
RULES = r.Rules(
    hold_minutes=10, trail_r=0.0, cooldown_minutes=0, max_trades=6, strike_offset=0,
    max_spread=0.05, entry_slippage=0.02, entry_timeout=10, min_reward_to_cost=0.0,
    est_delta=0.5, est_fees=1.25,
)  # fmt: skip


def day_quotes(tmp_path, path):
    """A quote a second from 10:00 for SPY (following `path`, SPY at each second) and
    its $650 call (worth $1 plus SPY's move from 650), a penny or two wide."""
    rows = ["ts,symbol,bid,ask"]
    for second, spy in enumerate(path):
        t = at(10, 0) + timedelta(seconds=second)
        rows.append(f"{t.isoformat()},SPY,{spy - 0.005:.3f},{spy + 0.005:.3f}")
        bid = round(1.0 + (spy - 650), 2)
        rows.append(
            f"{(t + timedelta(milliseconds=500)).isoformat()},{CALL},{bid},{bid + 0.02:.2f}"
        )
    file = tmp_path / "quotes.csv"
    file.write_text("\n".join(rows) + "\n")
    return r.DayQuotes(file)


def signal(stop=649.5, target=651.0):
    return r.Signal(
        at(10, 0, 1).timestamp(), 1, 650.0, stop, target
    )  # after the call's first quote


def exit_of(grid, target, stop, hold, trail):
    return grid[r.GRID.index(r.Exit(target, stop, hold, trail))]


def fees(buy, sell):
    model = FEE_MODELS["tastytrade"]
    return model.order_fees(Side.BUY, 1, buy) + model.order_fees(Side.SELL, 1, sell)


def test_a_target_is_reached_and_sold_at_the_bid(tmp_path):
    # SPY flat for 10 seconds, then up a cent a second
    path = [650.0] * 10 + [650 + 0.01 * i for i in range(1, 600)]
    quotes = day_quotes(tmp_path, path)
    grid, stats = r.outcomes(
        quotes, signal(), RULES, flatten=(at(10, 0) + timedelta(minutes=9)).timestamp()
    )
    two_to_one = exit_of(grid, 2.0, 1.0, None, 0.0)  # target: 650 + 2 x 0.5 = 651
    # Bought at the ask ($1.02) at second 1.5; SPY reaches 651 at second 109, and the call
    # is sold at the next quote's bid, a quarter second later or more: $2.00.
    assert two_to_one.pnl == pytest.approx((2.00 - 1.02) * 100 - fees(1.02, 2.00), abs=1.5)
    assert two_to_one.minutes == pytest.approx((109.5 - 1.5) / 60, abs=0.03)
    one_to_one = exit_of(grid, 1.0, 1.0, None, 0.0)
    assert one_to_one.pnl < two_to_one.pnl and one_to_one.minutes < two_to_one.minutes
    timed = exit_of(grid, None, 1.0, 5, 0.0)  # no target: out at the 5-minute limit
    assert timed.minutes == pytest.approx(5.0, abs=0.03) and timed.pnl > two_to_one.pnl
    assert stats["mfe"] > 5 and stats["mae"] == 0 and stats["option_best"] > 1


def test_stops_time_limits_and_trailing_stops(tmp_path):
    # Up to 650.40 over 40 seconds, then down a cent a second
    path = (
        [650.0]
        + [650 + 0.01 * i for i in range(1, 41)]
        + [650.40 - 0.01 * i for i in range(1, 400)]
    )
    quotes = day_quotes(tmp_path, path)
    flatten = (at(10, 0) + timedelta(minutes=6)).timestamp()
    grid, _ = r.outcomes(quotes, signal(), RULES, flatten)
    stopped = exit_of(grid, 2.0, 1.0, None, 0.0)  # SPY back to 649.50: at second 130
    assert stopped.pnl < 0 and stopped.minutes == pytest.approx(2.15, abs=0.02)
    trailed = exit_of(grid, 2.0, 1.0, None, 0.5)  # 0.25 behind the best (650.40): 650.15
    assert trailed.pnl > 0 and trailed.minutes == pytest.approx(1.08, abs=0.02)
    half_stop = exit_of(grid, 2.0, 0.5, None, 0.0)  # stop at 649.75: sooner and smaller loss
    assert half_stop.minutes < stopped.minutes and stopped.pnl < half_stop.pnl < 0
    as_is = grid[r.AS_IS]  # its own target (651) and stop, with RULES' 10-minute hold
    assert as_is.minutes == pytest.approx(stopped.minutes)


def test_signals_are_taken_one_at_a_time(tmp_path):
    path = [650.0] * 10 + [650 + 0.01 * i for i in range(1, 600)]
    quotes = day_quotes(tmp_path, path)
    start = at(10, 0).timestamp()
    spy = [quotes.spy_at(start + s) for s in (1, 30, 200)]
    signals = [
        r.Signal(start + s, 1, x, x - 0.5, x + 1) for s, x in zip((1, 30, 200), spy, strict=True)
    ]
    totals, stats = r.evaluate(
        quotes, signals, RULES, (at(10, 0) + timedelta(minutes=9)).timestamp()
    )
    # With a 1 : 1 target (0.5 up: reached at second 59), the one at second 30 comes mid-trade.
    one = totals[r.GRID.index(r.Exit(1.0, 1.0, None, 0.0))]
    assert one[1] == 2 and one[2] == 2  # two trades, both won
    assert len(stats) == 3


def test_a_fixed_reward_to_risk_replaces_the_target():
    """In the real engine: a far target, replaced by one 1 risk away, exits much sooner."""
    import dataclasses

    from spy0dte.backtest import FreshEachDay, run_many
    from spy0dte.models import Bar, Quote
    from spy0dte.strategy import OptionScalper, ScalperSettings

    class Once(OptionScalper):
        def find_setup(self, prev, candle, snap):
            return (
                Setup(1, candle.close - 0.5, candle.close + 100) if not self._trades_today else None
            )

    def events():
        price, t, out = 650.0, at(9, 30), []
        while t < at(12, 0):
            end = t + timedelta(minutes=1)
            out.append(Bar("SPY", t, end, price, price + 0.06, price - 0.01, price + 0.05, 1000))
            price += 0.05
            quoted = end + timedelta(seconds=1)
            out.append(Quote("SPY", quoted, round(price - 0.01, 2), round(price + 0.01, 2)))
            for strike in range(648, 660):
                bid = round(max(price - strike, 0) + 0.5, 2)
                out.append(
                    Quote(
                        occ_symbol(t.date(), "C", strike),
                        quoted + timedelta(milliseconds=300),
                        bid,
                        bid + 0.02,
                    )
                )
            t = end
        return out

    base = ScalperSettings(max_hold=timedelta(minutes=45))
    far = Once(base, "far")
    near = Once(dataclasses.replace(base, fixed_target_r=1.0), "near")
    results = run_many(events(), [FreshEachDay(lambda: far), FreshEachDay(lambda: near)])
    held = [(t.closed - t.opened).total_seconds() / 60 for r_ in results for t in r_.trades[:1]]
    assert held[0] == pytest.approx(45, abs=2)  # the far target: out at the time limit
    assert held[1] < 15  # 0.5 above the entry: reached within about 10 minutes
