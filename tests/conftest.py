import os
from datetime import date, datetime

import pytest

# Keep the owner's own strategies (data/custom) out of the tests.
os.environ["SPY0DTE_DATA"] = os.path.join(os.path.dirname(__file__), "no-such-data")

from spy0dte.models import ET


@pytest.fixture(autouse=True)
def not_this_mac(monkeypatch):
    """Tests run on the owner's Mac as they do on GitHub's Linux: none reads this machine's
    power state or wakes its screen (the service does both, on a Mac). A test of that says
    it's on a Mac itself, and hands in what the Mac would answer."""
    from spy0dte import daily

    monkeypatch.setattr(daily, "MAC", False)


TRADING_DAY = date(2026, 9, 28)  # a Monday
CALL = "SPY260928C00650000"  # SPY $650 call expiring the same day
PUT = "SPY260928P00650000"


def at(hour: int, minute: int, second: int = 0, ms: int = 0, day: date = TRADING_DAY) -> datetime:
    """A New York time on the test trading day."""
    return datetime(day.year, day.month, day.day, hour, minute, second, ms * 1000, tzinfo=ET)
