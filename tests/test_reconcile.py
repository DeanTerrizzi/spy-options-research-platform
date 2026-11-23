from datetime import timedelta
from types import SimpleNamespace

from conftest import CALL, TRADING_DAY, at

from spy0dte import reconcile as rc
from spy0dte.models import Fill, Side
from spy0dte.paper import FillLog
from spy0dte.scoreboard import DayScore


def test_trades_are_paired_nearest_first_within_two_minutes():
    live = [(at(10, 0, 5), 10.0), (at(11, 0), -5.0), (at(13, 0), 3.0)]
    back = [(at(10, 0, 3), 12.0), (at(11, 1), -4.0), (at(14, 0), 1.0)]
    pairs, only_live, only_back = rc.match(live, back)
    assert [(a[1], b[1]) for a, b in pairs] == [(10.0, 12.0), (-5.0, -4.0)]
    assert only_live == [(at(13, 0), 3.0)] and only_back == [(at(14, 0), 1.0)]


def _paper_day(tmp_path):
    log = FillLog(tmp_path / "paper" / "orb")
    log.save(Fill("a", CALL, Side.BUY, 1, 1.00, 1.0, at(10, 0, 1)))
    log.save(Fill("b", CALL, Side.SELL, 1, 1.20, 0.2, at(10, 5)))  # +$18.80 live
    trade = lambda opened, pnl: SimpleNamespace(strategy="orb", opened=opened, pnl=pnl)  # noqa: E731
    records = [trade(at(10, 0, 0), 20.0), trade(at(12, 0), -10.0)]
    scores = {"orb": DayScore(2, 1, 10.0, 2.4, 0.0)}
    return scores, records


def test_a_day_live_against_its_backtest(tmp_path):
    scores, records = _paper_day(tmp_path)
    check = rc.compare_day(tmp_path, TRADING_DAY, ["orb", "vwap-trend"], scores, records)
    [s] = check.strategies  # vwap-trend didn't trade live: left out
    assert (s.live_pnl, s.backtest_pnl, s.diff) == (18.8, 10.0, 8.8)
    assert s.matched == 1 and s.matched_diff == -1.2  # the same trade, $1.20 worse live
    assert s.only_live == [] and s.only_backtest == ["12:00:00"]


def test_days_are_compared_only_on_the_same_code(tmp_path, monkeypatch):
    import spy0dte.ml as ml
    from spy0dte import picker, scoreboard

    scores, records = _paper_day(tmp_path)
    monkeypatch.setattr(ml, "load_records", lambda d, day, v: records)
    monkeypatch.setattr(scoreboard, "code_version", lambda: "new")
    path = picker._trading_path(tmp_path, TRADING_DAY)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"strategies": ["orb"], "code": "old"}')
    rc.update(tmp_path, [TRADING_DAY], {TRADING_DAY: scores}, log=lambda *a: None)
    [check] = rc.load_all(tmp_path)
    assert not check.comparable and "changed" in check.reason
    rc._path(tmp_path, TRADING_DAY).unlink()
    path.write_text('{"strategies": ["orb"], "code": "new"}')
    rc.update(tmp_path, [TRADING_DAY], {TRADING_DAY: scores}, log=lambda *a: None)
    [check] = rc.load_all(tmp_path)
    assert check.comparable and check.strategies[0].matched == 1
    s = rc.summary([check])
    assert s["compared_days"] == 1 and s["diff"] == 8.8 and s["per_matched_trade"] == -1.2


def test_a_strategy_worse_live_for_days_is_flagged():
    def day(i, live, back):
        s = rc.StrategyCheck("orb", live, back, 2, 2, 2, live - back)
        return rc.DayCheck(TRADING_DAY + timedelta(days=i), True, "", [s])

    worse = [day(i, -20.0, -5.0) for i in range(3)]  # $15 a day worse live
    assert rc.summary(worse)["drifting"] == ["orb"]
    assert rc.summary(worse[:2])["drifting"] == []  # too few days to say
    assert rc.summary([day(i, -5.0, -6.0) for i in range(5)])["drifting"] == []


def _bot_log(tmp_path, day, late_by_seconds, minutes=1):
    """The live bot's own log of each candle (`minutes` long) as it arrived."""
    from datetime import datetime, timedelta

    from spy0dte.models import ET

    lines = []
    for m in range(0, 30 * minutes, minutes):
        candle = datetime(day.year, day.month, day.day, 9, 30, tzinfo=ET) + timedelta(minutes=m)
        arrived = candle + timedelta(minutes=minutes, seconds=late_by_seconds)
        lines.append(f"{arrived:%H:%M:%S}  {candle:%H:%M} candle  SPY 650.00  VWAP 650.00")
    path = tmp_path / "logs" / f"{day}.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("09:20:02  [service] starting the paper trader\n" + "\n".join(lines) + "\n")


def test_a_day_whose_candles_came_late_isnt_counted(tmp_path, monkeypatch):
    """2026-10-12 and 13: the feed sent every candle 15 minutes late, so the live trades
    decided on old prices and were no test of the backtest."""
    import spy0dte.ml as ml
    from spy0dte import picker, quality, scoreboard

    scores, records = _paper_day(tmp_path)
    monkeypatch.setattr(ml, "load_records", lambda d, day, v: records)
    monkeypatch.setattr(scoreboard, "code_version", lambda: "same")
    path = picker._trading_path(tmp_path, TRADING_DAY)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"strategies": ["orb"], "code": "same"}')
    _bot_log(tmp_path, TRADING_DAY, 5)
    assert quality.candle_delay(tmp_path, TRADING_DAY) == 5 and not quality.late_candles(
        tmp_path, TRADING_DAY
    )
    rc.update(tmp_path, [TRADING_DAY], {TRADING_DAY: scores}, log=lambda *a: None)
    assert rc.load_all(tmp_path)[0].comparable  # on time: compared
    # Found late afterwards (the log says so): the saved day is kept but no longer counted
    _bot_log(tmp_path, TRADING_DAY, 900)
    said = []
    rc.update(tmp_path, [TRADING_DAY], {TRADING_DAY: scores}, log=said.append)
    [check] = rc.load_all(tmp_path)
    assert not check.comparable and "came late" in check.reason and check.strategies
    assert rc.summary([check])["compared_days"] == 0 and "no longer counted" in said[0]
    # ...and a late day compared for the first time is saved as not counted
    rc._path(tmp_path, TRADING_DAY).unlink()
    rc.update(tmp_path, [TRADING_DAY], {TRADING_DAY: scores}, log=lambda *a: None)
    assert not rc.load_all(tmp_path)[0].comparable
    # A day set aside as late that no longer reads late (a check since corrected) is
    # compared again
    _bot_log(tmp_path, TRADING_DAY, 5)
    rc.update(tmp_path, [TRADING_DAY], {TRADING_DAY: scores}, log=lambda *a: None)
    assert rc.load_all(tmp_path)[0].comparable
    assert quality.candle_delay(tmp_path, TRADING_DAY + timedelta(days=1)) is None  # no bot
