"""Sudden sharp moves in SPY during the day, and the news that might explain them.

While paper trading, every SPY candle goes through a `MoveWatcher`. When SPY moves at
least 0.25% within 5 minutes, the bot fetches fresh headlines right away, lists possible
reasons (market headlines published around the move, and any scheduled economic release
near it), logs them, sends a notification, and saves the move in `data/moves/`. It looks
again 5 minutes later, since free news feeds lag. The shock strategies (shocks.py) trade
on the same idea: moves with news tend to continue, moves without tend to reverse.

    uv run spy0dte-moves                 # sharp moves on recorded days, with possible reasons
    uv run spy0dte-moves --day 2026-09-28

Headlines only suggest reasons; a move with no matching headline may still have had one
the feeds didn't carry, or none at all (big orders, options hedging, a chart level).
"""

from __future__ import annotations

import argparse
import csv
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from spy0dte.headlines import Headline
from spy0dte.models import ET, Bar
from spy0dte.news import EconomicEvent, format_time

MOVES_DIR = "moves"
LOOK_BACK = timedelta(minutes=15)  # news this long before a move can explain it


@dataclass(frozen=True, slots=True)
class SharpMove:
    start: datetime
    end: datetime
    from_price: float
    to_price: float

    @property
    def change(self) -> float:
        return self.to_price - self.from_price

    @property
    def pct(self) -> float:
        return self.change / self.from_price * 100

    def describe(self) -> str:
        verb = "jumped" if self.change > 0 else "dropped"
        minutes = max(1, round((self.end - self.start).total_seconds() / 60))
        return (
            f"SPY {verb} ${abs(self.change):.2f} ({self.pct:+.2f}%) in {minutes} min, "
            f"to {self.to_price:.2f} at {format_time(self.end.astimezone(ET))}"
        )


class MoveWatcher:
    """Spots moves of at least `min_pct` within `window`, at most one per `cooldown`."""

    def __init__(
        self,
        min_pct: float = 0.25,
        window: timedelta = timedelta(minutes=5),
        cooldown: timedelta = timedelta(minutes=15),
    ) -> None:
        self.min_pct, self.window, self.cooldown = min_pct, window, cooldown
        self._recent: deque[tuple[datetime, float]] = deque()
        self._last_move: datetime | None = None

    def update(self, bar: Bar) -> SharpMove | None:
        now, price = bar.end, bar.close
        self._recent.append((now, price))
        while self._recent and self._recent[0][0] < now - self.window:
            self._recent.popleft()
        if self._last_move is not None and now - self._last_move < self.cooldown:
            return None
        # The biggest move from any price in the window to now.
        start, first = max(self._recent, key=lambda tp: abs(price - tp[1]))
        if abs(price - first) / first * 100 < self.min_pct:
            return None
        self._last_move = now
        self._recent.clear()
        self._recent.append((now, price))
        return SharpMove(start, now, first, price)


def possible_reasons(
    move: SharpMove,
    headlines: Iterable[Headline],
    events: Iterable[EconomicEvent],
    known_by: datetime,
    top: int = 3,
) -> list[str]:
    """Scheduled releases near the move, and market headlines published from 15 minutes
    before it that the bot had seen by `known_by`, newest first."""
    reasons = [
        f"{e.describe()} (scheduled)"
        for e in events
        if e.impact != "low" and move.start - LOOK_BACK <= e.when <= move.end + timedelta(minutes=2)
    ]
    matching = [
        h
        for h in headlines
        if h.market and h.seen <= known_by and h.published >= move.start - LOOK_BACK
    ]
    matching.sort(key=lambda h: h.published, reverse=True)
    reasons += [f"{format_time(h.published.astimezone(ET))}  {h.title}" for h in matching[:top]]
    return reasons


def save_move(data_dir: Path, move: SharpMove, reasons: list[str], note: str = "") -> None:
    path = data_dir / MOVES_DIR / f"{move.end.astimezone(ET).date()}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = not path.exists()
    with open(path, "a", newline="") as f:
        writer = csv.writer(f)
        if fresh:
            writer.writerow(["start", "end", "from", "to", "pct", "note", "reasons"])
        writer.writerow(
            [
                move.start.isoformat(),
                move.end.isoformat(),
                move.from_price,
                move.to_price,
                round(move.pct, 3),
                note,
                " | ".join(reasons),
            ]
        )


def moves_in(bars: Iterable[Bar], watcher: MoveWatcher | None = None) -> list[SharpMove]:
    """Every sharp move in a day's recorded bars."""
    watcher = watcher or MoveWatcher()
    return [m for b in bars if b.symbol == "SPY" and (m := watcher.update(b))]


def main() -> None:
    from spy0dte.backtest import load_bars_csv, recorded_days
    from spy0dte.headlines import load_headlines
    from spy0dte.news import load_events

    parser = argparse.ArgumentParser(description="Sharp moves in SPY, and possible reasons.")
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--day", type=date.fromisoformat, help="one day, e.g. 2026-09-28")
    parser.add_argument("--min-pct", type=float, default=0.25, help="size of a sharp move, %%")
    args = parser.parse_args()
    days = [args.day] if args.day else recorded_days(args.data)
    headlines = load_headlines(args.data)
    events = load_events(args.data)
    found = 0
    for day in days:
        path = args.data / "bars" / f"{day}.csv"
        if not path.exists():
            continue
        for move in moves_in(load_bars_csv(path), MoveWatcher(args.min_pct)):
            found += 1
            print(move.describe())
            # Looking back, allow headlines the bot saw up to 10 minutes after the move.
            reasons = possible_reasons(move, headlines, events, move.end + timedelta(minutes=10))
            for reason in reasons or ["no matching headline or scheduled news found"]:
                print(f"    {reason}")
    if not found:
        print(f"No moves of {args.min_pct}% within 5 minutes on the recorded days.")


if __name__ == "__main__":
    main()
