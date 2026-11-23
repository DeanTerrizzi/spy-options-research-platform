"""Level breaks with dealers short gamma (level_watch.py): news only, nothing trades on it."""

import json
from datetime import timedelta

import pytest
from conftest import TRADING_DAY, at

from spy0dte import level_watch as lw
from spy0dte.models import Bar


def _candles(closes: list[float], first=(9, 44)) -> list[Bar]:
    start = at(*first)
    out = []
    for i, c in enumerate(closes):
        s = start + timedelta(minutes=i)
        out.append(Bar("SPY", s, s + timedelta(minutes=1), c, c, c, c, 1000))
    return out


def test_a_cluster_is_three_levels_close_together_each_level_in_one_at_most():
    levels = [("a", 100.0), ("b", 100.1), ("c", 100.14), ("d", 100.2), ("e", 101.0), ("f", 103.0)]
    found = lw.clusters(levels, spot=100.0)  # 0.15% of 100: $0.15
    assert [[n for n, _ in c["levels"]] for c in found] == [["a", "b", "c"]]
    assert (found[0]["low"], found[0]["high"]) == (100.0, 100.14)
    assert lw.clusters(levels[:2] + levels[4:], spot=100.0) == []  # two close together: not one


def test_the_game_plans_levels_are_read_by_name():
    the_plan = {
        "levels": {"prior": {"high": 750, "low": 738, "close": 740},
                   "pivots": {"P": 742.6, "S1": 735.47},
                   "premarket": {"high": 741.7, "low": 735.71, "last": 739},
                   "expected": {"low": 732.8, "high": 743.9, "move": 5.5}},
        "gamma": {"net": -627, "flip": 742.66, "put_wall": 735, "call_wall": None},
    }  # fmt: skip
    names = dict(lw.named_levels(the_plan))
    assert names["the put wall"] == 735 and names["S1"] == 735.47 and names["the pivot"] == 742.6
    assert "the call wall" not in names and len(names) == 11


def test_a_break_is_a_close_beyond_after_a_close_that_wasnt_once_each_way():
    cluster = [{"low": 99.8, "high": 100.2, "levels": []}]
    # 9:44 100, 9:45 100, 9:46 99.7 (ends 9:47: a break down), 9:47 100, 9:48 99.6 (not again),
    # 9:49 100.3 (a break up)
    found = lw.breaks(_candles([100, 100, 99.7, 100, 99.6, 100.3]), cluster)
    assert [(b["way"], b["at"][11:16]) for b in found] == [(-1, "09:47"), (1, "09:50")]
    # a candle ending before 9:46 doesn't count
    assert lw.breaks(_candles([100, 99.7], first=(9, 43)), cluster) == []


def test_what_followed_a_break_is_measured_its_way():
    candles = _candles([100] * 2 + [99.7] + [99.0] * 40 + [98.0] * 400)
    brk = {"cluster": 0, "way": -1, "at": candles[2].end.isoformat(), "close": 99.7}
    after = lw.follow(candles, brk, {"low": 99.8, "high": 100.2})
    assert after["30"] == 0.7 and after["60"] == 1.7 and after["close"] == 1.7
    assert after["back_inside"] is False


@pytest.fixture
def day_of(tmp_path, monkeypatch):
    """A day with one cluster, its candles handed in."""
    state = {"short": True, "candles": [], "sent": []}

    def morning(data_dir, day):
        return {"day": str(day), "spot": 100.0, "gamma": -5 if state["short"] else 5,
                "short": state["short"], "levels": [],
                "clusters": [{"low": 99.8, "high": 100.2,
                              "levels": [["the put wall", 99.8], ["S1", 100.0],
                                         ["the pre-market low", 100.2]]}],
                "breaks": []}  # fmt: skip

    from spy0dte.app import server

    monkeypatch.setattr(lw, "morning", morning)
    monkeypatch.setattr(server, "candles_of", lambda data_dir, day: state["candles"])
    state["send"] = lambda title, text: state["sent"].append((title, text))
    return state


def test_a_break_is_kept_and_sent_once_only_with_dealers_short_gamma(tmp_path, day_of):
    day_of["candles"] = _candles([100, 100, 99.7, 99.5])
    assert lw.tick(tmp_path, at(9, 40), day_of["send"]) == "not now"
    assert lw.tick(tmp_path, at(9, 47, 3), day_of["send"]).endswith("0 new breaks")  # not final
    assert lw.tick(tmp_path, at(9, 47, 7), day_of["send"]).endswith("1 new breaks")
    lw.tick(tmp_path, at(9, 49), day_of["send"])
    assert len(day_of["sent"]) == 1
    title, text = day_of["sent"][0]
    assert title == lw.TITLE and "below $99.80 at 9:46" in text and "News only" in text
    assert "the pre-market low, S1 and the put wall" in text
    kept = json.loads((tmp_path / lw.FOLDER / f"{TRADING_DAY}.json").read_text())
    assert kept["breaks"][0]["sent"] is True and kept["made_at"]


def test_a_break_with_dealers_long_gamma_is_kept_and_not_sent(tmp_path, day_of):
    day_of["short"] = False
    day_of["candles"] = _candles([100, 100, 99.7])
    lw.tick(tmp_path, at(9, 48), day_of["send"])
    kept = json.loads((tmp_path / lw.FOLDER / f"{TRADING_DAY}.json").read_text())
    assert day_of["sent"] == [] and kept["breaks"][0]["sent"] is False


def test_no_straddle_by_10_15_is_a_day_without_clusters(tmp_path, monkeypatch):
    from spy0dte.app import server

    monkeypatch.setattr(lw, "morning", lambda data_dir, day: None)
    monkeypatch.setattr(server, "candles_of", lambda data_dir, day: [])
    assert lw.tick(tmp_path, at(9, 50)) == "the 9:45 straddle isn't known yet"
    assert not (tmp_path / lw.FOLDER).exists()
    lw.tick(tmp_path, at(10, 16))
    kept = json.loads((tmp_path / lw.FOLDER / f"{TRADING_DAY}.json").read_text())
    assert kept["clusters"] == [] and kept["why"]


def test_it_is_judged_once_and_not_before_its_30th_short_gamma_break(tmp_path):
    assert lw.judge(tmp_path)["too_early"] is True
    (tmp_path / lw.FOLDER).mkdir()
    (tmp_path / lw.JUDGED_FILE).write_text("{}")
    with pytest.raises(SystemExit):
        lw.judge(tmp_path)


def test_a_watch_started_late_keeps_the_mornings_breaks_without_sending_them(tmp_path, day_of):
    day_of["candles"] = _candles([100, 100, 99.7] + [99.5] * 60)
    lw.tick(tmp_path, at(10, 30), day_of["send"])
    kept = json.loads((tmp_path / lw.FOLDER / f"{TRADING_DAY}.json").read_text())
    assert day_of["sent"] == [] and len(kept["breaks"]) == 1 and kept["breaks"][0]["sent"] is False
