"""Whether picking past winners works: the picker's rule walked forward over the history."""

from datetime import date, timedelta

import pytest
from test_history import _tested, _trade

from spy0dte import winners as w
from spy0dte.scoreboard import DayScore

START = date(2025, 1, 6)
KINDS = {"quick": "scalp", "busy": "scalp", "patient": "day", "steady": "day"}


def table(results: dict[str, list[tuple[int, float]]]) -> dict:
    """Each strategy's (trades, P&L) on consecutive days."""
    days = max(len(v) for v in results.values())
    return {
        START + timedelta(days=i): {
            name: DayScore(scores[i][0], 0, scores[i][1], 0.0, 0.0)
            for name, scores in results.items()
            if i < len(scores)
        }
        for i in range(days)
    }


def trials(pnls: list[float], edges: list[float], random: float = -30.0) -> list[w.Trial]:
    """Test days whose picks made `pnls`, each `edges` ahead of its own kind's trades."""
    return [
        w.Trial(START + timedelta(days=i), ["patient"], 3, pnl, random, pnl - edge)
        for i, (pnl, edge) in enumerate(zip(pnls, edges, strict=True))
    ]


def rule(**changes) -> dict:
    """A judged memory, as the picker's own came out over the first years of history."""
    row = {
        "lookback": 10, "test_days": 900, "picked_days": 900, "trades": 5000, "per_day": -12.6,
        "low": -24.5, "high": -4.2, "verdict": "losing", "random": -34.0, "edge": 8.4,
        "edge_low": -0.1, "informed": False, "day_trades": 0.5, "picked": [], "years": {},
    }  # fmt: skip
    return row | changes


# --- the walk ---


def test_each_days_picks_come_from_the_days_before_it_only():
    # "quick" makes money for six days and then loses; "busy" the other way round
    quick = [(2, 10.0)] * 6 + [(2, -10.0)] * 6
    busy = [(2, -10.0)] * 6 + [(2, 10.0)] * 6
    found = w.walk(table({"quick": quick, "busy": busy}), KINDS, lookback=5, top=1)
    assert [t.day for t in found] == [START + timedelta(days=i) for i in range(5, 12)]
    # It keeps the past's winner for three days after it turned: it can't know sooner
    assert [t.picks for t in found] == [["quick"]] * 4 + [["busy"]] * 3
    assert [t.pnl for t in found] == [10.0, -10.0, -10.0, -10.0, 10.0, 10.0, 10.0]
    assert all(t.trades == 2 for t in found)
    # When nothing made money over the days before, the day is sat out
    losers = table({"quick": [(2, -10.0)] * 8, "busy": [(2, -5.0)] * 8})
    out = w.walk(losers, KINDS, lookback=5, top=1)
    assert len(out) == 3 and all(
        (t.picks, t.trades, t.pnl, t.random, t.same_kind) == ([], 0, 0.0, 0.0, 0.0) for t in out
    )
    assert w.walk(table({"quick": quick[:5]}), KINDS, lookback=5) == []  # no day to test on yet


def test_chance_is_as_many_strategies_and_as_many_trades_of_the_same_kind():
    results = {
        "patient": [(1, 20.0)] * 5 + [(2, 30.0)],  # a day trade: the past's winner
        "steady": [(1, -5.0)] * 5 + [(2, -10.0)],  # the other day trade
        "quick": [(6, -20.0)] * 6,
        "busy": [(6, -22.0)] * 6,
    }
    [t] = w.walk(table(results), KINDS, lookback=5, top=1)
    assert (t.picks, t.trades, t.pnl) == (["patient"], 2, 30.0)
    assert t.random == (30 - 10 - 20 - 22) / 4  # one of the four, picked blind: -5.50
    # Its two trades at the average day trade's result that day (+20 over four trades).
    # So of the $35.50 it led a blind pick by, $20 was better entries; the rest, fewer trades.
    assert t.same_kind == 10.0


# --- judging a memory ---


def test_a_memory_is_judged_on_its_picks_days_and_against_its_own_kind():
    # Picks that lose steadily, yet beat their own kind's trades by a little every day
    row = w.judge(trials([-12.0, -8.0] * 10, [3.0, 2.0] * 10), 10, tried=5, kinds=KINDS)
    assert (row["verdict"], row["per_day"]) == ("losing", -10.0) and row["high"] < 0
    assert (row["random"], row["edge"]) == (-30.0, 2.5) and row["edge_low"] > 0 and row["informed"]
    assert (row["test_days"], row["picked_days"], row["trades"]) == (20, 20, 60)
    assert row["picked"] == [["patient", 1.0]] and row["day_trades"] == 1.0
    assert row["years"] == {"2025": -10.0}
    # A lead that comes and goes isn't knowing anything, however large on average
    noisy = w.judge(trials([-12.0, -8.0] * 10, [40.0, -30.0] * 10), 10, tried=5, kinds=KINDS)
    assert noisy["edge"] == 5.0 and noisy["edge_low"] < 0 and not noisy["informed"]
    # ...and a steady one counts only over enough test days
    few = w.judge(trials([-12.0, -8.0] * 4, [3.0, 2.0] * 4), 10, tried=5, kinds=KINDS)
    assert few["edge"] == 2.5 and few["edge_low"] > 0 and not few["informed"]
    # A modest, noisy gain passes alone but not as one of five memories tried
    days = [15, -5, 20, 0.5, 10, -8, 25, 5, 12, -3]
    alone = w.judge(trials(days, [0.0] * 10), 10, tried=1, kinds=KINDS)
    among = w.judge(trials(days, [0.0] * 10), 10, tried=5, kinds=KINDS)
    assert alone["verdict"] == "promising" and among["verdict"] == "unclear"
    assert among["low"] < 0 < alone["low"] and among["high"] == alone["high"]


def test_trading_less_beats_random_picks_without_knowing_anything():
    # Two day trades that are one strategy twice over (so neither can know more than the
    # other), up $10 and down $12 on alternate days, and four scalps that lose $40 a day.
    days = 60
    swing = [(1, 10.0 if i % 2 == 0 else -12.0) for i in range(days)]
    scalps = {f"scalp-{i}": [(6, -40.0)] * days for i in range(4)}
    kinds = {"patient": "day", "steady": "day"} | dict.fromkeys(scalps, "scalp")
    results = {"patient": swing, "steady": swing} | scalps
    row = w.judge(w.walk(table(results), kinds, 5), 5, tried=5, kinds=kinds)
    # After three ups in five days both are picked, and the next day is a down day
    assert (row["test_days"], row["picked_days"], row["trades"]) == (55, 28, 56)
    assert row["verdict"] == "losing" and row["per_day"] == pytest.approx(-24 * 28 / 55, abs=0.01)
    # They lost far less than strategies picked blind: day trades trade once, scalps six times
    assert row["random"] == pytest.approx(-2 * (184 / 6) * 28 / 55, abs=0.01)
    assert row["per_day"] > row["random"] + 15 and row["day_trades"] == 1.0
    # ...but trade for trade they did exactly as their own kind: the past told them nothing
    assert row["edge"] == 0.0 and not row["informed"]
    text = w.verdict([row])
    assert "mostly by picking strategies that trade less" in text
    assert text.endswith("Trade for trade, they did no better than their own kind.")


def test_the_verdict_says_what_the_test_days_showed():
    own = rule()
    longer = rule(
        lookback=250, test_days=680, per_day=-3.3, low=-23.4, high=10.8, verdict="unclear"
    )
    text = w.verdict([own, rule(lookback=20, per_day=-14.7), longer])
    assert text.startswith(
        "No. Over 900 test days, the 3 that made the most over the 10 days before went on to "
        "lose $12.60 a day on average; even the optimistic end of its range (−$4.20) is a loss."
    )
    assert "That beat 3 picked at random (−$34.00), mostly by picking strategies that" in text
    assert "against their own kind they were $8.40 a day ahead, which could be luck." in text
    assert text.endswith(
        "A longer memory was no gain either: the best, 250 days, came to −$3.30 a day."
    )
    assert "$7.50 a day behind, which could be luck" in w.verdict([rule(edge=-7.5)])
    # Picks that knew a little, though not enough
    text = w.verdict([rule(informed=True, edge_low=1.2), longer])
    assert "did beat their own kind by more than luck (+$8.40 a day)" in text
    assert "say a little about the next, not enough to pay the costs." in text
    # ...and when most of their lead over blind picks is their own, it isn't put down to
    # trading less
    text = w.verdict([rule(informed=True, edge=18.0, edge_low=6.0)])
    assert "That beat 3 picked at random (−$34.00). Trade for trade" in text
    # A gain that can't be told from luck isn't a yes
    maybe = rule(per_day=4.0, low=-6.0, high=11.0, verdict="unclear", informed=True)
    text = w.verdict([maybe])
    assert text.startswith("Not that it shows.") and "between −$6.00 and +$11.00" in text
    assert "not enough to show a gain." in text
    # A memory that made money beyond luck is the answer, whichever memory it is
    gain = rule(lookback=60, test_days=870, per_day=9.0, low=1.5, high=14.0, verdict="promising")
    text = w.verdict([own, gain])
    assert text.startswith(
        "Yes, as far as candles can tell: the 3 that made the most over the 60 days before went "
        "on to make +$9.00 a day on average over 870 test days"
    )
    assert "(+$1.50), allowing for the 2 memories tried" in text and "not real money" in text
    # Too few days yet for the picker's own memory
    early = rule(verdict="too early", low=None, high=None)
    assert w.verdict([early, gain]).startswith("Not tested yet")
    assert w.verdict([]).startswith("Not tested yet")


# --- over the saved history, and kept for the app ---


def saved_history(tmp_path, days: int = 30) -> None:
    """Tested days on which one day trade makes money and nothing else does."""
    for i in range(days):
        day = START + timedelta(days=i)
        _tested(tmp_path, day, {
            "donchian-breakout": [_trade(day, 0, 0.60)],  # 50 x 0.60 - 2.24 = +27.76
            "orb-day": [_trade(day, 0, -0.10)],  # -7.24
            "orb-5": [_trade(day, m, -0.05) for m in (0, 20, 40)],  # 3 x -4.74
            "vwap-trend": [_trade(day, m, 0.0) for m in (0, 20, 40)],  # 3 x -2.24
        })  # fmt: skip


def test_the_check_runs_over_the_history_and_is_kept_for_the_app(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from spy0dte.app import server
    from spy0dte.app.server import create_app

    monkeypatch.setattr(w, "LOOKBACKS", (10, 20))
    saved_history(tmp_path)
    server._candles.clear()
    client = TestClient(create_app(tmp_path))
    assert w.load(tmp_path) is None  # nothing kept yet
    assert client.get("/api/strategies").json()["winners"] is None
    found = w.save(tmp_path)
    own, longer = found["rules"]
    assert (found["days"], found["strategies"], found["top"]) == (30, 4, 3)
    assert (found["first"], found["last"]) == ("2025-01-06", "2025-02-04")
    assert (own["lookback"], own["test_days"], longer["test_days"]) == (10, 20, 10)
    # Only the day trade that made money is ever picked
    assert own["picked"] == [["donchian-breakout", 1.0]] and own["day_trades"] == 1.0
    assert (own["per_day"], own["verdict"]) == (27.76, "promising")
    assert own["random"] == pytest.approx((27.76 - 7.24 - 14.22 - 6.72) / 4, abs=0.01)
    assert own["edge"] == pytest.approx(27.76 - (27.76 - 7.24) / 2) and own["informed"]
    assert longer["verdict"] == "too early"  # ten test days, a trade each: no grade yet
    assert found["verdict"].startswith("Yes, as far as candles can tell")
    assert w.load(tmp_path) == found
    # The Strategies page shows what was kept, without working it out
    monkeypatch.setattr(w, "check", lambda data_dir: 1 / 0)
    page = client.get("/api/strategies").json()
    assert page["winners"]["rules"][0]["verdict"] == "promising"
    report = w.format_report(found)
    assert "over 30 days of minute candles (2025-01-06 to 2025-02-04)" in report
    assert "10 days*" in report and "promising" in report and "more than luck" in report
    assert "Picked most with the 10-day memory: donchian-breakout on 100% of days." in report
    assert "100% of its picks were day trades." in report
    assert w.headline(found).startswith("Past winners, over 30 days of minute candles: Yes")
    # Another tested day: what's kept is no longer of the days there are, so it isn't shown
    later = START + timedelta(days=30)
    _tested(tmp_path, later, {"orb-5": [_trade(later, 0, 0.1)]})
    assert w.load(tmp_path) is None
    assert client.get("/api/strategies").json()["winners"] is None
    # If it can't be read, the page still loads without it
    monkeypatch.setattr(w, "load", lambda data_dir: 1 / 0)
    assert client.get("/api/strategies").json()["winners"] is None


def test_nothing_to_check_without_tested_days(tmp_path):
    found = w.check(tmp_path)
    assert found["days"] == 0 and found["verdict"].startswith("Not tested yet")
    assert [r["test_days"] for r in found["rules"]] == [0] * len(w.LOOKBACKS)
    assert "No days tested yet" in w.format_report(found)
    assert w.headline(found) == "Past winners: no days of minute candles tested yet."


def test_the_first_memory_is_the_pickers_own():
    from spy0dte import picker

    assert w.LOOKBACKS[0] == picker.LOOKBACK_DAYS and list(w.LOOKBACKS) == sorted(w.LOOKBACKS)
