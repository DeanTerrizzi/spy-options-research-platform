"""SPY's night: its trading from the last close to the open, kept each evening (2026-11-30, the
owner: "we gotta definitely have to start focusing on adapting with the market change and the
extended trading hours"; docs/EXTENDED-HOURS.md).

From Sunday 2026-12-06 at 9 PM ET, Nasdaq and NYSE Arca (where SPY trades) trade US stocks 23
hours a day, five days a week, pausing 8 to 9 PM. The minute history keeps only 9:00 to 4:15 of
each day (`history.KEEP_FROM`), so SPY's night would go unkept.

This keeps, for each trading day, SPY's and QQQ's 1-minute candles from the last session's close
(`holidays.last_close`: 1 PM after a half day) to 9:30, in data/overnight/DAY.csv. They come from
Alpaca's feed of every exchange's trades. Each night is split into its `PARTS`:
- after hours, from the close to 8 PM;
- the night, 8 PM to 4 AM (new from 12/6);
- before the open, 4 to 9:30.

A day is kept once its fetch is done. Alpaca keeps history, so a missed evening is caught up later
(`REACH`). From `NIGHTS_FROM`, a night without SPY trades is said as a problem: it would mean the
new session isn't there, or Alpaca doesn't carry it. It only records.

    uv run python -m spy0dte.overnight_session --day 2026-11-30   # keep one day, and say it
"""

from __future__ import annotations

import argparse
import csv
from datetime import date, datetime, time, timedelta
from pathlib import Path

from spy0dte.models import ET

FOLDER = "overnight"
MORNING = "morning"  # the morning's fetch, for the app before the evening keeps the day whole
DELAY = 16  # minutes: Alpaca's free plan gives every exchange's trades 15 minutes late
SYMBOLS = ("SPY", "QQQ")
OPEN = time(9, 30)
PARTS = (("after hours", time(16), time(20)), ("night", time(20), time(4)),
         ("before the open", time(4), OPEN))  # fmt: skip
NIGHTS_FROM = date(2026, 12, 7)  # the first trading day after 23-hour trading begins (12/6 9 PM)
REACH = 10  # trading days back a missed evening is caught up
HEADER = ["symbol", "start", "open", "high", "low", "close", "volume"]


def span(day: date) -> tuple[datetime, datetime]:
    """What leads into `day`: from the last session's close to 9:30 on `day`."""
    from spy0dte.holidays import last_close

    return last_close(day), datetime.combine(day, OPEN, tzinfo=ET)


def over(day: date, now: datetime) -> bool:
    """Whether `day`'s night has ended and Alpaca has all of it."""
    return now >= span(day)[1] + timedelta(minutes=DELAY)


def path_of(data_dir: Path, day: date) -> Path:
    return data_dir / FOLDER / f"{day}.csv"


def part_of(moment: datetime) -> str:
    """Which part of the night a candle starting at `moment` falls in."""
    t = moment.astimezone(ET).time()
    if time(4) <= t < OPEN:
        return "before the open"
    if time(16) > t >= OPEN:  # a half day's afternoon, 1 to 4 PM: after its close
        return "after hours"
    return "after hours" if time(16) <= t < time(20) else "night"


def parts(rows: list[list], symbol: str = "SPY") -> dict[str, int]:
    """How many of `symbol`'s minutes fell in each part of the night."""
    found = {name: 0 for name, _, _ in PARTS}
    for row in rows:
        if row[0] == symbol:
            found[part_of(datetime.fromisoformat(row[1]))] += 1
    return found


def fetch(day: date, keys: tuple[str, str], get=None, until: datetime | None = None) -> list[list]:
    """Every symbol's minutes over `day`'s span (to `until`, if sooner), as rows for the file."""
    from spy0dte import history

    start, end = span(day)
    end = min(end, until) if until else end
    rows = []
    for symbol in SYMBOLS:
        pages = history.alpaca_pages(symbol, start, end, keys, **({"get": get} if get else {}))
        for page in pages:
            for b in page:
                if start <= b.start < end:
                    rows.append([symbol, b.start.isoformat(), b.open, b.high, b.low, b.close,
                                 b.volume])  # fmt: skip
    return rows


def save(data_dir: Path, day: date, rows: list[list], path: Path | None = None) -> Path:
    path = path or path_of(data_dir, day)
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_suffix(".tmp")
    with scratch.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(HEADER)
        writer.writerows(rows)
    scratch.replace(path)
    return path


def load(data_dir: Path, day: date) -> list[list]:
    path = path_of(data_dir, day)
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.reader(f))[1:]


def words(day: date, rows: list[list]) -> str:
    found = parts(rows)
    said = ", ".join(f"{n} {name}" for name, n in found.items())
    return f"{day:%a %m/%d}: SPY {said} minutes"


def keep(data_dir: Path, today: date, said=None, keys=None, get=None,
         now: datetime | None = None) -> str:  # fmt: skip
    """The evening step: each trading day up to `today` within `REACH` not yet kept, fetched and
    saved; what was kept, in words. A night not over by `now` waits (a run by hand after midnight
    must not keep the half of it there is). With `said` (the run's step), a missing key or a night
    without SPY trades from `NIGHTS_FROM` is said as a problem."""
    from spy0dte import history, holidays

    now = now or datetime.combine(today, time(16, 5), tzinfo=ET)  # an ordinary evening

    keys = keys or history.alpaca_keys()
    if keys is None:
        if said is not None:
            said.problem("no Alpaca keys: SPY's night isn't kept")
        return "no Alpaca keys"
    days, d = [], today if holidays.is_trading_day(today) else holidays.previous_trading_day(today)
    for _ in range(REACH):
        if not path_of(data_dir, d).exists() and over(d, now):
            days.append(d)
        d = holidays.previous_trading_day(d)
    kept, quiet = [], []
    for day in sorted(days):
        rows = fetch(day, keys, get)
        if not any(r[0] == "SPY" for r in rows):
            continue  # nothing yet (Alpaca's latest minutes come later): tried again tomorrow
        save(data_dir, day, rows)
        kept.append(words(day, rows))
        if day >= NIGHTS_FROM and parts(rows)["night"] == 0:
            quiet.append(f"{day:%m/%d}")
    if quiet and said is not None:
        said.problem(f"no SPY trades between 8 PM and 4 AM before {', '.join(quiet)}: is 23-hour "
                     "trading on, and does Alpaca carry it?")  # fmt: skip
    return "; ".join(kept) if kept else "nothing new to keep"


def morning(data_dir: Path, now: datetime | None = None, keys=None, get=None) -> str:
    """The night so far, fetched before the bot starts, for the app's Today page: the trading
    day's span to `DELAY` minutes ago, into data/overnight/morning/DAY.csv. The evening keeps the
    whole day apart (`keep`), so this never stands in for it."""
    from spy0dte import history, holidays

    now = (now or datetime.now(ET)).astimezone(ET)
    if not holidays.is_trading_day(now.date()):
        return "not a trading day"
    keys = keys or history.alpaca_keys()
    if keys is None:
        return "no Alpaca keys"
    rows = fetch(now.date(), keys, get, until=now - timedelta(minutes=DELAY))
    if not any(r[0] == "SPY" for r in rows):
        return "nothing yet"
    save(data_dir, now.date(), rows, data_dir / FOLDER / MORNING / f"{now.date()}.csv")
    return words(now.date(), rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="SPY's night, from the last close to the open")
    parser.add_argument("--day", type=date.fromisoformat, help="keep this trading day's night")
    parser.add_argument("--morning", action="store_true", help="the night so far, for the app")
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    from spy0dte import history

    if args.morning:
        print(morning(args.data))
        return
    keys = history.alpaca_keys()
    if keys is None:
        raise SystemExit("No Alpaca keys: uv run spy0dte-history --alpaca-keys")
    day = args.day or datetime.now(ET).date()
    rows = fetch(day, keys)
    save(args.data, day, rows)
    print(words(day, rows))


if __name__ == "__main__":
    main()
