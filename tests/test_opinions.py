"""The machine learning's live opinions, judged against the trades that followed them."""

from datetime import timedelta

from conftest import CALL, TRADING_DAY, at

from spy0dte import ml, opinions
from spy0dte.models import Fill, Side
from spy0dte.paper import FillLog


def _trade(log, opened, pnl_cents, order):
    """A live round trip: bought at $1.00 at `opened`, sold ten minutes later."""
    log.save(Fill(f"{order}-in", CALL, Side.BUY, 1, 1.00, 0.0, opened))
    sold = 1.00 + pnl_cents / 100
    log.save(
        Fill(
            f"{order}-out", CALL, Side.SELL, 1, round(sold, 2), 0.0, opened + timedelta(minutes=10)
        )
    )


def _shadow(tmp_path, day, rows):
    path = tmp_path / "ml" / "shadow" / f"{day}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["ts,strategy,take,win_chance,expected,recipe"]
    lines += [f"{ts.isoformat()},{s},{int(take)},{p},{e},{k}" for ts, s, take, p, e, k in rows]
    path.write_text("\n".join(lines) + "\n")


def test_each_trade_is_paired_with_the_opinion_on_its_entry(tmp_path):
    log = FillLog(tmp_path / "paper" / "orb")
    _trade(log, at(10, 0, 5), 30, "a")
    _trade(log, at(10, 1, 5), -20, "b")  # a second entry a minute later
    _shadow(tmp_path, TRADING_DAY, [
        (at(10, 0, 2), "orb", 1, 0.6, 4.5, 2),
        (at(10, 1, 3), "orb", 0, 0.3, -6.0, 2),
        (at(12, 0), "orb", 0, 0.3, -6.0, 2),  # an entry that never filled
        (at(10, 0, 2), "vwap-trend", 1, 0.5, 1.0, 2),  # a strategy without fills
    ])  # fmt: skip
    rows, said = opinions.pairs(tmp_path, TRADING_DAY)
    assert said == 4
    assert [(r["take"], r["win_chance"], r["pnl"]) for r in rows] == [
        (True, 0.6, 30.0),
        (False, 0.3, -20.0),
    ]
    # An opinion goes with one trade at most: a trade with none of its own gets none
    _trade(FillLog(tmp_path / "paper" / "orb-5"), at(11, 0, 5), 10, "c")
    _shadow(tmp_path, TRADING_DAY + timedelta(days=1), [])
    assert len(opinions.pairs(tmp_path, TRADING_DAY)[0]) == 2


def test_live_opinions_are_judged_by_recipe_both_ways(tmp_path, monkeypatch):
    """Twelve days: recipe 1's chances told nothing, recipe 2's (two days) are too new."""
    log = FillLog(tmp_path / "paper" / "orb")
    for i in range(14):
        day = TRADING_DAY + timedelta(days=i)
        recipe = 1 if i < 12 else 2
        rows = []
        for k in range(10):
            opened = at(10, k * 5, 5, day=day)
            win = k % 5 < 2  # 40% win, whatever it says
            _trade(log, opened, 30 if win else -20, f"{i}-{k}")
            p = 0.9 if k % 2 else 0.1
            rows.append((opened - timedelta(seconds=3), "orb", p > 0.5, p, 1.0, recipe))
        _shadow(tmp_path, day, rows)
    monkeypatch.setattr(ml, "RECIPE", 2)
    monkeypatch.setattr(ml, "TRIED", 2)
    found = opinions.update(tmp_path, log=lambda _: None)
    assert found["opinions"] == 140 and [j["recipe"] for j in found["recipes"]] == [2, 1]
    new, old = found["recipes"]
    assert not new["trusted"] and new["verdict"].startswith(
        "Too early to judge its picks (2 live days"
    )
    assert old["trusted"] and old["days"] == 12 and old["trades"] == 120 and old["rate"] == 0.4
    assert old["skill"] < 0 and "told nothing" in old["verdict"] and not old["helps"]
    assert [b["trades"] for b in old["bands"]] == [60, 0, 0, 0, 60]
    assert old["bands"][0]["won"] == old["bands"][-1]["won"] == 0.4
    assert opinions.load(tmp_path) == found  # kept for the app
    # ...which shows it
    from datetime import datetime

    from spy0dte.app.learning import learning

    assert learning(tmp_path, datetime.now(ml.ET))["live"]["recipes"][1]["days"] == 12


def test_picks_better_than_chance_live_day_after_day_are_said_to_help(tmp_path):
    log = FillLog(tmp_path / "paper" / "orb")
    for i in range(12):
        day = TRADING_DAY + timedelta(days=i)
        rows = []
        for k in range(10):  # (judged once 100 trades over 10 days are in)
            opened = at(10, k * 5, 5, day=day)
            win = k < 5
            _trade(log, opened, 30 if win else -20, f"{i}-{k}")
            rows.append(
                (opened - timedelta(seconds=3), "orb", win, 0.8 if win else 0.2, 1.0, ml.RECIPE)
            )
        _shadow(tmp_path, day, rows)
    [j] = opinions.update(tmp_path, log=lambda _: None)["recipes"]
    assert j["helps"] and j["better_days"] == 12 and j["skill"] > 0
    assert "more than luck would explain" in j["verdict"]
    assert "better than saying 50% for every trade" in j["verdict"]


def test_a_day_whose_candles_came_late_is_left_out(tmp_path):
    from test_reconcile import _bot_log

    log = FillLog(tmp_path / "paper" / "orb")
    for i, late in enumerate((5, 900)):
        day = TRADING_DAY + timedelta(days=i)
        _trade(log, at(10, 0, 5, day=day), 30, f"{i}")
        _shadow(tmp_path, day, [(at(10, 0, 2, day=day), "orb", 1, 0.6, 4.5, ml.RECIPE)])
        _bot_log(tmp_path, day, late)
    found = opinions.update(tmp_path, log=lambda _: None)
    assert found["left_out"] == [str(TRADING_DAY + timedelta(days=1))]
    assert found["opinions"] == 1 and found["recipes"][0]["days"] == 1


def test_a_model_that_stepped_aside_is_said_to_have_nothing_to_judge(tmp_path):
    log = FillLog(tmp_path / "paper" / "orb")
    rows = []
    for k in range(4):
        opened = at(10, k * 5, 5)
        _trade(log, opened, 30 if k == 0 else -20, f"{k}")
        rows.append((opened - timedelta(seconds=3), "orb", 1, 0.342, 0.0, 3))
    _shadow(tmp_path, TRADING_DAY, rows)
    [j] = opinions.update(tmp_path, log=lambda _: None)["recipes"]
    assert j["one_chance"] == 0.342
    assert j["verdict"] == (
        "Over 1 live day it gave all 4 trades the same chance (34%) and would have let every "
        "one through (−$30.00), as it does while its model hasn't beaten the plain average: "
        "nothing to judge yet. 25% of them won."
    )
    # A chance in the middle for everything, from a model that didn't step aside: no "; :"
    j |= {"recipe": 2, "trusted": False}
    assert "trades won: its chances told nothing" in opinions.verdict(j)
