"""Stocks in play: The One's next lead (2026-11-06, the owner: "try that more research"), the
5-minute opening range breakout on the day's stocks in play, as published by Zarattini, Barbon
and Aziz, "A Profitable Day Trading Strategy For The U.S. Equity Market" (2024, Swiss Finance
Institute research paper 24-98). Over 2016-2023 they report 41.6% a year after $0.0035 a share,
a Sharpe ratio of 2.81. It's tested by The One's rules (the_one.py: explored on 2023-2024,
checked once on 2025 to 2026-11-04, the years kept apart once if it passes).

The rule, as published:
- The stocks: each day, of US stocks opening above $5 (`MIN_PRICE`), trading at least 1,000,000
  shares a day on average over the 14 days before (`MIN_VOLUME`, `DAYS`) and with a 14-day
  average true range over $0.50 (`MIN_ATR`), those whose first 5 minutes traded at least their
  average first 5 minutes of the 14 days before (relative volume, `MIN_RELATIVE`): the 20 with
  the highest relative volume (`TOP`).
- Each one is traded the way its first 5 minutes went: up (closing above where it opened), a buy
  stop at their high; down, a sell stop at their low; even, nothing.
- Once in, a stop 10% of the average true range from the fill (`STOP_ATR`); otherwise out at
  4 PM.
- Each of the 20 places is a twentieth of the account: sized to lose 1% of that at the stop
  (`RISK`), at most 4 times it in shares (`MAX_LEVERAGE`).

Fills here are pessimistic, as the simulated broker's: a stop order fills at its price or at
the minute's open if that's past it, a cent a share worse (`SLIP`); a stop the entry's own minute
reached counts as hit; and the fees on every sale (the_one.share_fee). Half days aren't traded.

The stocks are the US-listed ones on Alpaca's list, active or not: listed on NYSE, Nasdaq or NYSE
American, a symbol of letters, and not a fund by its name (`stock`). That list leaves out most
companies that have since merged or failed (found 2026-12-22: 27 of 35 checked by name), so this was
partly a test of the survivors; night_and_day.py adds them. Prices are as traded, not adjusted for
splits since, so the $5 and the cent are what they were then. They come from Alpaca with the owner's
keys (as the minute history's), into the minute history's Alpaca folder (`FOLDER`, out of the safe
copy: Alpaca has them again):
- assets.json: the stocks;
- daily-FIRST-LAST.npz: every stock's daily candles (`fetch_daily`);
- opening/DAY.csv: the first 5 minutes of every stock that's a candidate within the 14 days
  after DAY (so each candidate's relative volume can be worked out: `fetch_opening`);
- minutes/DAY.csv.gz: the minutes of the `FETCH_TOP` stocks with the highest relative volume
  (`fetch_minutes`), so the rule's sensitivity to how many it trades can be checked too.
It only measures: nothing here trades.

What the exploring years showed (2023-2024, 497 days, 7,941 trades; 2026-11-06): the rule loses.
As published, with these fills, -$46,852 on a $25,000 account, every month red: a stop a tenth of
a day's range is so tight that the entry's own minute reached it 58% of the time, and a minute's
candle can't say whether that came before the entry (`strict`, counted as hit). Not counting
the entry minute at all, it still lost (-0.05 R a trade, $10.53 a day). With no slippage and no
fees it made +0.13 R a trade: the edge the paper reports needs fills a retail trader doesn't get.
Wider stops (`stop_atr`) lost less but never made money beyond luck (a whole day's range: $0.99 a
day). So it wasn't written down as an idea, and no check was used.

    uv run python -m spy0dte.in_play --fetch FIRST LAST
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import math
import time as clock
import urllib.parse
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

import numpy as np

from spy0dte import history, holidays
from spy0dte.models import ET

FOLDER = Path(history.HISTORY_DIR) / history.ALPACA / "stocks"
ASSETS = FOLDER / "assets.json"
OPENING = FOLDER / "opening"
MINUTES = FOLDER / "minutes"
TRADING_API = "https://paper-api.alpaca.markets"  # only to list the stocks: never an order
EXCHANGES = ("NYSE", "NASDAQ", "AMEX")
FUND_WORDS = ("ETF", "ETN", "Fund", "iShares", "SPDR", "ProShares", "Direxion")

MIN_PRICE = 5.0
MIN_VOLUME = 1_000_000
MIN_ATR = 0.50
MIN_RELATIVE = 1.0
DAYS = 14
TOP = 20
FETCH_TOP = 40
STOP_ATR = 0.10
RISK = 0.01
MAX_LEVERAGE = 4.0
SLIP = 0.01
BATCH = 300  # symbols a request for one day's first 5 minutes (at 1,000 Alpaca timed out)
DAILY_BATCH = 100  # symbols a request for daily candles: every page repeats the list
WORKERS = 4  # requests at once (Alpaca's free plan allows 200 a minute)
OPEN = time(9, 30)
OPENING_END = time(9, 35)
SESSION = 390


def stock(asset: dict) -> bool:
    """Whether one of Alpaca's assets is a listed stock, not a fund."""
    symbol = asset.get("symbol", "")
    return (
        asset.get("exchange") in EXCHANGES
        and symbol.replace(".", "").isalpha()
        and not any(word in asset.get("name", "") for word in FUND_WORDS)
    )


# --- Alpaca ---


def _get_retrying(url: str, keys, get, wait) -> dict:
    for tries in range(6):
        try:
            return get(url, keys)
        except (history.AlpacaError, OSError) as e:
            status = getattr(e, "status", 0)  # 0: the connection itself failed
            if not (status == 429 or status >= 500 or status == 0) or tries == 5:
                raise
            wait(20 * (tries + 1))  # too many requests, or Alpaca's side timed out: pause
    raise AssertionError("unreachable")


def bars_pages(query: dict, keys, get=None, wait=clock.sleep) -> Iterator[dict[str, list[dict]]]:
    """Alpaca's candles for several symbols (`query`'s), a page at a time: {symbol: rows}."""
    get = get or history._alpaca_get
    query = dict(query)
    while True:
        data = _get_retrying(f"{history.ALPACA_URL}?{urllib.parse.urlencode(query)}", keys, get,
                             wait)  # fmt: skip
        yield data.get("bars") or {}
        token = data.get("next_page_token")
        if not token:
            return
        query["page_token"] = token


def _stamp(t: datetime) -> str:
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _query(symbols: list[str], timeframe: str, start: datetime, end: datetime) -> dict:
    return {"symbols": ",".join(symbols), "timeframe": timeframe, "start": _stamp(start),
            "end": _stamp(end), "limit": 10_000, "adjustment": "raw", "feed": "sip",
            "sort": "asc"}  # fmt: skip


def _at(day: date, when: time) -> datetime:
    return datetime.combine(day, when, tzinfo=ET)


def _day_of(row: dict) -> date:
    return datetime.fromisoformat(row["t"].replace("Z", "+00:00")).astimezone(ET).date()


def _keys(keys):
    keys = keys or history.alpaca_keys()
    if keys is None:
        raise SystemExit("No Alpaca keys: set them up with spy0dte-history --alpaca-keys.")
    return keys


def fetch_assets(data_dir: Path, keys=None, get=None) -> list[dict]:
    """The stocks Alpaca lists, active or not, kept in ASSETS (most merged ones are missing)."""
    keys, get = _keys(keys), get or history._alpaca_get
    found = []
    for status in ("active", "inactive"):
        url = f"{TRADING_API}/v2/assets?status={status}&asset_class=us_equity"
        found += [{"symbol": a["symbol"], "name": a.get("name", ""), "exchange": a["exchange"],
                   "status": a.get("status", status)}
                  for a in _get_retrying(url, keys, get, clock.sleep) if stock(a)]  # fmt: skip
    path = data_dir / ASSETS
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(found))
    return found


def symbols_of(data_dir: Path) -> list[str]:
    return sorted({a["symbol"] for a in json.loads((data_dir / ASSETS).read_text())})


# --- daily candles ---


@dataclass
class Daily:
    """Every stock's daily candles: `symbols` by `days`, NaN where a stock didn't trade."""

    symbols: list[str]
    days: list[date]
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    volume: np.ndarray

    def index(self) -> dict[str, int]:
        return {s: i for i, s in enumerate(self.symbols)}


def _daily_path(data_dir: Path, first: date, last: date) -> Path:
    return data_dir / FOLDER / f"daily-{first}-{last}.npz"


def fetch_daily(data_dir: Path, first: date, last: date, keys=None, get=None,
                log=print) -> Daily:  # fmt: skip
    """Every stock's daily candles from `first` to `last`, as traded, kept in one file."""
    keys = _keys(keys)
    symbols = symbols_of(data_dir)
    rows: dict[str, dict[date, list[float]]] = {}
    start, end = _at(first, time(0)), _at(last, time(23, 59))
    for k in range(0, len(symbols), DAILY_BATCH):
        query = _query(symbols[k : k + DAILY_BATCH], "1Day", start, end)
        for page in bars_pages(query, keys, get):
            for symbol, bars in page.items():
                mine = rows.setdefault(symbol, {})
                for b in bars:
                    mine[_day_of(b)] = [b["o"], b["h"], b["l"], b["c"], b["v"]]
        if (k // DAILY_BATCH) % 10 == 9 or k + DAILY_BATCH >= len(symbols):
            log(f"Daily candles: {min(k + DAILY_BATCH, len(symbols))} of {len(symbols)} stocks.")
    daily = _assemble(rows)
    save_daily(_daily_path(data_dir, first, last), daily)
    return daily


def _assemble(rows: dict[str, dict[date, list[float]]]) -> Daily:
    symbols = sorted(rows)
    days = sorted({d for mine in rows.values() for d in mine})
    at = {d: j for j, d in enumerate(days)}
    table = np.full((5, len(symbols), len(days)), np.nan, dtype=np.float32)
    for i, symbol in enumerate(symbols):
        for d, values in rows[symbol].items():
            table[:, i, at[d]] = values
    return Daily(symbols, days, *table)


def save_daily(path: Path, daily: Daily) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    days = np.array([str(d) for d in daily.days])
    np.savez_compressed(path, symbols=np.array(daily.symbols), days=days, open=daily.open,
                        high=daily.high, low=daily.low, close=daily.close,
                        volume=daily.volume)  # fmt: skip


def load_daily(data_dir: Path) -> Daily | None:
    """The daily candles kept (the file covering the most days)."""
    files = sorted((data_dir / FOLDER).glob("daily-*.npz"))
    if not files:
        return None
    with np.load(max(files, key=lambda p: p.stat().st_size)) as f:
        days = [date.fromisoformat(str(d)) for d in f["days"]]
        return Daily([str(s) for s in f["symbols"]], days, f["open"], f["high"], f["low"],
                     f["close"], f["volume"])  # fmt: skip


def candidates(daily: Daily) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Before each day's open, which stocks pass the volume and ATR filters, from the `DAYS`
    days before it only: (passes, average volume, ATR), each symbols by days."""
    n, m = daily.close.shape
    passes = np.zeros((n, m), dtype=bool)
    average = np.full((n, m), np.nan)
    atr = np.full((n, m), np.nan)
    before = np.concatenate([np.full((n, 1), np.nan), daily.close[:, :-1]], axis=1)
    gaps = np.fmax(np.abs(daily.high - before), np.abs(daily.low - before))
    true_range = np.fmax(daily.high - daily.low, gaps)
    true_range[np.isnan(before)] = np.nan
    for j in range(DAYS, m):
        window = slice(j - DAYS, j)
        average[:, j] = np.mean(daily.volume[:, window], axis=1)  # NaN unless it traded every day
        atr[:, j] = np.mean(true_range[:, window], axis=1)
    with np.errstate(invalid="ignore"):
        passes = (average >= MIN_VOLUME) & (atr > MIN_ATR)
    return passes, average, atr


# --- the first five minutes ---


def _opening_path(data_dir: Path, day: date) -> Path:
    return data_dir / OPENING / f"{day}.csv"


def to_fetch(daily: Daily, passes: np.ndarray) -> dict[date, list[str]]:
    """For each day, the stocks whose first 5 minutes are needed: those that are candidates
    that day or in the `DAYS` days after (their relative volume looks back that far)."""
    n, m = passes.shape
    out = {}
    for j, day in enumerate(daily.days):
        if history.early_close(day):
            continue
        ahead = passes[:, j : j + DAYS + 2].any(axis=1)  # a half day between adds one
        out[day] = [daily.symbols[i] for i in np.flatnonzero(ahead)]
    return out


def fetch_opening(data_dir: Path, wanted: dict[date, list[str]], keys=None, get=None,
                  workers: int = WORKERS, log=print) -> int:  # fmt: skip
    """Each day's first 5 minutes (one 5-minute candle a stock) of the stocks wanted, for the
    days not yet kept. Returns how many days were fetched."""
    keys = _keys(keys)
    days = [d for d in sorted(wanted) if wanted[d] and not _opening_path(data_dir, d).exists()]

    def one(day: date) -> None:
        found: dict[str, dict] = {}
        symbols = wanted[day]
        for k in range(0, len(symbols), BATCH):
            query = _query(symbols[k : k + BATCH], "5Min", _at(day, OPEN),
                           _at(day, OPENING_END) - timedelta(seconds=1))  # fmt: skip
            for page in bars_pages(query, keys, get):
                for symbol, bars in page.items():
                    for b in bars:
                        if datetime.fromisoformat(b["t"].replace("Z", "+00:00")) == _at(day, OPEN):
                            found[symbol] = b
        path = _opening_path(data_dir, day)
        path.parent.mkdir(parents=True, exist_ok=True)
        scratch = path.with_suffix(".tmp")
        with open(scratch, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["symbol", "open", "high", "low", "close", "volume", "asked"])
            for (
                symbol
            ) in symbols:  # every stock asked, so "no trade" isn't mistaken for "not asked"
                b = found.get(symbol)
                writer.writerow([symbol, *([b["o"], b["h"], b["l"], b["c"], b["v"]] if b else
                                           ["", "", "", "", 0]), 1])  # fmt: skip
        scratch.replace(path)

    done = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for _ in pool.map(one, days):
            done += 1
            if done % 25 == 0 or done == len(days):
                log(f"First five minutes: {done} of {len(days)} days.")
    return done


def load_opening(data_dir: Path, day: date) -> dict[str, tuple[float, float, float, float, float]]:
    """A day's first 5 minutes by stock: (open, high, low, close, volume); volume 0 (and NaN
    prices) for a stock asked about that didn't trade then. {} if the day wasn't fetched."""
    path = _opening_path(data_dir, day)
    if not path.exists():
        return {}
    out = {}
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            prices = [
                float(row[k]) if row[k] else math.nan for k in ("open", "high", "low", "close")
            ]
            out[row["symbol"]] = (*prices, float(row["volume"] or 0))
    return out


@dataclass(frozen=True)
class Pick:
    symbol: str
    relative: float
    atr: float
    open: float
    high: float
    low: float
    close: float


def picks(data_dir: Path, daily: Daily, passes: np.ndarray, atr: np.ndarray, day: date,
          top: int = FETCH_TOP) -> list[Pick] | None:  # fmt: skip
    """The day's stocks in play, highest relative volume first: candidates opening above $5
    whose first 5 minutes traded at least as much as their average first 5 minutes over the
    `DAYS` days before. None if the day or the days before it weren't fetched."""
    if day not in daily.days:
        return None
    j = daily.days.index(day)
    if j < DAYS:
        return None
    today = load_opening(data_dir, day)
    before = [load_opening(data_dir, d) for d in _sessions_before(daily.days, j)]
    if not today or len(before) < DAYS or not all(before):
        return None
    index = daily.index()
    found = []
    for symbol in daily.symbols:
        i = index[symbol]
        if not passes[i, j] or symbol not in today:
            continue
        o, h, lo, c, v = today[symbol]
        if not o > MIN_PRICE:
            continue
        past = [b[symbol][4] if symbol in b else math.nan for b in before]
        average = sum(past) / DAYS
        if not average > 0:  # NaN (not asked on a day before) or no trades at all
            continue
        relative = v / average
        if relative >= MIN_RELATIVE:
            found.append(Pick(symbol, relative, float(atr[i, j]), o, h, lo, c))
    found.sort(key=lambda p: -p.relative)
    return found[:top]


def _sessions_before(days: list[date], j: int) -> list[date]:
    """The `DAYS` full sessions before `days[j]` (half days don't count)."""
    out = []
    k = j - 1
    while k >= 0 and len(out) < DAYS:
        if not history.early_close(days[k]):
            out.append(days[k])
        k -= 1
    return out


# --- the minutes of the stocks in play ---


def _minutes_path(data_dir: Path, day: date) -> Path:
    return data_dir / MINUTES / f"{day}.csv.gz"


def fetch_minutes(data_dir: Path, day: date, symbols: list[str], keys=None, get=None,
                  path: Path | None = None) -> None:  # fmt: skip
    """The minutes from 9:30 to 4 PM of `symbols` on `day`, kept (in `path`, if given)."""
    keys = _keys(keys)
    query = _query(symbols, "1Min", _at(day, OPEN), _at(day, time(15, 59)))
    path = path or _minutes_path(data_dir, day)
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_suffix(".tmp")
    with gzip.open(scratch, "wt", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["symbol", "minute", "open", "high", "low", "close", "volume"])
        for page in bars_pages(query, keys, get):
            for symbol, bars in page.items():
                for b in bars:
                    start = datetime.fromisoformat(b["t"].replace("Z", "+00:00")).astimezone(ET)
                    minute = start.hour * 60 + start.minute - (9 * 60 + 30)
                    if 0 <= minute < SESSION:
                        writer.writerow([symbol, minute, b["o"], b["h"], b["l"], b["c"], b["v"]])
    scratch.replace(path)


def load_minutes(data_dir: Path, day: date,
                 path: Path | None = None) -> dict[str, list[tuple | None]] | None:  # fmt: skip
    """A day's minutes by stock: SESSION places, (open, high, low, close) or None where it
    didn't trade. None if the day wasn't fetched."""
    path = path or _minutes_path(data_dir, day)
    if not path.exists():
        return None
    out: dict[str, list[tuple | None]] = {}
    with gzip.open(path, "rt", newline="") as f:
        for row in csv.DictReader(f):
            mine = out.setdefault(row["symbol"], [None] * SESSION)
            mine[int(row["minute"])] = tuple(
                float(row[k]) for k in ("open", "high", "low", "close")
            )
    return out


# --- the trade ---


def trade(pick: Pick, minutes: list[tuple | None], account: float, places: int = TOP,
          slip: float = SLIP, strict: bool = True,
          stop_atr: float = STOP_ATR) -> dict | None:  # fmt: skip
    """One stock's trade by the rule on its minutes: None if its first 5 minutes went nowhere
    or the order was never reached. `strict`: a stop the entry's own minute reached counts as
    hit (it may have come before the entry: a minute's candle can't tell)."""
    from spy0dte.the_one import share_fee

    if pick.close == pick.open:
        return None
    side = 1 if pick.close > pick.open else -1
    level = pick.high if side > 0 else pick.low
    share = account / places
    entry = None
    for k in range(5, SESSION):  # from 9:35
        bar = minutes[k]
        if bar is None:
            continue
        o, h, lo, c = bar
        if entry is None:
            if (side > 0 and h >= level) or (side < 0 and lo <= level):
                price = max(level, o) if side > 0 else min(level, o)
                entry = price + slip * side
                stop = entry - side * stop_atr * pick.atr
                shares = int(
                    min(RISK * share / (stop_atr * pick.atr), MAX_LEVERAGE * share / entry)
                )
                if shares <= 0:
                    return None
                if strict and ((side > 0 and lo <= stop) or (side < 0 and h >= stop)):
                    return _closed(side, entry, stop - slip * side, shares, "stopped", share_fee)
            continue
        if side > 0 and (o <= stop or lo <= stop):
            return _closed(side, entry, min(o, stop) - slip, shares, "stopped", share_fee)
        if side < 0 and (o >= stop or h >= stop):
            return _closed(side, entry, max(o, stop) + slip, shares, "stopped", share_fee)
    if entry is None:
        return None
    last = next((b for b in reversed(minutes) if b is not None), None)
    return _closed(side, entry, last[3] - slip * side, shares, "at the close", share_fee)


def _closed(side: int, entry: float, out: float, shares: int, how: str,
            share_fee: Callable[[float, int], float]) -> dict:  # fmt: skip
    sold = out if side > 0 else entry  # a long's sale is its exit; a short's, its entry
    fees = share_fee(sold * shares, shares)
    return {"side": "long" if side > 0 else "short", "shares": shares, "entry": round(entry, 4),
            "exit": round(out, 4), "how": how, "fees": round(fees, 2),
            "pnl": round(side * (out - entry) * shares - fees, 2)}  # fmt: skip


def day_result(day: date, chosen: list[Pick], minutes: dict, account: float, top: int = TOP,
               longs_only: bool = False, slip: float = SLIP,
               strict: bool = True, stop_atr: float = STOP_ATR) -> dict:  # fmt: skip
    """The day's trades in its `top` stocks in play, added up."""
    trades = {}
    for pick in chosen[:top]:
        if longs_only and not pick.close > pick.open:
            continue
        found = trade(pick, minutes.get(pick.symbol) or [None] * SESSION, account, top, slip,
                      strict, stop_atr)  # fmt: skip
        if found is not None:
            trades[pick.symbol] = found
    if not trades:
        return {"pnl": 0.0, "skipped": "no stock reached its order"}
    return {"pnl": round(sum(t["pnl"] for t in trades.values()), 2), "trades": len(trades),
            "fees": round(sum(t["fees"] for t in trades.values()), 2),
            "stocks": {s: t["pnl"] for s, t in trades.items()}}  # fmt: skip


# --- putting it together ---


def fetch(data_dir: Path, first: date, last: date, keys=None, get=None, log=print) -> None:
    """Everything the rule needs from `first` to `last` (the daily candles from 30 days
    earlier, for the look back)."""
    keys = _keys(keys)
    if not (data_dir / ASSETS).exists():
        log(f"Stocks: {len(fetch_assets(data_dir, keys, get))} listed.")
    daily = fetch_daily(data_dir, first - timedelta(days=30), last, keys, get, log)
    passes, _, atr = candidates(daily)
    wanted = {d: s for d, s in to_fetch(daily, passes).items() if d <= last}
    fetch_opening(data_dir, wanted, keys, get, log=log)
    days = [d for d in daily.days if first <= d <= last and not history.early_close(d)
            and not _minutes_path(data_dir, d).exists()]  # fmt: skip

    def one(day: date) -> None:
        chosen = picks(data_dir, daily, passes, atr, day)
        if chosen:
            fetch_minutes(data_dir, day, [p.symbol for p in chosen], keys, get)

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for n, _ in enumerate(pool.map(one, days), 1):
            if n % 50 == 0 or n == len(days):
                log(f"Minutes of the stocks in play: {n} of {len(days)} days.")
    log("Stocks in play: fetched.")


def run(data_dir: Path, days: list[date], account: float, top: int = TOP,
        longs_only: bool = False, slip: float = SLIP) -> list[dict]:  # fmt: skip
    """The rule on each of `days` that has what it needs, in order."""
    daily = load_daily(data_dir)
    if daily is None:
        return []
    passes, _, atr = candidates(daily)
    out = []
    for day in days:
        if history.early_close(day) or not holidays.is_trading_day(day):
            continue
        chosen = picks(data_dir, daily, passes, atr, day)
        minutes = load_minutes(data_dir, day)
        if chosen is None or minutes is None:
            continue
        out.append({"day": str(day)} | day_result(day, chosen, minutes, account, top, longs_only,
                                                  slip))  # fmt: skip
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--fetch", nargs=2, metavar=("FIRST", "LAST"))
    args = parser.parse_args()
    if args.fetch:
        first, last = (date.fromisoformat(d) for d in args.fetch)
        fetch(args.data, first, last, log=lambda s: print(s, flush=True))


if __name__ == "__main__":
    main()
