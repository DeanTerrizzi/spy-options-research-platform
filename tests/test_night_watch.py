"""The futures through the night (night_watch.py)."""

import csv
import json
from datetime import UTC, date, datetime, timedelta

from spy0dte import night_watch as nw
from spy0dte.models import ET


def et(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=ET)


MON, TUE, FRI = date(2026, 11, 16), date(2026, 11, 17), date(2026, 11, 13)


def rows(product, start: datetime, prices: list[float]) -> list[list]:
    out = []
    for k, p in enumerate(prices):
        ms = int((start + timedelta(minutes=k)).timestamp() * 1000)
        out.append([product, f"/{product}Z6", ms, p, p, p, p, 10.0])
    return out


def test_each_candle_belongs_to_the_trading_day_it_leads_into():
    assert nw.day_of(et(FRI, 17, 30)) == MON  # Friday evening leads into Monday
    assert nw.day_of(et(MON, 15, 59)) == MON
    assert nw.day_of(et(MON, 16, 0)) == TUE
    assert nw.day_of(et(date(2026, 11, 25), 16, 30)) == date(2026, 11, 27)  # past Thanksgiving
    assert nw.span(MON) == (et(FRI, 16), et(MON, 16))


def test_the_watch_looks_only_through_the_night_and_while_futures_trade():
    assert nw.night_of(et(TUE, 2)) == TUE
    assert nw.night_of(et(TUE, 12)) is None  # the session: the recorder records
    assert nw.night_of(et(TUE, 16, 5)) == date(2026, 11, 18)
    assert nw.night_of(et(date(2026, 11, 15), 19)) == MON  # Sunday evening
    assert nw.futures_open(et(date(2026, 11, 15), 18, 30))
    assert not nw.futures_open(et(date(2026, 11, 15), 17, 30))  # not yet open on Sunday
    assert not nw.futures_open(et(date(2026, 11, 14), 3))  # Saturday
    assert not nw.futures_open(et(TUE, 17, 30))  # the daily break
    assert not nw.futures_open(et(FRI, 17, 5))


def test_each_level_is_said_once_a_night():
    assert nw.levels_crossed("ES", -1.4) == ["ES-1"]
    assert nw.levels_crossed("ES", -2.0) == ["ES-1", "ES-2"]
    assert nw.levels_crossed("NQ", 1.9) == []
    assert nw.levels_crossed("NQ", 2.1) == ["NQ+2"]
    start = datetime(2026, 11, 17, 6, tzinfo=UTC)
    steady = nw._bars(rows("ES", start, [100.0] * 30 + [99.9] * 10))
    falling = nw._bars(rows("ES", start, [100.0] * 30 + [99.2] * 10))
    prices = {"ES": 100.0, "NQ": None}
    assert nw.news({"ES": steady}, prices, set())["new"] == []
    assert nw.news({"ES": falling}, prices, set())["new"] == ["jolt"]
    assert nw.news({"ES": falling}, prices, {"jolt"})["new"] == []
    gap = nw._bars(rows("ES", start, [100.0]) + rows("ES", start + timedelta(hours=2), [99.0]))
    assert nw.jolt(gap) is None  # a gap in trading isn't a jolt


def test_the_phone_is_told_when_futures_cross_a_level_with_the_hour_s_headlines(tmp_path):
    now = et(TUE, 2)
    since = et(MON, 15, 30)
    minutes = int((now - since).total_seconds() // 60)
    es = [100.0] * 30 + [100 - 1.2 * k / (minutes - 30) for k in range(minutes - 30)]
    es[-1] = 98.8
    got = {
        "ES": ("/ESZ6", rows("ES", since, es)),
        "NQ": ("/NQZ6", rows("NQ", since, [200.0] * minutes)),
    }
    (tmp_path / "headlines").mkdir()
    with (tmp_path / "headlines" / f"{TUE}.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["seen", "published", "source", "title", "link"])
        w.writerow([(now - timedelta(minutes=20)).astimezone(UTC).isoformat(), "", "x",
                    "Stock futures slide as chip shares fall in Asia", ""])  # fmt: skip
        w.writerow([(now - timedelta(hours=3)).astimezone(UTC).isoformat(), "", "x",
                    "Stocks: an older story", ""])  # fmt: skip
    sent = []
    fetch = lambda products, start: got  # noqa: E731
    state = nw.tick(tmp_path, now, fetch=fetch, send=lambda t, m: sent.append((t, m)))
    assert len(sent) == 1 and sent[0][0] == nw.TITLE
    text = sent[0][1]
    assert "S&P 500 futures are down 1.2%" in text and "yesterday's 4 PM close" in text
    assert "chip shares fall in Asia" in text and "older story" not in text
    assert state["sent"] == ["ES-1"] and state["reference"]["ES"] == 100.0
    assert not nw.due(tmp_path, now + timedelta(minutes=2))
    assert nw.due(tmp_path, now + timedelta(minutes=5))
    nw.tick(tmp_path, now + timedelta(minutes=5), fetch=fetch, send=lambda t, m: sent.append(m))
    assert len(sent) == 1  # said once
    kept = json.loads((tmp_path / "night-watch" / f"{TUE}.json").read_text())
    assert kept["told"][0]["message"] == text


def test_a_product_is_kept_in_a_day_once_and_only_when_its_candles_reach_over_all_of_it(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(nw, "PRODUCTS", ("ES", "NQ"))
    now = et(TUE, 16, 30)  # the evening run
    since = now - timedelta(minutes=nw.CAP)  # tastytrade's last 8,000 minutes: from Thursday
    got = {"ES": ("/ESZ6", rows("ES", since, [100.0] * nw.CAP))}
    said = nw.keep(tmp_path, now, fetch=lambda p, s: got, log=lambda line: None)
    assert said.startswith("kept 3 days") and "none came for NQ" in said
    kept = sorted(p.stem for p in (tmp_path / "futures").glob("*.csv"))
    assert kept == [str(FRI), str(MON), str(TUE)]  # Thursday's span began before; Wednesday's
    with (tmp_path / "futures" / f"{TUE}.csv").open() as f:
        found = list(csv.DictReader(f))
    assert found[0]["start"] == et(MON, 16).astimezone(UTC).isoformat()
    assert found[-1]["start"] == et(TUE, 15, 59).astimezone(UTC).isoformat()
    tuesday = (tmp_path / "futures" / f"{TUE}.csv").read_text()
    # Two evenings on, it asks from the first day still lacking a product (Monday's span), and
    # adds Nasdaq to the days kept before; S&P is capped, so Wednesday has only Nasdaq
    later = et(date(2026, 11, 19), 16, 30)
    capped = {"ES": ("/ESZ6", rows("ES", et(date(2026, 11, 18), 9), [100.0] * nw.CAP)),
              "NQ": ("/NQZ6", rows("NQ", et(FRI, 16), [200.0] * 7000))}  # fmt: skip
    got_since = []

    def fetch(products, s):
        got_since.append(s)
        return capped

    said = nw.keep(tmp_path, later, fetch=fetch, log=lambda line: None)
    assert (
        said == "kept 2 days of futures (2026-11-18 to 2026-11-19); added markets to 2 kept before"
    )
    assert got_since == [et(FRI, 16)]
    with (tmp_path / "futures" / f"{TUE}.csv").open() as f:
        found = list(csv.DictReader(f))
    assert {r["symbol"] for r in found} == {"ES", "NQ"}
    assert (tmp_path / "futures" / f"{TUE}.csv").read_text().startswith(tuesday)  # as it was
    with (tmp_path / "futures" / "2026-11-18.csv").open() as f:
        assert {r["symbol"] for r in csv.DictReader(f)} == {"NQ"}


def test_after_a_half_day_the_night_is_watched_from_its_1_pm_close(tmp_path):
    """Friday 2026-11-27 closed at 1 PM and the futures at 1:15: measured from 4 PM, there was
    no price to start from, and nothing was watched all weekend."""
    friday = date(2026, 11, 27)
    since = et(friday, 12, 30)
    es = rows("ES", since, [100.0] * 45)  # to 1:15 PM, then the weekend
    es += rows("ES", et(date(2026, 11, 29), 18), [99.0] * 60)  # Sunday evening: -1%
    nq = rows("NQ", since, [200.0] * 45) + rows("NQ", et(date(2026, 11, 29), 18), [200.0] * 60)
    got = {"ES": ("/ESZ6", es), "NQ": ("/NQZ6", nq)}
    asked, sent = [], []

    def fetch(products, start):
        asked.append(start)
        return got

    now = et(date(2026, 11, 29), 19)
    state = nw.tick(tmp_path, now, fetch=fetch, send=lambda t, m: sent.append(m))
    assert asked == [et(friday, 12, 30)] and state["reference"]["ES"] == 100.0
    assert len(sent) == 1 and "since Friday's 1 PM close" in sent[0]
