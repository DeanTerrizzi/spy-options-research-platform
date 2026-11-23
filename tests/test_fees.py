import pytest

from spy0dte.fees import TASTYTRADE, TRADIER_PRO, FeeModel
from spy0dte.models import Side


@pytest.mark.parametrize(
    ("qty", "price", "expected"),
    [
        (1, 1.00, 1.00),  # $0.65 is below the $1.00 per-order minimum
        (2, 1.00, 1.30),
        (3, 0.07, 1.50),  # $0.50 tier for premiums from $0.05 up to $0.10
        (10, 0.03, 2.50),  # $0.25 tier below $0.05
        (1, 0.03, 1.00),
    ],
)
def test_ibkr_commission_tiers(qty, price, expected):
    assert FeeModel().commission(qty, price) == pytest.approx(expected)


def test_only_sells_pay_finra_taf():
    fees = FeeModel()
    buy = fees.order_fees(Side.BUY, 1, 1.00)
    sell = fees.order_fees(Side.SELL, 1, 1.00)
    assert buy == pytest.approx(1.00 + 0.025 + 0.0003 + 0.02)
    assert sell - buy == pytest.approx(0.00329)


def test_tradier_pro_round_trip_is_about_twenty_cents():
    round_trip = TRADIER_PRO.order_fees(Side.BUY, 1, 1.00) + TRADIER_PRO.order_fees(
        Side.SELL, 1, 1.00
    )
    assert round_trip == pytest.approx(0.20, abs=0.01)


def test_tastytrade_charges_to_open_but_not_to_close():
    assert TASTYTRADE.commission(2, 1.00, Side.BUY) == 2.00
    assert TASTYTRADE.commission(2, 1.00, Side.SELL) == 0.0
    assert TASTYTRADE.commission(20, 1.00, Side.BUY) == 10.00  # capped per order
