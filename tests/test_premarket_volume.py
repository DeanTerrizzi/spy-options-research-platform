"""Volume before the open and the size of the day (premarket_volume.py)."""

from datetime import date, datetime

from spy0dte import premarket_volume as pv
from spy0dte.models import ET


def _bar(day: date, hour: int, minute: int, volume: float, high=100.0, low=100.0) -> dict:
    at = datetime(day.year, day.month, day.day, hour, minute, tzinfo=ET)
    return {"t": at.astimezone().isoformat(), "v": volume, "h": high, "l": low, "c": high}


def test_a_window_holds_only_its_own_day_s_minutes_from_its_start_to_before_its_end():
    day = date(2025, 3, 4)
    bars = [_bar(date(2025, 3, 3), 16, 30, 7), _bar(day, 3, 59, 1), _bar(day, 4, 0, 2),
            _bar(day, 9, 29, 3), _bar(day, 9, 30, 4)]  # fmt: skip
    assert [b["v"] for b in pv.window(bars, day, pv.PRE)] == [2, 3]
    assert [b["v"] for b in pv.window(bars, date(2025, 3, 3), pv.AFTER)] == [7]


def test_each_reading_is_set_against_the_days_before_it_only():
    raws = [(f"d{i}", {"pre": 100.0, "pre_range": 1.0}) for i in range(20)]
    raws.append(("today", {"pre": 300.0, "pre_range": 1.5}))
    raws.append(("next", {"pre": 100.0, "pre_range": 1.0}))
    facts = pv.facts_from(raws)
    assert facts["today"]["V_pre"] == 3.0 and facts["today"]["V_pre_range"] == 1.5
    assert facts["today"]["V_pre_per_range"] == 2.0
    assert facts["d10"] == {}  # under 15 days before it: no usual yet
    assert round(facts["next"]["V_pre"], 3) == round(100 / (19 * 100 / 20 + 300 / 20), 3)
