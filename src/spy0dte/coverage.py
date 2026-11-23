"""Check a recorded day's data is complete, so gaps get noticed the same day, not weeks later.

Shown by `uv run spy0dte-daily status`, and in the paper trader's end-of-day notification
when something is missing.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path

from spy0dte.models import ET, parse_option_symbol

INDEXES = ("VIX", "VIX1D", "VIX9D")


@dataclass(slots=True)
class Coverage:
    quotes: int = 0
    first_spy: datetime | None = None
    last_spy: datetime | None = None
    options: set[str] = field(default_factory=set)
    indexes: set[str] = field(default_factory=set)
    bars: int = 0
    option_stats: int = 0
    premarket: int = 0
    headlines: int = 0
    flow: int = 0  # 5-second order-flow rows
    market: int = 0  # option-market summaries (put/call volume, IV)
    context: int = 0  # related markets' 1-minute candles

    def summary(self) -> str:
        if not self.quotes:
            return "nothing recorded"
        span = f"{self.first_spy:%H:%M}-{self.last_spy:%H:%M}" if self.first_spy else "no SPY"
        return (
            f"SPY {span}, {self.quotes:,} quotes ({len(self.options)} options, "
            f"{len(self.indexes)} indexes), {self.bars:,} bars, {self.option_stats:,} option "
            f"snapshots, {self.premarket} pre-market minutes, {self.headlines} headlines"
            + (f", {self.flow:,} order-flow rows" if self.flow else "")
            + (f", {self.context:,} related-market candles" if self.context else "")
        )

    def problems(self, close: time = time(16, 0)) -> list[str]:
        """What's missing from a full day, for a day that has finished."""
        found = []
        if self.first_spy is None:
            return ["no SPY quotes"]
        if self.first_spy.time() > time(9, 31):
            found.append(f"quotes start at {self.first_spy:%H:%M}, after the open")
        closed = datetime.combine(self.last_spy.date(), close, tzinfo=ET)
        if closed - self.last_spy > timedelta(minutes=5):
            found.append(f"quotes stop at {self.last_spy:%H:%M}, before the close")
        if not self.options:
            found.append("no option quotes")
        missing = [i for i in INDEXES if i not in self.indexes]
        if missing:
            found.append(f"no {', '.join(missing)} levels")
        if not self.option_stats:
            found.append("no option Greeks")
        if not self.headlines:
            found.append("no headlines")
        return found


def _count(path: Path) -> int:
    if not path.exists():
        return 0
    with open(path, newline="") as f:
        return max(sum(1 for _ in f) - 1, 0)


def day_coverage(data_dir: Path, day: date) -> Coverage:
    c = Coverage()
    path = data_dir / "quotes" / f"{day}.csv"
    if path.exists():
        with open(path, newline="") as f:
            for row in csv.DictReader(f):
                c.quotes += 1
                symbol = row["symbol"]
                if symbol == "SPY":
                    ts = datetime.fromisoformat(row["ts"]).astimezone(ET)
                    c.first_spy = c.first_spy or ts
                    c.last_spy = ts
                elif symbol in INDEXES:
                    c.indexes.add(symbol)
                elif parse_option_symbol(symbol):
                    c.options.add(symbol)
    c.bars = _count(data_dir / "bars" / f"{day}.csv")
    c.option_stats = _count(data_dir / "options" / f"{day}.csv")
    c.premarket = _count(data_dir / "premarket" / f"{day}.csv")
    c.headlines = _count(data_dir / "headlines" / f"{day}.csv")
    c.flow = _count(data_dir / "flow" / f"{day}.csv")
    c.market = _count(data_dir / "underlying" / f"{day}.csv")
    c.context = _count(data_dir / "context" / f"{day}.csv")
    return c
