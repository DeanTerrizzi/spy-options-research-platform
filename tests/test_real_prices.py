"""The strategies at real option prices (real_prices.py). No ThetaData, no minute history: the
days are made up."""

import json
from datetime import date, datetime, timedelta

import numpy as np
import pytest

from spy0dte import history, real_prices, thetadata
from spy0dte.models import ET, Bar, Quote

DAY = date(2026, 10, 28)


def _minute(h, m):
    return datetime(2026, 10, 28, h, m, tzinfo=ET)


def _keep_book(data_dir, rows):
    """ThetaData's kept minutes: rows of (symbol, [(hour, minute, bid, ask), ...])."""
    minutes = sorted({_minute(h, m).timestamp() for _, q in rows for h, m, *_ in q})
    table = np.full((len(rows), len(minutes), 4), -1, dtype=np.int32)
    for i, (_, quotes) in enumerate(rows):
        for h, m, bid, ask in quotes:
            table[i, minutes.index(_minute(h, m).timestamp())] = (bid, ask, 1, 1)
    folder = data_dir / thetadata.FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(folder / f"{DAY}.npz", symbols=np.array([s for s, _ in rows]),
                        minutes=np.array(minutes, dtype=np.int64), quotes=table)  # fmt: skip


def test_the_book_is_thetadatas_minutes_else_the_bots_own_read_the_same_way(tmp_path):
    _keep_book(tmp_path, [("SPY261028C00770000", [(9, 31, 210, 212), (9, 32, -1, -1)])])
    assert real_prices.book(tmp_path, DAY) == [
        (int(_minute(9, 31).timestamp()), "SPY261028C00770000", 2.10, 2.12)]  # fmt: skip
    other = tmp_path / "other"
    (other / "quotes").mkdir(parents=True)
    (other / "quotes" / f"{DAY}.csv").write_text(
        "ts,symbol,bid,ask\n"
        "2026-10-28T13:30:30+00:00,SPY261028C00770000,1.00,1.02\n"  # 9:30:30
        "2026-10-28T13:31:00.5+00:00,SPY261028C00770000,2.10,2.12\n"  # 9:31:00.5: 9:31's
        "2026-10-28T13:31:03+00:00,SPY261028C00770000,3.00,3.02\n"  # after: 9:32's
    )  # fmt: skip
    found = {at: (bid, ask) for at, _, bid, ask in real_prices.book(other, DAY)}
    assert int(_minute(9, 30).timestamp()) not in found  # nothing quoted by then
    assert found[int(_minute(9, 31).timestamp())] == (2.10, 2.12)  # the one a second after
    assert found[int(_minute(9, 32).timestamp())] == (3.00, 3.02)  # 58 seconds old: still it
    assert int(_minute(9, 33).timestamp()) not in found  # over a minute old: not a quote


def test_each_minutes_quote_comes_a_second_late_and_again_after_the_candle(tmp_path, monkeypatch):
    spy = [Bar("SPY", _minute(9, 30 + k), _minute(9, 31 + k), 770, 770, 770, 770, 100)
           for k in range(3)]  # fmt: skip
    monkeypatch.setattr(history, "spy_minutes", lambda d, day: ("own", spy))
    monkeypatch.setattr(history, "usable", lambda bars: True)
    monkeypatch.setattr(history, "levels_of", lambda d, day: {s: [] for s in history.INDEXES})
    _keep_book(tmp_path, [
        ("SPY261028C00770000", [(9, 31, 210, 212), (9, 32, 210, 212), (9, 33, 300, 302)]),
        ("SPY261028C00810000", [(9, 31, 1, 2)]),  # $40 from SPY: not passed on
    ])  # fmt: skip
    events, have_vix, source = real_prices.day_events(tmp_path, DAY)
    assert not have_vix and source == "own"
    shown = [(e.ts - _minute(9, 30), e.bid) for e in events
             if isinstance(e, Quote) and e.symbol.startswith("SPY2")]  # fmt: skip
    first, after = real_prices.SHOWN_AT
    one = timedelta(minutes=1)
    assert shown == [
        (one + first, 2.10), (one + after, 2.10),  # 9:31: a second late, then after the candle
        (2 * one + after, 2.10),  # 9:32, unchanged: only the showing orders fill on
        (3 * one + first, 3.00), (3 * one + after, 3.00),
    ]  # fmt: skip
    bar_ready = [e.available for e in events if isinstance(e, Bar)][0] - _minute(9, 31)
    assert first < bar_ready < after  # the candle's order sees 9:31's quote and fills on it


def test_breakeven_moves_the_stop_to_the_entry_once_half_the_risk_is_made():
    class Strategy:
        def _trail(self, pos):
            pass

    class Pos:
        direction, risk, first_stop, stop, best, trailing = 1, 2.0, 768.0, 768.0, 770.5, False

    strategy = real_prices._with_breakeven(Strategy(), 0.5)
    pos = Pos()
    strategy._trail(pos)
    assert pos.stop == 768.0  # SPY up $0.50, a quarter of the risk: not yet
    pos.best = 771.0
    strategy._trail(pos)
    assert pos.stop == 770.0 and pos.trailing  # up half the risk: the stop is at the entry
    pos.stop = 770.5  # a trailing stop already past it is never moved back
    strategy._trail(pos)
    assert pos.stop == 770.5


def test_the_spreads_trade_only_their_own_way():
    from spy0dte.strategies import STRATEGIES

    spread = next(n for n in STRATEGIES if STRATEGIES[n]().s.style == "spread")
    pairs = real_prices._pairs(["vwap-pullback", spread])
    assert pairs == [("vwap-pullback", v) for v in real_prices.VARIANTS] + [(spread, "own")]


def _kept(folder, day, results):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{day}.json").write_text(
        json.dumps({"day": str(day), "version": "v", "results": results})
    )


def test_a_strategy_makes_money_only_if_its_cautious_end_and_both_halves_are_up(tmp_path):
    folder = tmp_path / "real-prices"
    first = date(2025, 1, 6)
    for i in range(60):
        noise = (i % 5 - 2) * 3.0
        own = {"vwap-pullback": [2, 1, 40.0 + noise, 2.0], "orb-day": [2, 1, -5.0 + noise, 2.0]}
        half = {"vwap-pullback": [2, 1, 30.0 + noise, 2.0], "orb-day": [2, 1, -5.0 + noise, 2.0]}
        same = {k: v for k, v in own.items()}
        _kept(folder, first + timedelta(days=i),
              {"own": own, "half stop": half, "breakeven": same, "both": half})  # fmt: skip
    _kept(folder, first + timedelta(days=99), {"own": {}})  # another version's: left out
    (folder / f"{first + timedelta(days=99)}.json").write_text('{"version": "old"}')
    found = real_prices.summary(folder, "v")
    assert found["days"] == 60 and found["passed"] == ["vwap-pullback"]
    vwap = found["strategies"]["vwap-pullback"]["own"]
    assert vwap["makes money"] and vwap["per_day"] == pytest.approx(40.0)
    assert vwap["per_trade"] == pytest.approx(20.0) and vwap["trades"] == 120
    assert not found["strategies"]["orb-day"]["own"]["makes money"]
    buyers = found["styles"]["every option buyer"]
    assert buyers["variants"]["half stop"]["verdict"] == "hurts"  # $10 a day less, every day
    assert buyers["variants"]["breakeven"]["verdict"] == "unclear"
    assert "Strategies that made money by the rule: vwap-pullback." in found["said"]


def test_nothing_replayed_yet_says_so(tmp_path):
    assert real_prices.summary(tmp_path / "none", "v")["said"].startswith("No day replayed")


def test_the_estimate_skips_days_followed_to_an_older_list_of_exits(tmp_path):
    import json

    import numpy as np

    from spy0dte import reward_risk

    folder = tmp_path / "replayed"
    folder.mkdir()
    for day, columns in (("2026-11-02", reward_risk.AS_IS + 1), ("2026-11-03", 25)):
        found = {"version": "v", "results": {"own": {"a": [2, 1, -10.0, 2.0]}}}
        (folder / f"{day}.json").write_text(json.dumps(found))
        results = np.zeros((1, columns, 3))
        results[0, -1] = (6.0, 2, 1)  # its own exits: the last column, wherever that is
        (tmp_path / reward_risk.FOLDER).mkdir(parents=True, exist_ok=True)
        np.savez_compressed(tmp_path / reward_risk.FOLDER / f"{day}.npz", names=np.array(["a"]),
                            results=results)  # fmt: skip
    found = real_prices.estimate_against_real(tmp_path, folder, "v")
    assert found["2026"]["estimate_trades"] == 2  # the older day left out...
    assert found["2026"]["real_trades"] == 2  # ...both ways: the same days only
