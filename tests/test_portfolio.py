from datetime import date, timedelta
from types import SimpleNamespace

from conftest import CALL, PUT, TRADING_DAY, at

from spy0dte import portfolio as pf
from spy0dte.scoreboard import DayScore


def trade(strategy, opened, closed, symbol, pnl, day=TRADING_DAY):
    return SimpleNamespace(strategy=strategy, day=day, opened=opened, closed=closed,
                           symbol=symbol, pnl=pnl)  # fmt: skip


def test_one_account_takes_each_option_once_and_respects_its_limits():
    trades = [
        trade("a", at(10, 0), at(10, 10), CALL, 20.0),
        trade("b", at(10, 0, 5), at(10, 9), CALL, 18.0),  # the same call, at once: skipped
        trade("c", at(10, 1), at(10, 20), PUT, -30.0),
        trade("d", at(10, 2), at(10, 5), "SPY260928C00651000", 5.0),  # two held already
        trade("e", at(10, 30), at(10, 40), CALL, 7.0),  # both closed by then: taken
    ]
    sim = pf.simulate_day(TRADING_DAY, trades, max_open=2, max_daily_loss=200)
    assert (sim.taken, sim.same_option, sim.full, sim.loss_limit) == (3, 1, 1, 0)
    assert sim.pnl == 20.0 - 30.0 + 7.0


def test_the_daily_loss_limit_counts_closed_trades():
    trades = [
        trade("a", at(10, 0), at(10, 5), CALL, -150.0),
        trade("b", at(10, 6), at(10, 8), PUT, -60.0),  # the day closed -150: still allowed
        trade("c", at(10, 10), at(10, 20), CALL, 50.0),  # -210 by then: past the limit
    ]
    sim = pf.simulate_day(TRADING_DAY, trades, max_open=2, max_daily_loss=200)
    assert (sim.taken, sim.loss_limit, sim.pnl) == (2, 1, -210.0)


def test_which_strategies_it_follows_comes_from_earlier_days_only():
    days = [date(2026, 9, 1) + timedelta(days=i) for i in range(12)]
    table = {d: {"loser": DayScore(3, 0, -20.0, 3, 0), "winner": DayScore(3, 2, 15.0, 3, 0)}
             for d in days}  # fmt: skip
    names = ["loser", "winner"]
    assert pf.followed("all", table, days[3], names) == names
    assert pf.followed("skip-losers", table, days[3], names) == names  # too early to grade
    assert pf.followed("skip-losers", table, days[11], names) == ["winner"]
    assert "winner" in pf.followed("picks", table, days[11], names)


def test_the_summary_over_days():
    days = [TRADING_DAY, TRADING_DAY + timedelta(days=1)]
    records = [trade("a", at(10, 0, day=d), at(10, 5, day=d), CALL, p, day=d)
               for d, p in zip(days, (30.0, -50.0), strict=True)]  # fmt: skip
    records.append(trade("b", at(10, 1), None, CALL, 9.0))  # no close saved: 10 minutes assumed
    table = {d: {"a": DayScore(1, 1, 0, 1, 0), "b": DayScore(1, 1, 0, 1, 0)} for d in days}
    s = pf.simulate(table, records, ["a", "b"])
    assert s["pnl"] == -20.0 and s["green_days"] == 1 and s["max_drawdown"] == 50.0
    assert s["same_option"] == 1 and s["separately"] == -11.0 and s["estimated_holds"] == 1
