"""Forced flows (docs/FORCED-FLOWS.md): the published rules by hand, and the check's locks."""

import json
from datetime import date, timedelta

import numpy as np
import pytest
from conftest import at

from spy0dte import forced_flows as ff
from spy0dte import history
from spy0dte.models import Bar
from spy0dte.the_one import share_fee


def test_a_day_that_outruns_bonds_leaves_every_portfolio_overweight():
    """The paper's own example: stocks up 10%, bonds flat, and 60/40 becomes 62.26%."""
    threshold, calendar = ff.signals([0.10, 0.0], [0.0, 0.0], [False, False])
    assert threshold[0] == pytest.approx(0.66 / 1.06 - 0.6)
    assert calendar[0] == pytest.approx(0.66 / 1.06 - 0.6)
    # The next day is flat: the portfolios that put themselves back at 2.2% drift or less are at
    # 60/40 again, and the three with wider bands (2.3, 2.4 and 2.5%) still wait.
    assert threshold[1] == pytest.approx(3 / 26 * (0.66 / 1.06 - 0.6))
    assert calendar[1] == pytest.approx(0.66 / 1.06 - 0.6)


def test_the_other_reading_puts_them_back_a_day_later():
    threshold, calendar = ff.signals([0.10, 0.0, 0.0], [0.0] * 3, [True, False, False], late=True)
    drift = 0.66 / 1.06 - 0.6
    # Out of their bands when the second day begins, but its return still counts on them; the
    # one rebalanced every day (0%) is at 60/40 at once.
    assert threshold[1] == pytest.approx(25 / 26 * drift)
    assert threshold[2] == pytest.approx(3 / 26 * drift)
    assert calendar[1] == pytest.approx(drift) and calendar[2] == pytest.approx(0)


def test_the_monthly_portfolio_goes_back_after_the_months_last_day():
    _, calendar = ff.signals([0.10, 0.0], [0.0, 0.0], [True, False])
    assert calendar[0] == pytest.approx(0.66 / 1.06 - 0.6) and calendar[1] == pytest.approx(0)


def test_the_position_is_the_average_of_the_two_parts():
    # Seven trading days: mid-month, the last five, and the new month's first.
    left = [5, 4, 3, 2, 1, 0, 19]
    threshold = np.full(7, 0.0075)  # half of 1.5%
    calendar = np.array([0.02, 0.02, 0.02, -0.01, 0.02, 0.02, 0.001])
    held = ff.positions(threshold, calendar, left)
    assert held[0] == pytest.approx(-0.25)  # mid-month: the threshold part alone
    assert held[1] == pytest.approx((-0.5 - 1) / 2)
    assert held[3] == pytest.approx((-0.5 + 1) / 2)  # bonds ahead that day: buy stocks
    # The first day of the month turns round what it had four trading days before (day 2's +).
    assert held[6] == pytest.approx((-0.5 + 1) / 2)


def test_a_notes_return_is_its_interest_and_its_price():
    assert ff.note_return(4.0, 4.0, 1) == pytest.approx(0.04 / 365)
    up = ff.note_return(4.0, 4.1, 1)
    assert up == pytest.approx(-0.0081, abs=2e-4)  # a tenth of a percent on about 8 years
    assert ff.note_return(4.0, 3.9, 1) > -up  # and a fall gains a little more


def test_how_many_trading_days_a_month_has_left():
    assert ff.to_go(date(2026, 12, 31)) == 0
    assert ff.to_go(date(2026, 12, 24)) == 4  # the 25th is a holiday
    days = [date(2026, 11, 27), date(2026, 11, 30), date(2026, 12, 1)]
    assert ff._left(days) == [1, 0, ff.to_go(date(2026, 12, 1))]


def _bars(day: date, prices: dict) -> list[Bar]:
    """One-minute candles: each `(hour, minute)` opens and closes at its two prices."""
    out = []
    for (h, m), (o, c) in prices.items():
        start = at(h, m, day=day)
        out.append(Bar("SPY", start, start + timedelta(minutes=1), o, max(o, c), min(o, c), c, 1))
    return out


def test_a_days_prices_are_the_ones_the_rules_use():
    day = date(2026, 12, 21)
    bars = _bars(day, {(9, 0): (1, 1), (9, 30): (100, 101), (10, 30): (102, 103),
                       (15, 30): (104, 105), (15, 54): (106, 107), (15, 55): (108, 109),
                       (15, 56): (110, 111), (16, 5): (1, 1)})  # fmt: skip
    got = ff.day_of(day, bars)
    # Decided on the last trade by 3:55 (the 3:54 candle's close), never on the one after.
    assert (got.open, got.hour, got.late, got.decide, got.fill) == (100, 102, 104, 107, 110)


def test_a_half_day_is_decided_before_one():
    day = date(2026, 12, 24)
    assert history.early_close(day)
    bars = _bars(day, {(9, 30): (100, 100), (10, 30): (101, 101), (12, 30): (102, 102),
                       (12, 54): (103, 103), (12, 56): (104, 104), (15, 56): (1, 1)})  # fmt: skip
    got = ff.day_of(day, bars)
    assert (got.late, got.decide, got.fill) == (102, 103, 104)


def test_a_day_without_a_price_it_needs_is_left_out():
    day = date(2026, 12, 21)
    assert ff.day_of(day, _bars(day, {(9, 30): (100, 100), (10, 30): (101, 101)})) is None
    assert ff.day_of(day, []) is None


def test_dividends_come_from_the_records_and_the_closes_fill_their_gaps():
    a, b, c = date(2026, 1, 2), date(2026, 1, 5), date(2026, 1, 6)
    raw = {a: 100.0, b: 99.0, c: 99.0}
    worked = ff.implied(raw, {a: 99.0, b: 99.0, c: 99.0})
    assert worked == {b: 1.0}
    assert ff.implied(raw, {a: 99.99, b: 99.0, c: 99.0}) == {}  # a cent is rounding
    assert ff.dividends({b: 1.01}, worked) == {b: 1.01}
    assert ff.dividends({}, worked) == {b: 1.0}


def _day(day: date, price: float, dividend: float = 0.0) -> ff.Day:
    return ff.Day(day, price, price, price, price, price, dividend)


def test_what_a_position_makes_after_its_costs():
    days = [date(2026, 12, 14), date(2026, 12, 15), date(2026, 12, 16)]
    series = [_day(days[0], 100), _day(days[1], 101), _day(days[2], 103, 0.5)]
    got = ff.book(series, np.array([0.4, -0.2, 0.0]), lambda day: 3.65)
    # 100 shares bought at 100: +$1 each, a cent each, one night of 3.65% on $10,000 ($1).
    assert got[0] == pytest.approx(100 - 1.00 - 1.00)
    # Then -0.2 of $25,000 is 49 shares short: 149 sold; $2 against and a $0.50 dividend to pay;
    # half a percent a year on what's short; and the 49 bought back at the end.
    short = -49 * 2.5 - 149 * 0.01 - share_fee(149 * 101, 149) - 49 * 101 * 0.005 / 365 - 0.49
    assert got[1] == pytest.approx(short)


def test_the_month_end_rule_holds_the_last_three_days(tmp_path, monkeypatch):
    days = [d for k in range(70) if (d := date(2026, 9, 28) + timedelta(days=k)).weekday() < 5]
    series, price = {}, 100.0
    for d in days:
        month = [x for x in days if x.month == d.month]
        price += 1.0 if d in month[-3:] else 0.0  # a dollar up on each of a month's last three
        series[d] = _day(d, price)
    monkeypatch.setattr(ff, "load", lambda *_: series)
    monkeypatch.setattr(ff, "_rate", lambda *_: lambda day: 0.0)
    got = ff.month_end(tmp_path, "IEF", ((2026, 10), (2026, 11)))
    assert got["months"] == ["2026-10", "2026-11"]
    start = series[date(2026, 10, 27)].fill
    shares = int(10_000 // (start + 0.01))
    made = shares * (3 - 0.02) - share_fee(shares * (start + 3 - 0.01), shares)
    assert got["last"][0] == pytest.approx(100 * made / (shares * (start + 0.01)))
    assert all(v < 0 for v in got["rest"])  # nothing moved: the costs alone


def _folder(tmp_path, days: list[date], spy: list[float]) -> None:
    """Prices kept as `fetch` keeps them, the Treasury's yields flat, the reading settled."""
    from spy0dte import factors

    folder = tmp_path / ff.FOLDER
    folder.mkdir(parents=True)
    head = "day,open,hour,late,decide,fill,dividend\n"
    rows = [f"{d},{p},{p + 1},{p + 2},{p + 3},{p + 3},0\n" for d, p in zip(days, spy, strict=True)]
    (folder / "SPY.csv").write_text(head + "".join(rows))
    (folder / "IEF.csv").write_text(head + "".join(f"{d},95,95,95,95,95,0\n" for d in days))
    (folder / "TLT.csv").write_text((folder / "IEF.csv").read_text())
    (folder / "replicate.json").write_text(json.dumps({"late": False, "matches": True}))
    yields = tmp_path / factors.TREASURY
    yields.mkdir(parents=True)
    lines = [f"{d:%m/%d/%Y},4.0,4.0,4.0,4.0\n" for d in days]
    (yields / "2026.csv").write_text("Date,3 Mo,2 Yr,10 Yr,30 Yr\n" + "".join(lines))


def test_the_parts_of_the_day_add_up_to_the_whole(tmp_path):
    days = [d for k in range(20) if (d := date(2026, 6, 1) + timedelta(days=k)).weekday() < 5]
    rng = np.random.default_rng(3)
    spy = [round(600 * (1 + x), 2) for x in np.cumsum(rng.normal(0, 0.01, len(days)))]
    _folder(tmp_path, days, spy)
    parts = ff.by_part(tmp_path, (days[0], days[-1]))
    assert [len(v) for v in parts.values()] == [len(days) - 1] * 4
    series = ff.load(tmp_path, "SPY")
    held = ff.positions(*ff.signals(ff._returns([series[d] for d in days]),
                                    [0.0] + [ff.note_return(4, 4, (b - a).days)
                                             for a, b in zip(days, days[1:], strict=False)],
                                    [False] * len(days)), ff._left(days))  # fmt: skip
    for i in range(len(days) - 1):
        whole = 100 * held[i] * (series[days[i + 1]].fill / series[days[i]].fill - 1)
        assert sum(v[i] for v in parts.values()) == pytest.approx(whole, abs=0.02)


def test_a_bond_holiday_isnt_counted_as_a_night(tmp_path):
    days = [d for k in range(12) if (d := date(2026, 6, 1) + timedelta(days=k)).weekday() < 5]
    _folder(tmp_path, days, [600.0 + k for k in range(len(days))])
    from spy0dte import factors

    path = tmp_path / factors.TREASURY / "2026.csv"
    gone = f"{days[4]:%m/%d/%Y}"
    path.write_text("".join(x for x in path.read_text().splitlines(True) if gone not in x))
    # No yield on the fifth day: neither the move into it nor the one over it is counted.
    assert len(ff.by_part(tmp_path, (days[0], days[-1]))["overnight"]) == len(days) - 3


def test_the_check_waits_for_the_replication_and_runs_once(tmp_path, monkeypatch):
    with pytest.raises(SystemExit, match="replication"):
        ff.check(tmp_path)
    ff._keep(tmp_path, "replicate.json", {"late": False, "matches": False})
    with pytest.raises(SystemExit, match="replication"):
        ff.check(tmp_path)
    ff._keep(tmp_path, "replicate.json", {"late": False, "matches": True})
    with pytest.raises(SystemExit, match="explore"):
        ff.check(tmp_path)
    ff._keep(tmp_path, "check.json", {"run": "2026-12-23"})
    with pytest.raises(SystemExit, match="once"):
        ff.check(tmp_path)


def test_what_the_check_was_made_from_stays_as_it_was(tmp_path):
    ff._keep(tmp_path, "check.json", {"run": "2026-12-23"})
    for step in (ff.fetch, ff.replicate, ff.explore):
        with pytest.raises(SystemExit, match="stays as it was"):
            step(tmp_path)


def test_a_check_judges_both_ideas_and_keeps_them(tmp_path, monkeypatch):
    days = [d for k in range(200) if (d := date(2026, 1, 5) + timedelta(days=k)).weekday() < 5]
    rng = np.random.default_rng(5)
    _folder(tmp_path, days, list(600 * np.exp(np.cumsum(rng.normal(0, 0.01, len(days))))))
    monkeypatch.setattr(ff, "CHECK", (days[5], days[-1]))
    monkeypatch.setattr(ff, "MONTHS", ((2026, 2), (2026, 6)))
    ff._keep(tmp_path, "explore.json", {"finalists": ["overnight"]})
    got = ff.check(tmp_path)
    assert got["rebalancing"]["n"] == len(days) - 6
    assert got["month-end"]["n"] == 5 and set(got["parts"]) == {"overnight"}
    # Only what's judged carries a verdict.
    assert {k for k, v in got.items() if isinstance(v, dict) and "passes" in v} == {
        "rebalancing", "month-end"}  # fmt: skip
    assert "passes" in got["parts"]["overnight"]
    assert not any("passes" in v for v in got["described"].values())
    assert "passes" not in got["month-end"]["rest_of_month"]
    pair, before = got["rebalancing"]["total"], got["described"]["before costs"]["total"]
    assert pair < before  # costs only ever take away
    assert json.loads((tmp_path / ff.FOLDER / "check.json").read_text())["run"] == got["run"]


def test_the_fetch_asks_only_who_its_handed(tmp_path, monkeypatch):
    """Tests never reach Alpaca: `get` answers from here, and saved minutes are used first."""
    day = date(2026, 6, 1)
    asked = []

    def get(url, keys):
        asked.append(url)
        if "corporate-actions" in url:
            return {"corporate_actions": {"cash_dividends": [
                {"ex_date": "2026-06-02", "rate": 0.31}]}}  # fmt: skip
        if "timeframe=1Day" in url:
            return {"bars": {s: [{"t": f"{d}T04:00:00Z", "c": 100.0} for d in
                                 (day, date(2026, 6, 2))] for s in ff.FUNDS}}  # fmt: skip
        return {"bars": {s: [{"t": at(h, m, day=date(2026, 6, 2)).astimezone().isoformat(),
                              "o": 100, "h": 100, "l": 100, "c": 100, "v": 5}
                             for h, m in ((9, 30), (10, 30), (15, 30), (15, 54), (15, 56))]
                         for s in ff.FUNDS}}  # fmt: skip

    ff.fetch(tmp_path, keys=("a", "b"), get=get, log=lambda *_: None)
    got = ff.load(tmp_path, "IEF")
    assert list(got) == [date(2026, 6, 2)] and got[date(2026, 6, 2)].dividend == 0.31
    assert len(asked) == 3 * 4  # each fund: its closes twice, its dividends, its minutes
