import pytest
from conftest import TRADING_DAY, at

from spy0dte.flows import OptionFlows
from spy0dte.gamma import stretched_back
from spy0dte.models import Bar
from spy0dte.recorder import occ_symbol


def snapshot(rows):
    """Rows of (right, strike, open interest, gamma) at 10:00, 18% implied volatility."""
    when = at(10, 0)
    return OptionFlows(
        {"ts": when.isoformat(), "symbol": occ_symbol(TRADING_DAY, right, strike), "volume": "0",
         "open_interest": str(oi), "gamma": str(g), "iv": "0.18"}
        for right, strike, oi, g in rows
    )  # fmt: skip


def test_net_gamma_sign_flip_and_walls():
    # Heavy call open interest at 652, heavy puts at 648: long gamma up high, short down low.
    flows = snapshot([("C", 652, 50_000, 0.1), ("P", 648, 50_000, 0.1), ("C", 650, 1000, 0.1)])
    later = at(10, 1, 30)
    assert flows.gamma_exposure(at(10, 0, 30), 650.0) is None  # not known until a minute later
    assert flows.gamma_exposure(later, 651.9) > 0  # near the calls
    assert flows.gamma_exposure(later, 648.1) < 0  # near the puts
    flip = flows.gamma_flip(later, 650.0)
    assert 648 < flip < 652
    assert flows.gamma_walls(later, 650.0) == (648.0, 652.0)


def test_a_stretch_from_vwap_that_turns_back():
    prev = Bar("SPY", at(11, 0), at(11, 1), 652.9, 653.2, 652.8, 653.1, 1000)
    turn = Bar("SPY", at(11, 1), at(11, 2), 653.1, 653.1, 652.5, 652.6, 1000)
    assert stretched_back(prev, turn, vwap=650, std=1.5, stretch=1.5) == -1
    assert stretched_back(prev, turn, vwap=652, std=1.5, stretch=1.5) == 0  # not stretched


def test_the_expected_move_is_the_at_the_money_straddle():
    from spy0dte.gamma import ExpectedMoveFade, straddle
    from spy0dte.models import Quote

    strategy = ExpectedMoveFade()
    call, put = occ_symbol(TRADING_DAY, "C", 650), occ_symbol(TRADING_DAY, "P", 650)
    strategy._options = {
        call: ("C", 650.0),
        put: ("P", 650.0),
        occ_symbol(TRADING_DAY, "C", 655): ("C", 655.0),
    }

    class Ctx:
        quotes = {call: Quote(call, at(9, 45), 2.00, 2.10), put: Quote(put, at(9, 45), 1.90, 2.00)}

        def quote(self, symbol):
            return self.quotes.get(symbol)

    strategy.ctx = Ctx()
    assert straddle(strategy, 650.3) == pytest.approx(2.05 + 1.95)
