from datetime import date, timedelta

import pytest

from spy0dte import report_card as rc
from spy0dte.scoreboard import DayScore


def table(results: dict[str, list[float]], trades: int = 3) -> dict:
    """Each strategy's P&L on consecutive days (0 means it didn't trade that day)."""
    days = max(len(v) for v in results.values())
    start = date(2026, 9, 1)
    return {
        start + timedelta(days=i): {
            name: DayScore(trades if pnls[i] else 0, 1 if pnls[i] > 0 else 0, pnls[i], 3.0, 0.0)
            for name, pnls in results.items()
            if i < len(pnls)
        }
        for i in range(days)
    }


def test_too_early_until_enough_trades_and_days():
    g = rc.grades(table({"a": [-10.0] * 5}))["a"]
    assert g.verdict == "too early" and g.low is None and "15 trades on 5 days" in g.explanation


def test_losing_promising_and_unclear():
    t = table({
        "loser": [-20, -15, -30, -10, -25, -18, -22, -12, -28, -16],
        "winner": [30, 25, 35, 28, 32, 27, 31, 29, 33, 26],
        "coin": [40, -35, 20, -30, 45, -40, 10, -15, 30, -25],
    })  # fmt: skip
    found = rc.grades(t)
    assert found["loser"].verdict == "losing" and found["loser"].high < 0
    assert found["winner"].verdict == "promising" and found["winner"].low > 0
    assert found["coin"].verdict == "unclear" and found["coin"].low < 0 < found["coin"].high
    assert found["loser"].green_days == 0 and found["winner"].per_day == 29.6


def test_a_strategy_that_only_costs_lose_says_so():
    days = [DayScore(3, 1, p, 12.0, 0) for p in [-5, -8, -3, -6, -4, -7, -5, -6, -4, -5]]
    g = rc.grade("x", days, strategies=1)
    assert g.verdict == "losing" and g.fees_per_day == 12.0 and "Before fees" in g.explanation


def test_promising_allows_for_how_many_strategies_are_tried():
    # A modest, noisy gain passes alone but not as one of a hundred tries.
    days = [15, -5, 20, 0.5, 10, -8, 25, 5, 12, -3]
    scored = [DayScore(3, 1, p, 3, 0) for p in days]
    alone = rc.grade("x", scored, strategies=1)
    crowd = rc.grade("x", scored, strategies=100)
    assert alone.verdict == "promising" and crowd.verdict == "unclear"


def test_walk_forward_skips_only_what_earlier_days_graded_losing():
    loser = [-20.0] * 20
    winner = [15.0 if i % 3 else -5.0 for i in range(20)]
    wf = rc.walk_forward(table({"loser": loser, "winner": winner}))
    assert len(wf.days) == 20 - rc.MIN_HISTORY
    assert all(d.skipped == 1 and d.without - d.everything == 20 for d in wf.days)
    assert wf.change == 20 * len(wf.days)
    # Skipping one of the two at random would have saved their average day; the loser's
    # own days were worse than that every time, so the grade beat chance.
    first = wf.days[0]
    assert first.chance == first.everything - (first.everything / 2)
    assert wf.edge > 0 and wf.helped == len(wf.days) and wf.hurt == 0 and wf.trusted
    assert "beyond chance" in wf.summary() and wf.summary().endswith("Trusted.")
    assert not rc.walk_forward(table({"loser": loser[:12]})).trusted  # too few test days


def test_skipping_isnt_trusted_just_because_everything_loses():
    # Four strategies that all lose alike: skipping them saves money, as skipping any
    # four would. The grades pick no better than chance, so the check doesn't trust them.
    days = 24
    alike = {
        name: [-30.0 if (i + shift) % 2 else -10.0 for i in range(days)]
        for shift, name in enumerate("abcd")
    }
    wf = rc.walk_forward(table(alike))
    assert all(d.skipped == 4 for d in wf.days) and wf.change > 0  # it "helped"...
    assert wf.edge == 0 and not wf.trusted  # ...exactly as much as chance would
    assert wf.summary().endswith("Not trusted: that much could be luck.")
    # An edge over chance that comes and goes isn't trusted either, however much was saved
    edges = [12, -10, 8, -11, 9, -7, 10, -9, 6, -5, 4, -6]
    noisy = rc.WalkForward([
        rc.TestDay(date(2026, 9, 1) + timedelta(days=i), 3, -100.0, -40.0, -40.0 - edge)
        for i, edge in enumerate(edges)
    ])  # fmt: skip
    assert noisy.change == 60 * len(edges) and noisy.edge == 1 and not noisy.trusted
    steady = rc.WalkForward([
        rc.TestDay(d.day, 3, -100.0, -40.0, -40.0 - abs(edge))
        for d, edge in zip(noisy.days, edges, strict=True)
    ])  # fmt: skip
    assert steady.trusted and steady.helped == len(edges)


def test_the_cautious_end_of_an_average():
    assert rc.low_end([5.0]) is None and rc.low_end([]) is None
    assert rc.low_end([1.0, 2.0, 3.0]) == pytest.approx(0.314, abs=0.001)
    assert rc.low_end([4.0, 4.0, 4.0]) == 4.0  # no spread: the average itself


def test_skipping_losers_follows_the_setting(tmp_path, monkeypatch):
    import spy0dte.scoreboard as sb

    t = table({"loser": [-20.0] * 20, "winner": [15.0 if i % 3 else -5.0 for i in range(20)]})
    monkeypatch.setattr(sb, "load_saved", lambda data_dir: t)
    names = ["loser", "winner"]
    assert rc.skip_mode(tmp_path) == "auto"
    assert rc.losers_to_skip(tmp_path, names) == ["loser"]  # auto, and the check trusts it
    rc.save_skip_mode(tmp_path, "off")
    assert rc.losers_to_skip(tmp_path, names) == []
    rc.save_skip_mode(tmp_path, "on")
    assert rc.losers_to_skip(tmp_path, names) == ["loser"]
    short = table({"loser": [-20.0] * 12, "winner": [15.0] * 12})
    monkeypatch.setattr(sb, "load_saved", lambda data_dir: short)
    rc._skips.clear()  # (new results always come with new score files, which reset it)
    rc.save_skip_mode(tmp_path, "auto")
    assert rc.losers_to_skip(tmp_path, names) == []  # auto, not trusted yet
    assert "loser" in rc.format_report(rc.grades(short), rc.walk_forward(short), "auto")


def test_trading_everything_leaves_out_the_skipped(tmp_path, monkeypatch):
    from spy0dte import picker
    from spy0dte.strategies import STRATEGIES

    picker.save_manual(tmp_path, [], everything=True)
    monkeypatch.setattr(rc, "losers_to_skip", lambda data_dir, names: ["orb-5", "vwap-trend"])
    chosen = picker.load_manual(tmp_path)
    assert "orb-5" not in chosen and len(chosen) == len(STRATEGIES) - 2
    picks = picker.morning_picks(tmp_path, None, "vwap-trend")
    assert "except 2 the report card grades losing" in picks.reason
