"""Daily history for SPY and the volatility indexes: the bigger picture a day starts from.

The live feed saves daily candles in `data/daily/<SYMBOL>.csv`, and SPY's 30-minute
regular-hours candles in `data/daily/SPY-30m.csv` (about 3 months back, then growing),
refreshed each morning. Strategies and machine learning only ever see days before the
current one, in backtests exactly as live.
"""

from __future__ import annotations

import csv
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

from spy0dte.models import ET, Bar

DAILY_DIR = "daily"
HALF_HOURS_FILE = "SPY-30m.csv"


@dataclass(frozen=True, slots=True)
class DailyBar:
    day: date
    open: float
    high: float
    low: float
    close: float
    volume: float


def load_daily(data_dir: Path, symbol: str = "SPY") -> list[DailyBar]:
    path = data_dir / DAILY_DIR / f"{symbol}.csv"
    if not path.exists():
        return []
    with open(path, newline="") as f:
        return [
            DailyBar(
                date.fromisoformat(r["date"]),
                float(r["open"]),
                float(r["high"]),
                float(r["low"]),
                float(r["close"]),
                float(r["volume"]),
            )
            for r in csv.DictReader(f)
        ]


def save_daily(data_dir: Path, symbol: str, bars: list[DailyBar]) -> None:
    """Merge `bars` into the saved history; newer data for a day replaces older."""
    merged = {b.day: b for b in load_daily(data_dir, symbol)} | {b.day: b for b in bars}
    path = data_dir / DAILY_DIR / f"{symbol}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["date", "open", "high", "low", "close", "volume"])
        for b in sorted(merged.values(), key=lambda b: b.day):
            writer.writerow([b.day.isoformat(), b.open, b.high, b.low, b.close, b.volume])


def load_half_hours(data_dir: Path) -> list[Bar]:
    path = data_dir / DAILY_DIR / HALF_HOURS_FILE
    if not path.exists():
        return []
    with open(path, newline="") as f:
        return [
            Bar(
                "SPY",
                datetime.fromisoformat(r["start"]),
                datetime.fromisoformat(r["end"]),
                float(r["open"]),
                float(r["high"]),
                float(r["low"]),
                float(r["close"]),
                float(r["volume"]),
            )
            for r in csv.DictReader(f)
        ]


def save_half_hours(data_dir: Path, bars: list[Bar]) -> None:
    """Merge SPY's 30-minute candles into the saved ones; newer data replaces older."""
    merged = {b.start: b for b in load_half_hours(data_dir)} | {b.start: b for b in bars}
    path = data_dir / DAILY_DIR / HALF_HOURS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["start", "end", "open", "high", "low", "close", "volume"])
        for b in sorted(merged.values(), key=lambda b: b.start):
            writer.writerow(
                [b.start.isoformat(), b.end.isoformat(), b.open, b.high, b.low, b.close, b.volume]
            )


def _candles(bars: list[Bar], minutes: int) -> list[Bar]:
    """A day's minutes as regular-hours candles of `minutes` each."""
    groups: dict[datetime, list[Bar]] = defaultdict(list)
    for b in sorted(bars, key=lambda b: b.start):
        local = b.start.astimezone(ET)
        if time(9, 30) <= local.time() < time(16, 0):
            m = (local.hour * 60 + local.minute - 570) // minutes * minutes + 570
            groups[local.replace(hour=m // 60, minute=m % 60, second=0, microsecond=0)].append(b)
    return [Bar("SPY", start, start + timedelta(minutes=minutes), g[0].open, max(b.high for b in g),
                min(b.low for b in g), g[-1].close, sum(b.volume for b in g))
            for start, g in sorted(groups.items())]  # fmt: skip


class DailyHistory:
    """SPY's past days, never including the day being traded."""

    def __init__(self, bars: list[DailyBar] = (), half_hours: list[Bar] = ()) -> None:
        self._bars = sorted(bars, key=lambda b: b.day)
        self._set_half_hours(half_hours)
        self._minutes_of: Callable[[date], list[Bar]] | None = None
        self._past: dict[tuple[date, int], list[Bar]] = {}

    def set_minutes(self, minutes_of: Callable[[date], list[Bar]]) -> None:
        """Where a past day's SPY minutes come from (the minute history), for `past_candles`."""
        self._minutes_of, self._past = minutes_of, {}

    def past_candles(self, day: date, minutes: int = 5, count: int = 400) -> list[Bar]:
        """The last `count` regular-hours candles of `minutes` each from the trading days
        before `day` (never `day` itself), oldest first; none without a minute source. A
        strategy counting on through the days, as a chart does, starts each morning from them."""
        if self._minutes_of is None:
            return []
        out: list[Bar] = []
        d = day
        for _ in range(40):  # calendar days: enough for 1,500 5-minute candles
            if len(out) >= count:
                break
            d -= timedelta(days=1)
            if (d, minutes) not in self._past:
                try:
                    bars = self._minutes_of(d) or []
                except Exception:  # noqa: BLE001 - a day it can't read is a day without
                    bars = []
                self._past[(d, minutes)] = _candles(bars, minutes)
            out = self._past[(d, minutes)] + out
        return out[-count:]

    def _set_half_hours(self, half_hours: list[Bar]) -> None:
        # Each day's open, and its close at the end of each half hour.
        self._opens: dict[date, float] = {}
        self._closes: dict[date, dict[time, float]] = defaultdict(dict)
        self._first_hour: dict[date, tuple[float, float]] = {}  # the first hour's high, low
        for b in sorted(half_hours, key=lambda b: b.start):
            local = b.start.astimezone(ET)
            if local.time() == time(9, 30):
                self._opens[local.date()] = b.open
            self._closes[local.date()][(local + timedelta(minutes=30)).time()] = b.close
            if local.time() in (time(9, 30), time(10, 0)):
                high, low = self._first_hour.get(local.date(), (b.high, b.low))
                self._first_hour[local.date()] = (max(high, b.high), min(low, b.low))

    def noise(self, day: date, at: time, days: int = 14) -> float | None:
        """How far SPY typically was from its open at time `at` over the last `days` days
        before `day`: the average of |close / open - 1|. None without that many days."""
        moves = []
        for d in sorted((d for d in self._opens if d < day), reverse=True):
            close = self._closes[d].get(at)
            if close is not None:
                moves.append(abs(close / self._opens[d] - 1))
            if len(moves) == days:
                return sum(moves) / days
        return None

    def first_hour_range(self, day: date, days: int = 14) -> float | None:
        """SPY's average first-hour range (high minus low, 9:30-10:30) over the last `days`
        days before `day`. None without that many days."""
        earlier = sorted((d for d in self._first_hour if d < day), reverse=True)[:days]
        if len(earlier) < days:
            return None
        return sum(self._first_hour[d][0] - self._first_hour[d][1] for d in earlier) / days

    def half_hour_closes(self, day: date, count: int) -> list[float]:
        """The last `count` 30-minute closes before `day`, oldest first (for a higher time
        frame's averages, ready from the open)."""
        closes = []
        for d in sorted((d for d in self._closes if d < day), reverse=True):
            closes = [self._closes[d][t] for t in sorted(self._closes[d])] + closes
            if len(closes) >= count:
                break
        return closes[-count:]

    def before(self, day: date, count: int | None = None) -> list[DailyBar]:
        """The last `count` days before `day` (all of them if `count` is None), oldest first."""
        earlier = [b for b in self._bars if b.day < day]
        return earlier if count is None else earlier[-count:]

    def previous(self, day: date) -> DailyBar | None:
        earlier = self.before(day, 1)
        return earlier[0] if earlier else None


def minutes_from(data_dir: Path) -> Callable[[date], list[Bar]]:
    """A past day's SPY minutes from the data folder (history.spy_minutes: Alpaca's, tastytrade's
    or the bot's own recording), for `DailyHistory.set_minutes`."""

    def minutes(day: date) -> list[Bar]:
        from spy0dte import history

        return history.spy_minutes(data_dir, day)[1]

    return minutes


def daily_history(data_dir: Path) -> DailyHistory:
    """The saved daily history and half hours, with the past days' minutes behind it."""
    found = DailyHistory(load_daily(data_dir), load_half_hours(data_dir))
    found.set_minutes(minutes_from(data_dir))
    return found


class LiveDailyHistory(DailyHistory):
    """A history that picks up the file again after the live feed refreshes it."""

    def __init__(self, data_dir: Path) -> None:
        super().__init__(load_daily(data_dir))
        self._path = data_dir / DAILY_DIR / "SPY.csv"
        self._data_dir = data_dir
        self._set_half_hours(load_half_hours(data_dir))
        self.set_minutes(minutes_from(data_dir))
        self._mtime = self._path.stat().st_mtime if self._path.exists() else 0.0
        self._checked = datetime.min

    def refresh(self, now: datetime) -> None:
        if now.replace(tzinfo=None) - self._checked < timedelta(seconds=30):
            return
        self._checked = now.replace(tzinfo=None)
        if self._path.exists() and self._path.stat().st_mtime != self._mtime:
            self._mtime = self._path.stat().st_mtime
            self._bars = sorted(load_daily(self._data_dir), key=lambda b: b.day)
            self._set_half_hours(load_half_hours(self._data_dir))
