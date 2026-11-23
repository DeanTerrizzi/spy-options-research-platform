"""Do option sellers get paid? What the options market expected of SPY's day against what
SPY did.

A strategy that buys options needs SPY to move; one that sells them (the spreads) needs it
to move less than the options' prices implied. Whether sellers are paid for that is a
question about the market, not about any entry signal, and it can be asked of years:

- Cboe publishes what SPX's one-day options imply the next day will bring: VIX1D, each
  day's open and close since May 2022, free (`fetch`, into `data/history/cboe/`). Its open
  prices the day's session; the close before prices the night and the session.
- The minute history (`history.py`) has what SPY then did.

So `days` sets, for each day, the movement the options priced beside the movement that came
(as variances: the whole strip of options pays its seller the first and costs the second),
and `summary` adds them up by day and by year, with the cautious end of the average
(`report_card.low_end`), allowing for the measures tried.

A real option isn't the index: at-the-money options cost less than VIX1D says, since it
prices the whole strip, crash insurance included. On the recorded days `calibration`
measures the real at-the-money straddle at 9:35 against VIX1D's formula, and `summary`
prices that straddle on every day of the history accordingly, sold at 9:35 and held to the
close. Never let it flatter: with fewer than `MIN_CALIBRATION` recorded days the straddle
is shown, not judged.

What it can't see: the price of any particular spread (the wings a covered seller must buy
cost part of this), or its costs. It says whether the premise holds, not that a strategy
works. It changes no trade.

    uv run spy0dte-premium
"""

from __future__ import annotations

import argparse
import bisect
import csv
import math
import os
import statistics
import urllib.request
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path

from spy0dte import history
from spy0dte.models import ET, parse_option_symbol
from spy0dte.report_card import CONFIDENCE, low_end

CBOE_URL = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX1D_History.csv"
INDEX_FILE = Path(history.HISTORY_DIR) / "cboe" / "VIX1D.csv"  # as Cboe publishes it
PREMIUM_FILE = Path(history.HISTORY_DIR) / "premium.json"  # the check as last worked out
HEADER = "DATE,OPEN,HIGH,LOW,CLOSE"
TRADING_DAYS = 252  # VIX1D counts time in business days, and in the session's minutes
SESSION_MINUTES = 390
SOLD_AT = time(9, 35)  # the straddle's time, on the recorded days and across the history
STRADDLE_SHARE = math.sqrt(2 / math.pi)  # an at-the-money straddle's fair price, in sigmas
MIN_CALIBRATION = 10  # recorded days before the straddle's estimate is judged
SANE = (0.5, 1.5)  # a real straddle this far from the formula is a bad quote, not a price
TRIED = 3  # the measures judged: the session's variance, the whole day's, and the straddle
MEASURES = (
    ("session", "During the day", "from the open to the close, priced by VIX1D at the open"),
    ("day", "With the night before", "close to close, priced by VIX1D at the close before"),
)


@dataclass(frozen=True, slots=True)
class Level:
    """VIX1D on a day: percent a year."""

    open: float
    close: float


@dataclass(frozen=True, slots=True)
class Session:
    """SPY on a day, from its minute candles."""

    open: float
    sold: float | None  # its price at SOLD_AT
    close: float
    half: bool  # a 1 PM close


@dataclass(frozen=True, slots=True)
class Day:
    """A day's movement as priced and as it came, each a variance (a squared return)."""

    day: date
    implied_session: float
    real_session: float
    implied_day: float
    real_day: float
    straddle: float | None  # the formula's at-the-money straddle at SOLD_AT, dollars a share
    paid: float | None  # what it went on to pay: SPY's distance from its strike at the close


# --- Cboe's index ---


def _download(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "spy0dte"})
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - a fixed URL
        return response.read().decode()


def _parse(text: str) -> dict[date, Level]:
    levels = {}
    for row in csv.DictReader(text.splitlines()):
        try:
            day = datetime.strptime(row["DATE"], "%m/%d/%Y").date()
            levels[day] = Level(float(row["OPEN"]), float(row["CLOSE"]))
        except (KeyError, TypeError, ValueError):
            continue
    return levels


def load_index(data_dir: Path) -> dict[date, Level]:
    """VIX1D's open and close on each day of the saved file."""
    path = data_dir / INDEX_FILE
    return _parse(path.read_text()) if path.exists() else {}


def fetch(data_dir: Path, get=_download, log=print) -> int:
    """Save Cboe's daily history of VIX1D (a small file, whole each time). Returns the days
    in it. A file that isn't what's expected, or holds fewer days than the saved one, is
    refused: the saved one stays."""
    text = get(CBOE_URL)
    lines = text.strip().splitlines()
    found = _parse(text)
    if not lines or lines[0].strip().upper() != HEADER or not found:
        raise ValueError("Cboe's file isn't the VIX1D history expected")
    if len(found) < len(load_index(data_dir)):
        raise ValueError("Cboe's file has fewer days than the saved one")
    path = data_dir / INDEX_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_suffix(".tmp")
    scratch.write_text(text)
    os.replace(scratch, path)
    log(f"VIX1D from Cboe: {len(found)} days, {min(found)} to {max(found)}.")
    return len(found)


# --- what was priced, and what came ---


def sessions(data_dir: Path) -> dict[date, Session]:
    """SPY's open, its price at SOLD_AT, and its close on each day the minute history
    holds whole (a half day's close is its 1 PM one)."""
    found = {}
    for day in history.history_days(data_dir):
        bars = history.session(history.spy_minutes(data_dir, day)[1])
        half = history.early_close(day)
        if half:
            bars = [b for b in bars if b.start.astimezone(ET).time() < history.EARLY_CLOSE]
        whole = len(bars) >= (history.HALF_DAY if half else history.FULL_DAY)
        if not whole or bars[0].start.astimezone(ET).time() != history.OPEN:
            continue
        sold = next((b.open for b in bars if b.start.astimezone(ET).time() == SOLD_AT), None)
        found[day] = Session(bars[0].open, sold, bars[-1].close, half)
    return found


def formula(spot: float, level: float) -> float:
    """The at-the-money straddle at SOLD_AT, dollars a share, if options were priced at
    VIX1D's open: sqrt(2/pi) sigmas of SPY's move over what's left of the session."""
    left = SESSION_MINUTES - (SOLD_AT.hour * 60 + SOLD_AT.minute - 9 * 60 - 30)
    sigma = level / 100 / math.sqrt(TRADING_DAYS) * math.sqrt(left / SESSION_MINUTES)
    return STRADDLE_SHARE * spot * sigma


def days(data_dir: Path) -> list[Day]:
    """Each full day that has VIX1D and SPY's day before it: what was priced and what came.
    Half days are left out (what VIX1D prices on them isn't a session)."""
    index, spy = load_index(data_dir), sessions(data_dir)
    listed = sorted(index)
    order = sorted(spy)
    found = []
    for before, day in zip(order, order[1:], strict=False):
        if spy[day].half or day not in index or before not in index:
            continue
        if listed[bisect.bisect_left(listed, day) - 1] != before:
            continue  # a trading day between them is missing from the minutes
        s, level = spy[day], index[day]
        straddle = paid = None
        if s.sold is not None:
            straddle = formula(s.sold, level.open)
            paid = abs(s.close - round(s.sold))  # SPY's strikes are a dollar apart
        found.append(
            Day(
                day,
                (level.open / 100) ** 2 / TRADING_DAYS,
                math.log(s.close / s.open) ** 2,
                (index[before].close / 100) ** 2 / TRADING_DAYS,
                math.log(s.close / spy[before].close) ** 2,
                straddle,
                paid,
            )
        )
    return found


# --- the recorded days: real options against the index ---


def straddle(data_dir: Path, day: date, at: time = SOLD_AT) -> tuple[float, float] | None:
    """(price, SPY) of the at-the-money straddle at `at` on a recorded day: the call's and
    the put's midpoints at the strike nearest SPY, from the recorded quotes."""
    path = data_dir / "quotes" / f"{day}.csv"
    if not path.exists():
        return None
    cutoff = datetime.combine(day, at, tzinfo=ET)
    latest: dict[str, tuple[float, float]] = {}
    with open(path, newline="") as f:
        reader = csv.reader(f)
        next(reader, None)
        for row in reader:
            if len(row) != 4:
                continue
            if datetime.fromisoformat(row[0]) > cutoff:
                break
            latest[row[1]] = (float(row[2]), float(row[3]))
    if "SPY" not in latest:
        return None
    spot = sum(latest["SPY"]) / 2
    legs: dict[float, dict[str, float]] = {}
    for symbol, (bid, ask) in latest.items():
        parsed = parse_option_symbol(symbol)
        if parsed and parsed[0] == day and bid > 0:
            legs.setdefault(parsed[2], {})[parsed[1]] = (bid + ask) / 2
    if not legs:
        return None
    strike = min(legs, key=lambda k: abs(k - spot))
    return (round(sum(legs[strike].values()), 2), spot) if len(legs[strike]) == 2 else None


def calibration(data_dir: Path) -> dict:
    """On the recorded days, the real straddle at SOLD_AT over the formula's: each day's
    ratio and their median, the share of the formula a real straddle costs."""
    index = load_index(data_dir)
    ratios = {}
    for path in sorted((data_dir / "quotes").glob("*.csv")):
        try:
            day = date.fromisoformat(path.stem)
        except ValueError:
            continue
        found = straddle(data_dir, day) if day in index else None
        if found is None:
            continue
        ratio = found[0] / formula(found[1], index[day].open)
        if SANE[0] <= ratio <= SANE[1]:
            ratios[str(day)] = round(ratio, 4)
    return {
        "days": sorted(ratios),
        "ratios": ratios,
        "ratio": statistics.median(ratios.values()) if ratios else None,
    }


def own_record(data_dir: Path) -> dict | None:
    """What the bot's own sellers (the spread strategies) have done in paper so far, from
    the nightly costs: their trades, the result at the midpoint, the costs, and the net."""
    from spy0dte import costs
    from spy0dte.strategies import STRATEGIES

    sellers = {n for n in STRATEGIES if STRATEGIES[n]().s.style == "spread"}
    total: dict[str, float] = defaultdict(float)
    days_ = 0
    for day in costs.paper_days(data_dir):
        saved = costs.load(data_dir, day) or {}
        rows = [r for n, r in saved.get("strategies", {}).items() if n in sellers and r["trades"]]
        days_ += bool(rows)
        for r in rows:
            for key in ("trades", "mid", "spread", "fees", "net"):
                total[key] += r[key]
    if not total["trades"]:
        return None
    return {
        "strategies": len(sellers),
        "days": days_,
        "trades": int(total["trades"]),
        "mid": round(total["mid"], 2),
        "costs": round(total["spread"] + total["fees"], 2),
        "net": round(total["net"], 2),
    }


# --- what it adds up to ---


def _measure(key: str, label: str, note: str, found: list[Day]) -> dict:
    """One measure over the days: the movement priced and the movement that came (each the
    typical day's, percent), the share of the price sellers kept, its cautious end, and
    how often SPY moved more than was priced."""
    implied = [getattr(d, f"implied_{key}") for d in found]
    real = [getattr(d, f"real_{key}") for d in found]
    n = len(found)
    priced, came = sum(implied), sum(real)
    low = low_end([i - r for i, r in zip(implied, real, strict=True)], _confidence())
    years: dict[int, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for d, i, r in zip(found, implied, real, strict=True):
        years[d.day.year][0] += i
        years[d.day.year][1] += r
    return {
        "key": key,
        "label": label,
        "note": note,
        "days": n,
        "implied": round(100 * math.sqrt(priced / n), 3) if n else None,  # a typical day's move
        "actual": round(100 * math.sqrt(came / n), 3) if n else None,
        "kept": round(1 - came / priced, 4) if priced else None,  # of what sellers were paid
        "kept_low": round(low * n / priced, 4) if low is not None and priced else None,
        "more_than_luck": low is not None and low > 0,
        "beyond": round(sum(r > i for i, r in zip(implied, real, strict=True)) / n, 4)
        if n
        else None,
        "years": {str(y): round(1 - r / i, 4) for y, (i, r) in sorted(years.items()) if i},
    }


def _confidence() -> float:
    return 1 - (1 - CONFIDENCE) / TRIED


def _straddle(found: list[Day], checked: dict) -> dict | None:
    """The at-the-money straddle sold at SOLD_AT every day and held to the close, a contract
    of each: priced by the formula times what real straddles cost of it on the recorded
    days. Dollars, before costs."""
    ratio = checked["ratio"]
    sold = [d for d in found if d.straddle is not None]
    if ratio is None or len(sold) < 2:
        return None
    results = [100 * (ratio * d.straddle - d.paid) for d in sold]
    low = low_end(results, _confidence())
    judged = len(checked["days"]) >= MIN_CALIBRATION
    years: dict[int, list[float]] = defaultdict(list)
    for d, x in zip(sold, results, strict=True):
        years[d.day.year].append(x)
    return {
        "days": len(sold),
        "calibrated_on": len(checked["days"]),
        "ratio": round(ratio, 4),
        "premium": round(statistics.fmean(100 * ratio * d.straddle for d in sold), 2),
        "per_day": round(statistics.fmean(results), 2),
        "low": round(low, 2),
        "won": round(sum(x > 0 for x in results) / len(results), 4),
        "worst": round(min(results), 2),
        "judged": judged,  # enough recorded days behind the pricing to say more than this
        "more_than_luck": judged and low > 0,
        "years": {str(y): round(statistics.fmean(v), 2) for y, v in sorted(years.items())},
    }


def verdict(measures: list[dict], sold: dict | None) -> str:
    """The check in a few sentences."""
    session = next((m for m in measures if m["key"] == "session" and m["days"]), None)
    if session is None or session["kept"] is None:
        return (
            "Not worked out yet: it needs Cboe's VIX1D history and the minute history "
            "(both are fetched by the nightly run)."
        )
    moves = (
        f"Over {session['days']:,} days the options market priced SPY's day at a typical "
        f"±{session['implied']:.2f}% and SPY moved ±{session['actual']:.2f}%"
    )
    if session["kept"] <= 0:
        parts = [f"No. {moves}: sellers paid out more than they were paid."]
    elif session["more_than_luck"]:
        parts = [
            f"Yes, as far as an index can tell. {moves}: sellers kept {session['kept']:.0%} of "
            "what they were paid for the day's movement, more than luck would explain."
        ]
    else:
        parts = [
            f"A little on average, not proven. {moves}: sellers kept {session['kept']:.0%} of "
            "what they were paid for the day's movement, which could be luck (a few violent "
            "days take most of it back)."
        ]
    whole = next((m for m in measures if m["key"] == "day" and m["kept"] is not None), None)
    if whole:
        luck = "more than luck" if whole["more_than_luck"] else "which could be luck too"
        parts.append(f"With the night before included they kept {whole['kept']:.0%}, {luck}.")
    if sold:
        made = "made" if sold["per_day"] >= 0 else "lost"
        parts.append(
            f"Priced as your recorded days price it ({sold['ratio']:.0%} of the index's "
            f"formula, from {sold['calibrated_on']} of them), the at-the-money straddle sold at "
            f"9:35 and held to the close {made} ${abs(sold['per_day']):,.2f} a day before costs "
            f"on ${sold['premium']:,.0f} collected, winning {sold['won']:.0%} of days; its worst "
            f"day lost ${-sold['worst']:,.0f}."
        )
        if not sold["judged"]:
            parts.append(
                f"That pricing rests on too few recorded days to judge yet (it takes "
                f"{MIN_CALIBRATION})."
            )
        elif sold["more_than_luck"]:
            parts.append("That is more than luck would explain.")
        else:
            parts.append("That could be luck.")
    parts.append("A covered spread keeps less: its wings cost part of this, then its costs.")
    return " ".join(parts)


def summary(data_dir: Path) -> dict:
    """What the options market priced against what SPY did, over every day with both."""
    found = days(data_dir)
    checked = calibration(data_dir)
    measures = [_measure(key, label, note, found) for key, label, note in MEASURES]
    sold = _straddle(found, checked)
    return {
        "days": len(found),
        "first": str(found[0].day) if found else None,
        "last": str(found[-1].day) if found else None,
        "measures": measures,
        "straddle": sold,
        "calibration": checked,
        "own": own_record(data_dir),
        "verdict": verdict(measures, sold),
    }


def _stamp(data_dir: Path) -> str:
    """What the check is made from: the minutes, Cboe's file, the recorded quotes, the
    paper costs, and this code."""
    import hashlib

    from spy0dte import costs

    digest = hashlib.sha256(Path(__file__).read_bytes())
    digest.update(Path(history.__file__).read_bytes())
    folders = [data_dir / history.HISTORY_DIR / "SPY", data_dir / history.HISTORY_DIR / "cboe",
               data_dir / history.HISTORY_DIR / history.ALPACA / "SPY", data_dir / "quotes",
               data_dir / costs.COSTS_DIR]  # fmt: skip
    for folder in folders:
        for f in sorted(folder.glob("*.*")):
            digest.update(
                f"{folder.name}/{f.name}:{f.stat().st_mtime_ns}:{f.stat().st_size}".encode()
            )
    return digest.hexdigest()[:16]


def save(data_dir: Path) -> dict:
    """Work the check out and keep it for the app. Returns it."""
    found = summary(data_dir)
    history.keep(data_dir / PREMIUM_FILE, _stamp(data_dir), found)
    return found


def load(data_dir: Path) -> dict | None:
    """The kept check, if it's of the files and the code there are now."""
    return history.kept(data_dir / PREMIUM_FILE, _stamp(data_dir))


def update(data_dir: Path, log=print) -> dict:
    """The nightly step: fetch Cboe's file (the saved one serves if that fails), then work
    the check out and keep it."""
    try:
        fetch(data_dir, log=log)
    except Exception as e:  # noqa: BLE001 - yesterday's file is nearly as good
        log(f"Couldn't fetch VIX1D from Cboe ({type(e).__name__}: {e}).")
    return save(data_dir)


# --- the command ---


def _money(x: float) -> str:
    return f"{'−' if x < 0 else '+'}${abs(x):,.2f}"


def headline(found: dict) -> str:
    """The check in a line or two, for the night's log."""
    return f"Option sellers: {found['verdict']}"


def format_report(found: dict) -> str:
    if not found["days"]:
        return found["verdict"]
    lines = [
        "Do option sellers get paid? What the options market priced for SPY's day (Cboe's "
        f"VIX1D) against what SPY did, over {found['days']} days ({found['first']} to "
        f"{found['last']}).",
        "",
        f"{'':<24}{'Days':>6}{'Priced':>10}{'Came':>9}{'Sellers kept':>14}{'Cautious end':>14}"
        f"{'Moved more':>12}",
    ]
    for m in found["measures"]:
        luck = "  more than luck" if m["more_than_luck"] else "  could be luck"
        lines.append(
            f"{m['label']:<24}{m['days']:>6}{f'±{m["implied"]:.2f}%':>10}"
            f"{f'±{m["actual"]:.2f}%':>9}{m['kept']:>14.0%}{m['kept_low']:>14.0%}"
            f"{m['beyond']:>12.0%}{luck}"
        )
        each = "  ".join(f"{y} {kept:+.0%}" for y, kept in m["years"].items())
        lines.append(f"{'':<24}kept, by year: {each}")
    lines += ["", found["verdict"]]
    sold = found["straddle"]
    if sold:
        each = "  ".join(f"{y} {x:+.2f}" for y, x in sold["years"].items())
        lines += ["", f"The straddle, an average day by year: {each}"]
    own = found["own"]
    if own:
        lines += [
            "",
            f"The bot's own sellers so far ({own['strategies']} spread strategies, in paper): "
            f"{own['trades']} trades on {own['days']} days, {_money(own['mid'])} at the "
            f"midpoint, ${own['costs']:,.2f} of costs, {_money(own['net'])} net. Far too few "
            "to judge.",
        ]
    lines += [
        "",
        "Priced and Came: a typical day's move. Sellers kept: the share of what the whole "
        "strip of options was paid for that movement that the movement didn't take back. "
        "Moved more: the days SPY moved more than was priced.",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Do option sellers get paid? What was priced for SPY's day against what came."
    )
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--no-fetch", action="store_true", help="don't fetch Cboe's file first")
    args = parser.parse_args()
    found = save(args.data) if args.no_fetch else update(args.data)
    print(format_report(found))


if __name__ == "__main__":
    main()
