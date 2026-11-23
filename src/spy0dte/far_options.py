"""Options a month or more out (2026-11-06, The One, at the owner's asking: "let's focus on
options"): selling SPY options 30-45 days from expiry, the options trade with the longest public
track record, never tested here before (every other option price here is a same-day option's).

Prices: ThetaData's end-of-day bid and ask (from `FIRST`), through
the Theta Terminal (thetadata.py), of every SPY option of the standard monthly expirations
(`monthly`), on each day from `MOST_DAYS` to `LEAST_DAYS` calendar days before it, kept one
file an expiration in
data/thetadata/eod/ (out of the safe copy, as all ThetaData's). End of day is 4:15 PM, when
SPY's options stop trading. It only measures: nothing here trades.

What June 2023 to 2024 showed (SPY up 39%): a put spread managed as tastytrade teaches about
broke even (+1% on the money it ties up, worst fall -34%); held to expiry +36% (-42%); a put
with no near protection +12% to +28% (-6% to -20%). None beat holding SPY, in the market that
suits selling puts best; call spreads and iron condors lost. Not written down as an idea.

    uv run python -m spy0dte.far_options --fetch
"""

from __future__ import annotations

import argparse
import csv
import gzip
from collections.abc import Callable
from datetime import date, timedelta
from io import StringIO
from pathlib import Path

from spy0dte import thetadata

FIRST = date(2020, 1, 1)  # the Value plan's prices start here (a free account's: 2023-06-01;
# the owner's Value plan was still on, though cancelled, on 2026-11-06)
MOST_DAYS = 75
LEAST_DAYS = 0
FOLDER = Path("thetadata") / "eod"


def _path(data_dir: Path, expiration: date) -> Path:
    return data_dir / FOLDER / f"{expiration}.csv.gz"


def fetch_expiration(data_dir: Path, expiration: date, today: date,
                     get: Callable = thetadata._get) -> int:  # fmt: skip
    """`expiration`'s end-of-day quotes from `MOST_DAYS` before it to its last day (or today),
    kept. Returns the rows kept."""
    start = max(FIRST, expiration - timedelta(days=MOST_DAYS))
    end = min(expiration - timedelta(days=LEAST_DAYS), today)
    text = get("/v3/option/history/eod", {
        "symbol": "SPY", "expiration": f"{expiration:%Y%m%d}", "start_date": f"{start:%Y%m%d}",
        "end_date": f"{end:%Y%m%d}", "format": "csv"})  # fmt: skip
    rows = []
    for row in csv.DictReader(StringIO(text)):
        try:
            day = row["created"][:10]
            rows.append(
                [
                    day,
                    row["right"][0],
                    float(row["strike"]),
                    float(row["bid"]),
                    float(row["ask"]),
                    float(row["close"] or 0),
                    int(row["volume"] or 0),
                ]
            )
        except (KeyError, TypeError, ValueError):
            continue
    path = _path(data_dir, expiration)
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_suffix(".tmp")
    with gzip.open(scratch, "wt", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["day", "right", "strike", "bid", "ask", "last", "volume"])
        writer.writerows(rows)
    scratch.replace(path)
    return len(rows)


def monthly(expirations: list[date]) -> list[date]:
    """The standard monthly expirations: the third Friday, or the Thursday before it when
    that Friday is a holiday."""
    listed = set(expirations)
    return [e for e in expirations if 15 <= e.day <= 21 and (e.weekday() == 4 or (
        e.weekday() == 3 and e + timedelta(days=1) not in listed))]  # fmt: skip


def fetch(data_dir: Path, today: date, get: Callable = thetadata._get, log=print) -> int:
    """Every monthly expiration with days in reach, not yet kept whole (an expiration still
    open is fetched again). The free account's answers take about two minutes an expiration,
    so the weeklies are left out."""
    wanted = [e for e in monthly(thetadata.expirations(get))
              if e >= FIRST + timedelta(days=LEAST_DAYS)
              and e - timedelta(days=MOST_DAYS) <= today]  # fmt: skip
    done = 0
    for n, expiration in enumerate(wanted, 1):
        path = _path(data_dir, expiration)
        if path.exists() and expiration < today - timedelta(days=thetadata.SETTLE_DAYS):
            continue
        fetch_expiration(data_dir, expiration, today, get)
        done += 1
        if n % 20 == 0 or n == len(wanted):
            log(f"End-of-day prices: {n} of {len(wanted)} expirations.")
    return done


def load(data_dir: Path, expiration: date) -> dict[str, dict[tuple[str, float], tuple]]:
    """An expiration's quotes by day: {day: {(right, strike): (bid, ask)}}."""
    path = _path(data_dir, expiration)
    out: dict[str, dict] = {}
    if not path.exists():
        return out
    with gzip.open(path, "rt", newline="") as f:
        for row in csv.DictReader(f):
            out.setdefault(row["day"], {})[(row["right"], float(row["strike"]))] = (
                float(row["bid"]), float(row["ask"]))  # fmt: skip
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    if args.fetch:
        fetch(args.data, date.today(), log=lambda s: print(s, flush=True))


if __name__ == "__main__":
    main()


# --- selling them ---

import functools  # noqa: E402
import math  # noqa: E402
from dataclasses import dataclass  # noqa: E402


@dataclass(frozen=True)
class Sale:
    """A credit spread sold every trading day: `right` "P" (puts under SPY), "C" (calls over
    it) or "PC" (both: an iron condor), the sold option the one nearest `delta`, the bought one
    `width` dollars further out, on the Friday expiration nearest `days` calendar days away
    (between `soonest` and `latest`). Bought back once it's worth `take` of the credit less, or
    `exit_days` before expiry, or when it costs `stop` times the credit to buy back; else it
    expires."""

    right: str = "P"
    delta: float = 0.16
    width: float = 5.0
    days: int = 45
    soonest: int = 30
    latest: int = 60
    take: float | None = 0.5
    exit_days: int | None = 21
    stop: float | None = None
    min_credit: float = 0.10


def _norm(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def _price(right: str, forward: float, strike: float, years: float, vol: float) -> float:
    s = vol * math.sqrt(years)
    d1 = (math.log(forward / strike) + s * s / 2) / s
    d2 = d1 - s
    if right == "C":
        return forward * _norm(d1) - strike * _norm(d2)
    return strike * _norm(-d2) - forward * _norm(-d1)


def delta_of(right: str, forward: float, strike: float, years: float, mid: float) -> float | None:
    """The option's delta (Black's, on the forward) from its own price's implied volatility."""
    if mid <= 0 or years <= 0:
        return None
    low, high = 0.01, 3.0
    if not _price(right, forward, strike, years, low) <= mid <= _price(right, forward, strike,
                                                                        years, high):  # fmt: skip
        return None
    for _ in range(50):
        vol = (low + high) / 2
        if _price(right, forward, strike, years, vol) > mid:
            high = vol
        else:
            low = vol
    s = vol * math.sqrt(years)
    d1 = (math.log(forward / strike) + s * s / 2) / s
    return _norm(d1) if right == "C" else -_norm(-d1)


def forward_of(quotes: dict[tuple[str, float], tuple]) -> float | None:
    """SPY's forward for an expiration from put-call parity where the call and put are nearest
    in price."""
    best = None
    for (right, strike), (bid, ask) in quotes.items():
        if right != "C" or (put := quotes.get(("P", strike))) is None:
            continue
        if min(bid, ask, *put) <= 0:
            continue
        gap = (bid + ask) / 2 - (put[0] + put[1]) / 2
        if best is None or abs(gap) < abs(best[1]):
            best = (strike, gap)
    return None if best is None else best[0] + best[1]


@functools.lru_cache(maxsize=32)
def _loaded(data_dir: Path, expiration: date) -> dict:
    return load(data_dir, expiration)


def _mid(q: tuple | None) -> float | None:
    return None if q is None or q[1] <= 0 else (max(q[0], 0.0) + q[1]) / 2


def kept(data_dir: Path) -> list[date]:
    return sorted(date.fromisoformat(p.name[:10]) for p in (data_dir / FOLDER).glob("*.csv.gz"))


def _settle(data_dir: Path, day: date) -> float | None:
    from datetime import time

    from spy0dte import the_one

    return the_one._spy(data_dir, day).get(time(16))


def _open_fees(legs: int) -> float:
    from spy0dte.the_one import fee

    return legs * (fee(True, True) + fee(True, False))


def _close_fees(legs: int) -> float:
    from spy0dte.the_one import fee

    return legs * (fee(False, False) + fee(False, True))


def _choose(sale: Sale, quotes: dict, forward: float, years: float) -> list[tuple] | None:
    """The spread(s) to sell: [(right, sold strike, bought strike)], or None."""
    out = []
    for right in sale.right:
        best = None
        for (r, strike), q in quotes.items():
            if r != right or (mid := _mid(q)) is None:
                continue
            if (right == "P" and strike >= forward) or (right == "C" and strike <= forward):
                continue
            d = delta_of(right, forward, strike, years, mid)
            if d is not None and (best is None or abs(abs(d) - sale.delta) < best[0]):
                best = (abs(abs(d) - sale.delta), strike)
        if best is None:
            return None
        far = best[1] - sale.width if right == "P" else best[1] + sale.width
        if (right, far) not in quotes:
            return None
        out.append((right, best[1], far))
    return out


def margin_of(legs: list[tuple], forward: float, credit: float) -> float:
    """Roughly what a broker holds for the position, in dollars: a spread's width less its
    credit; a sold option with protection far away, Reg T's 20% of SPY less how far out of the
    money it is (at least 10% of the strike), plus the credit."""
    total = 0.0
    for right, sold, bought in legs:
        width = abs(sold - bought)
        out = (forward - sold) if right == "P" else (sold - forward)
        naked = max(0.2 * forward - max(out, 0.0), 0.1 * sold)
        total += min(width, naked) * 100
    return total - (credit * 100 if len(legs) == 1 else 0.0)


def _value(legs: list[tuple], quotes: dict, how: str) -> float | None:
    """What buying the spread(s) back costs: "mid", or "natural" (the sold one's ask, the
    bought one's bid)."""
    total = 0.0
    for right, sold, bought in legs:
        a, b = quotes.get((right, sold)), quotes.get((right, bought))
        if a is None or b is None or a[1] <= 0:
            return None
        if how == "mid":
            total += _mid(a) - (_mid(b) or 0.0)
        else:
            total += a[1] - max(b[0], 0.0)
    return total


def run(data_dir: Path, sale: Sale, first: date, last: date,
        spy_dir: Path | None = None) -> list[dict]:  # fmt: skip
    """`sale` every trading day from `first` to `last`, and each day's result in dollars (one
    spread a day): what the open spreads' midpoints moved, what was paid to get in and out
    beyond the midpoint, and the fees. SPY's settlement comes from `spy_dir`'s minutes (the
    fresh years' folder for 2020-2022), else `data_dir`'s."""
    expirations = [e for e in monthly(kept(data_dir)) if e >= first]
    days = sorted({date.fromisoformat(d) for e in expirations for d in _loaded(data_dir, e)
                   if first <= date.fromisoformat(d) <= last})  # fmt: skip
    positions: list[dict] = []
    out = []
    for day in days:
        pnl, opened, closed = 0.0, 0, 0
        for pos in list(positions):
            quotes = _loaded(data_dir, pos["expiration"]).get(str(day), {})
            left = (pos["expiration"] - day).days
            if day >= pos["expiration"]:
                spot = _settle(spy_dir or data_dir, pos["expiration"])
                if spot is None:
                    continue
                owed = sum(max(0.0, (s - spot) if r == "P" else (spot - s))
                           - max(0.0, (b - spot) if r == "P" else (spot - b))
                           for r, s, b in pos["legs"])  # fmt: skip
                pnl += (pos["mark"] - owed) * 100
                positions.remove(pos)
                closed += 1
                continue
            mark = _value(pos["legs"], quotes, "mid")
            natural = _value(pos["legs"], quotes, "natural")
            if mark is None or natural is None:
                continue
            pnl += (pos["mark"] - mark) * 100
            pos["mark"] = mark
            why = None
            if sale.take is not None and natural <= pos["credit"] * (1 - sale.take):
                why = "took profit"
            elif sale.stop is not None and natural >= pos["credit"] * sale.stop:
                why = "stopped"
            elif sale.exit_days is not None and left <= sale.exit_days:
                why = "out by the date"
            if why:
                pnl -= (natural - mark) * 100 + _close_fees(len(pos["legs"]))
                positions.remove(pos)
                closed += 1
        # today's sale
        choice = [e for e in expirations if sale.soonest <= (e - day).days <= sale.latest]
        if choice:
            expiration = min(choice, key=lambda e: abs((e - day).days - sale.days))
            quotes = _loaded(data_dir, expiration).get(str(day), {})
            forward = forward_of(quotes)
            years = ((expiration - day).days + 0.3) / 365
            legs = _choose(sale, quotes, forward, years) if forward else None
            if legs:
                natural = 0.0
                for right, sold, bought in legs:
                    a, b = quotes[(right, sold)], quotes[(right, bought)]
                    natural += max(a[0], 0.0) - b[1]
                mark = _value(legs, quotes, "mid")
                if mark is not None and natural >= sale.min_credit * len(legs):
                    pnl += (natural - mark) * 100 - _open_fees(len(legs))
                    positions.append({"expiration": expiration, "legs": legs, "credit": natural,
                                      "mark": mark, "opened": day,
                                      "margin": margin_of(legs, forward, natural)})  # fmt: skip
                    opened = 1
        result = {
            "day": str(day),
            "pnl": round(pnl, 2),
            "open": len(positions),
            "margin": round(sum(p["margin"] for p in positions)),
            "opened": opened,
        }
        if not opened and not closed and not positions:
            result["skipped"] = "nothing open"
        out.append(result)
    return out
