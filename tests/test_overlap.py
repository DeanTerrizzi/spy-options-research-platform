from datetime import timedelta

from conftest import CALL, PUT, TRADING_DAY, at

from spy0dte import overlap
from spy0dte.ml import TradeRecord


def trade(name, hour, minute, held=10, symbol=CALL, pnl=1.0, day=TRADING_DAY):
    opened = at(hour, minute, day=day)
    return TradeRecord(day, name, {}, pnl, opened, opened + timedelta(minutes=held), symbol)


def every_half_hour(name, shift=0, **how):
    """Ten trades, one each half hour from 10:00 (plus `shift` minutes)."""
    return [trade(name, 10 + i // 2, 30 * (i % 2) + shift, **how) for i in range(10)]


def test_which_way_a_trade_faces_and_when_two_are_one():
    assert overlap.side(CALL) == "C" and overlap.side(PUT) == "P"
    assert overlap.side(f"{PUT}/{PUT[:-8]}00648000") == "PP"  # a put spread
    assert overlap.side(f"{PUT}/{PUT}/{CALL}/{CALL}") == "PPCC"  # an iron condor
    ten = (0.0, 600.0)
    assert overlap.together(ten, (300.0, 900.0))  # half of the shorter one, held together
    assert not overlap.together(ten, (400.0, 1000.0))  # a third of it isn't enough
    assert overlap.together(ten, (60.0, 82.0))  # a quick stop-out inside a longer trade
    assert overlap.together(ten, (100.0, 100.0)) and not overlap.together(ten, (700.0, 700.0))
    assert not overlap.together(ten, (601.0, 1200.0))  # one after the other


def test_how_alike_two_strategies_are():
    records = (
        every_half_hour("a")
        + every_half_hour("twin", shift=1)  # in a minute later, every time
        + every_half_hour("other", shift=15)  # in as the others get out
        + every_half_hour("bear", symbol=PUT)  # at the same times, the other way
        + every_half_hour("half")[:5]
    )
    made, shared = overlap.shared_trades(records)
    assert made["a"] == 10 and made["half"] == 5
    assert overlap.alike("a", "twin", made, shared) == 1.0
    assert overlap.alike("a", "other", made, shared) == 0.0
    assert overlap.alike("a", "bear", made, shared) == 0.0
    # Every one of its 5 trades is one of a's 10, and 5 of a's are its: 10 of their 15
    assert round(overlap.alike("a", "half", made, shared), 3) == 0.667
    # A trade saved without its close is taken to last ten minutes
    open_ended = [TradeRecord(TRADING_DAY, "loose", {}, 0.0, at(10, 2), None, CALL)]
    made, shared = overlap.shared_trades(records + open_ended)
    assert shared["loose"]["a"] == 1 and shared["loose"]["other"] == 0


def test_strategies_are_grouped_into_separate_ideas():
    records = (
        every_half_hour("a", pnl=5.0)
        + every_half_hour("twin", shift=4, pnl=-2.0)  # in most of a's trades, and of triplet's
        + every_half_hour("triplet", shift=8)  # too late for a's
        + every_half_hour("other", shift=15)
        + every_half_hour("bear", symbol=PUT)
        + every_half_hour("rare")[:3]
    )
    s = overlap.summary(records)
    assert (s["trades"], s["strategies"], s["placed"], s["ideas"]) == (53, 6, 5, 3)
    (group,) = s["groups"]
    # The one in the middle is most like the rest, whatever each of them made
    assert group["stands_for"] == "twin" and group["members"] == ["twin", "a", "triplet"]
    assert group["alike"] == 0.667 and group["trades"] == 30 and group["pnl"] == 40.0
    assert s["alone"] == ["bear", "other"] and s["thin"] == ["rare"]
    # "a" and "rare" bought the same call in the same minute three times: 3 trades fewer
    assert s["different"] == 50 and group["different"] == 30
    assert s["biggest"] == {
        "day": str(TRADING_DAY),
        "time": "11:00",
        "symbol": CALL,
        "strategies": 2,
    }
    assert [(p["a"], p["b"], p["alike"]) for p in s["pairs"]] == [
        ("triplet", "twin", 1.0),
        ("a", "twin", 1.0),
    ]
    assert s["verdict"] == (
        "The 6 strategies that traded made 53 backtested trades, but only 50 different ones "
        "(the same option bought in the same minute counts once). The 5 with enough trades to "
        "place are about 3 separate ideas: 1 group of look-alikes (3 strategies) and 2 that "
        "stand alone. The biggest pile-up: 2 strategies in one trade."
    )
    report = overlap.format_report(s)
    assert "twin  +2: a, triplet" in report and "Alone: bear, other" in report
    # Each strategy's nearest look-alikes, for its own page: the most alike first
    assert s["near"] == {
        "triplet": [{"name": "twin", "alike": 1.0}],
        "twin": [{"name": "triplet", "alike": 1.0}, {"name": "a", "alike": 1.0}],
        "a": [{"name": "twin", "alike": 1.0}],
    }


def test_too_little_to_say_and_the_kept_map(tmp_path):
    assert overlap.summary([])["verdict"].startswith("No backtested trades yet")
    few = overlap.summary(every_half_hour("a")[:4])
    assert few["placed"] == 0 and "Too few have 10 trades yet" in few["verdict"]
    assert overlap.load(tmp_path) is None
    said = []
    assert overlap.current(tmp_path)["trades"] == 0  # worked out, nothing saved
    assert not (tmp_path / overlap.OVERLAP_FILE).exists()
    kept = overlap.update(tmp_path, said.append)
    assert said == [kept["verdict"]] and overlap.load(tmp_path) == kept
    assert overlap.current(tmp_path) == kept
