"""The switching account (switching.py, docs/SWITCHING.md): the month's ten chosen from the days
before it only, a day counted from the paper fills with quiet days sat out, and the one
judgment."""

import json
from datetime import date, datetime, time, timedelta

import pytest
from fastapi.testclient import TestClient

from spy0dte import big_days, day_kinds, holidays, picker, real_prices
from spy0dte import switching as sw
from spy0dte.app.server import create_app
from spy0dte.models import ET, Fill, Side
from spy0dte.paper import FillLog

NAMES = [f"s{k:02d}" for k in range(30)]
CALL = "SPY270104C00730000"


def _at(day: date, hour: int = 17, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=ET)


def _trade(data, name: str, day: date, hour: int, minute: int, made: float) -> None:
    """A paper trade of one contract, `made` dollars after fees, held five minutes."""
    log, opened = FillLog(data / "paper" / name), _at(day, hour, minute)
    log.save(Fill(f"{name}-{opened}-b", CALL, Side.BUY, 1, 2.0, 0.0, opened))
    log.save(Fill(f"{name}-{opened}-s", CALL, Side.SELL, 1, 2.0 + made / 100, 0.0,
                  opened + timedelta(minutes=5)))  # fmt: skip


def _flag(data, day: date, flag: str, at: time = time(9, 47)) -> None:
    path = big_days.flag_path(data, day)
    path.parent.mkdir(parents=True, exist_ok=True)
    made = {"day": str(day), "flag": flag, "made_at": datetime.combine(day, at, ET).isoformat()}
    path.write_text(json.dumps(made))


@pytest.fixture
def years(tmp_path, monkeypatch):
    """150 replayed days to December 31, 2026: strategy sNN makes NN dollars a day on them."""
    days = [holidays.previous_trading_day(sw.SINCE)]
    while len(days) < 150:
        days.insert(0, holidays.previous_trading_day(days[0]))
    replays = {d: {"day": str(d), "names": NAMES,
                   "trades": [[k, 5, 9, float(k)] for k in range(30)]} for d in days}  # fmt: skip
    monkeypatch.setattr(real_prices, "days_to_replay", lambda data_dir, since: sorted(replays))
    monkeypatch.setattr(real_prices, "replayable", lambda data_dir: NAMES)
    monkeypatch.setattr(day_kinds, "kept", lambda data_dir, day: replays[day])
    picker.save_trading(tmp_path, days[-1], [*NAMES, "reads-more-than-candles"])
    return replays


def test_the_first_day_of_a_month():
    assert sw.first_day("2027-01") == sw.SINCE == date(2027, 1, 4)  # after New Year's weekend
    assert sw.first_day("2027-02") == date(2027, 2, 1)
    assert holidays.trading_days_from(sw.SINCE, sw.JUDGE_DAYS)[-1].year == 2028


def test_the_months_ten_made_the_most_and_a_tie_goes_by_name():
    days = [{"names": ["b", "a", "c", "gone"],
             "trades": [[0, 1, 2, 5.0], [1, 1, 2, 5.0], [2, 1, 2, -3.0], [3, 1, 2, 99.0]]},
            {"names": ["c"], "trades": [[0, 1, 2, 9.0]]}]  # fmt: skip
    # Not on the list: left out. No trade ("idle"): it can't be chosen.
    assert sw.ranked(days, ["a", "b", "c", "idle"]) == [("c", 6.0), ("a", 5.0), ("b", 5.0)]


def test_a_month_is_chosen_from_the_days_before_it_only(tmp_path, years):
    choice, trouble = sw.choose(tmp_path, "2027-01", _at(date(2026, 12, 31)))
    assert trouble == "" and choice["names"] == [f"s{k}" for k in range(29, 19, -1)]
    assert choice["through"] == "2026-12-31" and choice["past"]["s29"] == 29.0 * sw.MEMORY
    assert choice["list"] == NAMES  # those that can be replayed and that the paper trader started
    # Chosen late, with the month's own days in: the same ten, from the same days
    later = date(2027, 1, 4)
    years[later] = {"day": str(later), "names": NAMES, "trades": [[0, 5, 9, 1e6]]}
    late, _ = sw.choose(tmp_path, "2027-01", _at(date(2027, 1, 5)))
    assert {k: v for k, v in late.items() if k != "made"} == {
        k: v for k, v in choice.items() if k != "made"
    }


def test_a_month_waits_for_a_day_not_replayed_yet(tmp_path, years):
    last = date(2026, 12, 31)
    whole, years[last] = years[last], None
    assert sw.choose(tmp_path, "2027-01", _at(last)) == (
        None, "2027-01 waits for the replay of 2026-12-31")  # fmt: skip
    found, troubles = sw.record(tmp_path, _at(sw.SINCE))
    assert found["choices"] == {} and found["days"] == [] and len(troubles) == 1  # its days too
    years[last] = whole
    found, troubles = sw.record(tmp_path, _at(last))
    assert list(found["choices"]) == ["2027-01"] and not troubles
    years[last] = {"day": str(last), "none": True}  # one that can't be replayed is passed over
    assert sw.choose(tmp_path, "2027-01", _at(last))[0]["through"] == "2026-12-30"


def test_a_day_is_counted_from_the_paper_fills(tmp_path):
    choice = {"names": NAMES[:10], "list": NAMES}
    day = sw.SINCE
    picker.save_trading(tmp_path, day, NAMES)
    _trade(tmp_path, "s00", day, 9, 40, 30.0)  # before the flag
    _trade(tmp_path, "s00", day, 10, 30, -90.0)
    _trade(tmp_path, "s20", day, 11, 0, 120.0)  # on the list, not one of the ten
    _trade(tmp_path, "other", day, 11, 0, 999.0)  # not on the list
    usual = sw.booked(tmp_path, day, choice)
    assert usual["switching"] == usual["switching_all"] == -60.0 and usual["quiet_from"] is None
    assert usual["average"] == usual["average_all"] == 20.0  # ten times 60 / 30
    _flag(tmp_path, day, "big")
    assert sw.booked(tmp_path, day, choice) == usual
    _flag(tmp_path, day, "quiet")  # both sides open nothing from 9:47
    quiet = sw.booked(tmp_path, day, choice)
    assert quiet["switching"] == 30.0 and quiet["average"] == 10.0 and quiet["trades"] == 1
    assert quiet["switching_all"] == -60.0 and quiet["average_all"] == 20.0
    assert quiet["by"]["s00"] == 30.0 and sum(quiet["by"].values()) == 30.0


def test_a_day_most_strategies_didnt_start_is_left_out_for_both(tmp_path):
    choice = {"names": NAMES[:10], "list": NAMES}
    assert "started 0 of the 30" in sw.booked(tmp_path, sw.SINCE, choice)["left_out"]
    picker.save_trading(tmp_path, sw.SINCE, NAMES[:26])
    assert "left_out" in sw.booked(tmp_path, sw.SINCE, choice)
    picker.save_trading(tmp_path, sw.SINCE, NAMES[3:])  # nine in ten: the missing count as zero
    assert sw.booked(tmp_path, sw.SINCE, choice)["switching"] == 0.0


def test_the_record_books_a_day_once_and_never_changes_a_choice(tmp_path, years):
    said, troubles = sw.evening(tmp_path, now=_at(date(2026, 12, 30)))
    assert said == "The switching account starts January 4, 2027." and not troubles
    said, _ = sw.evening(tmp_path, now=_at(date(2026, 12, 31)))
    assert said == "The switching account: s29, s28, s27 and 7 more for January; no day booked yet."
    first, second = sw.SINCE, date(2027, 1, 5)
    for day in (first, second):
        picker.save_trading(tmp_path, day, NAMES)
    _trade(tmp_path, "s29", first, 10, 0, 50.0)
    sw.evening(tmp_path, now=_at(first, 12))  # the session isn't over
    assert sw.load(tmp_path)["days"] == []
    said, _ = sw.evening(tmp_path, now=_at(first))
    assert "+$50 over 1 day, against +$17 for 10 average strategies" in said
    before = sw.load(tmp_path)
    _trade(tmp_path, "s29", first, 11, 0, 50.0)  # what comes later changes nothing booked
    for k in range(30):
        next(iter(years.values()))["trades"][k][3] = -1e6 * k
    sw.evening(tmp_path, now=_at(date(2027, 1, 6)))  # an evening missed is caught up
    after = sw.load(tmp_path)
    assert after["choices"] == before["choices"] and after["days"][0] == before["days"][0]
    assert [d["day"] for d in after["days"]] == ["2027-01-04", "2027-01-05"]
    assert [d["day"] for d in after["left_out"]] == ["2027-01-06"]  # never started that day
    assert after["totals"]["months"][0]["days"] == 2


def _days(n: int, mine, average) -> list[dict]:
    """`n` days counted from the first, 20 to a month, at `mine(i)` and `average(i)`."""
    out = []
    for i in range(n):
        a, b = float(mine(i)), float(average(i))
        out.append({"day": str(sw.SINCE + timedelta(days=i)), "month": f"m{i // 20}",
                    "quiet_from": None, "switching": a, "average": b, "switching_all": -a,
                    "average_all": b, "by": {}})  # fmt: skip
    return out


def test_the_one_judgment_takes_each_version_by_itself():
    wave = [30.0, -20.0]
    v = sw.judge(_days(520, lambda i: 40 + wave[i % 2], lambda i: 5.0), date(2028, 12, 27))
    assert v["days"] == 500  # on the first 500 only
    sat, every = v["versions"]["quiet days sat out"], v["versions"]["every day"]
    assert sat["verdict"] == "it works" and sat["account"]["per_day"] == 45.0
    assert sat["gap"]["low"] > 0 and every["verdict"] == "no better than not switching"
    words = sw.verdict_words(v)
    assert "Quiet days sat out: it works (+$45 a day, +$40 against 10 average" in words
    assert "Every day: no better than not switching (−$45 a day" in words

    def verdict(mine, average):
        return sw.judge(_days(500, mine, average), date(2029, 1, 2))["versions"][
            "quiet days sat out"
        ]["verdict"]

    ahead = "switching helps, but it doesn't pay"
    assert verdict(lambda i: -10 + wave[i % 2], lambda i: -50.0) == ahead
    assert verdict(lambda i: 1 + 900 * (-1) ** i, lambda i: 0.0) == "unclear"
    # Made in one half only: not enough, however far beyond luck in all
    assert verdict(lambda i: (90 if i < 250 else -1) + wave[i % 2] / 10, lambda i: 0.0) == "unclear"


def test_days_that_hang_together_by_month_widen_the_range():
    loose = sw.reading(_days(200, lambda i: 10 * (-1) ** i, lambda i: 0), lambda d: d["switching"])
    tight = sw.reading(_days(200, lambda i: 10 * (-1) ** (i // 20), lambda i: 0),
                       lambda d: d["switching"])  # fmt: skip
    assert tight["high"] > 3 * loose["high"]  # the same swings, but a month at a time


def test_its_judged_once_and_the_owner_told_once(tmp_path, years):
    told, now = [], _at(date(2028, 12, 29))
    sw.evening(tmp_path, now=_at(date(2026, 12, 31)))
    kept = sw.load(tmp_path)
    kept["days"] = _days(499, lambda i: 1.0 + i % 2, lambda i: 0.0)
    assert not sw.due(kept["days"], now.date()) and sw.due(kept["days"], sw.JUDGE_BY)
    assert not sw.due(kept["days"][:249], sw.JUDGE_BY)  # too few even then
    kept["days"] = _days(500, lambda i: 1.0 + i % 2, lambda i: 0.0)
    for d in kept["days"]:
        d["month"] = "2027-01"
        d["by"] = dict.fromkeys(kept["choices"]["2027-01"]["names"], 0.0)
    for i, d in enumerate(kept["days"][250:]):
        d["month"] = ["2027-02", "2027-03"][i % 2]
    (tmp_path / sw.FILE).write_text(json.dumps(kept))
    early = _at(date(2026, 12, 31), 18)  # nothing new to book: only the judgment is due
    said, _ = sw.evening(tmp_path, lambda *a: told.append(a), early)
    assert [title for title, _ in told] == [sw.TITLE] and told[0][1] == said
    again, _ = sw.evening(tmp_path, lambda *a: told.append(a), early)
    assert again == said and len(told) == 1


def test_a_damaged_record_is_never_begun_again(tmp_path):
    (tmp_path / sw.FILE).parent.mkdir(parents=True)
    (tmp_path / sw.FILE).write_text("{half")
    with pytest.raises(ValueError):
        sw.evening(tmp_path, now=_at(sw.SINCE))
    assert (tmp_path / sw.FILE).read_text() == "{half"
    page = TestClient(create_app(tmp_path)).get("/api/strategies")
    assert page.status_code == 200 and page.json()["switching"] is None  # the page still opens


def test_the_app_shows_the_record(tmp_path, years):
    client = TestClient(create_app(tmp_path))
    assert client.get("/api/strategies").json()["switching"] is None  # before the first evening
    sw.evening(tmp_path, now=_at(date(2026, 12, 31)))
    found = client.get("/api/strategies").json()["switching"]
    assert found["since"] == "2027-01-04" and found["judge"]["days"] == 500
    assert list(found["totals"]["months"][0]["by"])[0] == "s29" and found["left_out"] == 0
    assert "choices" not in found  # the days themselves stay out of the page
