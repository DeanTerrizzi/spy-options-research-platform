"""Which entries to skip (skip_entries.py, docs/SKIP-ENTRIES.md): each rule uses only what's
known at entry, and is judged against skipping as many trades at random."""

import json
from datetime import timedelta

import pytest
from conftest import at

from spy0dte import skip_entries as se
from spy0dte.giveback import NONE
from spy0dte.models import Bar


def _bars(prices):
    out = []
    for k, (o, c) in enumerate(prices):
        start = at(9, 30) + timedelta(minutes=k)
        out.append(Bar("SPY", start, start + timedelta(minutes=1), o, max(o, c), min(o, c), c, 1))
    return out


def test_the_day_so_far_uses_only_candles_that_have_ended():
    found = se.so_far(_bars([(100, 101), (101, 99), (99, 100)]))
    assert found["range"][:4] == [None, 1, 2, 2]
    assert found["move"][:4] == [None, 1, -1, 0]
    assert se.known_at("09:33") == 2  # an entry at 9:33 sees the candles ended by 9:32
    assert se.known_at("09:30") == 0


def test_each_rule_skips_what_it_says():
    day = {"range": [None, 1.0, 2.0], "move": [None, 1.0, -0.5], "usual": [None, 1.5, 1.5]}
    assert se.skips(se.QUIET, "09:32", 1, 0, day)  # 1 so far against 1.5 usual
    assert not se.skips(se.QUIET, "09:33", 1, 0, day)
    assert se.skips(se.AGAINST, "09:33", 1, 0, day)  # a call with SPY under its open
    assert not se.skips(se.AGAINST, "09:33", -1, 0, day)
    assert se.skips(se.AFTER_A_LOSS, "10:00", 1, 1, None)
    assert not se.skips(se.AFTER_TWO, "10:00", 1, 1, None)
    assert not se.skips(se.QUIET, "10:00", 1, 0, None)  # can't tell: not skipped


def test_losses_before_count_only_the_strategys_own_earlier_trades():
    columns = se.wh.columns()
    blank = [0.0] * len(columns)

    def made(pnl):
        row = list(blank)
        row[columns.index((None, NONE))] = pnl
        return row

    kept = {"trades": [["a", "10:00", 1, made(-5), 0], ["b", "10:01", 1, made(-5), 0],
                       ["a", "11:00", 1, made(-3), 0], ["a", "12:00", 1, made(9), 0]]}  # fmt: skip
    trades = se.day_trades(kept, se.wh.NO_TARGET, {})
    assert [(t[0], t[1], t[4]) for t in trades] == [
        ("a", "10:00", 0), ("a", "11:00", 1), ("a", "12:00", 2), ("b", "10:01", 0)]  # fmt: skip


def test_the_edge_is_against_skipping_as_many_at_random():
    trades = [("a", "10:00", 1, -10.0, 0), ("a", "11:00", 1, -2.0, 1), ("b", "10:00", 1, 0.0, 0)]
    e, saved = se.edge(trades, [False, True, False])
    assert saved == 2.0  # it skipped a $2 loss
    assert e == pytest.approx(-4.0 + 2.0)  # but a trade at random lost $4 on average


def test_the_bar_and_the_check_runs_once(tmp_path):
    assert se.TRIED == 136 and len(se.COMPARISONS) == 8
    (tmp_path / se.FOLDER).mkdir(parents=True)
    (tmp_path / se.EXPLORE_FILE).write_text(json.dumps({"comparisons": []}))
    assert se.check(tmp_path)["finalists"] == []
    with pytest.raises(SystemExit):
        se.check(tmp_path)
