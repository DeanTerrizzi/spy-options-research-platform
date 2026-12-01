"""Running every strategy at once: picking them all, one's error not stopping the rest, and
notifications that don't flood."""

import json
from datetime import date, timedelta
from types import SimpleNamespace

from conftest import CALL, at

from spy0dte.engine import TradingEngine
from spy0dte.models import Bar, OrderRequest, Quote, Side
from spy0dte.paper import (
    Desk,
    FillLog,
    Narrated,
    Retired,
    day_done_message,
    feed,
    moved_words,
)
from spy0dte.picker import load_manual, morning_picks, save_manual, trades_everything
from spy0dte.risk import RiskGuard, RiskLimits
from spy0dte.sim_broker import SimBroker
from spy0dte.strategies import STRATEGIES


def test_every_strategy_includes_ones_added_later(tmp_path):
    save_manual(tmp_path, [], everything=True)
    assert trades_everything(tmp_path)
    assert load_manual(tmp_path) == list(STRATEGIES)
    picks = morning_picks(tmp_path, None, "vwap-trend")
    assert picks.method == "all" and picks.strategies == list(STRATEGIES)
    saved = json.loads((tmp_path / "picks-manual.json").read_text())
    assert saved["all"] and saved["strategies"] == []  # not a fixed list
    save_manual(tmp_path, ["orb", "vwap-trend"])
    assert not trades_everything(tmp_path) and load_manual(tmp_path) == ["orb", "vwap-trend"]
    save_manual(tmp_path, [])
    assert load_manual(tmp_path) == [] and morning_picks(tmp_path, None, "vwap-trend").method


class BuysThenBreaks:
    """Buys the call at 10:00, then fails on every candle from 10:05."""

    name = "breaks"

    def __init__(self) -> None:
        self.journal = []
        self.bought = False

    def on_quote(self, quote, ctx):
        if quote.symbol == CALL and not self.bought and ctx.now >= at(10, 0):
            self.bought = True
            ctx.submit(OrderRequest(CALL, Side.BUY, 1))

    def on_bar(self, bar, ctx):
        if bar.end >= at(10, 5):
            raise ZeroDivisionError("a bug")

    def on_fill(self, fill, ctx):
        pass


class Counts:
    name = "counts"

    def __init__(self) -> None:
        self.journal = []
        self.events = 0

    def on_quote(self, quote, ctx):
        self.events += 1

    def on_bar(self, bar, ctx):
        self.events += 1

    def on_fill(self, fill, ctx):
        pass


def _desk(tmp_path, strategy):
    fills = FillLog(tmp_path / strategy.name)
    engine = TradingEngine(
        Narrated(strategy, fills, alerts=False), SimBroker(), RiskGuard(RiskLimits())
    )
    return Desk(strategy.name, strategy, fills, engine)


def _events():
    t = at(9, 58)
    while t < at(10, 12):
        yield Quote("SPY", t, 650.0, 650.02)
        yield Quote(CALL, t + timedelta(milliseconds=300), 1.00, 1.02)
        if t.second == 0:
            yield Bar("SPY", t - timedelta(minutes=1), t, 650, 650.1, 649.9, 650, 100)
        t += timedelta(seconds=15)


def test_one_strategys_error_stops_only_that_strategy(tmp_path, caplog):
    breaks, counts = _desk(tmp_path, BuysThenBreaks()), _desk(tmp_path, Counts())
    for event in _events():
        feed(breaks, event)
        feed(counts, event)
    # It bought, broke at 10:05, was set aside, and its position was closed (and saved).
    assert breaks.errors == 1 and isinstance(breaks.engine.strategy.strategy, Retired)
    assert breaks.engine.position(CALL) == 0
    sides = [f.side for f in breaks.fills.load(at(10, 0).date())]
    assert sides == [Side.BUY, Side.SELL]
    assert "breaks hit an error" in caplog.text
    # The other strategy saw every event.
    assert counts.errors == 0 and counts.strategy.events == len(list(_events()))


def test_the_close_notification_sums_up_many_strategies():
    def result(pnl, trades):
        return SimpleNamespace(net_pnl=pnl, trades=[None] * trades)

    few = day_done_message([("orb", result(12.5, 2))], [])
    assert few == "orb $12.50 (2 trades). Data complete."
    many = [(f"s{i}", result(float(i - 2), i)) for i in range(5)] + [("idle", result(0.0, 0))]
    text = day_done_message(many, ["no VIX"])
    assert text.startswith("6 strategies, 10 trades, $0.00 in all; 2 of 4 that traded")
    assert "Best s4 $2.00; worst s1 $-1.00." in text and "Data gaps: no VIX." in text


def test_the_close_notification_says_how_far_spy_moved():
    since = date(2023, 1, 3)
    quiet = day_done_message([("orb", SimpleNamespace(net_pnl=-5.0, trades=[None]))], [],
                             (0.0054, 0.86, since))  # fmt: skip
    assert quiet == (
        "orb $-5.00 (1 trades). SPY moved 0.54% from its low to its high, quieter than 86% of "
        "days since 2023: a quiet day, when buying options seldom pays. Data complete."
    )
    assert moved_words(0.0163, 0.11, since) == (
        "SPY moved 1.63% from its low to its high, busier than 89% of days since 2023: a busy "
        "day, the kind the bot does best on."
    )
    assert moved_words(0.008, 0.55, since).endswith("quieter than 55% of days since 2023.")
    assert moved_words(0.009, 0.45, since).endswith("busier than 55% of days since 2023.")


def test_only_a_close_before_4_pm_is_taken_as_an_early_close(caplog):
    """tastytrade's regular close sets a half day's close; a later one (23-hour trading from
    2026-12-06) is refused, since same-day options expire at 4 PM."""
    from datetime import time as clock

    from spy0dte.paper import early_close

    assert early_close(at(13, 0)) == clock(13, 0)
    assert early_close(at(16, 0)) is None
    assert early_close(at(20, 0)) is None and "closes at 20:00" in caplog.text
