"""Option volume and open interest by strike, from the recorder's once-a-minute snapshots.

The live feed saves each recorded option's traded volume and open interest (how many
contracts are held open) in `data/options/YYYY-MM-DD.csv` every minute. A snapshot is used
from a minute after its time, in backtests exactly as by the live bot, which reads the
file as it grows.

What strategies and machine learning take from it:
- the put/call volume ratio: more puts than calls traded today leans fearful
- the "pin" strike: the strike near SPY with the most open interest. On expiration day,
  prices tend to close at strikes with heavy open interest, as options dealers' hedging
  pulls toward them (Ni, Pearson & Poteshman, 2005, "Stock price clustering on option
  expiration dates", Journal of Financial Economics).
- dealers' gamma: how much the dealers on the other side of these options must buy or
  sell SPY as it moves, by the usual convention (they're long the calls customers sell
  and short the puts customers buy). Long gamma, their hedging leans against moves;
  short, it adds to them (Barbon & Buraschi, 2021, "Gamma Fragility"). Also the "gamma
  flip" (where that changes sign) and the call and put "walls" (the strikes with the
  most gamma above and below SPY).
"""

from __future__ import annotations

import bisect
import csv
import math
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

from spy0dte.models import ET, parse_option_symbol
from spy0dte.options import SECONDS_PER_YEAR, _pdf

OPTIONS_DIR = "options"
SNAPSHOT_DELAY = timedelta(minutes=1)


@dataclass(frozen=True, slots=True)
class StrikeStats:
    volume: float  # contracts traded today so far
    open_interest: float  # contracts held open (as of the morning)
    gamma: float = 0.0  # how much the option's delta changes per $1 of SPY
    iv: float = 0.0  # implied volatility, e.g. 0.18


def _number(text: str) -> float:
    return float(text) if text else 0.0


class OptionFlows:
    """Option snapshots over time; `latest(now)` is what the bot knew at `now`."""

    def __init__(self, rows: Iterable[dict] = ()) -> None:
        self._available: list[datetime] = []
        self._snapshots: list[dict[str, StrikeStats]] = []
        self.add(rows)

    def add(self, rows: Iterable[dict]) -> None:
        """Add CSV rows (ts, symbol, volume, open_interest, ...), in time order."""
        grouped: dict[datetime, dict[str, StrikeStats]] = defaultdict(dict)
        for r in rows:
            ts = datetime.fromisoformat(r["ts"])
            grouped[ts][r["symbol"]] = StrikeStats(
                _number(r["volume"]),
                _number(r["open_interest"]),
                _number(r.get("gamma") or ""),
                _number(r.get("iv") or ""),
            )
        for ts in sorted(grouped):
            available = ts + SNAPSHOT_DELAY
            if self._available and available <= self._available[-1]:
                self._snapshots[-1].update(grouped[ts])  # the same snapshot, read in two parts
                continue
            self._available.append(available)
            self._snapshots.append(grouped[ts])

    def latest(self, now: datetime) -> dict[str, StrikeStats]:
        i = bisect.bisect_right(self._available, now)
        if i == 0:
            return {}
        snapshot = self._snapshots[i - 1]
        day = now.astimezone(ET).date()
        return {s: v for s, v in snapshot.items() if (p := parse_option_symbol(s)) and p[0] == day}

    def put_call_volume(self, now: datetime) -> float | None:
        """Today's put volume divided by call volume, across the recorded strikes."""
        totals = {"P": 0.0, "C": 0.0}
        for symbol, stats in self.latest(now).items():
            totals[parse_option_symbol(symbol)[1]] += stats.volume
        return totals["P"] / totals["C"] if totals["C"] else None

    def pin_strike(self, now: datetime, spot: float, within: float = 3.0) -> float | None:
        """The strike within `within` dollars of SPY with the most open interest, calls and
        puts together."""
        by_strike: dict[float, float] = defaultdict(float)
        for symbol, stats in self.latest(now).items():
            strike = parse_option_symbol(symbol)[2]
            if abs(strike - spot) <= within:
                by_strike[strike] += stats.open_interest
        if not by_strike or max(by_strike.values()) <= 0:
            return None
        return max(by_strike, key=lambda k: by_strike[k])

    def gamma_exposure(self, now: datetime, spot: float, at: float | None = None) -> float | None:
        """Dealers' net gamma in $ millions per 1% move of SPY: positive, their hedging
        leans against moves; negative, it adds to them. With `at`, as it would be with SPY
        there instead."""
        snapshot = self.latest(now)
        if not snapshot:
            return None
        s = at if at is not None else spot
        close = datetime.combine(now.astimezone(ET).date(), CLOSE, tzinfo=ET)
        years = max((close - now).total_seconds(), 60) / SECONDS_PER_YEAR
        total, counted = 0.0, False
        for symbol, stats in snapshot.items():
            if stats.open_interest <= 0:
                continue
            _, right, strike = parse_option_symbol(symbol)
            # From each option's implied volatility, so the flip and this agree; the
            # recorded gamma where there's no volatility.
            gamma = _gamma(s, strike, years, stats.iv) if stats.iv > 0 else stats.gamma
            total += (1 if right == "C" else -1) * gamma * stats.open_interest * 100 * s * s * 0.01
            counted = True
        return total / 1e6 if counted else None

    def gamma_flip(
        self, now: datetime, spot: float, reach: float = 5.0, step: float = 0.25
    ) -> float | None:
        """The SPY price nearest `spot`, within `reach` dollars, where dealers' net gamma
        changes sign (the "zero gamma" level), or None."""
        prices = [spot + step * i for i in range(-round(reach / step), round(reach / step) + 1)]
        values = [(p, self.gamma_exposure(now, spot, at=p)) for p in prices]
        crossings = []
        for (a, ga), (b, gb) in zip(values, values[1:], strict=False):
            if ga is None or gb is None or ga == gb or (ga > 0) == (gb > 0):
                continue
            crossings.append(a + (b - a) * ga / (ga - gb))
        return min(crossings, key=lambda p: abs(p - spot)) if crossings else None

    def gamma_walls(self, now: datetime, spot: float) -> tuple[float | None, float | None]:
        """(put wall, call wall): the strike below SPY with the most put gamma (gamma x open
        interest), and the one above with the most call gamma."""
        puts: dict[float, float] = defaultdict(float)
        calls: dict[float, float] = defaultdict(float)
        for symbol, stats in self.latest(now).items():
            _, right, strike = parse_option_symbol(symbol)
            weight = stats.gamma * stats.open_interest
            if right == "P" and strike < spot:
                puts[strike] += weight
            elif right == "C" and strike > spot:
                calls[strike] += weight
        put_wall = max(puts, key=lambda k: puts[k]) if puts and max(puts.values()) > 0 else None
        call_wall = (
            max(calls, key=lambda k: calls[k]) if calls and max(calls.values()) > 0 else None
        )
        return put_wall, call_wall


CLOSE = time(16, 0)


def _gamma(spot: float, strike: float, years: float, vol: float) -> float:
    if years <= 0 or vol <= 0:
        return 0.0
    sd = vol * math.sqrt(years)
    d1 = (math.log(spot / strike) + sd * sd / 2) / sd
    return _pdf(d1) / (spot * sd)


def _path(data_dir: Path, day: date) -> Path:
    return data_dir / OPTIONS_DIR / f"{day}.csv"


def load_flows(data_dir: Path, days: Iterable[date] | None = None) -> OptionFlows:
    if days is None:
        days = sorted(date.fromisoformat(p.stem) for p in (data_dir / OPTIONS_DIR).glob("*.csv"))
    flows = OptionFlows()
    for day in days:
        path = _path(data_dir, day)
        if path.exists():
            with open(path, newline="") as f:
                flows.add(csv.DictReader(f))
    return flows


class LiveFlows(OptionFlows):
    """Reads today's file as the live feed appends to it, a few new lines at a time."""

    def __init__(self, data_dir: Path, now: datetime) -> None:
        super().__init__()
        self._path = _path(data_dir, now.astimezone(ET).date())
        self._offset = 0
        self._header: list[str] | None = None
        self._checked = now - timedelta(minutes=1)
        self.refresh(now)

    def refresh(self, now: datetime) -> None:
        """Pick up new snapshots, at most every 30 seconds."""
        if now - self._checked < timedelta(seconds=30) or not self._path.exists():
            return
        self._checked = now
        with open(self._path, "rb") as f:
            f.seek(self._offset)
            data = f.read()
        complete = data[: data.rfind(b"\n") + 1]  # a line still being written waits
        if not complete:
            return
        self._offset += len(complete)
        complete = complete.decode()
        lines = complete.splitlines()
        if self._header is None:
            self._header, lines = next(csv.reader([lines[0]])), lines[1:]
        self.add(csv.DictReader(lines, fieldnames=self._header))
