"""The Calculator page (app/calculator.py): what a sum of money would have become trading the
strategies chosen over the days chosen."""

import json
import re
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient

from spy0dte import day_kinds, once_a_day
from spy0dte.app import calculator as calc
from spy0dte.app.server import create_app
from spy0dte.models import ET

D1, D2, D3 = "2026-11-11", "2026-11-12", "2026-11-13"


def _book(trades: dict[str, list[tuple]], names=("a", "b"), days=None) -> calc.Book:
    """Each day's trades as (strategy index, pnl[, cost]); opened and closed made up, one after
    another; no cost given: not known, so not checked."""
    days = days or sorted(trades)
    kept = {d: [(t[0], 10 + 20 * i, 20 + 20 * i, t[1], t[2] if len(t) > 2 else None)
                for i, t in enumerate(trades.get(d, []))]
            for d in days}  # fmt: skip
    return calc.Book("replay", list(names), days, kept)


def test_the_account_adds_up_the_chosen_strategies_one_contract_a_trade():
    found = _book({D1: [(0, 100.0), (1, -50.0)], D2: [(0, -200.0)], D3: [(1, 300.0), (0, 50.0)]})
    r = calc.calculate(found, {"a"}, 1000, D1, D3)
    s = r["summary"]
    assert [row[2] for row in r["days"]] == [1100, 900, 950]  # "b" left out
    assert s["made"] == -50 and s["share"] == -0.05 and s["balance"] == 950
    assert (s["green"], s["red"], s["traded_days"], s["trades"]) == (2, 1, 3, 3)
    assert s["won"] == round(2 / 3, 3) and s["per_trade"] == round(-50 / 3, 2)
    assert s["best"] == {"day": D1, "pnl": 100} and s["worst"] == {"day": D2, "pnl": -200}
    assert s["drop"] == {"amount": 200, "share": round(200 / 1100, 4), "high": D1, "low": D2,
                         "back": None}  # fmt: skip
    assert s["under"] == {"days": 2, "from": D1, "to": D3, "back": False}
    assert r["months"] == {"2026-11": [-50, 3]} and r["chosen"] == 1
    # Each strategy on its own, chosen or not
    rows = {x["name"]: x for x in r["strategies"]}
    assert rows["a"]["pnl"] == -50 and rows["a"]["trades"] == 3 and rows["b"]["pnl"] == 250
    assert rows["a"]["before"] is None  # no days kept before these
    # More contracts: as many times every trade, fees and all
    twice = calc.calculate(found, {"a", "b"}, 1000, D1, D3, contracts=2)["summary"]
    assert twice["made"] == 2 * 200 and twice["contracts"] == {"asked": 2, "grow": False,
                                                               "least": 2, "most": 2}  # fmt: skip


def test_growing_with_the_account_is_set_each_morning_from_the_evening_before():
    found = _book({D1: [(0, 1000.0)], D2: [(0, 100.0)], D3: [(0, 100.0)]})
    r = calc.calculate(found, {"a"}, 1000, D1, D3, contracts=1, grow=True)
    assert [row[4] for row in r["days"]] == [1, 2, 2]  # $2,000, then $2,200: 2 contracts
    assert [row[2] for row in r["days"]] == [2000, 2200, 2400]
    assert calc.sized(1, True, 1e12, 1) == calc.MOST_CONTRACTS  # at most this many
    assert calc.sized(3, True, 100, 1000) == 1  # at least one while there's money
    assert calc.sized(3, False, 100, 1000) == 3


def test_the_account_stops_for_good_once_empty_or_past_the_most_to_lose():
    found = _book({D1: [(0, -800.0)], D2: [(0, 500.0)], D3: [(0, 500.0)]})
    r = calc.calculate(found, {"a"}, 500, D1, D3)
    assert r["summary"]["stopped"] == {"day": D1, "why": "empty"}
    assert [row[1:4] for row in r["days"]] == [[-500, 0, 1], [0, 0, 0], [0, 0, 0]]
    found = _book({D1: [(0, -800.0)], "2026-12-01": [(0, 500.0)]})
    r = calc.calculate(found, {"a"}, 500, D1, "2026-12-01")
    assert list(r["months"]) == ["2026-11"]  # no months once it has stopped
    # The owner's limit is checked at each day's close, so that day can go past it
    found = _book({D1: [(0, -200.0)], D2: [(0, -150.0)], D3: [(0, 500.0)]})
    r = calc.calculate(found, {"a"}, 1000, D1, D3, stop_after=300)
    assert r["summary"]["stopped"] == {"day": D2, "why": "limit"}
    assert r["summary"]["balance"] == 650 and r["summary"]["trades"] == 2


def test_the_most_open_at_once_counts_a_trade_closing_as_another_opens_as_both():
    trades = [(0, 0, 10, 1.0, None), (1, 5, 15, 1.0, None), (2, 10, 20, 1.0, None),
              (3, 21, 22, 1.0, None)]  # fmt: skip
    assert calc.account_day(trades, 1000.0, 1)["most_open"] == 3
    found = calc.Book("replay", ["a", "b", "c", "d"], [D1], {D1: trades})
    s = calc.calculate(found, {"a", "b", "c", "d"}, 1000, D1, D1, contracts=2)["summary"]
    assert s["most_open"] == {"positions": 3, "contracts": 6, "day": D1} and s["usual_open"] == 3


def test_each_strategy_also_carries_what_it_made_over_as_many_days_just_before():
    days = [f"2026-11-{d:02d}" for d in (2, 3, 4, 5, 6, 9)]
    trades = {days[0]: [(0, 999.0)], days[2]: [(0, 10.0)], days[3]: [(1, 30.0)],
              days[4]: [(0, 5.0)], days[5]: [(1, 7.0)]}  # fmt: skip
    found = _book(trades, days=days)
    r = calc.calculate(found, {"a", "b"}, 1000, days[4], days[5])
    assert r["before"] == {"days": 2, "first": days[2], "last": days[3]}  # not the first day's
    rows = {x["name"]: x for x in r["strategies"]}
    assert (rows["a"]["pnl"], rows["a"]["before"]) == (5, 10)
    assert (rows["b"]["pnl"], rows["b"]["before"]) == (7, 30)


def test_a_span_is_counted_back_from_the_last_day_kept():
    days = ["2025-12-31", "2026-01-02", "2026-10-19", "2026-11-17"]
    assert calc.span_of(days, "1m") == ("2026-10-18", "2026-11-17")
    assert calc.span_of(days, "ytd") == ("2026-01-01", "2026-11-17")
    assert calc.span_of(days, "all") == ("2025-12-31", "2026-11-17")
    assert calc.span_of(days, "1y", last="2026-03-31") == ("2025-04-01", "2026-03-31")
    assert calc.span_of(days, "custom", first="2026-01-02") == ("2026-01-02", "2026-11-17")
    assert calc._months_back(date(2026, 3, 31), 1) == date(2026, 2, 28)
    # days asked for beyond the ones kept are none, not a mistake
    assert calc.span_of(days, "custom", first="2026-12-01") == ("2026-12-01", "2026-12-01")
    assert calc.span_of(days, "custom", last="2025-01-02") == ("2025-01-02", "2025-01-02")
    wrongs = [
        ({"span": "5y"}, "no span called '5y'"),
        ({"span": "custom", "first": "2026-11-18", "last": "2026-11-17"},
         "the first day (Nov 18, 2026) is after the last (Nov 17, 2026)"),
        ({"span": "custom", "first": "soon"}, "the first day (soon) isn't a date"),
    ]  # fmt: skip
    for wrong, said in wrongs:
        with pytest.raises(ValueError, match=re.escape(said)):
            calc.span_of(days, **wrong)


def test_holding_spy_instead_buys_at_the_first_open_and_holds_to_each_close():
    found = _book({D1: [(0, 10.0)], D2: [], D3: []})
    spy = {D1: (100.0, 110.0), D2: (110.0, 99.0), D3: (99.0, 120.0)}
    r = calc.calculate(found, {"a"}, 1000, D1, D3, spy=spy)
    assert [row[5] for row in r["days"]] == [1100, 990, 1200]
    assert r["summary"]["spy"] == {"balance": 1200, "made": 200, "share": 0.2,
                                   "drop": {"amount": 110, "share": 0.1}}  # fmt: skip
    assert calc.calculate(found, {"a"}, 1000, D1, D3)["summary"]["spy"] is None


def _keep(tmp_path, folder, day: str, found: dict) -> None:
    path = tmp_path / folder / f"{day}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"day": day} | found))


def _kept_days(tmp_path) -> None:
    """Three days: one of once_a_day's, one the evening's own kept over once_a_day's, one that
    couldn't be replayed."""
    _keep(
        tmp_path,
        once_a_day.DAYS,
        D1,
        {"names": ["orb-30", "vwap-pullback"], "trades": [[0, 10, 20, 50.0], [1, 30, 40, -20.0]]},
    )
    _keep(tmp_path, once_a_day.DAYS, D2, {"names": ["orb-30"], "trades": [[0, 5, 9, 999.0]]})
    _keep(tmp_path, day_kinds.DAYS, D2, {"names": ["vwap-pullback", "orb-30"],
                                         "trades": [[1, 5, 9, 25.0]],
                                         "exits": str(day_kinds.SEEDED)})  # fmt: skip
    _keep(tmp_path, day_kinds.DAYS, "2026-11-16", {"none": True})


def test_the_replay_is_read_as_the_big_and_ordinary_days_page_reads_it(tmp_path):
    _kept_days(tmp_path)
    found = calc.replay_book(tmp_path)
    assert found.days == [D1, D2] and found.names == ["orb-30", "vwap-pullback"]
    assert found.trades[D2] == [(0, 5, 9, 25.0, None)]  # the evening's own, in its names' order
    assert calc.book(tmp_path, "replay") is calc.book(tmp_path, "replay")  # read once
    _keep(tmp_path, day_kinds.DAYS, "2026-11-17", {"names": ["orb-30"], "trades": []})
    assert calc.book(tmp_path, "replay").days[-1] == "2026-11-17"  # ...until a day is added


def test_a_paper_trading_day_counts_once_its_session_is_over():
    day = date(2026, 11, 17)
    assert not calc._counted(day, datetime(2026, 11, 17, 15, 59, tzinfo=ET))
    assert calc._counted(day, datetime(2026, 11, 17, 16, 5, tzinfo=ET))
    assert calc._counted(day, datetime(2026, 11, 18, 9, 0, tzinfo=ET))


def test_the_calculator_in_the_app(tmp_path):
    _kept_days(tmp_path)
    client = TestClient(create_app(tmp_path))
    found = client.get("/api/calculator?span=all&amount=1000").json()
    assert found["kept"] == {"first": D1, "through": D2, "days": 2, "strategies": 2,
                             "dates": [D1, D2]}  # fmt: skip
    assert found["summary"]["made"] == 55 and found["chosen"] == 2
    assert found["limits"]["starting_money"] is None  # the owner's numbers, once they're set
    row = {r["name"]: r for r in found["strategies"]}["vwap-pullback"]
    assert row["family"] and row["description"] and row["style"]
    one = client.get("/api/calculator?span=all&amount=1000&only=orb-30").json()
    assert one["chosen"] == 1 and one["summary"]["made"] == 75  # 50 + 25
    assert client.get("/api/calculator?span=all&only=").json()["chosen"] == 0
    left = client.get("/api/calculator?span=all&leave=orb-30,nope").json()
    assert left["chosen"] == 1 and left["summary"]["made"] == -20
    for wrong in ("amount=0", "contracts=0", "stop_after=0", "source=nope",
                  "span=custom&first=soon", "span=forever"):  # fmt: skip
        assert client.get(f"/api/calculator?{wrong}").status_code == 400, wrong
    # a most to lose of all it starts with, or more, is the same as none
    more = client.get("/api/calculator?span=all&amount=100&stop_after=200").json()
    assert more["summary"]["made"] == 55 and more["summary"]["stopped"] is None
    later = client.get("/api/calculator?span=custom&first=2027-01-04").json()
    assert later["summary"]["days"] == 0 and later["kept"]["through"] == D2
    assert client.get("/api/calculator?source=paper").json()["kept"] is None  # nothing yet


def test_every_trade_has_to_be_paid_for_when_it_opens():
    # three trades, $150 a contract: two at once, then one after the first has closed
    trades = [(0, 0, 30, 40.0, 150.0), (1, 10, 50, -20.0, 150.0), (2, 40, 60, 10.0, 150.0)]
    day = calc.account_day(trades, cash=200.0, size=1)
    assert [t[0] for t, _ in day["taken"]] == [0, 2] and day["skipped"] == 1  # 2nd: $50 free
    assert day["pnl"] == 50 and day["most_tied"] == 150
    # more contracts than the cash pays for: as many as it can
    day = calc.account_day(trades[:1], cash=400.0, size=3)
    assert day["taken"][0][1] == 2 and day["cut"] == 1 and day["pnl"] == 80
    # a cost not known: what the day's known ones usually cost
    day = calc.account_day([(0, 0, 10, 5.0, None), (1, 0, 10, 5.0, 300.0)], cash=500.0, size=1)
    assert len(day["taken"]) == 1 and day["skipped"] == 1


def test_a_dollar_buys_nothing_and_says_from_when():
    found = _book({D1: [(0, 100.0, 150.0)], D2: [(0, 50.0, 150.0)], D3: []})
    s = calc.calculate(found, {"a"}, 1, D1, D3)["summary"]
    assert s["balance"] == 1 and s["trades"] == 0 and s["skipped"] == 2
    assert s["too_small_from"] == D1 and s["typical_cost"] == 150 and s["stopped"] is None
    s = calc.calculate(found, {"a"}, 150, D1, D3)["summary"]
    assert s["balance"] == 300 and s["trades"] == 2 and s["too_small_from"] is None


def test_what_a_trade_tied_up_an_option_s_price_or_a_spread_s_width():
    from spy0dte.models import Fill, Side

    opened = datetime(2026, 11, 17, 10, 6, 5, tzinfo=ET)
    fills = [Fill("1", "SPY261117P00737000", Side.BUY, 1, 2.33, 1.12, opened)]
    assert calc._paid("SPY261117P00737000", opened, fills) == 233
    condor = "SPY261117P00730000/SPY261117P00728000/SPY261117C00745000/SPY261117C00747000"
    assert calc._paid(condor, opened, []) == 200  # one side's width: only one side can lose
    assert calc.spread_width("calm-condor") == 2.0 and calc.spread_width("orb-30") is None


def test_the_at_the_money_option_s_cost_by_the_minute(tmp_path, monkeypatch):
    import numpy as np

    from spy0dte import the_one

    symbols = ["SPY261117C00700000", "SPY261117P00700000", "SPY261117C00701000",
               "SPY261117P00701000"]  # fmt: skip
    quotes = np.full((4, 391, 4), -1, dtype=np.int32)
    # at 700 the call 150/152 and put 90/92 (far apart); at 701 the call 120/122 and the put
    # 118/121 (nearest each other): the at-the-money one, its dearer ask 122
    for i, (bid, ask) in enumerate(((150, 152), (90, 92), (120, 122), (118, 121))):
        quotes[i, 5:, 0], quotes[i, 5:, 1] = bid, ask
    # a stub quote isn't a price: no bid and a wild ask (the opening minute's, or a gap's)
    quotes[2, 7] = quotes[0, 7] = (0, 3778, 0, 0)  # both calls: no real pair, the nearest minute's
    quotes[2, 8] = (0, 2000, 0, 0)  # 701's call alone: 700's pair is the real one nearest
    monkeypatch.setattr(the_one, "option_minutes", lambda data_dir, day: (symbols, None, quotes))
    costs = calc.atm_costs(tmp_path, date(2026, 11, 17))
    assert len(costs) == 391 and costs[5] == 122 and costs[0] == 122  # the first minutes: nearest
    assert costs[7] == 122 and costs[8] == 152


def test_each_strategy_s_part_of_the_account_adds_up_to_its_result():
    # $300: "a" and "b" open together at $150 a contract, asked for 2 contracts each: "a" gets
    # both (all the cash), "b" none; later "a" alone, cut to what's free; "c" not chosen
    trades = {D1: [(0, 0, 30, 40.0, 150.0), (1, 10, 50, -20.0, 150.0), (2, 12, 40, 99.0, 150.0)],
              D2: [(0, 0, 30, -60.0, 150.0), (1, 40, 60, 25.0, 150.0)]}  # fmt: skip
    kept = {d: list(v) for d, v in trades.items()}
    found = calc.Book("replay", ["a", "b", "c"], [D1, D2], kept)
    r = calc.calculate(found, {"a", "b"}, 300, D1, D2, contracts=2)
    rows = {x["name"]: x for x in r["strategies"]}
    a, b = rows["a"]["account"], rows["b"]["account"]
    assert a == {"trades": 2, "skipped": 0, "cut": 0, "pnl": 2 * 40 + 2 * -60}
    # D1: nothing free when "b" came; D2: $340 at the open, "a" ties up $300, then gives back
    # $180, so "b" gets one contract of two
    assert b == {"trades": 1, "skipped": 1, "cut": 1, "pnl": 25}
    assert rows["c"]["account"] is None  # not chosen: not in this account
    assert a["pnl"] + b["pnl"] == r["summary"]["made"]
    # on its own: every trade at the contracts asked, money no object
    assert (rows["a"]["pnl"], rows["b"]["pnl"], rows["c"]["pnl"]) == (-40, 10, 198)


def test_a_day_that_would_go_below_nothing_is_shared_out_as_the_account_lost_it():
    # costs not known (not checked): the two lose $900 between them from $600
    found = _book({D1: [(0, -600.0), (1, -300.0)]})
    r = calc.calculate(found, {"a", "b"}, 600, D1, D1)
    s, rows = r["summary"], {x["name"]: x for x in r["strategies"]}
    assert s["balance"] == 0 and s["made"] == -600 and s["stopped"]["why"] == "empty"
    assert rows["a"]["account"]["pnl"] == -400 and rows["b"]["account"]["pnl"] == -200


def test_a_most_to_lose_of_all_the_money_or_more_is_the_same_as_none():
    found = _book({D1: [(0, -800.0)], D2: [(0, 500.0)]})
    for most in (None, 500, 5000):
        s = calc.calculate(found, {"a"}, 500, D1, D2, stop_after=most)["summary"]
        assert s["stopped"] == {"day": D1, "why": "empty"} and s["balance"] == 0, most


def test_the_busiest_moment_says_how_much_of_what_it_had_was_in_trades():
    # $200: one $150 trade (75%); it makes $100, and then a $250 trade is 250 of 300
    trades = [(0, 0, 10, 100.0, 150.0), (1, 20, 30, 5.0, 250.0)]
    day = calc.account_day(trades, cash=200.0, size=1)
    assert day["most_tied"] == 250 and day["most_share"] == round(250 / 300, 4)
    assert day["each"] == {0: [1, 0, 0, 100.0], 1: [1, 0, 0, 5.0]}


def test_each_strategy_s_own_fills_scale_what_its_options_are_counted_as_costing(
    tmp_path, monkeypatch
):
    # paper: "cheap" paid 30 of a $100 ask, five times; "few" twice only (not enough to say)
    paper = calc.Book("paper", ["cheap", "few", "calm-condor"], [D1],
                      {D1: [(0, 5, 9, 1.0, 30.0)] * 5 + [(1, 5, 9, 1.0, 300.0)] * 2
                           + [(2, 5, 9, 1.0, 200.0)] * 5})  # fmt: skip
    monkeypatch.setattr(calc, "paper_book", lambda data_dir, now: paper)
    scales = calc.cost_scales(tmp_path, {D1: [100] * 391})
    assert scales == {"cheap": 0.3}  # (a spread ties up its width, not a price)
    # kept nightly beside the minutes' costs, and the replay counts a trade at both
    monkeypatch.setattr(calc, "atm_costs", lambda data_dir, day: [100] * 391)
    trades = [[0, 10, 20, 5.0], [1, 10, 20, 5.0]]
    _keep(tmp_path, once_a_day.DAYS, D1, {"names": ["cheap", "other"], "trades": trades})
    assert "1 more day" in calc.keep_costs(tmp_path)
    assert calc.load_scales(tmp_path) == {"cheap": 0.3}
    found = calc.replay_book(tmp_path)
    assert [t[4] for t in found.trades[D1]] == [30.0, 100.0]
    assert "0 more days" in calc.keep_costs(tmp_path)  # (and nothing to do the next evening)


def test_a_risk_budget_skips_a_trade_one_contract_of_which_is_over_it():
    # $150 a contract against a $200 budget: one fits, two don't; at $100 none does
    trades = [(0, 0, 30, 40.0, 150.0)]
    day = calc.account_day(trades, cash=10_000.0, size=3, budget=200.0)
    assert day["taken"][0][1] == 1 and day["cut"] == 1 and day["over_budget"] == 0
    day = calc.account_day(trades, cash=10_000.0, size=3, budget=100.0)
    assert not day["taken"] and day["over_budget"] == 1 and day["skipped"] == 0
    assert day["each"][0][1] == 1  # the strategy's part counts it skipped


def test_the_budget_is_a_share_of_the_balance_the_evening_before():
    found = _book({D1: [(0, 100.0, 150.0)], D2: [(0, 50.0, 150.0)], D3: [(0, 10.0, 150.0)]})
    # 1% of $15,000 is $150: the first trade fits; after it, 1% of $15,100 still fits
    s = calc.calculate(found, {"a"}, 15_000, D1, D3, risk_share=0.01)["summary"]
    assert s["trades"] == 3 and s["over_budget"] == 0 and s["risk_share"] == 0.01
    # 1% of $10,000 is $100, under a contract's $150: every trade skipped
    s = calc.calculate(found, {"a"}, 10_000, D1, D3, risk_share=0.01)["summary"]
    assert s["trades"] == 0 and s["over_budget"] == 3 and s["balance"] == 10_000


def test_the_page_takes_the_risk_in_percent_and_refuses_a_wrong_one(tmp_path, monkeypatch):
    found = _book({D1: [(0, 100.0, 150.0)], D2: [], D3: []})
    monkeypatch.setattr(calc, "book", lambda *a, **k: found)
    monkeypatch.setattr(calc, "spy_prices", lambda *a, **k: {})
    got = calc.page(tmp_path, amount=10_000, span="all", risk=1)
    assert got["summary"]["over_budget"] == 1
    with pytest.raises(ValueError, match="most to risk"):
        calc.page(tmp_path, amount=10_000, span="all", risk=0)
