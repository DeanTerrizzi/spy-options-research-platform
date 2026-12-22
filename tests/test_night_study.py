"""SPY's night and the 9:45 big-day flag (night_study.py)."""

import csv
import json
from datetime import UTC, date, datetime, timedelta

import pytest

from spy0dte import big_days
from spy0dte import night_study as ns
from spy0dte.models import ET


def et(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=ET)


def night_file(folder, day: date, night_range: float = 1.0, volume: float = 100.0,
               traded: bool = True):  # fmt: skip
    """A day's file: after hours from the close before, a night (if `traded`), before the open."""
    folder.mkdir(parents=True, exist_ok=True)
    before = day - timedelta(days=1)
    rows = [("SPY", et(before, 16, 1), 100, 100.2, 99.9, 100.1, 50)]
    if traded:
        rows += [("SPY", et(before, 21), 100, 100 + night_range, 100, 100.5, volume),
                 ("SPY", et(day, 3), 100.5, 100.6, 100.4, 100.4, volume)]  # fmt: skip
    rows += [("SPY", et(day, 8), 100.4, 100.5, 100.3, 100.3, 30),
             ("QQQ", et(day, 8), 1, 1, 1, 1, 1)]  # fmt: skip
    with (folder / f"{day}.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["symbol", "start", "open", "high", "low", "close", "volume"])
        for s, t, *v in rows:
            w.writerow([s, t.astimezone(UTC).isoformat(), *v])


def test_a_days_night_is_its_8_pm_to_4_am_trading():
    import tempfile
    from pathlib import Path

    folder = Path(tempfile.mkdtemp()) / "overnight"
    night_file(folder, date(2026, 12, 8), night_range=2.0, volume=150)
    r = ns.raw(folder / "2026-12-08.csv")
    assert r["night_minutes"] == 2 and r["night_volume"] == 300
    assert r["night_range"] == pytest.approx(0.02) and r["night_size"] == pytest.approx(0.004)
    assert r["night_high"] == 102 and r["night_high_at"] == "21:00" and r["pre_volume"] == 30
    assert r["span_range"] == pytest.approx((102 - 99.9) / 100)


def test_each_fact_is_against_the_usual_nights_before_that_traded():
    raws = [(f"d{i:02d}", {"night_range": 0.01, "night_volume": 100.0, "night_size": 0.002,
                           "span_range": 0.02, "pre_volume": 30.0, "night_minutes": 300})
            for i in range(ns.LEAST)]  # fmt: skip
    quiet = {
        "night_range": 0.0,
        "night_volume": 0.0,
        "night_size": 0.0,
        "span_range": 0.02,
        "pre_volume": 30.0,
        "night_minutes": 0,
    }
    raws.insert(3, ("quiet", quiet))
    today = {
        "night_range": 0.02,
        "night_volume": 300.0,
        "night_size": 0.002,
        "span_range": 0.04,
        "pre_volume": 30.0,
        "night_minutes": 300,
    }
    raws.append(("today", today))
    facts = ns.facts_from(raws)
    assert facts["today"]["N_night_range"] == pytest.approx(2.0)  # the night without trading
    assert facts["today"]["N_night_volume"] == pytest.approx(3.0)  # isn't in the usual
    assert facts["today"]["N_span_range"] == pytest.approx(2.0)
    assert facts["d05"]["N_night_range"] is None  # too few nights behind it
    assert facts["quiet"]["N_night_range"] is None


def test_it_is_judged_once_on_days_from_the_plan_on(tmp_path):
    day, flags = date(2026, 12, 1), {}
    folder = tmp_path / ns.OVERNIGHT
    k = 0
    while k < ns.LEAST + ns.JUDGE_DAYS + 5:
        if day.weekday() < 5:
            big = k % 3 == 0
            night_file(folder, day, night_range=2.0 if big else 0.5, volume=300 if big else 80)
            flags[str(day)] = {"chance": 0.3, "big": big, "flag": "usual"}
            k += 1
        day += timedelta(days=1)
    (tmp_path / big_days.FORWARD).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / big_days.FORWARD).write_text(json.dumps(flags))
    rows = ns.table(tmp_path)
    assert rows and rows[0]["day"] >= str(ns.JUDGED_FROM)
    sent = []
    words = ns.evening(tmp_path, tell=lambda t, m: sent.append((t, m)))
    assert sent and sent[0][0] == "SPY bot: SPY's night and the big-day flag"
    assert "adds to it" in words  # the night here tells the big days exactly
    with pytest.raises(SystemExit, match="judged once"):
        ns.judge(tmp_path)
    assert ns.evening(tmp_path).endswith("judged already.")


def test_too_early_says_how_far_it_has_got(tmp_path):
    assert ns.said(ns.judge(tmp_path)) == (
        "SPY's night and the 9:45 flag: 0 of 60 days in; judged once they're all in."
    )


def test_the_app_shows_the_evenings_night_or_the_mornings_before_it(tmp_path):
    folder = tmp_path / ns.OVERNIGHT
    day = date(2026, 12, 8)
    night_file(folder / "morning", day, night_range=1.0)
    early = ns.reading(tmp_path, day)
    assert early["found"] and early["source"] == "morning" and early["night"]["minutes"] == 2
    assert early["minutes"] == {"after hours": 1, "night": 2, "before the open": 1}
    assert early["vs_usual"]["night_range"] is None and early["nights_behind"] == 0
    assert early["path"][0] == 0.1 and early["move"] == pytest.approx(0.003)
    night_file(folder, day, night_range=3.0)
    assert ns.reading(tmp_path, day)["source"] == "evening"
    assert not ns.reading(tmp_path, date(2026, 12, 9))["found"]


def test_the_mornings_look_stops_15_minutes_back_and_only_on_trading_days(tmp_path):
    from spy0dte import overnight_session as o

    day = date(2026, 12, 8)
    got = []

    def get(url, keys):
        got.append(url)
        symbol = url.split("symbols=")[1].split("&")[0]
        stamps = [et(date(2026, 12, 7), 21), et(day, 8, 40), et(day, 8, 50)]
        bars = [{"t": t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "o": 1, "h": 1, "l": 1,
                 "c": 1, "v": 5} for t in stamps]  # fmt: skip
        return {"bars": {symbol: bars}, "next_page_token": None}

    said = o.morning(tmp_path, et(day, 9, 5), keys=("k", "s"), get=get)
    assert "end=2026-12-08T13%3A49%3A00Z" in got[0]  # 9:05 less 16 minutes
    rows = ns.raw(tmp_path / ns.OVERNIGHT / o.MORNING / f"{day}.csv")
    assert rows["night_minutes"] == 1 and "1 night" in said
    assert not (tmp_path / ns.OVERNIGHT / f"{day}.csv").exists()  # the evening's stays its own
    assert o.morning(tmp_path, et(date(2026, 12, 12), 9, 5), keys=("k", "s")) == "not a trading day"


def test_the_service_looks_at_the_night_from_9_until_the_bot_starts():
    from spy0dte.daily import night_due

    day = date(2026, 12, 8)
    assert night_due(et(day, 9, 5)) and not night_due(et(day, 8, 55))
    assert not night_due(et(day, 9, 25)) and not night_due(et(date(2026, 12, 12), 9, 5))


def test_the_page_asks_for_the_night(tmp_path):
    from fastapi.testclient import TestClient

    from spy0dte.app.server import create_app

    (tmp_path / "scoreboard").mkdir()
    client = TestClient(create_app(tmp_path))
    assert client.get("/api/night?day=2026-12-08").json()["found"] is False
