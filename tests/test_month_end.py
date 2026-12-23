"""The paper record of Treasuries at the month's end (month_end.py, docs/MONTH-END.md): the days
it trades, how a month is counted, and the one judgment."""

import json
from datetime import UTC, date, datetime, time, timedelta

import pytest

from spy0dte import forced_flows as ff
from spy0dte import month_end as me
from spy0dte.models import ET

KEYS = ("k", "s")
BUY, SELL = date(2026, 12, 28), date(2026, 12, 31)


def _get(prices: dict[date, float], dividends: dict[date, float] | None = None, asked=None):
    """Alpaca, with a candle a minute at each day's price, and the fund's dividends."""

    def get(url, keys):
        if asked is not None:
            asked.append(url)
        if "corporate-actions" in url:
            paid = [{"ex_date": str(d), "rate": v} for d, v in (dividends or {}).items()]
            return {"corporate_actions": {"cash_dividends": paid}}
        day = date.fromisoformat(url.split("start=")[1][:10])
        rows = []
        if day in prices:
            opens = datetime.combine(day, time(9, 30), tzinfo=ET)
            for k in range(390):
                stamp = (opens + timedelta(minutes=k)).astimezone(UTC)
                p = prices[day]
                rows.append({"t": stamp.strftime("%Y-%m-%dT%H:%M:%SZ"), "o": p, "h": p, "l": p,
                             "c": p, "v": 100})  # fmt: skip
        return {"bars": {"IEF": rows}}

    return get


def _at(day: date, hour: int = 17) -> datetime:
    return datetime.combine(day, time(hour), tzinfo=ET)


def _bills(percent: float):
    return lambda day: percent


def test_the_days_it_buys_and_sells():
    assert me.dates_of((2026, 12)) == (BUY, SELL)
    assert me.dates_of((2027, 3)) == (date(2027, 3, 25), date(2027, 3, 31))  # Good Friday between
    assert me.dates_of((2026, 11)) == (date(2026, 11, 24), date(2026, 11, 30))  # Thanksgiving
    for month in range(1, 13):  # the same days the study counts to
        buy, sell = me.dates_of((2027, month))
        assert (ff.to_go(buy), ff.to_go(sell)) == (ff.HOLD, 0)


def test_a_month_is_counted_as_the_study_counts_it(tmp_path):
    get = _get({BUY: 95.0, SELL: 95.4}, {date(2026, 12, 30): 0.2, date(2026, 12, 18): 9.0})
    found, troubles = me.record(tmp_path, _at(SELL), KEYS, get, _bills(3.65))
    (t,) = found["trades"]
    shares = int(10_000 // 95.01)
    spent = shares * 95.01
    fee = ff.share_fee(shares * 95.39, shares)
    made = shares * (95.39 + 0.2) - fee - spent - spent * 0.0365 * 3 / 365  # the 18th's isn't his
    assert (t["month"], t["shares"], t["dividends"]) == ("2026-12", shares, 0.2)
    assert t["pct"] == pytest.approx(100 * made / spent, abs=1e-4)
    assert t["dollars"] == pytest.approx(made, abs=0.01)
    assert troubles == [] and found["open"] is None
    assert found["next"] == {"buys": "2027-01-26", "sells": "2027-01-29"}


def test_nothing_is_asked_for_before_its_day_is_over(tmp_path):
    asked = []
    get = _get({BUY: 95.0, SELL: 95.4}, asked=asked)
    found, _ = me.record(tmp_path, _at(BUY, 15), KEYS, get, _bills(3))
    assert not asked and not found["trades"] and found["open"] is None
    assert found["next"] == {"buys": str(BUY), "sells": str(SELL)}
    found, _ = me.record(tmp_path, _at(date(2026, 12, 30)), KEYS, get, _bills(3))
    assert found["open"] == {"month": "2026-12", "bought": {"day": str(BUY), "price": 95.0},
                             "sells": str(SELL)}  # fmt: skip
    assert not any(f"start={SELL}" in url for url in asked)


def test_a_month_once_booked_never_changes(tmp_path):
    first = _get({BUY: 95.0, SELL: 95.4})
    line, _ = me.evening(tmp_path, None, _at(SELL), KEYS, first, _bills(3))
    assert line.startswith("Treasuries at the month's end: 1 month since December 2026, +0.")
    kept = me.load(tmp_path)["trades"]
    asked = []
    other = _get({BUY: 1.0, SELL: 2.0}, asked=asked)
    me.evening(tmp_path, None, _at(date(2027, 1, 4)), KEYS, other, _bills(3))
    assert me.load(tmp_path)["trades"] == kept and not asked


def test_a_missing_price_is_said_and_given_up_on_after_a_week(tmp_path):
    get = _get({BUY: 95.0})
    line, troubles = me.evening(tmp_path, None, _at(SELL), KEYS, get, _bills(3))
    assert troubles == ["No price of IEF's on 2026-12-31."] and "no month finished" in line
    assert me.load(tmp_path)["left_out"] == []
    me.evening(tmp_path, None, _at(date(2027, 1, 8)), KEYS, get, _bills(3))
    assert me.load(tmp_path)["left_out"] == ["2026-12"]
    _, troubles = me.evening(tmp_path, None, _at(date(2027, 1, 11)), KEYS, get, _bills(3))
    assert troubles == []


def test_without_a_fresh_bill_yield_the_month_waits(tmp_path, monkeypatch):
    fetched = []
    monkeypatch.setattr(me.factors, "fetch_treasury", lambda *a, **k: fetched.append(k["first"]))
    get = _get({BUY: 95.0, SELL: 95.4})
    found, troubles = me.record(tmp_path, _at(SELL), KEYS, get)
    assert fetched == [2026] and not found["trades"]
    assert troubles == ["No Treasury bill yield near 2026-12-28: 2026-12 waits for it."]
    folder = tmp_path / me.factors.TREASURY
    folder.mkdir(parents=True)
    (folder / "2026.csv").write_text('Date,"3 Mo","10 Yr"\n12/24/2026,3.65,4.1\n')
    found, troubles = me.record(tmp_path, _at(SELL), KEYS, get)
    assert len(found["trades"]) == 1 and troubles == []


def test_a_december_first_booked_in_january_still_gets_its_yields(tmp_path):
    """The year's file, last fetched in November, is fetched again though the year is over."""
    folder = tmp_path / me.factors.TREASURY
    folder.mkdir(parents=True)
    path, asked = folder / "2025.csv", []
    path.write_text('Date,"3 Mo"\n11/28/2025,3.9\n')

    def get(url):
        asked.append(url)
        return b'Date,"3 Mo"\n12/31/2025,3.6\n12/24/2025,3.7\n11/28/2025,3.9\n'

    for _ in range(2):  # whole after the first time, so it isn't asked for again
        me.factors.fetch_treasury(tmp_path, first=2025, last=2025, get=get, log=lambda _: None)
    assert len(asked) == 1 and ff._rate(tmp_path)(date(2025, 12, 26)) == 3.7


def test_without_keys_it_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(me.history, "alpaca_keys", lambda: None)
    found, troubles = me.record(tmp_path, _at(SELL), rate=_bills(3))
    assert not found["trades"] and "No Alpaca keys" in troubles[0]


def _found(values: list[float]) -> dict:
    return {"trades": [{"month": f"m{k}", "pct": v} for k, v in enumerate(values)]}


def test_the_verdict_follows_the_plan():
    good = [0.3, 0.1] * 30
    assert me.judge(_found(good), SELL)["verdict"] == "still there"
    assert me.judge(_found([-0.3, 0.1] * 30), SELL)["verdict"] == "not seen"
    assert me.judge(_found([1.0, -0.95] * 30), SELL)["verdict"] == "unclear"
    later = me.judge(_found(good + [-50.0] * 5), SELL)  # only the first 60 count
    assert later["months"] == 60 and later["verdict"] == "still there"
    for values in (good, [-0.3, 0.1] * 30, [1.0, -0.95] * 30):
        assert "against Treasury bills" in me.verdict_words(me.judge(_found(values), SELL))


def test_it_is_judged_once_and_the_owner_told(tmp_path):
    path = tmp_path / me.FILE
    path.parent.mkdir(parents=True)
    trades = _found([0.3, 0.1] * 30)["trades"] + [{"month": "2026-12", "pct": 0.1}]
    path.write_text(json.dumps({"trades": trades, "left_out": []}))
    told = []
    tell = lambda title, words: told.append((title, words))  # noqa: E731
    line, _ = me.evening(tmp_path, tell, _at(date(2027, 1, 4)), KEYS, _get({}), _bills(3))
    assert len(told) == 1 and told[0][0] == me.TITLE and told[0][1] == line
    assert me.load(tmp_path)["verdict"]["verdict"] == "still there"
    me.evening(tmp_path, tell, _at(date(2027, 1, 5)), KEYS, _get({}), _bills(3))
    assert len(told) == 1  # never twice


def test_a_damaged_record_is_never_begun_again(tmp_path):
    path = tmp_path / me.FILE
    path.parent.mkdir(parents=True)
    path.write_text('{"trades": [')
    with pytest.raises(ValueError):
        me.evening(tmp_path, None, _at(SELL), KEYS, _get({}), _bills(3))
    assert path.read_text() == '{"trades": ['
