"""The world's futures overnight and the 9:45 big-day flag (futures_morning.py)."""

import json
import random

import pytest

from spy0dte import big_days
from spy0dte import futures_morning as fm


def _raws(n: int, big_on=()) -> list[tuple[str, dict]]:
    out = []
    for i in range(n):
        size = 3.0 if i in big_on else 1.0
        reading = {"range": 0.002 * size, "volume": 1000.0 * size}
        today = {s: {"move": 0.001 * size * (-1) ** i} | reading
                 for group in fm.GROUPS.values() for s in group}  # fmt: skip
        out.append((f"d{i:03d}", today))
    return out


def test_the_facts_are_set_against_the_days_before_only():
    facts = fm.facts_from(_raws(22, big_on={20}))
    assert facts["d010"] == {}  # under LEAST days before: no usual yet
    assert facts["d020"]["F_all_size"] == pytest.approx(3.0)
    assert facts["d020"]["F_stocks_size"] == pytest.approx(3.0)
    assert facts["d020"]["F_all_volume"] == pytest.approx(3.0)
    assert facts["d021"]["F_all_size"] == pytest.approx(1 / ((19 + 3) / 20))  # 20 before, one big
    assert facts["d020"]["F_es_move"] == pytest.approx(0.003) and set(fm.COMBINED) <= set(
        facts["d020"]
    )


def _judgeable(tmp_path, monkeypatch, n: int, signal: bool) -> None:
    rng = random.Random(1)
    facts, forward = {}, {}
    for i in range(n):
        big = rng.random() < 0.35
        day = f"2027-{1 + i // 28:02d}-{1 + i % 28:02d}"
        hint = (2.0 if big else 0.6) if signal else rng.uniform(0.5, 2.0)
        facts[day] = {k: rng.uniform(0.5, 2.0) for k in fm.COMBINED} | {
            "F_all_size": hint + rng.uniform(-0.2, 0.2)
        }
        forward[day] = {"chance": 0.3, "big": big}
    monkeypatch.setattr(fm, "all_facts", lambda data_dir: facts)
    path = tmp_path / big_days.FORWARD
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(forward))


def test_it_is_judged_once_and_not_before_its_days_are_in(tmp_path, monkeypatch):
    _judgeable(tmp_path, monkeypatch, fm.JUDGE_DAYS - 1, signal=True)
    told = []
    assert "59 of 60 days in" in fm.evening(tmp_path, tell=lambda *a: told.append(a))
    assert told == []
    _judgeable(tmp_path, monkeypatch, fm.JUDGE_DAYS, signal=True)
    words = fm.evening(tmp_path, tell=lambda *a: told.append(a))
    assert (
        told and told[0][0] == "SPY bot: the futures and the big-day flag" and "add to it" in words
    )
    assert json.loads((tmp_path / fm.JUDGED_FILE).read_text())["adds"] is True
    assert fm.evening(tmp_path, tell=lambda *a: told.append(a)).endswith("judged already.")
    with pytest.raises(SystemExit):
        fm.judge(tmp_path)


def test_facts_that_tell_nothing_dont_add(tmp_path, monkeypatch):
    _judgeable(tmp_path, monkeypatch, fm.JUDGE_DAYS, signal=False)
    assert fm.judge(tmp_path)["adds"] is False
