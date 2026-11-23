"""Related markets and SPY's order flow, as strategies see them (`ctx.markets`).

The recorder saves both from the open (recorder.py):
- related markets (`data/context/`): 1-minute candles of QQQ (big tech), IWM (smaller
  companies), DIA, RSP (the S&P 500 with every company weighted equally, so it shows how
  broad a move is), TLT (long-term Treasury bonds), HYG (riskier corporate bonds), the
  XLK and XLF sectors (tech, banks), SMH (chipmakers), GLD (gold), and UUP (the dollar);
- order flow (`data/flow/`): SPY's volume every 5 seconds, split into what traded at the
  ask (buyers in a hurry) and at the bid (sellers in a hurry), estimated from the feed's
  trade updates.

Each candle, and each 5 seconds of flow, is usable a minute after it ends, in backtests
exactly as by the live bot: the recorder rewrites the related-markets file every 10
seconds and adds flow about 10 seconds after each 5 seconds end, and the live bot reads
both every 30 seconds.
"""

from __future__ import annotations

import bisect
import csv
from collections.abc import Iterable
from datetime import date, datetime, time, timedelta
from itertools import accumulate
from pathlib import Path

from spy0dte.models import ET, Bar

CONTEXT_DIR, FLOW_DIR = "context", "flow"
MARKETS_DELAY = timedelta(minutes=1)
FLOW_SECONDS = timedelta(seconds=5)
# The opening auction's volume arrives as one lump at 9:30, neither buying nor selling
# pressure in the usual sense: flow counts from the minute after.
FLOW_FROM = time(9, 31)


class Markets:
    """Related markets' candles and SPY's order flow over time; every question takes
    `now` and answers with what the bot knew then, for the New York day `now` falls on."""

    def __init__(self) -> None:
        self._bars: dict[tuple[str, date], dict[datetime, Bar]] = {}
        self._flow: dict[date, dict[datetime, list[float]]] = {}
        self._bar_index: dict[tuple[str, date], tuple[list[datetime], list[Bar]]] = {}
        self._flow_index: dict[date, tuple[list[datetime], list[datetime], list, list]] = {}

    # --- adding ---

    def add_candles(self, rows: Iterable[dict]) -> None:
        """Rows of symbol, start, end, open, high, low, close, volume; a candle seen again
        replaces the earlier version (the file holds each candle's latest)."""
        for r in rows:
            start = datetime.fromisoformat(r["start"])
            key = (r["symbol"], start.astimezone(ET).date())
            self._bars.setdefault(key, {})[start] = Bar(
                r["symbol"], start, datetime.fromisoformat(r["end"]), float(r["open"]),
                float(r["high"]), float(r["low"]), float(r["close"]), float(r["volume"] or 0),
            )  # fmt: skip
            self._bar_index.pop(key, None)

    def add_flow(self, rows: Iterable[dict]) -> None:
        """Rows of start, buy_volume, sell_volume, ...; rows with the same start add up."""
        for r in rows:
            start = datetime.fromisoformat(r["start"])
            day = start.astimezone(ET).date()
            bucket = self._flow.setdefault(day, {}).setdefault(start, [0.0, 0.0])
            bucket[0] += float(r["buy_volume"] or 0)
            bucket[1] += float(r["sell_volume"] or 0)
            self._flow_index.pop(day, None)

    # --- related markets ---

    def bars(self, symbol: str, now: datetime) -> list[Bar]:
        """`symbol`'s 1-minute candles today that were known at `now`, oldest first."""
        available, bars = self._bars_of(symbol, now.astimezone(ET).date())
        return bars[: bisect.bisect_right(available, now)]

    def change(self, symbol: str, now: datetime, minutes: int | None = None) -> float | None:
        """`symbol`'s move as a fraction (0.004 is +0.4%): since today's open, or over the
        last `minutes` known candles. None without enough candles."""
        bars = self.bars(symbol, now)
        if not bars:
            return None
        if minutes is None:
            base = bars[0].open
        elif len(bars) > minutes:
            base = bars[-minutes - 1].close
        else:
            return None
        return bars[-1].close / base - 1 if base else None

    def at_high(self, symbol: str, now: datetime, minutes: int) -> int:
        """+1 if `symbol`'s latest known close is the highest of its last `minutes`
        candles, -1 if the lowest, else 0."""
        bars = self.bars(symbol, now)[-minutes:]
        if len(bars) < minutes:
            return 0
        closes = [b.close for b in bars]
        if closes[-1] >= max(closes):
            return 1
        if closes[-1] <= min(closes):
            return -1
        return 0

    def _bars_of(self, symbol: str, day: date) -> tuple[list[datetime], list[Bar]]:
        key = (symbol, day)
        index = self._bar_index.get(key)
        if index is None:
            bars = sorted(self._bars.get(key, {}).values(), key=lambda b: b.start)
            index = self._bar_index[key] = ([b.end + MARKETS_DELAY for b in bars], bars)
        return index

    # --- order flow ---

    def flow(self, now: datetime, minutes: int | None = None) -> tuple[float, float]:
        """SPY's volume bought at the ask and sold at the bid, known at `now`: today from
        9:31, or over the last `minutes` before `now`'s latest known flow."""
        day = now.astimezone(ET).date()
        starts, available, bought, sold = self._flow_of(day)
        end = bisect.bisect_right(available, now)
        first = bisect.bisect_left(starts, datetime.combine(day, FLOW_FROM, tzinfo=ET))
        if minutes is not None and end:
            since = starts[end - 1] + FLOW_SECONDS - timedelta(minutes=minutes)
            first = max(first, bisect.bisect_left(starts, since))
        if end <= first:
            return 0.0, 0.0
        return bought[end] - bought[first], sold[end] - sold[first]

    def buying_share(self, now: datetime, minutes: int) -> float | None:
        """Of the last `minutes`' volume that hit the ask or the bid, the share bought at
        the ask (0.5 is even), or None without any."""
        bought, sold = self.flow(now, minutes)
        total = bought + sold
        return bought / total if total else None

    def _flow_of(self, day: date):
        index = self._flow_index.get(day)
        if index is None:
            buckets = self._flow.get(day, {})
            starts = sorted(buckets)
            available = [s + FLOW_SECONDS + MARKETS_DELAY for s in starts]
            bought = [0.0, *accumulate(buckets[s][0] for s in starts)]
            sold = [0.0, *accumulate(buckets[s][1] for s in starts)]
            index = self._flow_index[day] = (starts, available, bought, sold)
        return index


def _rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="") as f:
        text = f.read()
    complete = text[: text.rfind("\n") + 1]  # a line still being written waits
    return list(csv.DictReader(complete.splitlines()))


def load_markets(data_dir: Path, days: Iterable[date] | None = None) -> Markets:
    """The recorded days' related markets and order flow (every recorded day if None)."""
    markets = Markets()
    if days is None:
        found = {p.stem for d in (CONTEXT_DIR, FLOW_DIR) for p in (data_dir / d).glob("*.csv")}
        days = sorted(date.fromisoformat(s) for s in found)
    for day in days:
        markets.add_candles(_rows(data_dir / CONTEXT_DIR / f"{day}.csv"))
        markets.add_flow(_rows(data_dir / FLOW_DIR / f"{day}.csv"))
    return markets


class LiveMarkets(Markets):
    """Reads today's files as the recorder writes them: the related-markets file whole
    (it's rewritten), the order flow's new lines (it's added to)."""

    def __init__(self, data_dir: Path, now: datetime) -> None:
        super().__init__()
        day = now.astimezone(ET).date()
        self._context = data_dir / CONTEXT_DIR / f"{day}.csv"
        self._flow_path = data_dir / FLOW_DIR / f"{day}.csv"
        self._flow_offset = 0
        self._flow_header: list[str] | None = None
        self._context_mtime = 0.0
        self._checked = now - timedelta(minutes=1)
        self.refresh(now)

    def refresh(self, now: datetime) -> None:
        """Pick up what's new, at most every 30 seconds."""
        if now - self._checked < timedelta(seconds=30):
            return
        self._checked = now
        if self._context.exists() and self._context.stat().st_mtime != self._context_mtime:
            self._context_mtime = self._context.stat().st_mtime
            self.add_candles(_rows(self._context))
        if self._flow_path.exists():
            with open(self._flow_path, "rb") as f:
                f.seek(self._flow_offset)
                data = f.read()
            complete = data[: data.rfind(b"\n") + 1]
            if complete:
                self._flow_offset += len(complete)
                lines = complete.decode().splitlines()
                if self._flow_header is None:
                    self._flow_header, lines = next(csv.reader([lines[0]])), lines[1:]
                self.add_flow(csv.DictReader(lines, fieldnames=self._flow_header))
