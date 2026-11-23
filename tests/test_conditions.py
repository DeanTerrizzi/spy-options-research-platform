import random
from datetime import date, timedelta
from types import SimpleNamespace

from spy0dte import conditions as c


def trades(edge_with_trend: float, days: int = 20, seed: int = 3) -> list:
    """40 trades a day; those with the 30-minute trend do `edge_with_trend` better."""
    rng = random.Random(seed)
    out = []
    for d in range(days):
        day = date(2026, 9, 1) + timedelta(days=d)
        for _ in range(40):
            trend = rng.choice([1, 0, -1])
            out.append(SimpleNamespace(
                day=day, strategy="x", pnl=rng.gauss(-3 + edge_with_trend * trend, 15),
                features={"htf_trend": trend, "minutes_since_open": rng.randint(0, 360),
                          "is_call": rng.choice([0, 1]), "choppiness": rng.uniform(20, 80)},
            ))  # fmt: skip
    return out


def test_a_real_pattern_is_found_and_held_in_both_halves():
    a = c.analyze(trades(edge_with_trend=6))
    found = {(f["condition"], f["group"], f["verdict"]) for f in a["findings"]}
    assert ("The 30-minute trend", "With it", "better") in found
    assert ("The 30-minute trend", "Against it", "worse") in found
    assert all(f["condition"] == "The 30-minute trend" for f in a["findings"])  # nothing else
    htf = next(x for x in a["conditions"] if x["key"] == "htf")
    assert htf["hint"] == "spy0dte-compare --htf" and htf["groups"][0]["held"]


def test_noise_finds_nothing_even_with_many_groups():
    for seed in range(5):
        assert c.analyze(trades(edge_with_trend=0, seed=seed))["findings"] == []


def test_too_few_trades_or_days_are_not_judged():
    a = c.analyze(trades(edge_with_trend=6, days=3))
    htf = next(x for x in a["conditions"] if x["key"] == "htf")
    assert {g["verdict"] for g in htf["groups"]} == {"too few"} and a["findings"] == []


def test_related_markets_before_they_were_recorded_fall_in_no_group():
    a = c.analyze(trades(edge_with_trend=0))  # no breadth fact at all: all 0
    breadth = next(x for x in a["conditions"] if x["key"] == "breadth")
    assert all(g["trades"] == 0 for g in breadth["groups"])
