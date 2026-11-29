"""ThetaData's option prices, through the Theta Terminal on this Mac (docs/ROADMAP.md, step 1).

ThetaData sells years of every SPY option's bid and ask (the roadmap compares the vendors).
Its data comes through the Theta Terminal, a small Java program run on this Mac with the
owner's ThetaData login: ~/ThetaTerminal holds it, `start.sh` to run it and `login.sh`, which
keeps the login in `creds.txt` there, never in the project. Never read or print that file,
as with `.env`. The terminal answers on this Mac only (`URL`).

Nothing uses its prices before they're checked against the bot's own, recorded live from
tastytrade. Two checks:

- `check` (a free account can run it): ThetaData's end-of-day quote of each option the bot
  recorded against the bot's own last quote of it. Not a like-for-like test: SPY's options
  trade until 4:15 PM, and ThetaData's end of day is the last quote then, while the bot records
  until 4 PM. Found 2026-11-06: on a day SPY barely moved after 4 PM (2026-11-03) they agreed
  to a median 1.8 cents. Its latest day fills in late (`SETTLE_DAYS`).
- `check_minutes` (the Value plan): ThetaData's quote at each minute (the quote at that clock
  time) against the bot's own a second later (`LAG`, what its feed takes), every recorded day.
  A day the bot's feed came late (`quality.late_candles`) is shown apart: those days its own
  quotes were the late ones (2026-10-12 and 13 line up 15 minutes on). It `matches` when
  `MATCH_SHARE` of the option-minutes are within 5 cents on both sides and neither the spread
  nor the midpoint leans either way by more than `MAX_LEAN` (fixed 2026-11-06, when the first
  run passed: 98% within 5 cents, spreads 0.1 cent wider than the bot's, midpoints even).

`fetch` keeps every day's same-day options by the minute (from `FIRST`, on the days that had
one) in data/thetadata/minutes/, strikes within `BAND` of SPY at the open, and only once the
minute check has matched (`CHECK_FILE`). Bought data is the owner's to keep: it's out of the
nightly safe copy (one zip a day since 2020), so copy it off this disk as one archive.

    uv run python -m spy0dte.thetadata --check [--days 5]
    uv run python -m spy0dte.thetadata --check-minutes
    uv run python -m spy0dte.thetadata --fetch [--since 2020-01-01]
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
import time as time_module
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from io import StringIO
from pathlib import Path

import numpy as np

from spy0dte.models import ET

URL = "http://127.0.0.1:25503"  # the Theta Terminal's own server, on this Mac
CLOSE = time(16, 0)
NEAR = 0.01  # dollars: a quote this close to the bot's own is the same quote
CLOSE_ENOUGH = 0.05
SETTLE_DAYS = 2  # calendar days: ThetaData's latest day was still filling in at 1 AM the next
LAG = 1.0  # seconds: the bot's feed shows a quote about this long after ThetaData's stamp
MATCH_SHARE = 0.95  # of option-minutes within CLOSE_ENOUGH on both sides, for `matches`
MAX_LEAN = 0.005  # dollars: the most the spread or midpoint may lean either way on average
FIRST = date(2020, 1, 1)  # the Value plan's minute quotes start here
BAND = 50.0  # dollars either side of SPY at the open: the strikes kept
FOLDER = Path("thetadata") / "minutes"
NO_DATA = 472  # the terminal's answer for a day it has nothing of (2025-01-09, a closed day
# it lists an expiration for)
CHECK_FILE = Path("thetadata") / "check.json"


RETRIES = 5  # a server error is asked again this many times, a little later each time: on
# 2026-11-07 ThetaData's servers failed about one request in five for hours, each one fine when
# asked again


def _get(path: str, params: dict, sleep: Callable = time_module.sleep) -> str:
    query = urllib.parse.urlencode(params)
    for attempt in range(RETRIES + 1):
        try:
            with urllib.request.urlopen(f"{URL}{path}?{query}", timeout=300) as response:  # noqa: S310
                return response.read().decode()
        except urllib.error.HTTPError as e:
            if e.code < 500 or attempt == RETRIES:
                raise
            sleep(2 * (attempt + 1))
    raise AssertionError("unreachable")


def symbol_of(underlying: str, expiration: str, right: str, strike: str) -> str:
    """The option's symbol as the bot writes it (SPY261029C00769000) from ThetaData's fields:
    an expiration as 2026-10-29 or 20261029, a right as call/put or C/P, a strike in dollars."""
    expires = date.fromisoformat(expiration) if "-" in expiration else (
        datetime.strptime(expiration, "%Y%m%d").date())  # fmt: skip
    price = float(strike)
    if price > 100_000:  # an older terminal gives tenths of a cent
        price /= 1000
    return f"{underlying}{expires:%y%m%d}{right.strip()[0].upper()}{round(price * 1000):08d}"


def eod(day: date, expiration: date, get: Callable = _get) -> dict[str, tuple[float, float]]:
    """Every SPY option of `expiration`'s end-of-day bid and ask on `day`, by symbol."""
    text = get("/v3/option/history/eod", {
        "symbol": "SPY", "expiration": f"{expiration:%Y%m%d}", "start_date": f"{day:%Y%m%d}",
        "end_date": f"{day:%Y%m%d}", "format": "csv"})  # fmt: skip
    found = {}
    for row in csv.DictReader(StringIO(text)):
        try:
            symbol = symbol_of(row["symbol"], row["expiration"], row["right"], row["strike"])
            found[symbol] = (float(row["bid"]), float(row["ask"]))
        except (KeyError, TypeError, ValueError):
            continue
    return found


def recorded_last(data_dir: Path, day: date) -> dict[str, tuple[float, float]]:
    """The bot's own last quote of each option it recorded on `day` before the close: the
    same-day options' from data/quotes, the later expirations' from data/swing."""
    last: dict[str, tuple[float, float]] = {}
    close = datetime.combine(day, CLOSE, tzinfo=ET)
    for folder in ("quotes", "swing"):
        path = data_dir / folder / f"{day}.csv"
        if not path.exists():
            continue
        with open(path, newline="") as f:
            for row in csv.DictReader(f):
                symbol = row.get("symbol", "")
                if len(symbol) < 15 or not symbol.startswith("SPY"):
                    continue  # SPY itself, the indexes
                try:
                    if datetime.fromisoformat(row["ts"]) >= close:
                        continue
                    last[symbol] = (float(row["bid"]), float(row["ask"]))
                except (KeyError, TypeError, ValueError):
                    continue
    return last


def _expiration(symbol: str) -> date:
    return datetime.strptime(symbol[3:9], "%y%m%d").date()


def check(data_dir: Path, days: list[date], get: Callable = _get) -> dict:
    """ThetaData's end-of-day quotes against the bot's own last ones, on the recorded `days`:
    for same-day options and for later ones apart, how many matched and how close they are."""
    groups: dict[str, list[tuple[str, float, float]]] = {"same day": [], "later": []}
    missing = {"same day": 0, "later": 0}
    for day in days:
        ours = recorded_last(data_dir, day)
        theirs: dict[str, tuple[float, float]] = {}
        for expiration in sorted({_expiration(s) for s in ours}):
            theirs |= eod(day, expiration, get)
        for symbol, (bid, ask) in ours.items():
            group = "same day" if _expiration(symbol) == day else "later"
            if symbol not in theirs:
                missing[group] += 1
                continue
            their_bid, their_ask = theirs[symbol]
            groups[group].append((f"{day} {symbol}", their_bid - bid, their_ask - ask))
    out = {"days": [str(d) for d in days]}
    for group, rows in groups.items():
        gaps = [abs(x) for _, b, a in rows for x in (b, a)]
        out[group] = {
            "options": len(rows),
            "missing": missing[group],
            "same": round(sum(g <= NEAR + 1e-9 for g in gaps) / len(gaps), 3) if gaps else None,
            "close": round(sum(g <= CLOSE_ENOUGH + 1e-9 for g in gaps) / len(gaps), 3)
            if gaps
            else None,
            "median": round(statistics.median(gaps), 3) if gaps else None,
            "worst": sorted(rows, key=lambda r: -max(abs(r[1]), abs(r[2])))[:5],
        }
    return out


def format_check(found: dict) -> str:
    lines = [f"ThetaData's end-of-day quotes against the bot's own, {len(found['days'])} days:"]
    labels = (("same day", "Same-day options (theirs is the last quote at 4:15 PM, the bot's "
                            "before 4 PM: SPY's move between counts)"),
              ("later", "Later expirations (the same)"))  # fmt: skip
    for group, label in labels:
        g = found[group]
        if not g["options"]:
            lines.append(f"  {label}: none to compare ({g['missing']} not in ThetaData's).")
            continue
        lines.append(
            f"  {label}: {g['options']} options; bid and ask within a cent of the bot's "
            f"{g['same']:.0%} of the time, within 5 cents {g['close']:.0%}, half within "
            f"${g['median']:.2f}; {g['missing']} of the bot's weren't in ThetaData's."
        )
        for name, b, a in g["worst"][:3]:
            lines.append(f"     furthest: {name}: bid {b:+.2f}, ask {a:+.2f}")
    return "\n".join(lines)


# --- by the minute (the Value plan) ---


def minute_quotes(day: date, expiration: date, get: Callable = _get, symbol: str = "SPY"
                  ) -> dict[str, dict]:  # fmt: skip
    """Every option of `symbol`'s `expiration`, by the minute on `day`: {symbol: {minute (unix
    seconds): (bid, ask, bid size, ask size)}}. Each is the quote at that clock time."""
    text = get("/v3/option/history/quote", {
        "symbol": symbol, "expiration": f"{expiration:%Y%m%d}", "strike": "*", "right": "both",
        "date": f"{day:%Y%m%d}", "interval": "1m", "format": "csv"})  # fmt: skip
    found: dict[str, dict] = {}
    for row in csv.DictReader(StringIO(text)):
        try:
            option = symbol_of(row["symbol"], row["expiration"], row["right"], row["strike"])
            at = datetime.fromisoformat(row["timestamp"]).replace(tzinfo=ET).timestamp()
            quote = (float(row["bid"]), float(row["ask"]),
                     int(float(row["bid_size"])), int(float(row["ask_size"])))  # fmt: skip
        except (KeyError, TypeError, ValueError):
            continue
        found.setdefault(option, {})[at] = quote
    return found


def recorded_same_day(data_dir: Path, day: date) -> dict[str, tuple[list[float], list]]:
    """Every quote the bot recorded of `day`'s same-day options: {symbol: (times, quotes)}."""
    found: dict[str, tuple[list[float], list]] = {}
    path = data_dir / "quotes" / f"{day}.csv"
    if not path.exists():
        return found
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            symbol = row.get("symbol", "")
            if len(symbol) < 15 or not symbol.startswith("SPY"):
                continue
            try:
                if _expiration(symbol) != day:
                    continue
                times, quotes = found.setdefault(symbol, ([], []))
                times.append(datetime.fromisoformat(row["ts"]).timestamp())
                quotes.append((float(row["bid"]), float(row["ask"])))
            except (KeyError, TypeError, ValueError):
                continue
    return found


def _paired(theirs: dict[str, dict], ours: dict[str, tuple[list[float], list]]) -> list[tuple]:
    """(bid gap, ask gap, spread lean, midpoint lean) for each minute ThetaData quoted an option
    the bot had a fresh quote of (from the minute before), theirs less the bot's."""
    import bisect

    rows = []
    for symbol, (times, quotes) in ours.items():
        for at, (bid, ask, *_) in theirs.get(symbol, {}).items():
            i = bisect.bisect_right(times, at + LAG) - 1
            if i < 0 or at + LAG - times[i] > 60 or ask <= 0 or quotes[i][1] <= 0:
                continue
            our_bid, our_ask = quotes[i]
            rows.append((bid - our_bid, ask - our_ask, (ask - bid) - (our_ask - our_bid),
                         (bid + ask - our_bid - our_ask) / 2))  # fmt: skip
    return rows


def _measured(rows: list[tuple]) -> dict:
    gaps = [max(abs(b), abs(a)) for b, a, _, _ in rows]
    if not gaps:
        return {"minutes": 0}
    return {
        "minutes": len(rows),
        "same": round(sum(g <= NEAR + 1e-9 for g in gaps) / len(gaps), 4),
        "close": round(sum(g <= CLOSE_ENOUGH + 1e-9 for g in gaps) / len(gaps), 4),
        "spread_lean": round(statistics.fmean(r[2] for r in rows), 5),
        "mid_lean": round(statistics.fmean(r[3] for r in rows), 5),
    }


def check_minutes(data_dir: Path, days: list[date], get: Callable = _get, late=None) -> dict:
    """ThetaData's minute quotes of the same-day options against the bot's own at the same
    moment, on the recorded `days`; the days the bot's feed came late apart."""
    from spy0dte import quality

    late = late or quality.late_candles
    rows: dict[str, list] = {"days": [], "late": []}
    by_day, missing = {}, 0
    for day in days:
        ours = recorded_same_day(data_dir, day)
        if not ours:
            continue
        theirs = minute_quotes(day, day, get)
        missing += sum(s not in theirs for s in ours)
        paired = _paired(theirs, ours)
        group = "late" if late(data_dir, day) else "days"
        rows[group] += paired
        by_day[str(day)] = {"group": group} | _measured(paired)
    found = {"checked": datetime.now(ET).isoformat(timespec="seconds"), "days": by_day,
             "missing": missing, "all": _measured(rows["days"]),
             "late": _measured(rows["late"])}  # fmt: skip
    a = found["all"]
    found["matches"] = bool(
        a["minutes"] and a["close"] >= MATCH_SHARE and abs(a["spread_lean"]) <= MAX_LEAN
        and abs(a["mid_lean"]) <= MAX_LEAN)  # fmt: skip
    return found


def format_minutes(found: dict) -> str:
    a, n = found["all"], sum(d["group"] == "days" for d in found["days"].values())
    if not a["minutes"]:
        return "No recorded day to set ThetaData's minute quotes against."
    lines = [
        f"ThetaData's minute quotes against the bot's own, {n} recorded days, "
        f"{a['minutes']:,} option-minutes: both sides within a cent {a['same']:.0%}, within 5 "
        f"cents {a['close']:.0%}. Their spread {a['spread_lean'] * 100:+.2f} cents against the "
        f"bot's, their midpoint {a['mid_lean'] * 100:+.2f} cents.",
    ]
    late = [d for d, v in found["days"].items() if v["group"] == "late"]
    if late:
        lines.append(f"  Left apart, the bot's own feed came late: {', '.join(late)}"
                     f" (within 5 cents {found['late']['close']:.0%}).")  # fmt: skip
    worst = sorted(((v["close"], d) for d, v in found["days"].items()
                    if v["group"] == "days" and v["minutes"]))[:3]  # fmt: skip
    if worst:
        lines.append("  Least alike: " + ", ".join(f"{d} ({c:.0%})" for c, d in worst) + ".")
    if found["missing"]:
        lines.append(f"  {found['missing']} of the bot's options weren't in ThetaData's.")
    lines.append("It matches: its prices can be used." if found["matches"] else
                 "It doesn't match: nothing uses its prices.")  # fmt: skip
    return "\n".join(lines)


def checked(data_dir: Path) -> dict | None:
    """The last minute check kept, or None."""
    try:
        return json.loads((data_dir / CHECK_FILE).read_text())
    except (OSError, ValueError):
        return None


def _keep(quotes: dict[str, dict]) -> tuple[list[str], np.ndarray, np.ndarray] | None:
    """The options within BAND of SPY at the open (the strike where a call and its put cost the
    same, each at its first quote: in 2020 the 9:30 one is often blank), as (symbols, minutes,
    [bid, ask, bid size, ask size] by option and minute; bid and ask in cents, -1 where it
    wasn't quoted, a blank quote included)."""
    mids: dict[tuple[str, float], float] = {}
    for symbol, by_minute in quotes.items():
        quoted = [t for t, (_, ask, *_) in by_minute.items() if ask > 0]
        if quoted:
            bid, ask, *_ = by_minute[min(quoted)]
            mids[(symbol[9], int(symbol[-8:]) / 1000)] = (bid + ask) / 2
    pairs = [(abs(mids[("C", k)] - mids[("P", k)]), k) for (r, k) in mids if r == "C"
             and ("P", k) in mids]  # fmt: skip
    if not pairs:
        return None
    middle = min(pairs)[1]
    symbols = sorted(s for s in quotes if abs(int(s[-8:]) / 1000 - middle) <= BAND)
    minutes = np.array(sorted({t for s in symbols for t in quotes[s]}), dtype=np.int64)
    at = {t: i for i, t in enumerate(minutes.tolist())}
    table = np.full((len(symbols), len(minutes), 4), -1, dtype=np.int32)
    for i, s in enumerate(symbols):
        for t, (bid, ask, bid_size, ask_size) in quotes[s].items():
            if ask > 0:  # a blank quote (no bid, no ask) stays -1, never a free option
                table[i, at[int(t)]] = (round(bid * 100), round(ask * 100), bid_size, ask_size)
    return symbols, minutes, table


def _path(data_dir: Path, day: date) -> Path:
    return data_dir / FOLDER / f"{day}.npz"


# --- the options a few days out (2026-11-07, the owner's: day trades in options 1 to 7 days
# from expiry, which lose less to time decay than same-day ones) ---

NEAR_FOLDER = Path("thetadata") / "near"
NEAR_DAYS = 7  # calendar days to expiry: the options expiring 1 to this many days later


def near_expirations(listed: list[date], day: date) -> list[date]:
    """The expirations 1 to `NEAR_DAYS` calendar days after `day`."""
    return [e for e in listed if day < e <= day + timedelta(days=NEAR_DAYS)]


def _merged(tables: list[tuple]) -> tuple[list[str], np.ndarray, np.ndarray]:
    """Several expirations' kept minutes (`_keep`) as one: every minute any was quoted."""
    minutes = np.array(sorted({int(m) for _, ms, _ in tables for m in ms.tolist()}),
                       dtype=np.int64)  # fmt: skip
    at = {m: i for i, m in enumerate(minutes.tolist())}
    symbols = [s for found, _, _ in tables for s in found]
    table = np.full((len(symbols), len(minutes), 4), -1, dtype=np.int32)
    row = 0
    for found, ms, quotes in tables:
        columns = [at[int(m)] for m in ms.tolist()]
        table[row : row + len(found)][:, columns] = quotes
        row += len(found)
    return symbols, minutes, table


def _near_path(data_dir: Path, day: date) -> Path:
    return data_dir / NEAR_FOLDER / f"{day}.npz"


def load_near(data_dir: Path, day: date) -> tuple[list[str], np.ndarray, np.ndarray] | None:
    """A kept day's options 1 to `NEAR_DAYS` days out, laid out as `load_minutes`'s (an empty
    day: no symbols), or None."""
    path = _near_path(data_dir, day)
    if not path.exists():
        return None
    with np.load(path, allow_pickle=False) as saved:
        return [str(s) for s in saved["symbols"]], saved["minutes"], saved["quotes"]


def fetch_near(data_dir: Path, since: date = FIRST, today: date | None = None,
               get: Callable = _get, log=print) -> int:  # fmt: skip
    """Keep each trading day from `since`, newest first, with its options expiring 1 to
    `NEAR_DAYS` calendar days later, by the minute: each expiration's strikes within `BAND` of
    SPY at the open (`_keep`), all in one file a day. Settled days only, and refused until the
    minute check has matched, as `fetch`. Returns how many days were kept."""
    from spy0dte.holidays import is_trading_day

    found = checked(data_dir)
    if not (found and found.get("matches")):
        log("Not fetched: run the minute check first (--check-minutes); it has to match.")
        return 0
    today = today or datetime.now(ET).date()
    last = today - timedelta(days=SETTLE_DAYS)
    listed = expirations(get)
    days = [since + timedelta(days=k) for k in range((last - since).days + 1)]
    days = [d for d in reversed(days) if is_trading_day(d) and not _near_path(data_dir, d).exists()
            and near_expirations(listed, d)]  # fmt: skip
    if not days:
        log("Every day is kept already.")
        return 0
    log(f"Fetching {len(days)} days of the options 1 to {NEAR_DAYS} days out, by the minute, "
        f"{days[0]} back to {days[-1]}...")  # fmt: skip
    (data_dir / NEAR_FOLDER).mkdir(parents=True, exist_ok=True)
    kept = 0
    for n, day in enumerate(days, 1):
        tables = []
        for expiration in near_expirations(listed, day):
            try:
                table = _keep(minute_quotes(day, expiration, get))
            except urllib.error.HTTPError as e:
                if e.code != NO_DATA:
                    raise
                continue
            if table is not None:
                tables.append(table)
        if tables:
            symbols, minutes, quotes = _merged(tables)
        else:  # nothing quoted (a closed day): kept empty, so it isn't asked again
            symbols, minutes = [], np.zeros(0, dtype=np.int64)
            quotes = np.zeros((0, 0, 4), dtype=np.int32)
        path = _near_path(data_dir, day)
        partial = path.with_suffix(".part.npz")
        np.savez_compressed(partial, symbols=np.array(symbols, dtype=str), minutes=minutes,
                            quotes=quotes)  # fmt: skip
        partial.replace(path)  # never a half-written day
        kept += 1
        if n % 25 == 0 or n == len(days):
            log(f"  {n} of {len(days)} done ({day}: {len(symbols)} options, "
                f"{len(tables)} expirations)")  # fmt: skip
    return kept


def load_minutes(data_dir: Path, day: date) -> tuple[list[str], np.ndarray, np.ndarray] | None:
    """A kept day: (symbols, minutes in unix seconds, [bid, ask, bid size, ask size] by option
    and minute, bid and ask in cents, -1 where it wasn't quoted), or None."""
    path = _path(data_dir, day)
    if not path.exists():
        return None
    with np.load(path, allow_pickle=False) as saved:
        return [str(s) for s in saved["symbols"]], saved["minutes"], saved["quotes"]


def expirations(get: Callable = _get, symbol: str = "SPY") -> list[date]:
    text = get("/v3/option/list/expirations", {"symbol": symbol, "format": "csv"})
    found = []
    for row in csv.DictReader(StringIO(text)):
        try:
            found.append(date.fromisoformat(row["expiration"].strip()))
        except (KeyError, AttributeError, ValueError):
            continue
    return sorted(found)


QQQ_FOLDER = Path("thetadata") / "qqq" / "minutes"  # 2026-11-29: QQQ's same-day options, for
# docs/QQQ.md (a market none of the strategies was built on), before the plan ends


def fetch(data_dir: Path, since: date = FIRST, today: date | None = None, get: Callable = _get,
          log=print, symbol: str = "SPY", folder: Path = FOLDER) -> int:  # fmt: skip
    """Keep every day from `since` that had a same-day option of `symbol` and isn't kept yet in
    `folder`, settled days only. Refused until the minute check (SPY's, against the bot's own
    recording) has matched. Returns how many days were kept."""
    found = checked(data_dir)
    if not (found and found.get("matches")):
        log("Not fetched: run the minute check first (--check-minutes); it has to match.")
        return 0
    today = today or datetime.now(ET).date()
    last = today - timedelta(days=SETTLE_DAYS)

    def path_of(day: date) -> Path:
        return data_dir / folder / f"{day}.npz"

    days = [d for d in expirations(get, symbol) if since <= d <= last
            and not path_of(d).exists()]  # fmt: skip
    if not days:
        log("Every day is kept already.")
        return 0
    log(
        f"Fetching {len(days)} days of {symbol}'s same-day options by the minute, "
        f"{days[0]} to {days[-1]}..."
    )
    (data_dir / folder).mkdir(parents=True, exist_ok=True)
    kept = 0
    for n, day in enumerate(days, 1):
        try:
            table = _keep(minute_quotes(day, day, get, symbol))
        except urllib.error.HTTPError as e:
            if e.code != NO_DATA:
                raise
            log(f"  {day}: ThetaData has nothing that day (the market was closed), skipped")
            continue
        if table is None:
            log(f"  {day}: nothing quoted, skipped")
            continue
        symbols, minutes, quotes = table
        path = path_of(day)
        partial = path.with_suffix(".part.npz")
        np.savez_compressed(partial, symbols=np.array(symbols), minutes=minutes, quotes=quotes)
        partial.replace(path)  # never a half-written day
        kept += 1
        if n % 25 == 0 or n == len(days):
            log(f"  {n} of {len(days)} done ({day}: {len(symbols)} options)")
    return kept


# --- what traded, and what's held (2026-11-07, the owner's: "download any of the data that
# might help", for testing the strategies that read option flows over the years) ---

VOLUME_FOLDER = Path("thetadata") / "volume"


def minute_trades(day: date, expiration: date, get: Callable = _get) -> dict[str, dict]:
    """Every SPY option of `expiration` traded on `day`, by the minute: {symbol: {minute
    (unix seconds, its start): (volume, trades, volume-weighted price, close)}}, the minutes
    it traded in only."""
    text = get("/v3/option/history/ohlc", {
        "symbol": "SPY", "expiration": f"{expiration:%Y%m%d}", "strike": "*", "right": "both",
        "date": f"{day:%Y%m%d}", "interval": "1m", "format": "csv"})  # fmt: skip
    found: dict[str, dict] = {}
    for row in csv.DictReader(StringIO(text)):
        try:
            volume = int(float(row["volume"]))
            if volume <= 0:
                continue
            symbol = symbol_of(row["symbol"], row["expiration"], row["right"], row["strike"])
            at = datetime.fromisoformat(row["timestamp"]).replace(tzinfo=ET).timestamp()
            found.setdefault(symbol, {})[at] = (
                volume,
                int(float(row["count"])),
                float(row["vwap"]),
                float(row["close"]),
            )
        except (KeyError, TypeError, ValueError):
            continue
    return found


def open_interest(day: date, expiration: date, get: Callable = _get) -> dict[str, int]:
    """Each SPY option of `expiration`'s open interest as reported early on `day` (the
    contracts held at the end of the day before)."""
    text = get("/v3/option/history/open_interest", {
        "symbol": "SPY", "expiration": f"{expiration:%Y%m%d}", "strike": "*", "right": "both",
        "date": f"{day:%Y%m%d}", "format": "csv"})  # fmt: skip
    found = {}
    for row in csv.DictReader(StringIO(text)):
        try:
            symbol = symbol_of(row["symbol"], row["expiration"], row["right"], row["strike"])
            found[symbol] = int(float(row["open_interest"]))
        except (KeyError, TypeError, ValueError):
            continue
    return found


def _volume_path(data_dir: Path, day: date) -> Path:
    return data_dir / VOLUME_FOLDER / f"{day}.npz"


def _kept_symbols(data_dir: Path, day: date) -> list[str]:
    """The options whose quotes are kept for `day`: the same-day ones and those 1 to
    `NEAR_DAYS` days out."""
    out = []
    for found in (load_minutes(data_dir, day), load_near(data_dir, day)):
        if found is not None:
            out += found[0]
    return out


def load_volume(data_dir: Path, day: date) -> tuple[list[str], np.ndarray, np.ndarray,
                                                     np.ndarray] | None:  # fmt: skip
    """A kept day's trading: (symbols, minutes in unix seconds, [volume, trades, volume-weighted
    price in cents, close in cents] by option and minute, 0 volume and -1 prices where it didn't
    trade, open interest by option, -1 where none was reported), or None."""
    path = _volume_path(data_dir, day)
    if not path.exists():
        return None
    with np.load(path, allow_pickle=False) as saved:
        return ([str(s) for s in saved["symbols"]], saved["minutes"], saved["trades"],
                saved["open_interest"])  # fmt: skip


def fetch_volume(data_dir: Path, since: date = FIRST, today: date | None = None,
                 get: Callable = _get, log=print) -> int:  # fmt: skip
    """Keep, for each day whose option quotes are kept (`FOLDER`, `NEAR_FOLDER`), newest first,
    those same options' volume and trades by the minute and their open interest that morning,
    one file a day. Returns how many days were kept."""
    today = today or datetime.now(ET).date()
    last = today - timedelta(days=SETTLE_DAYS)
    days = sorted({date.fromisoformat(p.name[:10]) for folder in (FOLDER, NEAR_FOLDER)
                   for p in (data_dir / folder).glob("*.npz") if not p.name.endswith(".part.npz")
                   and since <= date.fromisoformat(p.name[:10]) <= last}, reverse=True)  # fmt: skip
    days = [d for d in days if not _volume_path(data_dir, d).exists()]
    if not days:
        log("Every day is kept already.")
        return 0
    log(f"Fetching {len(days)} days of option volume and open interest, {days[0]} back to "
        f"{days[-1]}...")  # fmt: skip
    (data_dir / VOLUME_FOLDER).mkdir(parents=True, exist_ok=True)
    kept = 0
    for n, day in enumerate(days, 1):
        symbols = _kept_symbols(data_dir, day)
        wanted = set(symbols)
        traded: dict[str, dict] = {}
        held: dict[str, int] = {}
        for expiration in sorted({_expiration(s) for s in symbols}):
            for ask in (minute_trades, open_interest):
                try:
                    found = ask(day, expiration, get)
                except urllib.error.HTTPError as e:
                    if e.code != NO_DATA:
                        raise
                    continue
                target = traded if ask is minute_trades else held
                target.update({s: v for s, v in found.items() if s in wanted})
        minutes = np.array(sorted({int(t) for v in traded.values() for t in v}), dtype=np.int64)
        at = {t: i for i, t in enumerate(minutes.tolist())}
        table = np.zeros((len(symbols), len(minutes), 4), dtype=np.int32)
        table[:, :, 2:] = -1
        for i, s in enumerate(symbols):
            for t, (volume, count, vwap, close) in traded.get(s, {}).items():
                table[i, at[int(t)]] = (volume, count, round(vwap * 100), round(close * 100))
        oi = np.array([held.get(s, -1) for s in symbols], dtype=np.int64)
        path = _volume_path(data_dir, day)
        partial = path.with_suffix(".part.npz")
        np.savez_compressed(partial, symbols=np.array(symbols, dtype=str), minutes=minutes,
                            trades=table, open_interest=oi)  # fmt: skip
        partial.replace(path)  # never a half-written day
        kept += 1
        if n % 25 == 0 or n == len(days):
            log(f"  {n} of {len(days)} done ({day}: {len(traded)} of {len(symbols)} options "
                f"traded, {int(table[:, :, 0].sum()):,} contracts)")  # fmt: skip
    return kept


CHAIN_FOLDER = Path("thetadata") / "chain"


def chain(day: date, get: Callable = _get) -> dict[str, tuple]:
    """Every SPY option of every expiration on `day`: (open interest early that morning, then
    that day's end-of-day bid, ask, last price and volume), by symbol. Two requests."""
    found: dict[str, list] = {}
    text = get("/v3/option/history/open_interest", {
        "symbol": "SPY", "expiration": "*", "date": f"{day:%Y%m%d}", "format": "csv"})  # fmt: skip
    for row in csv.DictReader(StringIO(text)):
        try:
            symbol = symbol_of(row["symbol"], row["expiration"], row["right"], row["strike"])
            found.setdefault(symbol, [-1, np.nan, np.nan, np.nan, 0])[0] = int(
                float(row["open_interest"])
            )
        except (KeyError, TypeError, ValueError):
            continue
    text = get("/v3/option/history/eod", {
        "symbol": "SPY", "expiration": "*", "start_date": f"{day:%Y%m%d}",
        "end_date": f"{day:%Y%m%d}", "format": "csv"})  # fmt: skip
    for row in csv.DictReader(StringIO(text)):
        try:
            symbol = symbol_of(row["symbol"], row["expiration"], row["right"], row["strike"])
            kept = found.setdefault(symbol, [-1, np.nan, np.nan, np.nan, 0])
            kept[1:] = [float(row["bid"]), float(row["ask"]), float(row["close"]),
                        int(float(row["volume"]))]  # fmt: skip
        except (KeyError, TypeError, ValueError):
            continue
    return {s: tuple(v) for s, v in found.items()}


def _chain_path(data_dir: Path, day: date) -> Path:
    return data_dir / CHAIN_FOLDER / f"{day}.npz"


def load_chain(data_dir: Path, day: date) -> dict[str, np.ndarray] | None:
    """A kept day's whole option chain: symbols, open interest that morning (-1 where none was
    reported), and that day's end-of-day bid, ask, last price (NaN where none) and volume."""
    path = _chain_path(data_dir, day)
    if not path.exists():
        return None
    with np.load(path, allow_pickle=False) as saved:
        return {k: saved[k] for k in saved.files}


def fetch_chain(data_dir: Path, first: date, last: date, get: Callable = _get, log=print) -> int:
    """Keep each trading day's whole chain from `first` to `last`, one file a day (for the
    day-type research: docs/DAY-TYPES.md). Returns how many days were kept."""
    from spy0dte import holidays

    days = [first + timedelta(days=k) for k in range((last - first).days + 1)]
    days = [d for d in days if holidays.is_trading_day(d) and not _chain_path(data_dir, d).exists()]
    (data_dir / CHAIN_FOLDER).mkdir(parents=True, exist_ok=True)
    kept = 0
    for n, day in enumerate(days, 1):
        try:
            found = chain(day, get)
        except urllib.error.HTTPError as e:
            if e.code != NO_DATA:
                raise
            continue
        symbols = sorted(found)
        rows = [found[s] for s in symbols]
        path = _chain_path(data_dir, day)
        partial = path.with_suffix(".part.npz")
        np.savez_compressed(
            partial, symbols=np.array(symbols, dtype=str),
            open_interest=np.array([r[0] for r in rows], dtype=np.int64),
            bid=np.array([r[1] for r in rows], dtype=np.float32),
            ask=np.array([r[2] for r in rows], dtype=np.float32),
            close=np.array([r[3] for r in rows], dtype=np.float32),
            volume=np.array([r[4] for r in rows], dtype=np.int64))  # fmt: skip
        partial.replace(path)  # never a half-written day
        kept += 1
        if n % 25 == 0 or n == len(days):
            log(f"  {n} of {len(days)} days kept, to {day} ({len(symbols):,} options)")
    return kept


# The owner's Value plan was cancelled on 2026-11-06 and runs about a month more; the evening
# run keeps each new day's minutes until this day (change it if the plan is taken again).
KEEP_UNTIL = date(2026, 12, 10)


def keep_new(data_dir: Path, today: date | None = None, get: Callable = _get, log=print) -> str:
    """The evening run's: the days since the latest kept, while the Theta Terminal runs and
    until `KEEP_UNTIL`. Returns what happened in a few words; a terminal that isn't running or
    a plan that has ended is said, never raised."""
    today = today or datetime.now(ET).date()
    if today > KEEP_UNTIL:
        return "ThetaData's plan has ended: no new minutes"
    kept = sorted(date.fromisoformat(p.name[:10]) for p in (data_dir / FOLDER).glob("*.npz")
                  if not p.name.endswith(".part.npz"))  # fmt: skip
    if not kept:
        return "no ThetaData minutes kept yet: nothing to add to"
    try:
        found = fetch(data_dir, kept[-1] + timedelta(days=1), today, get, log)
    except urllib.error.HTTPError as e:
        return f"ThetaData refused ({e.code}): the plan may have ended"
    except OSError:
        return "the Theta Terminal isn't running: no new minutes (zsh ~/ThetaTerminal/start.sh)"
    try:  # ...and the options a few days out, the last fortnight (older ones: --fetch-near)
        near = fetch_near(data_dir, today - timedelta(days=14), today, get, log)
    except OSError as e:
        return f"ThetaData's minutes: {found} new; a few days out: refused ({e})"[:200]
    return (f"ThetaData's minutes: {found} new day{'' if found == 1 else 's'} kept, "
            f"{near} of the options a few days out")  # fmt: skip


def main() -> None:
    parser = argparse.ArgumentParser(description="ThetaData's option prices, checked.")
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--check", action="store_true", help="its end-of-day quotes, checked")
    parser.add_argument("--days", type=int, default=5, help="the latest recorded days to check")
    parser.add_argument(
        "--check-minutes",
        action="store_true",
        help="its minute quotes against every recorded day (the Value plan)",
    )
    parser.add_argument("--fetch", action="store_true", help="keep its minute quotes since --since")
    parser.add_argument(
        "--fetch-volume",
        action="store_true",
        help="keep the kept options' volume by the minute and open interest, since --since",
    )
    parser.add_argument(
        "--fetch-near",
        action="store_true",
        help="keep the options 1 to 7 days out, by the minute, since --since",
    )
    parser.add_argument(
        "--fetch-chain",
        action="store_true",
        help="keep every option's open interest and end-of-day prices, --since to --until",
    )
    parser.add_argument(
        "--fetch-qqq",
        action="store_true",
        help="keep QQQ's same-day options by the minute since --since (docs/QQQ.md)",
    )
    parser.add_argument("--since", type=date.fromisoformat, default=FIRST)
    parser.add_argument("--until", type=date.fromisoformat, default=None)
    args = parser.parse_args()
    if not (args.check or args.check_minutes or args.fetch or args.fetch_near or args.fetch_volume
            or args.fetch_chain or args.fetch_qqq):  # fmt: skip
        parser.print_help()
        return
    recorded = sorted(date.fromisoformat(p.stem) for p in (args.data / "quotes").glob("*.csv"))
    today = datetime.now(ET).date()
    settled = [d for d in recorded if d <= today - timedelta(days=SETTLE_DAYS)]
    try:
        if args.check:
            print(format_check(check(args.data, settled[-args.days :])))
        if args.check_minutes:
            found = check_minutes(args.data, settled)
            (args.data / CHECK_FILE).parent.mkdir(parents=True, exist_ok=True)
            (args.data / CHECK_FILE).write_text(json.dumps(found, indent=1))
            print(format_minutes(found))
        if args.fetch:
            fetch(args.data, args.since, today)
        if args.fetch_qqq:
            fetch(args.data, args.since, today, symbol="QQQ", folder=QQQ_FOLDER,
                  log=lambda s: print(s, flush=True))  # fmt: skip
        if args.fetch_near:
            fetch_near(args.data, args.since, today)
        if args.fetch_volume:
            fetch_volume(args.data, args.since, today)
        if args.fetch_chain:
            until = args.until or today - timedelta(days=SETTLE_DAYS)
            fetch_chain(args.data, args.since, until, log=lambda s: print(s, flush=True))
    except OSError as e:
        print(f"Couldn't reach the Theta Terminal ({e}). Start it first: "
              "zsh ~/ThetaTerminal/start.sh", file=sys.stderr)  # fmt: skip
        sys.exit(1)


if __name__ == "__main__":
    main()
