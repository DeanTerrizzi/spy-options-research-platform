import pytest
from conftest import CALL, at

from spy0dte.backtest import load_quotes_csv, run_backtest
from spy0dte.models import OrderRequest, Quote, Side


class BuyOnceThenSell:
    """Buys one contract on the first quote and sells when the bid is up 10 cents."""

    def __init__(self, target_gain=0.10):
        self.target_gain = target_gain
        self.entry = None
        self.sent_entry = False

    def on_quote(self, quote, ctx):
        if not self.sent_entry:
            self.sent_entry = ctx.submit(OrderRequest(quote.symbol, Side.BUY, 1)) is not None
        elif (
            self.entry
            and ctx.position(quote.symbol)
            and not ctx.working_orders
            and quote.bid >= self.entry + self.target_gain
        ):
            ctx.submit(OrderRequest(quote.symbol, Side.SELL, 1))

    def on_bar(self, bar, ctx):
        pass

    def on_fill(self, fill, ctx):
        if fill.side is Side.BUY:
            self.entry = fill.price


def q(ts, bid, ask):
    return Quote(CALL, ts, bid, ask)


def test_round_trip_is_recorded_as_one_trade_net_of_fees():
    quotes = [
        q(at(10, 0), 0.98, 1.00),
        q(at(10, 0, 1), 0.99, 1.01),  # entry fills at the ask, 1.01
        q(at(10, 1), 1.11, 1.13),  # bid up 10 cents: exit sent
        q(at(10, 1, 1), 1.11, 1.13),  # exit fills at the bid, 1.11
    ]
    result = run_backtest(quotes, BuyOnceThenSell())

    assert len(result.trades) == 1
    assert result.trades[0].pnl == pytest.approx(10.00 - result.total_fees)
    assert result.net_pnl == pytest.approx(result.trades[0].pnl)
    assert result.win_rate == 1.0
    assert not result.open_positions


def test_engine_flattens_before_the_close_even_if_the_strategy_would_hold():
    quotes = [
        q(at(15, 0), 0.98, 1.00),
        q(at(15, 0, 1), 0.98, 1.00),  # entry fills
        q(at(15, 45), 0.90, 0.92),  # 15 minutes before close: engine sells
        q(at(15, 45, 1), 0.90, 0.92),
    ]
    result = run_backtest(quotes, BuyOnceThenSell(target_gain=5.00))

    assert not result.open_positions
    assert result.trades[0].pnl == pytest.approx(-10.00 - result.total_fees)
    assert result.max_drawdown > 10.00


def test_entries_are_rejected_before_the_open():
    result = run_backtest([q(at(9, 0), 0.98, 1.00)], BuyOnceThenSell())

    assert result.trades == []
    assert result.rejections[0].reason == "market is not open yet"


def test_out_of_order_quotes_are_an_error():
    with pytest.raises(ValueError, match="out of order"):
        run_backtest([q(at(10, 1), 1, 1.02), q(at(10, 0), 1, 1.02)], BuyOnceThenSell())


def test_load_quotes_csv(tmp_path):
    path = tmp_path / "quotes.csv"
    path.write_text(f"ts,symbol,bid,ask\n2026-09-28T10:00:00.250-04:00,{CALL},0.98,1.00\n")

    [quote] = load_quotes_csv(path)

    assert quote == Quote(CALL, at(10, 0, ms=250), 0.98, 1.00)


def test_load_quotes_csv_skips_a_cut_off_last_line(tmp_path):
    path = tmp_path / "quotes.csv"
    path.write_text(
        f"ts,symbol,bid,ask\n2026-09-28T10:00:00.250-04:00,{CALL},0.98,1.00\n"
        f"2026-09-28T10:00:01-04:00,{CALL},0.9"
    )
    assert len(list(load_quotes_csv(path))) == 1
