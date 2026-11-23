"""Markets abroad and the days that pay (foreign_markets.py)."""

from datetime import date, datetime, timedelta

from spy0dte import foreign_markets as fm
from spy0dte.models import ET


def _closes(price: float, days: int = 25, swing: float = 0.01) -> dict[str, float]:
    start = date(2025, 3, 3)
    out, p = {}, price
    for k in range(days):
        p *= 1 + (swing if k % 2 else -swing)
        out[str(start + timedelta(days=k))] = p
    return out


def _bar(day: str, hour: int, minute: int, close: float) -> dict:
    at = datetime.fromisoformat(day).replace(hour=hour, minute=minute, tzinfo=ET)
    return {"t": at.astimezone().isoformat().replace("+00:00", "Z"), "c": close}


def test_a_fund_s_move_is_from_the_close_before_to_its_last_trade_before_9_45():
    day = "2025-03-28"
    closes = {f: _closes(100.0) for f in (*fm.FUNDS, "SPY")}
    last = {f: c[max(c)] for f, c in closes.items()}
    minutes = {f: [_bar(day, 8, 0, last[f] * 0.97), _bar(day, 9, 44, last[f] * 0.98),
                   _bar(day, 9, 45, last[f] * 0.5)] for f in fm.FUNDS}  # fmt: skip
    minutes["SPY"] = [_bar(day, 9, 44, last["SPY"] * 0.995)]
    facts = fm.fund_facts(minutes, closes, day)
    assert round(facts["W_EWT_move"], 4) == -0.02  # 9:45's own minute isn't known by 9:45
    assert round(facts["W_EWT_size"], 2) == 2.0  # twice its usual 1%
    assert round(facts["W_world_over_spy"], 2) == 1.5  # abroad 2 usuals, SPY half of one
    assert facts["W_world_agree"] == 1.0
    assert round(facts["W_world_signed"], 2) == -2.0


def test_taiwan_counts_only_when_it_traded_that_date_and_against_the_sessions_before():
    taiex = {str(date(2025, 3, 1) + timedelta(days=k)): [100.0, 101.0, 99.0, 100.0]
             for k in range(25)}  # fmt: skip
    day = "2025-03-26"
    taiex[day] = [100.0, 103.0, 99.0, 102.0]
    facts = fm.taiex_facts(taiex, day)
    assert round(facts["W_taiex_move"], 4) == 0.02 and round(facts["W_taiex_range"], 2) == 2.0
    assert fm.taiex_facts(taiex, "2025-03-27") == {}  # Taiwan closed: nothing


def test_a_gauge_is_read_only_from_closes_before_the_day():
    levels = {f"2025-03-{d:02d}": float(d) for d in range(1, 11)}
    vix = {f"2025-03-{d:02d}": 2.0 * d for d in range(1, 11)}
    facts = fm.gauge_facts(levels, vix, "2025-03-08", "vxeem", with_level=True)
    assert facts["W_vxeem"] == 7.0 and facts["W_vxeem_vix"] == 0.5  # the 7th, not the 8th
