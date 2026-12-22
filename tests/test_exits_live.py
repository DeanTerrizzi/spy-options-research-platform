"""The chosen exits against each strategy's own, on the live days (exits_live.py)."""

import pytest

from spy0dte import exits_live as el


def _days(n=30, edge=10.0):
    """Two strategies on n days; the chosen exits make `edge` more a day, much more on the
    widest days."""
    days = []
    for i in range(n):
        wide = i % 5 == 0
        own_a, own_b = -20.0 + i % 3, 5.0
        chosen_a = own_a + (edge * 4 if wide else edge)
        days.append({
            "day": f"2026-{11 + i // 28:02d}-{1 + i % 28:02d}",
            "own": {"a": [2, 1, own_a], "b": [1, 1, own_b]},
            "chosen": {"a": [1, 0, chosen_a], "b": [1, 1, own_b]},
            "range": 0.02 if wide else 0.008,
        })  # fmt: skip
    return days


def test_both_arms_are_set_side_by_side_by_day():
    s = el.summarize(_days())
    assert s["all"]["days"] == 30 and s["all"]["own"]["trades"] == 90
    assert s["all"]["chosen"]["trades"] == 60
    assert s["all"]["chosen_minus_own_a_day"] == pytest.approx((24 * 10 + 6 * 40) / 30)
    assert s["big_days"]["days"] == 6 and s["big_days"]["chosen_minus_own_a_day"] == 40
    assert s["other_days"]["chosen_minus_own_a_day"] == 10
    assert s["strategies_chosen_better"] == 1 and s["strategies_own_better"] == 0
    assert s["from_11_09"]["days"] + s["before_11_09"]["days"] == 30
    assert "Every live day: 30 days" in el.words(s)


def test_only_the_strategies_on_both_sides_count():
    day = {"day": "2026-12-01", "own": {"a": [1, 0, -5.0], "gone": [9, 9, 900.0]},
           "chosen": {"a": [1, 1, 5.0]}, "range": 0.01}  # fmt: skip
    s = el.summarize([day])
    assert s["all"]["own"]["net"] == -5.0 and s["by_day"][0]["own"] == -5.0
