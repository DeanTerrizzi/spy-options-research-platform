"""Options a month or more out (far_options.py): the monthly expirations, the forward and delta
from the options' own prices, and a sold put spread's day-by-day result. Made-up prices only:
nothing reaches the Theta Terminal."""

import csv
import gzip
from datetime import date

import pytest

from spy0dte import far_options


def test_the_monthly_expiration_is_the_third_friday_or_the_thursday_before_a_holiday():
    listed = [date(2025, 3, 21), date(2025, 3, 28), date(2025, 4, 11), date(2025, 4, 17),
              date(2025, 4, 25), date(2025, 5, 16)]  # fmt: skip
    assert far_options.monthly(listed) == [date(2025, 3, 21), date(2025, 4, 17), date(2025, 5, 16)]


def test_delta_comes_from_the_options_own_price():
    price = far_options._price("P", 500.0, 480.0, 45 / 365, 0.18)
    found = far_options.delta_of("P", 500.0, 480.0, 45 / 365, price)
    assert -0.30 < found < -0.15
    assert far_options.delta_of("P", 500.0, 480.0, 45 / 365, 0.0) is None
    call = far_options._price("C", 500.0, 500.0, 45 / 365, 0.18)
    assert far_options.delta_of("C", 500.0, 500.0, 45 / 365, call) == pytest.approx(0.51, abs=0.01)


def test_the_forward_is_where_the_call_and_put_cost_alike():
    quotes = {("C", 500.0): (5.0, 5.1), ("P", 500.0): (4.0, 4.1),
              ("C", 505.0): (2.5, 2.6), ("P", 505.0): (6.5, 6.6)}  # fmt: skip
    assert far_options.forward_of(quotes) == pytest.approx(501.0)


def _write(tmp_path, expiration, days):
    """`days`: {day: {(right, strike): (bid, ask)}}, kept as the fetch keeps them."""
    path = tmp_path / far_options.FOLDER / f"{expiration}.csv.gz"
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["day", "right", "strike", "bid", "ask", "last", "volume"])
        for day, quotes in days.items():
            for (right, strike), (bid, ask) in quotes.items():
                writer.writerow([day, right, strike, bid, ask, 0, 0])


def _chain(spot, put_mids):
    """Puts at the given midpoints (a cent wide), and a call and put at the money for the
    forward."""
    quotes = {("C", 500.0): (spot - 500 + 4.95, spot - 500 + 5.05), ("P", 500.0): (4.95, 5.05)}
    for strike, mid in put_mids.items():
        quotes[("P", strike)] = (round(mid - 0.005, 3), round(mid + 0.005, 3))
    return quotes


def test_a_sold_put_spread_is_bought_back_at_half_its_credit(tmp_path):
    far_options._loaded.cache_clear()
    expiration = date(2025, 3, 21)
    # 45 days out: the 470 put near 16 delta, the 465 bought
    entry = _chain(500.0, {470.0: 2.40, 465.0: 1.90, 450.0: 0.9, 480.0: 4.0, 490.0: 6.5})
    later = _chain(510.0, {470.0: 1.15, 465.0: 0.95, 450.0: 0.4, 480.0: 2.0, 490.0: 3.4})
    _write(tmp_path, expiration, {"2025-02-04": entry, "2025-02-05": later})
    sale = far_options.Sale(delta=0.16, width=5.0, soonest=45)  # only the first day sells
    found = far_options.run(tmp_path, sale, date(2025, 2, 1), date(2025, 2, 5))
    assert [r["day"] for r in found] == ["2025-02-04", "2025-02-05"]
    credit = 2.395 - 1.905  # sold at the bid, bought at the ask
    closing = 1.155 - 0.945  # the sold one's ask, the bought one's bid: under half the credit
    fees = far_options._open_fees(1) + far_options._close_fees(1)
    assert sum(r["pnl"] for r in found) == pytest.approx((credit - closing) * 100 - fees, abs=0.01)
    assert found[-1]["open"] == 0
