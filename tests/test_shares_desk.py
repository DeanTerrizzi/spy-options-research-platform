"""The shares desk (shares_desk.py, docs/SHARES-DESK.md): nine rules that buy SPY after a fall,
decided at 3:55 PM, kept in shares from their first day, and judged once."""

import math
from dataclasses import replace
from datetime import date, timedelta

import numpy as np
import pytest

from spy0dte import holidays, swing
from spy0dte import shares_desk as sd
from spy0dte import swing_ideas as si
from spy0dte.swing import Day, Trade
from spy0dte.the_one import share_fee

SIX = [r for r in sd.RULES if r not in sd.FROM_SWING]


def _days(n, start=date(2021, 1, 4)):
    out, d = [], start
    while len(out) < n:
        if holidays.is_trading_day(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def _walk(seed, n=700):
    """SPY's 3:55 PM prices and closes (the same) as a walk that rises and falls now and then."""
    rng = np.random.default_rng(seed)
    closes = 100 * np.exp(np.cumsum(rng.normal(0.0006, 0.012, n)))
    return [Day(d, float(c), float(c)) for d, c in zip(_days(n), closes, strict=True)]


def test_the_nine_rules():
    assert len(sd.RULES) == 9 and list(sd.RULES)[:3] == list(sd.FROM_SWING)
    assert all(sd.RULES[r] == swing.RULES[r] for r in sd.FROM_SWING)
    assert set(SIX) <= set(si.RULES)
    assert str(sd.SINCE) == "2026-11-23" and sd.SINCE.weekday() == 0  # the Monday after the plan


def test_the_six_trade_as_their_own_code_when_the_3_55_price_is_the_close():
    counts = dict.fromkeys(SIX, 0)
    for seed in range(6):
        series = _walk(seed)
        c = np.array([d.close for d in series])
        nan = np.full(len(c), math.nan)
        daily = si.Daily([d.day for d in series], c, c + 1, c - 1, c, nan, nan, nan, nan, nan)
        book, last = si.Book(daily), len(c) - 1
        index = {d.day: i for i, d in enumerate(series)}
        for rule in SIX:
            theirs = [(t.entry, t.exit) for t in si.RULES[rule](book, 0, last) if t.exit < last]
            found, _ = sd._replay(series, rule)
            mine = [(index[t.entered], index[t.left]) for t in found if index[t.left] < last]
            assert mine == theirs, (seed, rule)
            counts[rule] += len(mine)
    assert all(n >= 3 for n in counts.values()), counts  # each traded, so the match says something


def test_a_decision_uses_only_what_was_known_at_3_55():
    """A day's close comes after its decision: changing it changes nothing that day."""
    for rule in SIX:
        series, t = next((s, f[0]) for s in map(_walk, range(20)) if (f := sd._replay(s, rule)[0]))
        i = next(k for k, d in enumerate(series) if d.day == t.entered)
        moved = list(series)
        moved[i] = replace(series[i], close=series[i].close * 1.5)  # its 4 PM close
        again, _ = sd._replay(moved, rule)
        assert (again[0].entered, again[0].entry) == (t.entered, series[i].decide), rule


def test_a_trade_still_held_at_the_end_is_kept_apart():
    series = _walk(3)
    last = sd._replay(series, "bad-week")[0][-1]  # held 5 days: cut the days 2 days into it
    cut = series[: next(i for i, d in enumerate(series) if d.day == last.entered) + 3]
    found, still = sd._replay(cut, "bad-week")
    assert (still.entered, still.entry, still.held) == (last.entered, last.entry, 2)
    assert still.left == cut[-1].day and still.exit == cut[-1].decide  # worth its latest price
    assert found == sd._replay(series, "bad-week")[0][:-1]


def test_the_swing_desks_rules_are_its_own(monkeypatch):
    seen = []
    t = Trade("fear-spike", 1, date(2026, 11, 23), date(2026, 11, 24), 1, 600.0, 601.0)

    def made(series, rule, vix=None, still_open=None):
        seen.append((rule, vix))
        still_open.append(t)
        return []

    monkeypatch.setattr(swing, "trades", made)
    assert sd.trades([], "fear-spike", vix={"vix": 1}) == ([], t)
    assert seen == [("fear-spike", {"vix": 1})]


def test_a_trade_buys_whole_shares_a_cent_worse_each_way_and_pays_the_fees_on_the_sale():
    shares, fees, made = sd.result(500.0, 510.0)
    assert shares == 19  # $10,000 at $500.01 a share
    assert fees == pytest.approx(share_fee(19 * 509.99, 19))
    assert made == pytest.approx(19 * 509.99 - 19 * 500.01 - fees)
    flat = sd.result(500.0, 500.0)[2]  # SPY unchanged: two cents a share and the fees
    assert flat == pytest.approx(-19 * 0.02 - share_fee(19 * 499.99, 19))


def test_chance_is_the_same_money_held_as_long_from_every_day_of_the_record():
    prices = [100.0, 102.0, 101.0, 105.0, 104.0]
    window = [Day(d, p, p) for d, p in zip(_days(5), prices, strict=True)]
    chance = sd.chance_of(window)
    holds = ((100.0, 101.0), (102.0, 105.0), (101.0, 104.0))
    assert chance(2) == pytest.approx(np.mean([sd.result(a, b)[2] for a, b in holds]))
    assert chance(5) is None  # no hold that long yet


def test_the_record_books_only_trades_bought_from_its_first_day(tmp_path, monkeypatch):
    s = [Day(d, 600.0 + i, 600.0 + i) for i, d in enumerate(_days(30, date(2026, 11, 2)))]
    monkeypatch.setattr(sd, "SINCE", s[10].day)
    before = Trade("rsi2-dip", 1, s[5].day, s[12].day, 7, s[5].decide, s[12].decide)
    done = Trade("rsi2-dip", 1, s[14].day, s[17].day, 3, s[14].decide, s[17].decide)
    still = Trade("bad-week", 1, s[27].day, s[29].day, 2, s[27].decide, s[29].decide)

    def made(series, rule, vix=None):
        return {"rsi2-dip": ([before, done], None), "bad-week": ([], still)}.get(rule, ([], None))

    monkeypatch.setattr(sd, "trades", made)
    found = sd.record(tmp_path, series=s, vix={})
    assert [r["rule"] for r in found["rules"]] == list(sd.RULES)
    chance = sd.chance_of(s[10:])
    made_ = round(sd.result(614.0, 617.0)[2], 2)
    [booked] = found["rules"][0]["trades"]  # the one bought before its first day isn't counted
    assert booked == {
        "rule": "rsi2-dip", "open": False, "held": 3,
        "bought": {"day": str(s[14].day), "spy": 614.0, "shares": 16},
        "sold": {"day": str(s[17].day), "spy": 617.0},
        "spy_move": round(100 * (617 / 614 - 1), 3),
        "fees": round(sd.result(614.0, 617.0)[1], 2),
        "pnl": made_, "against": round(sd.result(614.0, 617.0)[2] - chance(3), 2),
    }  # fmt: skip
    [held] = found["open"]
    assert held["rule"] == "bad-week" and held["open"] and held["sold"]["spy"] == 629.0
    assert (found["closed"], found["won"], found["pnl"], found["bets"]) == (1, 1, made_, 1)
    assert found["held_spy"] == {"from": str(s[10].day), "spy": 610.0,
                                 "pnl": round(sd.result(610.0, 629.0)[2], 2)}  # fmt: skip
    assert found["verdict"] is None and not sd.due(found)


def test_trades_bought_the_same_week_are_one_bet():
    def b(day, against):
        return {"bought": {"day": day}, "against": against}

    closed = [b("2026-11-23", 10.0), b("2026-11-27", 30.0), b("2026-11-30", -5.0),
              b("2026-12-01", None)]  # fmt: skip
    assert sd._bets(closed) == [20.0, -5.0]  # Monday to Friday, averaged; one without chance out


def test_judged_at_the_100th_trade_in_20_weeks_or_on_its_last_day():
    found = {"through": "2027-06-01", "closed": 100, "bets": 19}
    assert not sd.due(found)  # a burst of trades in a few weeks doesn't use the judgment up
    assert sd.due(found | {"bets": 20})
    assert not sd.due(found | {"closed": 99, "bets": 40})
    assert sd.due({"through": str(sd.JUDGE_BY), "closed": 3, "bets": 2})
    assert not sd.due({"through": None, "closed": 0, "bets": 0})


def _desk(results, through="2028-01-03"):
    """A kept desk whose closed trades, one a week from 2026-11-23, made `results`: each its
    (pnl, against chance)."""
    trades = [{"rule": "bad-week", "open": False, "pnl": p, "against": a,
               "bought": {"day": str(date(2026, 11, 23) + timedelta(weeks=k))}}
              for k, (p, a) in enumerate(results)]  # fmt: skip
    pnl = round(sum(p for p, _ in results), 2)
    return {"since": "2026-11-23", "through": through, "made": "", "closed": len(trades),
            "won": sum(p > 0 for p, _ in results), "pnl": pnl, "bets": len(sd._bets(trades)),
            "open": [], "held_spy": None, "verdict": None,
            "rules": [{"rule": "bad-week", "trades": trades, "pnl": pnl}]}  # fmt: skip


def test_the_judgment():
    good = sd.judge(_desk([(60.0, 40.0), (70.0, 60.0)] * 20))
    assert good["verdict"] == "beats chance" and good["low"] > 0
    assert (good["trades"], good["bets"], good["per_bet"]) == (40, 40, 50.0)
    assert good["pnl"] == 2600.0 and good["halves"] == [1300.0, 1300.0]
    assert good["rules"]["bad-week"]["trades"] == 40
    assert "beat chance" in sd.verdict_words(good) and "your call" in sd.verdict_words(good)
    luck = sd.judge(_desk([(200.0, 200.0), (-180.0, -180.0)] * 20))  # ahead, within luck
    assert luck["verdict"] == "unclear" and luck["low"] < 0 < luck["pnl"]
    assert "unclear" in sd.verdict_words(luck)
    late = sd.judge(_desk([(-10.0, 50.0)] * 20 + [(100.0, 50.0)] * 20))  # lost the first half
    assert late["low"] > 0 and late["pnl"] > 0 and late["halves"][0] < 0
    assert late["verdict"] == "unclear"
    few = sd.judge(_desk([(60.0, 40.0)] * 10, through=str(sd.JUDGE_BY)))
    assert few["verdict"] == "too few to tell" and "too few trades" in sd.verdict_words(few)


def test_the_evening_keeps_the_record_and_judges_once(tmp_path, monkeypatch):
    early = _desk([(60.0, 40.0)] * 5, through="2027-01-04")
    ready = _desk([(60.0, 40.0), (70.0, 60.0)] * 50)  # 100 trades in 100 weeks
    later = _desk([(-60.0, -40.0)] * 120)
    kept = iter([early, ready, later])
    monkeypatch.setattr(sd, "record", lambda data_dir: next(kept))
    told = []

    def tell(title, words):
        told.append((title, words))

    assert sd.evening(tmp_path, tell).startswith("The shares desk since 2026-11-23: 5 trades")
    assert told == [] and sd.load_verdict(tmp_path) is None
    assert sd.load(tmp_path)["closed"] == 5 and sd.load(tmp_path)["verdict"] is None
    sd.evening(tmp_path, tell)  # due: judged, and the owner told
    verdict = sd.load_verdict(tmp_path)
    assert verdict["verdict"] == "beats chance" and verdict["trades"] == 100
    assert told == [("SPY bot: the shares desk", sd.verdict_words(verdict))]
    assert sd.evening(tmp_path, tell) == sd.verdict_words(verdict)  # never judged again
    assert len(told) == 1 and sd.load_verdict(tmp_path) == verdict
    assert sd.load(tmp_path)["verdict"] == verdict and sd.load(tmp_path)["closed"] == 120


def test_the_desk_in_a_sentence():
    empty = {"since": "2026-11-23", "closed": 0, "open": [], "verdict": None}
    assert sd.desk_line(empty) == "The shares desk since 2026-11-23: no trade closed yet."
    one = {"since": "2026-11-23", "closed": 1, "pnl": -12.5, "bets": 1, "verdict": None,
           "open": [{"rule": "bad-week"}]}  # fmt: skip
    assert sd.desk_line(one) == ("The shares desk since 2026-11-23: 1 trade closed, −$12.50 after "
                                 "costs, in 1 weekly bet. 1 open (bad-week).")  # fmt: skip
    assert sd.FILE.parent == swing.FORWARD_FILE.parent  # kept beside the swing desk's record
