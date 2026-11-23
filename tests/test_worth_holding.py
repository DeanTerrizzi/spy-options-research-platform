"""Worth holding all day? (worth_holding.py, docs/WORTH-HOLDING.md): at a set time each open trade
is kept or sold, the shortcut that follows its minutes making what the full engine makes."""

import json
import statistics
from datetime import date, time

import pytest
from conftest import TRADING_DAY
from test_giveback import FEES, _day, _strategy

from spy0dte import giveback
from spy0dte import worth_holding as wh
from spy0dte.backtest import FreshEachDay, run_many
from spy0dte.models import Bar


def _facts(events, usual: float) -> dict:
    bars = [e for e in events if isinstance(e, Bar)]
    out = {}
    for name, when in wh.TIMES.items():
        out[name] = wh.so_far(bars, when) | {"usual": usual}
    return out


@pytest.mark.parametrize("usual", [0.5, 5.0])  # a busy day, then a quiet one
def test_the_shortcut_makes_what_the_full_engine_makes(usual):
    events = _day(late=True)  # up 2R by 10:40, flat at 652 to 3 PM, then down to the close
    day_facts = _facts(events, usual)
    noted: list = []
    (held,) = run_many(events, [FreshEachDay(lambda: giveback._recording(_strategy(None), noted))],
                       fees=FEES)  # fmt: skip
    how = lambda trade, t, r, fees: wh.follow(trade, t, r, fees, day_facts)  # noqa: E731
    ((_, _, made, _),) = giveback.followed(noted, held.trades, FEES.order_fees, how, wh.columns())
    by_day = {str(TRADING_DAY): day_facts}
    for (target, rule), quick in zip(wh.columns(), made, strict=True):

        def built(t=target, r=rule):
            return wh.with_rule(_strategy(t), r, by_day)

        (full,) = run_many(events, [FreshEachDay(built)], fees=FEES)
        assert quick == pytest.approx(full.net_pnl, abs=0.011), (target, rule)


def test_each_way_keeps_what_it_says():
    events = _day(late=True)
    noted: list = []
    (held,) = run_many(events, [FreshEachDay(lambda: giveback._recording(_strategy(None), noted))],
                       fees=FEES)  # fmt: skip

    def made(usual):
        f = _facts(events, usual)
        how = lambda trade, t, r, fees: wh.follow(trade, t, r, fees, f)  # noqa: E731
        ((_, _, m, _),) = giveback.followed(noted, held.trades, FEES.order_fees, how,
                                            wh.columns())  # fmt: skip
        return dict(zip(wh.columns(), m, strict=True))

    busy, quiet = made(0.5), made(5.0)
    as_is = busy[(None, giveback.NONE)]
    assert as_is < 0  # held to the close, it gave the 2R back
    assert busy[(None, "sell everything at 11:00")] > 0
    assert busy[(None, "keep if busy at 11:00")] == as_is  # kept
    assert quiet[(None, "keep if busy at 11:00")] == busy[(None, "sell everything at 11:00")]
    assert busy[(None, "keep if ahead at 12:30")] == as_is  # 2R ahead: kept
    assert busy[(None, "keep if going its way at 2:00")] == as_is  # SPY up from the open
    assert (
        quiet[(None, "keep if busy and ahead at 2:00")] == quiet[(None, "sell everything at 2:00")]
    )
    assert busy[(2.0, "sell everything at 11:00")] == busy[(2.0, giveback.NONE)]  # out at 2R first


def test_keeps():
    facts = {"open": 650.0, "high": 652.0, "low": 649.0, "last": 651.8, "usual": 2.5}
    assert wh.keeps("keep if busy", facts, 651.8, 651.0, 1.0, 1)  # a range of 3 against 2.5
    assert not wh.keeps("keep if busy", facts | {"usual": 3.5}, 651.8, 651.0, 1.0, 1)
    assert not wh.keeps("keep if ahead", facts, 651.4, 651.0, 1.0, 1)  # under half a risk
    assert wh.keeps("keep if ahead", facts, 650.4, 651.0, 1.0, -1)  # a put, SPY down 0.6
    assert wh.keeps("keep if going its way", facts, 651.8, 651.0, 1.0, 1)  # up 1.8 of 3
    assert not wh.keeps("keep if going its way", facts, 651.8, 651.0, 1.0, -1)
    assert not wh.keeps("keep if going its way", facts | {"last": 651.2}, 0, 0, 1.0, 1)
    assert not wh.keeps("sell everything", None, 0, 0, 1.0, 1)
    assert wh.keeps("keep if busy and ahead", None, 0, 0, 1.0, 1)  # can't tell: as it is


def test_the_usual_range_is_from_the_days_before(monkeypatch, tmp_path):
    from datetime import datetime, timedelta

    from spy0dte import history
    from spy0dte.models import ET

    days = [date(2023, 1, 3) + timedelta(days=k) for k in range(40)]
    days = [d for d in days if d.weekday() < 5]

    def bars(_data, day):
        width = days.index(day) + 1.0  # each day's range is wider than the one before
        start = datetime.combine(day, time(9, 30), ET)
        return [Bar("SPY", start, start + timedelta(minutes=30), 100, 100 + width, 100, 100, 1)]

    monkeypatch.setattr(history, "history_days", lambda d: days)
    monkeypatch.setattr(wh, "_spy", bars)
    found = wh.build_facts(tmp_path, days[wh.USUAL_DAYS :])
    first = found[str(days[wh.USUAL_DAYS])]["11:00"]
    assert first["high"] - first["low"] == wh.USUAL_DAYS + 1
    assert first["usual"] == statistics.median(range(1, wh.USUAL_DAYS + 1))
    assert str(days[wh.USUAL_DAYS - 1]) not in found


def test_the_rules_and_the_bar():
    assert len(wh.RULES) == 15 and wh.TRIED_HERE == 30 and wh.TRIED == 128
    from spy0dte import exit_choices

    assert wh.TRIED == exit_choices.TRIED + wh.TRIED_HERE


def test_the_check_is_never_run_twice(tmp_path):
    (tmp_path / wh.FOLDER).mkdir(parents=True)
    with pytest.raises(SystemExit):  # not through the full engine yet
        wh.check(tmp_path)
    (tmp_path / wh.EXPLORE_FILE).write_text(json.dumps({"comparisons": []}))
    (tmp_path / wh.FULL_FILE).write_text(json.dumps({"passed": []}))
    assert wh.check(tmp_path)["finalists"] == []
    with pytest.raises(SystemExit):
        wh.check(tmp_path)
