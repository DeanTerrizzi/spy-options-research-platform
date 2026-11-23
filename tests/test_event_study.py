"""The event study's pieces (event_study.py): where a release is placed, its family, the rules'
signal, the price known at each minute, and how a rule is judged. No network, nothing from data/."""

from datetime import date, datetime, time

import numpy as np

from spy0dte import event_study as es
from spy0dte.models import ET


def test_a_release_is_placed_on_its_quarter_hour_when_its_headline_came_just_after():
    assert es._minute(datetime(2024, 3, 12, 8, 30, 4, tzinfo=ET)) == time(8, 30)
    assert es._minute(datetime(2024, 3, 12, 10, 3, 0, tzinfo=ET)) == time(10, 0)
    assert es._minute(datetime(2024, 3, 12, 9, 49, 0, tzinfo=ET)) == time(9, 49)  # 4 late: kept


def test_a_moment_takes_its_most_important_releases_family_and_sign():
    assert es.family_of(["initial jobless claims", "core cpi mom"])[:2] == ("cpi", 1)
    assert es.family_of(["initial jobless claims"])[:2] == ("jobless claims", -1)
    assert es.family_of(["unemployment rate"])[:2] == ("payrolls", -1)
    assert es.family_of(["nahb housing index"])[0] == "housing"
    assert es.family_of(["consumer credit"])[0] == "other"


def test_the_signal_is_the_days_first_minor_release_on_the_quarter_hour():
    def m(at, high=False, family="housing"):
        return {"at": at, "high": high, "family": family}

    assert es.signal([m("08:30", True, "cpi"), m("10:00", True, "ism services")]) is None
    assert es.signal([m("09:49", False, "s&p pmi"), m("10:00")])["at"] == "10:00"
    assert es.signal([m("09:45", False, "s&p pmi"), m("10:00")])["at"] == "09:45"
    assert es.signal([m("14:00", False, "fomc minutes")]) is None


def test_the_price_at_a_minute_is_the_last_close_before_it():
    day = date(2024, 3, 12)
    bars = [(datetime(2024, 3, 12, 8, 29, tzinfo=ET), 0, 0, 0, 100.0),
            (datetime(2024, 3, 12, 8, 33, tzinfo=ET), 0, 0, 0, 101.0)]  # fmt: skip
    p = es._known(bars, day)
    assert np.isnan(p[es.index_of(time(8, 29))])  # its close isn't known until 8:30
    assert p[es.index_of(time(8, 30))] == 100.0
    assert p[es.index_of(time(8, 33))] == 100.0  # the 8:33 candle isn't over yet
    assert p[es.index_of(time(8, 34))] == 101.0
    assert p[es.index_of(time(15, 0))] == 101.0


def test_a_rule_passes_only_if_its_cautious_end_and_both_halves_are_above_nothing():
    good = [{"shares_pct": v, "option": v * 100} for v in [0.3, 0.2, 0.25, 0.35] * 10]
    assert es.judge_rules(good)["shares"]["passed"]
    late = [{"shares_pct": v} for v in [0.5] * 20 + [-0.01] * 30]  # the second half loses
    assert not es.judge_rules(late)["shares"]["passed"]
    noisy = [{"shares_pct": v} for v in [1.0, -0.9] * 20]
    assert not es.judge_rules(noisy)["shares"]["passed"]
