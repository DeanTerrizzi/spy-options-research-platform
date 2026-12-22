"""The wider desk (wider_desk.py, docs/WIDER-DESK.md): the shares desk's nine dip rules and the
swing desk's other four, in four funds' shares from 2026-12-23, two families each judged once."""

from datetime import UTC, date, datetime, timedelta

import numpy as np
import pytest

from spy0dte import holidays, shares_desk, swing
from spy0dte import wider_desk as wd
from spy0dte.models import ET
from spy0dte.swing import Day, Trade
from spy0dte.the_one import share_fee


def _days(n, start=date(2026, 12, 1)):
    out, d = [], start
    while len(out) < n:
        if holidays.is_trading_day(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def test_thirteen_rules_in_two_judged_families_and_one_described():
    assert wd.FAMILIES["dips"] == tuple(shares_desk.RULES)  # the shares desk's nine
    assert wd.FAMILIES["calendar"] == ("turn-of-month", "pre-holiday", "opex-week")
    assert wd.DESCRIBED == ("breakout-20",)
    assert set(wd.RULES) == set(swing.RULES) | set(shares_desk.RULES) and len(wd.RULES) == 13
    assert all(wd.RULES[r] == (shares_desk.RULES.get(r) or swing.RULES[r]) for r in wd.RULES)
    assert wd.family_of("bad-week") == "dips" and wd.family_of("breakout-20") is None
    assert wd.MARKETS == ("SPY", "QQQ", "IWM", "DIA")
    assert str(wd.SINCE) == "2026-12-23" and holidays.is_trading_day(wd.SINCE)  # after the plan
    assert abs(wd.LEVEL - (1 - 0.05 / 3)) < 1e-12  # the shares desk's judgment and these two
    assert (wd.JUDGE_BETS, wd.MIN_BETS, str(wd.JUDGE_BY)) == (120, 40, "2030-12-20")


def test_each_rule_trades_by_its_own_desks_code(monkeypatch):
    seen = []
    t = Trade("opex-week", 1, date(2026, 12, 28), date(2026, 12, 31), 3, 600.0, 601.0)

    def swing_made(series, rule, vix=None, still_open=None):
        seen.append(("swing", rule))
        still_open.append(t)
        return []

    def shares_made(series, rule, vix=None):
        seen.append(("shares", rule))
        return [], None

    monkeypatch.setattr(swing, "trades", swing_made)
    monkeypatch.setattr(shares_desk, "trades", shares_made)
    assert wd.trades([], "opex-week") == ([], t)
    assert wd.trades([], "percent-b") == ([], None)
    assert seen == [("swing", "opex-week"), ("shares", "percent-b")]


def test_a_buy_is_the_shares_desks_and_a_short_is_sold_a_cent_below_and_bought_back_above():
    assert wd.result(500.0, 510.0) == shares_desk.result(500.0, 510.0)
    shares, fees, made = wd.result(500.0, 490.0, way=-1)
    assert shares == 20  # $10,000 at $499.99 a share
    assert fees == pytest.approx(share_fee(20 * 499.99, 20))  # the fees on the short sale
    assert made == pytest.approx(20 * 499.99 - 20 * 490.01 - fees)
    flat = wd.result(500.0, 500.0, way=-1)[2]  # unchanged: two cents a share and the fees
    assert flat == pytest.approx(-20 * 0.02 - share_fee(20 * 499.99, 20))


def test_chance_is_the_same_money_in_the_same_fund_held_as_long_either_way():
    prices = [100.0, 102.0, 101.0, 105.0, 104.0]
    window = [Day(d, p, p) for d, p in zip(_days(5), prices, strict=True)]
    chance = wd.chance_of(window)
    holds = ((100.0, 101.0), (102.0, 105.0), (101.0, 104.0))
    assert chance(2) == pytest.approx(np.mean([wd.result(a, b)[2] for a, b in holds]))
    assert chance(2, -1) == pytest.approx(np.mean([wd.result(a, b, -1)[2] for a, b in holds]))
    assert chance(5) is None


def test_the_record_books_every_fund_from_its_first_day(monkeypatch):
    days = _days(30)
    first = days.index(wd.SINCE)
    spy = [Day(d, 600.0 + i, 600.0 + i) for i, d in enumerate(days)]
    qqq = [Day(d, 500.0 - i, 500.0 - i) for i, d in enumerate(days[:-1])]  # a day behind
    markets = {"SPY": spy, "QQQ": qqq}

    def made(series, rule, vix=None):
        s, k = series, first
        if rule == "bad-week":
            before = Trade(rule, 1, s[k - 2].day, s[k + 3].day, 5, s[k - 2].decide, s[k + 3].decide)
            done = Trade(rule, 1, s[k + 4].day, s[k + 6].day, 2, s[k + 4].decide, s[k + 6].decide)
            return [before, done], None
        if rule == "breakout-20" and s is qqq:
            last = s[-1]
            short = Trade(rule, -1, s[k + 1].day, last.day, len(s) - 2 - k, s[k + 1].decide,
                          last.decide)  # fmt: skip
            return [], short
        if rule == "turn-of-month":
            t = Trade(rule, 1, s[k + 4].day, s[k + 8].day, 4, s[k + 4].decide, s[k + 8].decide)
            return [t], None
        return [], None

    monkeypatch.setattr(wd, "trades", made)
    found = wd.record(None, markets=markets, vix={})
    closed = [b for b in found["trades"] if not b["open"]]
    assert {(b["rule"], b["market"]) for b in closed} == {
        ("bad-week", "SPY"),
        ("bad-week", "QQQ"),
        ("turn-of-month", "SPY"),
        ("turn-of-month", "QQQ"),
    }  # the trade bought before the first day isn't counted, in either fund
    [spy_week] = [b for b in closed if b["rule"] == "bad-week" and b["market"] == "SPY"]
    bought, sold = spy[first + 4].decide, spy[first + 6].decide
    chance = wd.chance_of(spy[first:])
    assert spy_week == {
        "rule": "bad-week", "market": "SPY", "way": 1, "open": False, "held": 2,
        "bought": {"day": str(spy[first + 4].day), "price": bought, "shares": 16},
        "sold": {"day": str(spy[first + 6].day), "price": sold},
        "move": round(100 * (sold / bought - 1), 3),
        "fees": round(wd.result(bought, sold)[1], 2),
        "pnl": round(wd.result(bought, sold)[2], 2),
        "against": round(wd.result(bought, sold)[2] - chance(2), 2),
    }  # fmt: skip
    [short] = found["open"]
    assert (short["rule"], short["market"], short["way"]) == ("breakout-20", "QQQ", -1)
    assert short["pnl"] == round(wd.result(short["bought"]["price"], qqq[-1].decide, -1)[2], 2)
    assert found["through"] == str(qqq[-1].day)  # the last day every fund has
    dips, calendar = found["families"]["dips"], found["families"]["calendar"]
    assert (dips["closed"], dips["bets"], calendar["closed"], calendar["bets"]) == (2, 1, 2, 1)
    by_rule = {r["rule"]: r for r in found["rules"]}
    assert by_rule["breakout-20"]["family"] is None and by_rule["breakout-20"]["open"] == 1
    assert by_rule["bad-week"]["by_market"]["QQQ"]["closed"] == 1
    assert found["by_market"]["SPY"]["held"]["from"] == str(wd.SINCE)
    assert found["verdicts"] == {} and not wd.due(found, "dips")


def _desk(results, family="dips", through="2029-01-03"):
    """A kept desk whose family's closed trades, one a week from 2026-12-28, made `results`:
    each its (pnl, against chance)."""
    rule = wd.FAMILIES[family][0]
    monday = date(2026, 12, 28)
    trades = [{"rule": rule, "market": "SPY", "open": False, "pnl": p, "against": a,
               "bought": {"day": str(monday + timedelta(weeks=k))},
               "sold": {"day": str(monday + timedelta(weeks=k, days=2))}}
              for k, (p, a) in enumerate(results)]  # fmt: skip
    bets = len(wd._bets(trades))
    families = {f: {"closed": len(trades) if f == family else 0, "pnl": 0.0,
                    "bets": bets if f == family else 0} for f in wd.FAMILIES}  # fmt: skip
    return {"since": "2026-12-23", "through": through, "markets": ["SPY"], "trades": trades,
            "families": families, "by_market": {"SPY": {"held": None}}, "open": [],
            "closed": len(trades), "pnl": round(sum(p for p, _ in results), 2),
            "verdicts": {}}  # fmt: skip


def test_trades_open_on_the_same_days_or_bought_the_same_week_are_one_bet():
    def b(bought, sold, against):
        return {"bought": {"day": bought}, "sold": {"day": sold}, "against": against}

    closed = [
        b("2027-01-04", "2027-01-11", 10.0),  # a Monday, held a week...
        b("2027-01-08", "2027-01-12", 30.0),  # ...this one bought the Friday: open alongside
        b("2027-01-11", "2027-01-13", 20.0),  # bought the day the first was sold: still open
        b("2027-01-13", "2027-01-14", -6.0),  # bought as the last one sold, but the same week
        b("2027-01-19", "2027-01-20", 5.0),  # the week after, none open: a bet of its own
        b("2027-01-26", "2027-01-27", None),  # no chance to set it against: left out
    ]
    assert wd._bets(closed) == [pytest.approx(13.5), 5.0]
    weekly = shares_desk._bets(closed)
    assert len(weekly) == 3 > len(wd._bets(closed))  # stricter than counting by the week


def test_a_family_is_judged_at_120_bets_or_on_its_last_day():
    found = _desk([(10.0, 5.0)] * 119)
    assert not wd.due(found, "dips") and not wd.due(found, "calendar")
    assert wd.due(_desk([(10.0, 5.0)] * 120), "dips")
    assert wd.due(_desk([(10.0, 5.0)] * 3, through=str(wd.JUDGE_BY)), "calendar")
    assert not wd.due(found | {"through": None}, "dips")


def test_the_judgment_of_a_family():
    good = wd.judge(_desk([(60.0, 40.0), (70.0, 60.0)] * 30), "dips")
    assert good["verdict"] == "beats chance" and good["low"] > 0 and good["level"] == wd.LEVEL
    assert (good["trades"], good["bets"], good["per_bet"]) == (60, 60, 50.0)
    assert good["halves"] == [1950.0, 1950.0] and good["rules"]["rsi2-dip"]["trades"] == 60
    assert good["markets"]["SPY"]["trades"] == 60
    words = wd.verdict_words(good)
    assert "the dips beat chance" in words and "your call" in words
    # Clears the shares desk's 95% but not this desk's higher bar
    bets = [(100.0, a) for a in [253.0, -133.0] * 20]
    from spy0dte.report_card import low_end

    values = [a for _, a in bets]
    assert low_end(values, 0.95) > 0 > low_end(values, wd.LEVEL)
    assert wd.judge(_desk(bets), "dips")["verdict"] == "unclear"
    late = wd.judge(_desk([(-10.0, 50.0)] * 30 + [(100.0, 50.0)] * 30), "dips")  # lost early
    assert late["low"] > 0 and late["pnl"] > 0 and late["verdict"] == "unclear"
    few = wd.judge(_desk([(60.0, 40.0)] * 39, "calendar", str(wd.JUDGE_BY)), "calendar")
    assert few["verdict"] == "too few to tell"
    assert "judged the calendar rules once" in wd.verdict_words(few)


def test_the_evening_judges_each_family_once(tmp_path, monkeypatch):
    early = _desk([(60.0, 40.0)] * 5)
    ready = _desk([(60.0, 40.0), (70.0, 60.0)] * 60)  # the dips at 120 weekly bets
    later = _desk([(-60.0, -40.0)] * 130)
    kept = iter([early, ready, later])
    monkeypatch.setattr(wd, "record", lambda data_dir: next(kept))
    told = []

    def tell(title, words):
        told.append((title, words))

    line, troubles = wd.evening(tmp_path, tell, fetch=False)
    assert line.startswith("The wider desk since 2026-12-23: the dips 5 trades closed")
    assert troubles == [] and told == [] and wd.load_verdicts(tmp_path) == {}
    wd.evening(tmp_path, tell, fetch=False)  # the dips are due: judged, the owner told
    verdicts = wd.load_verdicts(tmp_path)
    assert list(verdicts) == ["dips"] and verdicts["dips"]["verdict"] == "beats chance"
    assert told == [(wd.TITLE, verdicts["dips"]["words"])]
    line, _ = wd.evening(tmp_path, tell, fetch=False)
    assert "the dips judged: beats chance" in line and len(told) == 1  # never judged again
    assert wd.load_verdicts(tmp_path) == verdicts and wd.load(tmp_path)["verdicts"] == verdicts


def test_a_fund_that_cant_be_fetched_is_a_trouble_not_a_failure(tmp_path, monkeypatch):
    def fails(data_dir, symbol, log=print):
        raise OSError("no network")

    monkeypatch.setattr(wd, "fetch_market", fails)
    monkeypatch.setattr(wd, "record", lambda data_dir: _desk([]))
    _, troubles = wd.evening(tmp_path, lambda *a: None)
    assert [t.split(" ")[2] for t in troubles] == ["QQQ's", "IWM's", "DIA's"]


# --- the funds' days, from Alpaca, checked against the bot's own recording ---


def _session(day, minutes, price):
    """A whole session's candles, `minutes` long: each its start, and its close, `price` of the
    minute of the session it ends at."""
    start = datetime(day.year, day.month, day.day, 9, 30, tzinfo=ET)
    return [(start + timedelta(minutes=k), price(k + minutes)) for k in range(0, 390, minutes)]


def _alpaca(days, price):
    def get(url, keys):
        n = 1 if "timeframe=1Min" in url else 5
        rows = [{"t": t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "o": p, "h": p, "l": p,
                 "c": p, "v": 100} for d in days for t, p in _session(d, n, price)]  # fmt: skip
        return {"bars": {"QQQ": rows}, "next_page_token": None}

    return get


def _record_context(tmp_path, days, price):
    folder = tmp_path / "context"
    folder.mkdir(exist_ok=True)
    for d in days:
        lines = ["symbol,start,end,open,high,low,close,volume"]
        for t, p in _session(d, 1, price):
            end = (t + timedelta(minutes=1)).astimezone(UTC).isoformat()
            lines.append(f"QQQ,{t.astimezone(UTC).isoformat()},{end},{p},{p},{p},{p},10")
        (folder / f"{d}.csv").write_text("\n".join(lines) + "\n")


def price(k):  # cents apart from minute to minute, so a candle off by one shows
    return round(500 + 0.1 * k, 2)


def _fetch(tmp_path, days, now, theirs=price):
    return wd.fetch_market(tmp_path, "QQQ", keys=("k", "s"), get=_alpaca(days, theirs), now=now,
                           log=lambda _: None)  # fmt: skip


def test_each_evenings_days_must_be_stamped_as_the_bots_own_minute_for_minute(
    tmp_path, monkeypatch
):
    days = _days(8, date(2026, 11, 2))
    now = datetime.combine(days[-1], datetime.min.time(), ET) + timedelta(hours=18)
    monkeypatch.setattr(wd, "FROM", days[0])
    _record_context(tmp_path, days[5:6], lambda k: price(k + 1))  # one day stamped a minute off
    with pytest.raises(ValueError, match="aren't stamped as the bot's own"):
        _fetch(tmp_path, days, now)
    assert wd.load_market(tmp_path, "QQQ") == []  # nothing kept
    _record_context(tmp_path, days[5:6], price)
    assert _fetch(tmp_path, days, now) == 8  # a day the bot didn't record has nothing to check
    kept = wd.load_market(tmp_path, "QQQ")
    assert [d.day for d in kept] == days
    assert kept[0].decide == price(385) and kept[0].close == price(390)  # 3:55 PM, and 4 PM
    assert wd.recorded(tmp_path, "QQQ", days[5]).decide == price(385)
    assert _fetch(tmp_path, [], now) == 0  # nothing new


def test_a_day_is_kept_only_once_its_close_is_in(tmp_path, monkeypatch):
    days = _days(3, date(2026, 11, 2))
    monkeypatch.setattr(wd, "FROM", days[0])
    early = datetime.combine(days[-1], datetime.min.time(), ET) + timedelta(hours=16, minutes=10)
    assert _fetch(tmp_path, days, early) == 2  # today's close isn't 16 minutes past yet
    late = early + timedelta(minutes=10)
    assert _fetch(tmp_path, days, late) == 1  # only the day not kept yet
    assert [d.day for d in wd.load_market(tmp_path, "QQQ")] == days


def test_the_years_must_agree_with_the_bots_own_at_3_55(tmp_path, monkeypatch):
    days = _days(30, date(2026, 10, 1))  # a long fetch: five-minute candles
    now = datetime.combine(days[-1], datetime.min.time(), ET) + timedelta(hours=18)
    monkeypatch.setattr(wd, "FROM", days[0])
    _record_context(tmp_path, days[:6], lambda k: price(k + 1))  # stamped a minute off
    with pytest.raises(ValueError, match="don't line up"):
        _fetch(tmp_path, days, now)
    _record_context(tmp_path, days[:6], price)
    assert _fetch(tmp_path, days, now) == 30


def test_a_damaged_verdict_file_is_never_read_as_no_verdict(tmp_path):
    assert wd.load_verdicts(tmp_path) == {}
    path = tmp_path / wd.VERDICT_FILE
    path.parent.mkdir(parents=True)
    path.write_text('{"dips": {"verdi')
    with pytest.raises(ValueError):
        wd.load_verdicts(tmp_path)
