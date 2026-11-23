"""The educated guesses (odds.py): a guess never sees its own day, and a day's pick uses only the
chances before it. No network, nothing from data/."""

import numpy as np

from spy0dte import odds


def test_a_guess_is_fitted_only_on_the_days_before_it():
    rng = np.random.default_rng(2)
    n = odds.FIRST_GUESS + 60
    up = rng.random(n) < 0.5
    rows = [
        {"day": f"d{i:04d}", "noise": float(rng.random()), "out_up_oc": int(u)}
        for i, u in enumerate(up)
    ]
    # a "fact" that is tomorrow's answer: a model that peeked would use it, one that can't, can't
    for i in range(n - 1):
        rows[i]["peek"] = float(up[i + 1])
    rows[-1]["peek"] = 0.5
    chances = odds.walk(rows, ["noise", "peek"], [r["out_up_oc"] for r in rows])
    assert chances[: odds.FIRST_GUESS] == [None] * odds.FIRST_GUESS
    found = odds.judge(rows, chances, [r["out_up_oc"] for r in rows])
    assert found["auc"] < 0.7


def test_a_day_is_picked_by_the_chances_before_it_only():
    rising = {f"d{i:04d}": i / 1000 for i in range(400)}  # each above all before it: always picked
    picks = odds.picked(rising)
    assert all(picks.values()) and "d0050" not in picks  # fewer than 100 days before: no pick
    falling = {f"d{i:04d}": 1 - i / 1000 for i in range(400)}
    assert not any(odds.picked(falling).values())
