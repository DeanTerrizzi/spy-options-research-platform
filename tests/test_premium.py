"""Whether option sellers get paid: what was priced for SPY's day against what came."""

import json
import math
from datetime import date, timedelta

import pytest
from conftest import at
from test_history import MINUTE, bar

from spy0dte import history as h
from spy0dte import premium as p

MON, TUE, WED = date(2026, 9, 21), date(2026, 9, 22), date(2026, 9, 23)


def minutes(day, open_, sold, close, last=(16, 0)):
    """A day of SPY's minutes: `open_` from 9:30, `sold` from 9:35, `close` at the end."""
    t, bars = at(9, 30, day=day), []
    while t < at(*last, day=day):
        price = open_ if t < at(9, 35, day=day) else sold
        bars.append(bar(t, price, price + 0.05, price - 0.05, price))
        t += MINUTE
    bars[-1] = bar(bars[-1].start, sold, max(sold, close) + 0.05, min(sold, close) - 0.05, close)
    return bars


def index_file(tmp_path, rows) -> None:
    """Cboe's file, with each day's (day, open, close)."""
    path = tmp_path / p.INDEX_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"{d:%m/%d/%Y},{o:.6f},{max(o, c):.6f},{min(o, c):.6f},{c:.6f}" for d, o, c in rows]
    path.write_text("\n".join([p.HEADER, *lines]) + "\n")


def quotes_file(tmp_path, day, rows) -> None:
    path = tmp_path / "quotes" / f"{day}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"{when.isoformat()},{symbol},{bid},{ask}" for when, symbol, bid, ask in rows]
    path.write_text("\n".join(["ts,symbol,bid,ask", *lines]) + "\n")


def a_day(i, implied, real, straddle=None, paid=None):
    """A day that priced `implied` and brought `real` (variances), in the session and whole."""
    return p.Day(date(2025, 1, 1) + timedelta(days=i), implied, real, implied, real, straddle, paid)


# --- Cboe's index ---


def test_cboes_file_is_saved_whole_and_a_bad_one_refused(tmp_path):
    good = "DATE,OPEN,HIGH,LOW,CLOSE\n09/21/2026,10.5,12,9,11.25\n09/22/2026,9,13,9,12.5\n"
    notes = []
    assert p.fetch(tmp_path, get=lambda url: good, log=notes.append) == 2
    assert "2 days, 2026-09-21 to 2026-09-22" in notes[0]
    assert p.load_index(tmp_path) == {MON: p.Level(10.5, 11.25), TUE: p.Level(9.0, 12.5)}
    # A page that isn't the file, and a file cut short, leave the saved one alone
    with pytest.raises(ValueError, match="isn't the VIX1D history"):
        p.fetch(tmp_path, get=lambda url: "<html>Sorry</html>", log=notes.append)
    with pytest.raises(ValueError, match="fewer days"):
        p.fetch(tmp_path, get=lambda url: good[: good.index("09/22")], log=notes.append)
    assert len(p.load_index(tmp_path)) == 2
    assert [f.name for f in (tmp_path / p.INDEX_FILE).parent.iterdir()] == ["VIX1D.csv"]
    assert p.load_index(tmp_path / "none") == {}


# --- what was priced, and what came ---


def test_each_day_sets_what_was_priced_beside_what_came(tmp_path):
    h.save_minutes(tmp_path, "SPY", minutes(MON, 700.0, 700.0, 700.0))
    # Tuesday opens up 3.50, is at 704 by 9:35, and closes at 697
    h.save_minutes(tmp_path, "SPY", minutes(TUE, 703.5, 704.0, 697.0))
    index_file(tmp_path, [(MON, 10.0, 15.87), (TUE, 12.6, 16.0)])
    [day] = p.days(tmp_path)
    assert day.day == TUE
    # The open's level prices the session; Monday's close, the night and the session
    assert day.implied_session == pytest.approx(0.126**2 / 252)
    assert day.real_session == pytest.approx(math.log(697 / 703.5) ** 2)
    assert day.implied_day == pytest.approx(0.1587**2 / 252)
    assert day.real_day == pytest.approx(math.log(697 / 700) ** 2)
    # The straddle at 9:35: sqrt(2/pi) sigmas of what's left of the session, at SPY's 704
    sigma = 0.126 / math.sqrt(252) * math.sqrt(385 / 390)
    assert day.straddle == pytest.approx(math.sqrt(2 / math.pi) * 704 * sigma)
    assert day.straddle == pytest.approx(p.formula(704.0, 12.6)) and day.paid == 7.0
    assert p.days(tmp_path / "none") == []


def test_half_days_and_days_after_a_gap_are_left_out(tmp_path):
    wed, half, mon = date(2025, 7, 2), date(2025, 7, 3), date(2025, 7, 7)
    h.save_minutes(tmp_path, "SPY", minutes(wed, 640.0, 640.0, 641.0))
    h.save_minutes(tmp_path, "SPY", minutes(half, 642.0, 642.0, 645.0, last=(13, 0)))
    h.save_minutes(tmp_path, "SPY", minutes(mon, 646.0, 646.0, 648.0))
    index_file(tmp_path, [(wed, 9.0, 12.0), (half, 8.0, 11.0), (mon, 10.0, 13.0)])
    # The 1 PM close isn't a day of its own here, but it is the close before Monday
    [day] = p.days(tmp_path)
    assert day.day == mon and day.real_day == pytest.approx(math.log(648 / 645) ** 2)
    assert day.implied_day == pytest.approx(0.11**2 / 252)
    # Without the half day's minutes, Monday's "day before" would be two days back: left out
    (tmp_path / "history" / "SPY" / f"{half}.csv").unlink()
    assert p.days(tmp_path) == []


def test_sellers_share_and_its_cautious_end():
    # Priced at 1% a day; what came was a little less, steadily: sellers kept 15%
    found = [a_day(i, 1e-4, 0.8e-4 if i % 2 else 0.9e-4) for i in range(40)]
    m = p._measure("session", "During the day", "", found)
    assert (m["days"], m["implied"]) == (40, 1.0)
    assert m["actual"] == pytest.approx(100 * math.sqrt(0.85e-4), abs=0.001)
    assert m["kept"] == 0.15 and 0 < m["kept_low"] < 0.15 and m["more_than_luck"]
    assert m["beyond"] == 0.0 and m["years"] == {"2025": 0.15}
    # One violent day takes most of it back, and what's left could be luck
    rough = [*found[:-1], a_day(39, 1e-4, 5.5e-4)]
    m = p._measure("session", "During the day", "", rough)
    assert m["kept"] == pytest.approx(0.0325) and m["kept_low"] < 0 and not m["more_than_luck"]
    assert m["beyond"] == 1 / 40
    # ...and when more came than was priced, sellers paid
    m = p._measure("day", "With the night before", "", [a_day(i, 1e-4, 1.2e-4) for i in range(20)])
    assert m["kept"] == pytest.approx(-0.2) and not m["more_than_luck"] and m["beyond"] == 1.0
    assert p._measure("session", "", "", [])["kept"] is None


# --- the recorded days: real options against the index ---


def test_the_real_straddle_is_read_from_the_recorded_quotes(tmp_path):
    day, tag = MON, "260921"
    quotes_file(tmp_path, day, [
        (at(9, 33, day=day), "SPY", 700.40, 700.42),
        (at(9, 34, day=day), f"SPY{tag}C00700000", 2.00, 2.02),
        (at(9, 34, day=day), f"SPY{tag}P00700000", 1.60, 1.62),
        (at(9, 34, day=day), f"SPY{tag}C00701000", 1.50, 1.52),  # no put there: not a pair
        (at(9, 34, day=day), "SPY260922C00700000", 5.00, 5.10),  # tomorrow's: not this day's
        (at(9, 36, day=day), f"SPY{tag}C00700000", 9.00, 9.02),  # after 9:35: not seen yet
    ])  # fmt: skip
    price, spot = p.straddle(tmp_path, day)
    assert (price, spot) == (3.62, pytest.approx(700.41))
    assert p.straddle(tmp_path, day, at(9, 37).time()) == (10.62, pytest.approx(700.41))
    assert p.straddle(tmp_path, TUE) is None  # not recorded
    # Against the index's formula that day, a real straddle costs this share of it
    index_file(tmp_path, [(MON, 11.0, 15.0), (TUE, 11.0, 15.0), (WED, 11.0, 15.0)])
    expected = 3.62 / p.formula(700.41, 11.0)
    assert 0.9 < expected < 1.0
    checked = p.calibration(tmp_path)
    assert checked["days"] == [str(MON)] and checked["ratio"] == pytest.approx(expected, abs=1e-4)
    # A day with a quote that can't be a price is left out; the median of the others stands
    quotes_file(tmp_path, TUE, [
        (at(9, 33, day=TUE), "SPY", 700.40, 700.42),
        (at(9, 34, day=TUE), "SPY260922C00700000", 20.0, 20.2),
        (at(9, 34, day=TUE), "SPY260922P00700000", 19.0, 19.2),
    ])  # fmt: skip
    quotes_file(tmp_path, WED, [
        (at(9, 33, day=WED), "SPY", 700.40, 700.42),
        (at(9, 34, day=WED), "SPY260923C00700000", 1.90, 1.92),
        (at(9, 34, day=WED), "SPY260923P00700000", 1.50, 1.52),
    ])  # fmt: skip
    checked = p.calibration(tmp_path)
    assert checked["days"] == [str(MON), str(WED)]
    assert checked["ratio"] == pytest.approx(
        (expected + 3.42 / p.formula(700.41, 11.0)) / 2, abs=1e-4
    )
    assert p.calibration(tmp_path / "none") == {"days": [], "ratios": {}, "ratio": None}


def test_the_straddle_is_priced_as_recorded_days_price_it_and_judged_only_with_enough():
    # The formula says $3.00; real ones cost 90% of it: $270 collected, a contract of each.
    # SPY then ends $2.40 or $2.80 from the strike: +$30 or -$10.
    found = [a_day(i, 1e-4, 1e-4, straddle=3.0, paid=2.4 if i % 2 else 2.8) for i in range(30)]
    few = {"days": ["a day"] * 4, "ratio": 0.9, "ratios": {}}
    s = p._straddle(found, few)
    assert (s["days"], s["calibrated_on"], s["ratio"], s["premium"]) == (30, 4, 0.9, 270.0)
    assert (s["per_day"], s["won"], s["worst"]) == (10.0, 0.5, -10.0) and s["low"] > 0
    assert s["years"] == {"2025": 10.0}
    # Steady as that is, four recorded days behind its pricing aren't enough to judge it
    assert not s["judged"] and not s["more_than_luck"]
    enough = few | {"days": ["a day"] * p.MIN_CALIBRATION}
    assert p._straddle(found, enough)["more_than_luck"]
    # Real straddles a little cheaper still, and the seller's edge is gone
    assert p._straddle(found, enough | {"ratio": 0.85})["per_day"] == -5.0
    assert not p._straddle(found, enough | {"ratio": 0.85})["more_than_luck"]
    assert p._straddle(found, few | {"ratio": None}) is None  # no recorded day to price from
    assert p._straddle([a_day(0, 1e-4, 1e-4)], few) is None  # no day with a 9:35 price


def test_the_verdict_says_what_the_days_showed():
    session = {"key": "session", "days": 932, "implied": 0.81, "actual": 0.77, "kept": 0.10,
               "more_than_luck": False}  # fmt: skip
    whole = {"key": "day", "days": 932, "kept": 0.16, "more_than_luck": False}
    sold = {"ratio": 0.93, "calibrated_on": 4, "per_day": 17.28, "premium": 302.0, "won": 0.62,
            "worst": -3341.0, "judged": False, "more_than_luck": False}  # fmt: skip
    text = p.verdict([session, whole], sold)
    assert text.startswith(
        "A little on average, not proven. Over 932 days the options market priced SPY's day at "
        "a typical ±0.81% and SPY moved ±0.77%: sellers kept 10% of what they were paid"
    )
    assert "which could be luck (a few violent days take most of it back)." in text
    assert "With the night before included they kept 16%, which could be luck too." in text
    assert "(93% of the index's formula, from 4 of them)" in text
    assert "made $17.28 a day before costs on $302 collected, winning 62% of days" in text
    assert "its worst day lost $3,341." in text and "too few recorded days to judge yet" in text
    assert text.endswith(
        "A covered spread keeps less: its wings cost part of this, then its costs."
    )
    # Proven, in both senses
    text = p.verdict(
        [session | {"more_than_luck": True}, whole | {"more_than_luck": True}],
        sold | {"judged": True, "more_than_luck": True},
    )
    assert text.startswith("Yes, as far as an index can tell.")
    assert "more than luck would explain." in text and "they kept 16%, more than luck." in text
    assert "That is more than luck would explain." in text
    # Enough recorded days, and still it could be luck; and a straddle that lost
    text = p.verdict([session], sold | {"judged": True, "per_day": -4.0})
    assert (
        "held to the close lost $4.00 a day before costs" in text and "That could be luck." in text
    )
    # When SPY moved more than was priced
    text = p.verdict([session | {"kept": -0.2, "implied": 0.7, "actual": 0.77}], None)
    assert (
        text.startswith("No. Over 932 days")
        and "sellers paid out more than they were paid." in text
    )
    assert "straddle" not in text
    assert p.verdict([], None).startswith("Not worked out yet")


# --- over the saved history, and kept for the app ---


def saved_history(tmp_path, days: int = 30) -> list[date]:
    """Weekdays on which SPY moves about 0.5% from the open, priced at about 0.76% a day."""
    made, day = [], date(2025, 3, 3)
    while len(made) < days:
        if day.weekday() < 5:
            up = 3.5 if len(made) % 2 else -3.0
            h.save_minutes(tmp_path, "SPY", minutes(day, 700.0, 700.4, 700.0 + up))
            made.append(day)
        day += timedelta(days=1)
    index_file(tmp_path, [(d, 12.0, 16.0) for d in made])
    return made


def test_the_check_runs_over_the_history_and_is_kept_for_the_app(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from spy0dte.app import server
    from spy0dte.app.server import create_app

    made = saved_history(tmp_path)
    server._candles.clear()
    client = TestClient(create_app(tmp_path))
    assert p.load(tmp_path) is None and client.get("/api/strategies").json()["premium"] is None
    found = p.save(tmp_path)
    session, whole = found["measures"]
    assert (found["days"], found["first"], found["last"]) == (29, str(made[1]), str(made[-1]))
    assert (session["key"], session["label"], whole["key"]) == ("session", "During the day", "day")
    assert session["implied"] == pytest.approx(100 * 0.12 / math.sqrt(252), abs=0.001)
    assert (
        0 < session["kept"] < 1
        and session["more_than_luck"]
        and session["years"].keys() == {"2025"}
    )
    # No recorded day to price a real straddle from: it's left out, and said so nowhere
    assert found["straddle"] is None and found["calibration"]["ratio"] is None
    assert found["own"] is None and "straddle" not in found["verdict"]
    assert found["verdict"].startswith("Yes, as far as an index can tell. Over 29 days")
    assert p.load(tmp_path) == found
    # The Strategies page shows what was kept, without working it out
    monkeypatch.setattr(p, "summary", lambda data_dir: 1 / 0)
    assert client.get("/api/strategies").json()["premium"]["measures"][0]["days"] == 29
    report = p.format_report(found)
    assert (
        "over 29 days" in report and "During the day" in report and "kept, by year: 2025" in report
    )
    assert p.headline(found).startswith("Option sellers: Yes, as far as an index can tell.")
    # A new file from Cboe: what's kept is no longer of what there is
    index_file(tmp_path, [(d, 12.5, 16.0) for d in made])
    assert p.load(tmp_path) is None and client.get("/api/strategies").json()["premium"] is None
    monkeypatch.setattr(p, "load", lambda data_dir: 1 / 0)
    assert client.get("/api/strategies").json()["premium"] is None  # the page loads without it


def test_the_nightly_step_goes_on_when_cboe_cant_be_reached(tmp_path, monkeypatch):
    saved_history(tmp_path, days=12)

    def unreachable(data_dir, log=print):
        raise OSError("no network")

    monkeypatch.setattr(p, "fetch", unreachable)
    notes = []
    found = p.update(tmp_path, log=notes.append)
    assert notes == ["Couldn't fetch VIX1D from Cboe (OSError: no network)."]
    assert found["days"] == 11 and p.load(tmp_path) == found
    assert "Not worked out yet" in p.format_report(p.summary(tmp_path / "none"))


def test_the_bots_own_sellers_are_totalled_from_the_nightly_costs(tmp_path):
    for day, strategies in (
        (MON, {"calm-condor": {"trades": 2, "mid": 30.0, "spread": 8.0, "fees": 7.5, "net": 14.5},
               "orb": {"trades": 5, "mid": -9.0, "spread": 5.0, "fees": 6.0, "net": -20.0}}),
        (TUE, {"pin-butterfly": {"trades": 1, "mid": 60.0, "spread": 4.0, "fees": 5.0, "net": 51.0},
               "calm-condor": {"trades": 0, "mid": 0.0, "spread": 0.0, "fees": 0.0, "net": 0.0}}),
        (WED, {"orb": {"trades": 1, "mid": 4.0, "spread": 1.0, "fees": 1.2, "net": 1.8}}),
    ):  # fmt: skip
        fills = tmp_path / "paper" / "orb" / f"{day}.csv"
        fills.parent.mkdir(parents=True, exist_ok=True)
        fills.write_text("ts,symbol,side,qty,price,fees,order\n")
        costs = tmp_path / "costs" / f"{day}.json"
        costs.parent.mkdir(exist_ok=True)
        costs.write_text(json.dumps({"day": str(day), "strategies": strategies}))
    own = p.own_record(tmp_path)
    # Only the strategies that sell spreads, on the days they traded
    assert own["trades"] == 3 and own["days"] == 2 and own["strategies"] >= 8
    assert (own["mid"], own["costs"], own["net"]) == (90.0, 24.5, 65.5)
    assert p.own_record(tmp_path / "none") is None
