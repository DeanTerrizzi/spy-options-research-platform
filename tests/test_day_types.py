"""The day-type research's pieces (day_types.py): its option math, and that no fact is used
before it was known. No network, nothing from data/."""

import numpy as np
import pytest

from spy0dte import day_types as dt


def test_implied_volatility_gives_back_the_volatility_a_price_was_made_with():
    spot = 500.0
    strikes = np.array([480.0, 500.0, 520.0, 500.0])
    calls = np.array([True, True, False, False])
    years = np.array([30, 30, 30, 1]) / 365
    price, _ = dt._bs(spot, strikes, years, np.full(4, 0.2), calls)
    assert dt.implied_vol(price, spot, strikes, years, calls) == pytest.approx(0.2, abs=1e-4)
    # below what it's worth at expiry: no volatility gives it
    assert np.isnan(dt.implied_vol(np.array([15.0]), spot, np.array([480.0]),
                                   np.array([0.1]), np.array([True]))[0])  # fmt: skip


def test_gamma_is_highest_at_the_money_and_for_the_nearest_expiry():
    spot = 500.0
    near = dt._gamma(spot, np.array([480.0, 500.0, 520.0]), np.full(3, 1 / 365), np.full(3, 0.2))
    far = dt._gamma(spot, np.array([500.0]), np.array([30 / 365]), np.array([0.2]))
    assert near[1] > near[0] and near[1] > near[2]
    assert near[1] > far[0] > 0


def test_option_symbols_are_read_apart():
    expiry, calls, strikes = dt._parts(np.array(["SPY240305C00460000", "SPY240419P00512500"]))
    assert expiry.tolist() == ["2024-03-05", "2024-04-19"]
    assert calls.tolist() == [True, False]
    assert strikes.tolist() == [460.0, 512.5]


def test_each_fact_is_known_only_from_its_time_and_what_came_after_never_is():
    assert dt.stage_of("gex") == "before"
    assert dt.stage_of("gap") == "open"
    assert dt.stage_of("tick_total_1030") == "1030"
    rows = [{"day": "2024-01-02", "trend": 0, "size": 1.0, "shape": 0.5, "type": "quiet",
             "gex": 1.0, "gap": 0.1, "move_size_0945": 0.2, "move_size_1030": 0.3,
             "rest_0945": 0.4}]  # fmt: skip
    assert dt.facts_known(rows, "before") == ["gex"]
    assert dt.facts_known(rows, "0945") == ["gap", "gex", "move_size_0945"]
    assert "rest_0945" not in dt.facts_known(rows, "1100")  # the move after: never a fact


def test_a_walk_forward_forecast_never_sees_its_own_day():
    # a fact that is the answer itself, but only from the day after: a model that peeked at
    # its test days would find it; one fitted on the days before can't use today's
    rng = np.random.default_rng(1)
    trend = rng.random(300) < 0.2
    rows = [{"day": f"d{i}", "trend": int(t), "size": 1.0, "shape": 0.5,
             "type": "trend" if t else "quiet", "noise": float(rng.random())}
            for i, t in enumerate(trend)]  # fmt: skip
    chances = dt.walk(rows, ["noise"], "trend", "linear")
    assert chances[: dt.FIRST_TEST] == [None] * dt.FIRST_TEST
    tested = np.array([c for c in chances if c is not None])
    assert len(tested) == 300 - dt.FIRST_TEST
    assert dt.scores(rows, chances)["auc"] < 0.65  # noise sorts nothing


def test_a_release_headline_gives_its_series_number_and_estimate():
    m = dt.RELEASE.match("USA PPI (MoM) For March 0.2% Vs 0.3% Est.; 0.6% Prior")
    assert m and dt.series_of(m["name"]) == "ppi mom"
    assert (dt._number(m["actual"]), dt._number(m["est"])) == (0.2, 0.3)
    m = dt.RELEASE.match("Nonfarm Payrolls (Apr) 253K vs 180K Est.")
    assert dt.series_of(m["name"]) == "nonfarm payrolls" and dt._number(m["actual"]) == 253
    assert dt.series_of("US Initial Jobless Claims") == dt.series_of("Initial Jobless Claims")
    assert dt.HIGH_IMPACT.search("core cpi mom") and not dt.HIGH_IMPACT.search("natural gas")


def test_the_calendar_knows_expirations_and_the_feds_quiet_period():
    from datetime import date

    opex = dt.calendar_of(date(2024, 3, 15))  # the third Friday of a quarter's last month
    assert opex["opex"] and opex["quad_witching"]
    assert dt.calendar_of(date(2024, 2, 14))["vix_expiry"]  # 30 days before March 15
    meeting = date(2024, 3, 20)
    assert (
        dt.calendar_of(meeting)["fed_quiet"] and dt.calendar_of(date(2024, 3, 19))["fed_tomorrow"]
    )
    assert dt.calendar_of(date(2024, 3, 21))["fed_yesterday"]
    assert not dt.calendar_of(date(2024, 3, 1))["fed_quiet"]  # before the second Saturday
    assert dt.calendar_of(date(2024, 1, 2))["first_of_month"]
    assert dt.calendar_of(date(2024, 1, 16))["after_holiday"]  # after Martin Luther King Day
    assert not dt.calendar_of(date(2024, 1, 8))["after_holiday"]  # an ordinary Monday


def test_a_day_is_flagged_by_the_chances_given_on_the_days_before_it_only():
    chances = [None] * 5 + [i / 300 for i in range(300)]  # rising: each day above the ones before
    flagged = dt.flags(chances)
    assert flagged[:105] == [None] * 105  # too few days before
    assert all(flagged[105:])
    falling = dt.flags([1 - i / 300 for i in range(300)])
    assert not any(f for f in falling if f is not None)


def test_a_stock_split_is_found_from_the_prices_themselves(tmp_path):
    import gzip
    import json
    from datetime import date

    folder = tmp_path / dt.MEGACAPS
    folder.mkdir(parents=True)

    def day(d, nvda, msft):  # one minute at 9:30 New York time (14:30 in UTC in winter)
        bars = {"NVDA": [["14:30", nvda, nvda, nvda, nvda, 100]],
                "MSFT": [["14:30", msft, msft, msft, msft, 100]]}  # fmt: skip
        (folder / f"{d}.json.gz").write_bytes(gzip.compress(json.dumps(bars).encode()))

    day(date(2024, 1, 8), 500.0, 400.0)
    day(date(2024, 1, 9), 51.0, 380.0)  # NVDA: 10 for 1; MSFT just fell 5%
    day(date(2024, 1, 10), 52.0, 390.0)
    found = dt.splits_of(tmp_path, date(2024, 1, 8), date(2024, 1, 10))
    assert found == {"NVDA": {"2024-01-09": 10.0}}
