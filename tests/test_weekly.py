from datetime import timedelta

from conftest import CALL, TRADING_DAY, at

from spy0dte import weekly
from spy0dte.models import Fill, Side
from spy0dte.paper import FillLog

FRIDAY = TRADING_DAY + timedelta(days=4)


def _week(tmp_path):
    log = FillLog(tmp_path / "paper" / "orb")
    log.save(Fill("a", CALL, Side.BUY, 1, 1.00, 1.0, at(10, 0)))
    log.save(Fill("b", CALL, Side.SELL, 1, 1.30, 0.2, at(10, 5)))  # +$28.80 on Monday
    quotes = tmp_path / "quotes" / f"{TRADING_DAY}.csv"
    quotes.parent.mkdir()
    quotes.write_text(f"ts,symbol,bid,ask\n{at(11, 0).isoformat()},SPY,650,650.02\n")  # starts late
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / f".alerted-battery-low-{TRADING_DAY}").touch()
    (logs / ".alerted-prices-2026-09-01").touch()  # another week
    return tmp_path


def test_the_week_in_review(tmp_path):
    data = _week(tmp_path)
    friday = at(17, 0, day=FRIDAY)
    r = weekly.review(data, TRADING_DAY, friday)
    assert r["week"] == str(TRADING_DAY) and r["data"]["weekdays"] == 5
    assert r["data"]["recorded"] == [str(TRADING_DAY)] and len(r["data"]["missing"]) == 4
    assert "after the open" in r["data"]["problems"][str(TRADING_DAY)][0]
    assert r["live"]["pnl"] == 28.8 and r["live"]["best"] == [{"name": "orb", "pnl": 28.8}]
    assert r["alerts"] == [{"kind": "battery-low", "name": "low battery", "days": 1}]
    assert r["account"] is None and r["reconcile"] is None  # nothing backtested yet
    text = weekly.headline(r)
    assert text.startswith("Week of Sep 28: paper +$28.80 over 1 strategies")
    assert "1 of 5 days recorded" in text and "warnings: low battery" in text


def test_it_is_announced_only_after_fridays_close(tmp_path, monkeypatch):
    import spy0dte.notify as notify

    sent = []
    monkeypatch.setattr(notify, "notify", lambda title, message: sent.append(message))
    data = _week(tmp_path)
    weekly.update(data, at(17, 0), notify_friday=True)  # a Monday
    assert sent == [] and (data / "weekly" / f"{TRADING_DAY}.json").exists()
    weekly.update(data, at(17, 0, day=FRIDAY), notify_friday=True)
    assert len(sent) == 1 and sent[0].startswith("Week of Sep 28")
