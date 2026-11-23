from datetime import timedelta

from conftest import TRADING_DAY, at

from spy0dte.confluence import (
    INDICATORS,
    combo,
    vote_adx,
    vote_cloud,
    vote_direction,
    vote_heikin,
    vote_level,
    vote_obv,
    vote_stoch,
)
from spy0dte.models import Bar
from spy0dte.scoreboard import run_day
from spy0dte.strategies import STRATEGIES
from spy0dte.strategy import Snapshot


def test_new_votes():
    assert vote_stoch((60, 50)) == 1 and vote_stoch((85, 80)) == 0 and vote_stoch((40, 50)) == -1
    assert vote_stoch(None) is None
    assert vote_level(80, 50) == 1 and vote_level(-0.1, 0.05) == -1 and vote_level(10, 50) == 0
    assert vote_direction((650.0, -1)) == -1 and vote_direction(None) is None
    assert (
        vote_adx((25, 30, 10)) == 1 and vote_adx((15, 30, 10)) == 0 and vote_adx((25, 10, 30)) == -1
    )
    assert vote_obv(100, 50) == 1 and vote_obv(10, 50) == -1 and vote_obv(None, 50) is None
    #                   tenkan kijun a    b    lagging
    assert vote_cloud(652, (0, 0, 650, 648, 0)) == 1 and vote_cloud(649, (0, 0, 650, 648, 0)) == 0
    green = Bar("SPY", at(10, 0), at(10, 1), 650, 651, 649.5, 650.8, 1)
    assert vote_heikin(green) == 1 and vote_heikin(None) is None


def test_every_indicator_can_vote_in_a_combo():
    from types import SimpleNamespace

    from spy0dte.markets import Markets

    strategy = combo(*INDICATORS)
    markets = Markets()  # the average stock up, and order flow, for those votes
    start = at(9, 30)
    markets.add_candles([{"symbol": "RSP", "start": start.isoformat(),
                          "end": (start + timedelta(minutes=1)).isoformat(), "open": 100,
                          "high": 101, "low": 100, "close": 101, "volume": 1}])  # fmt: skip
    markets.add_flow([{"start": at(10, 0).isoformat(), "buy_volume": 7, "sell_volume": 3}])
    strategy.ctx = SimpleNamespace(markets=markets, change=lambda symbol, minutes: -0.01)
    strategy.htf.seed([640 + i / 4 for i in range(40)])  # earlier days' 30-minute closes
    price = 650.0
    for i in range(120):
        price += 0.05 if i % 7 else -0.2
        t = at(9, 30) + timedelta(minutes=i)
        candle = Bar(
            "SPY", t, t + timedelta(minutes=1), price - 0.05, price + 0.1, price - 0.1, price, 1000
        )
        strategy.recent.append(candle)
        strategy.chop.update(candle)  # the base class keeps it, in on_bar
        strategy.observe(candle, Snapshot(candle, price, price - 0.1, price - 0.2, 55.0, 0.2))
    votes = strategy.votes(candle, Snapshot(candle, price, price - 0.1, price - 0.2, 55.0, 0.2))
    assert set(votes) == set(INDICATORS) and None not in votes.values()


def test_parallel_scoring_matches_one_process(tmp_path):
    bars = tmp_path / "bars" / f"{TRADING_DAY}.csv"
    bars.parent.mkdir()
    rows, t, price = ["start,end,open,high,low,close,volume"], at(9, 30), 650.0
    for i in range(12 * 60):  # an hour of 5-second bars
        end = t + timedelta(seconds=5)
        price += 0.01 if (i // 60) % 2 else -0.01
        rows.append(
            f"{t.isoformat()},{end.isoformat()},{price},{price + 0.02},{price - 0.02},{price},100"
        )
        t = end
    bars.write_text("\n".join(rows) + "\n")
    quotes = tmp_path / "quotes" / f"{TRADING_DAY}.csv"
    quotes.parent.mkdir()
    quotes.write_text(f"ts,symbol,bid,ask\n{at(9, 30, 1).isoformat()},SPY,650,650.02\n")
    names = list(STRATEGIES)[:8]
    assert run_day(tmp_path, TRADING_DAY, names, processes=2) == run_day(
        tmp_path, TRADING_DAY, names, processes=1
    )
