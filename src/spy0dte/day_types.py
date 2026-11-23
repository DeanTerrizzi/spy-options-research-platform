"""Telling the day's type in advance (2026-11-08, at the owner's asking): trend, choppy or quiet.

The plan, the facts and how they're judged were written first, in docs/DAY-TYPES.md, and are
kept as written. This module gathers the facts that weren't kept yet, builds each day's facts
from when each was known, and measures how well they tell the day's type: each alone, then
together in models fitted walk-forward on the explore years (2023-2024) only. It only measures.

The new data, each fetchable again (so out of the safe copy, in history/alpaca and research):
- Cboe's daily VIX9D, VIX3M, VVIX and SKEW (`fetch_cboe`), into history/cboe/;
- SPY, QQQ and VIXY by the minute from 4:00 to 11:00 AM (`fetch_early`), for the pre-market;
- the 500 most traded stocks by the minute from 9:30 to 11:00 (`fetch_breadth`), chosen each
  day from the 20 days before (`universe`), for breadth;
- every SPY option's open interest and end-of-day prices (thetadata.fetch_chain), for the
  dealers' positioning.

    uv run python -m spy0dte.day_types --fetch          # what isn't kept yet, 2022-11 to now
    uv run python -m spy0dte.day_types                  # measure on the explore years
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
import urllib.parse
from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

import numpy as np

from spy0dte import history, holidays
from spy0dte.models import ET

CBOE = "https://cdn.cboe.com/api/global/us_indices/daily_prices/{name}_History.csv"
CBOE_NAMES = ("VIX9D", "VIX3M", "VVIX", "SKEW")
EARLY = Path(history.HISTORY_DIR) / history.ALPACA / "early"
BREADTH = Path(history.HISTORY_DIR) / history.ALPACA / "breadth"
STOCKS = Path(history.HISTORY_DIR) / history.ALPACA / "stocks"
EARLY_SYMBOLS = ("SPY", "QQQ", "VIXY")
EARLY_FROM, EARLY_UNTIL = time(4, 0), time(11, 1)
BREADTH_FROM, BREADTH_UNTIL = time(9, 30), time(11, 1)
UNIVERSE = 500  # stocks, by dollar volume over the 20 trading days before
UNIVERSE_DAYS = 20
MIN_PRICE = 5.0
FILE = Path("research") / "day-types.json"


# --- the data ---


def fetch_cboe(data_dir: Path, get: Callable | None = None, log=print) -> None:
    """Cboe's free daily files of VIX9D, VIX3M, VVIX and SKEW, whole each time."""
    from spy0dte.premium import _download

    get = get or _download
    folder = data_dir / history.HISTORY_DIR / "cboe"
    folder.mkdir(parents=True, exist_ok=True)
    for name in CBOE_NAMES:
        text = get(CBOE.format(name=name))
        lines = text.strip().splitlines()
        if len(lines) < 100 or not lines[0].upper().startswith("DATE"):
            log(f"Cboe's {name} file isn't what's expected: kept the old one.")
            continue
        (folder / f"{name}.csv").write_text(text)
        log(f"{name} from Cboe: {len(lines) - 1} days.")


def _stamp(day: date, t: time) -> str:
    return datetime.combine(day, t, ET).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ask(url: str, keys, get, sleep: Callable | None = None) -> dict:
    """One request to Alpaca, asked again after a pause when it says too many requests or
    its server hiccups."""
    import time as time_module

    sleep = sleep or time_module.sleep
    for tries in range(8):
        try:
            return get(url, keys)
        except history.AlpacaError as e:
            if e.status not in (429, 500, 502, 503, 504) or tries == 7:
                raise
            sleep(20)
    raise AssertionError("unreachable")


def _bars(symbols: list[str], day: date, start: time, end: time, keys, get) -> dict[str, list]:
    """Alpaca's minutes of `symbols` on `day` from `start` to `end`, as traded (SIP)."""
    query = {"symbols": ",".join(symbols), "timeframe": "1Min", "start": _stamp(day, start),
             "end": _stamp(day, end), "limit": 10_000, "adjustment": "raw",
             "feed": "sip"}  # fmt: skip
    found: dict[str, list] = {}
    while True:
        data = _ask(f"{history.ALPACA_URL}?{urllib.parse.urlencode(query)}", keys, get)
        for symbol, rows in (data.get("bars") or {}).items():
            found.setdefault(symbol, []).extend(rows)
        token = data.get("next_page_token")
        if not token:
            return found
        query["page_token"] = token


def _days(first: date, last: date) -> list[date]:
    days = [first + timedelta(days=k) for k in range((last - first).days + 1)]
    return [d for d in days if holidays.is_trading_day(d)]


def fetch_early(data_dir: Path, first: date, last: date, keys=None, get=None, log=print) -> int:
    """SPY, QQQ and VIXY by the minute, 4:00 to 11:00 AM, one file a day."""
    keys = keys or history.alpaca_keys()
    get = get or history._alpaca_get
    folder = data_dir / EARLY
    folder.mkdir(parents=True, exist_ok=True)
    kept = 0
    for day in _days(first, last):
        path = folder / f"{day}.json.gz"
        if path.exists():
            continue
        found = _bars(list(EARLY_SYMBOLS), day, EARLY_FROM, EARLY_UNTIL, keys, get)
        partial = path.with_suffix(".part")
        partial.write_bytes(gzip.compress(json.dumps(found).encode()))
        partial.replace(path)
        kept += 1
        if kept % 100 == 0:
            log(f"  pre-market: {kept} days kept, to {day}")
    return kept


WORLD = Path(history.HISTORY_DIR) / history.ALPACA / "world"
WORLD_SYMBOLS = ("EWJ", "FXI", "EEM", "EFA", "TLT", "GLD", "USO", "UUP", "HYG")


def fetch_world(data_dir: Path, first: date, last: date, keys=None, get=None, log=print) -> int:
    """Funds tracking markets abroad, bonds, gold, oil, the dollar and junk bonds by the minute,
    from 3:55 PM the trading day before to 9:30 AM, one file a day: what moved overnight."""
    keys = keys or history.alpaca_keys()
    get = get or history._alpaca_get
    folder = data_dir / WORLD
    folder.mkdir(parents=True, exist_ok=True)
    kept = 0
    for day in _days(first, last):
        path = folder / f"{day}.json.gz"
        if path.exists():
            continue
        before = day - timedelta(days=1)
        while not holidays.is_trading_day(before):
            before -= timedelta(days=1)
        query = {"symbols": ",".join(WORLD_SYMBOLS), "timeframe": "1Min",
                 "start": _stamp(before, time(15, 55)), "end": _stamp(day, time(9, 30)),
                 "limit": 10_000, "adjustment": "raw", "feed": "sip"}  # fmt: skip
        found: dict[str, list] = {}
        while True:
            data = _ask(f"{history.ALPACA_URL}?{urllib.parse.urlencode(query)}", keys, get)
            for symbol, rows in (data.get("bars") or {}).items():
                found.setdefault(symbol, []).extend(rows)
            if not data.get("next_page_token"):
                break
            query["page_token"] = data["next_page_token"]
        partial = path.with_suffix(".part")
        partial.write_bytes(gzip.compress(json.dumps(found).encode()))
        partial.replace(path)
        kept += 1
        if kept % 100 == 0:
            log(f"  overnight markets: {kept} days kept, to {day}")
    return kept


HOLDINGS = Path("research") / "spy-holdings.json"  # State Street's file, as of 2026-11-05
HOLDINGS_AS_OF = "2026-11-05"
MEGACAPS = Path(history.HISTORY_DIR) / history.ALPACA / "megacaps"
MEGACAP_COUNT = 40  # SPY's largest holdings by weight


def megacaps(data_dir: Path) -> list[tuple[str, float]]:
    """SPY's `MEGACAP_COUNT` largest holdings and the shares of each it holds (State Street's
    daily file): each one's weight on a day is its shares times that day's price."""
    held = json.loads((data_dir / HOLDINGS).read_text())["holdings"]
    held = [h for h in held if h.get("shares") and h["ticker"] not in ("-", "CASH_USD")]
    held.sort(key=lambda h: -h["weight"])
    return [(h["ticker"], h["shares"]) for h in held[:MEGACAP_COUNT]]


def fetch_megacaps(data_dir: Path, first: date, last: date, keys=None, get=None,
                   log=print) -> int:  # fmt: skip
    """The largest holdings by the minute, 4:00 AM to 4:00 PM, one file a day."""
    keys = keys or history.alpaca_keys()
    get = get or history._alpaca_get
    symbols = [s for s, _ in megacaps(data_dir)]
    folder = data_dir / MEGACAPS
    folder.mkdir(parents=True, exist_ok=True)
    kept = 0
    for day in _days(first, last):
        path = folder / f"{day}.json.gz"
        if path.exists():
            continue
        found: dict[str, list] = {}
        for k in range(0, len(symbols), 20):
            found.update(_bars(symbols[k : k + 20], day, EARLY_FROM, time(16, 0), keys, get))
        compact = {s: [[r["t"][11:16], r["o"], r["h"], r["l"], r["c"], r["v"]] for r in rows]
                   for s, rows in found.items()}  # fmt: skip
        partial = path.with_suffix(".part")
        partial.write_bytes(gzip.compress(json.dumps(compact).encode()))
        partial.replace(path)
        kept += 1
        if kept % 100 == 0:
            log(f"  the largest holdings: {kept} days kept, to {day}")
    return kept


def _daily(data_dir: Path) -> dict:
    files = sorted((data_dir / STOCKS).glob("daily-*.npz"))
    with np.load(files[-1], allow_pickle=False) as z:
        return {k: z[k] for k in z.files}


FUNDS = re.compile(r"\b(ETF|ETN|Fund)\b|ProShares|Direxion|iShares|Invesco|SPDR|Vanguard|Series 1")


def _stock_symbols(data_dir: Path) -> set[str]:
    """The stocks Alpaca lists, less the few funds among them (QQQ is listed on Nasdaq)."""
    assets = json.loads((data_dir / STOCKS / "assets.json").read_text())
    return {a["symbol"] for a in assets if not FUNDS.search(a.get("name") or "")}


def universe(daily: dict, stocks: set[str], day: date) -> list[str]:
    """The `UNIVERSE` stocks most traded in dollars over the `UNIVERSE_DAYS` trading days before
    `day` (known before its open), closing above $5 the day before."""
    days = daily["days"].tolist()
    before = [i for i, d in enumerate(days) if d < str(day)][-UNIVERSE_DAYS:]
    if len(before) < UNIVERSE_DAYS:
        return []
    close, volume = daily["close"][:, before], daily["volume"][:, before]
    with np.errstate(all="ignore"):
        dollars = np.nanmean(np.where(np.isfinite(close * volume), close * volume, np.nan), axis=1)
    ok = np.array([s in stocks for s in daily["symbols"].tolist()]) & (close[:, -1] > MIN_PRICE)
    dollars = np.where(ok & np.isfinite(dollars), dollars, -1)
    best = np.argsort(-dollars)[:UNIVERSE]
    return [str(daily["symbols"][i]) for i in best if dollars[i] > 0]


def fetch_breadth(data_dir: Path, first: date, last: date, keys=None, get=None, log=print) -> int:
    """The day's `UNIVERSE` stocks by the minute, 9:30 to 11:00: each one's close at each minute
    (NaN where it didn't trade), and its close the day before, one file a day."""
    keys = keys or history.alpaca_keys()
    get = get or history._alpaca_get
    daily, stocks = _daily(data_dir), _stock_symbols(data_dir)
    days_known = daily["days"].tolist()
    row_of = {s: i for i, s in enumerate(daily["symbols"].tolist())}
    folder = data_dir / BREADTH
    folder.mkdir(parents=True, exist_ok=True)
    start = datetime.combine(date(2000, 1, 3), BREADTH_FROM)
    minutes = [(start + timedelta(minutes=k)).time() for k in range(90)]  # 9:30 to 10:59 starts
    kept = 0
    for day in _days(first, last):
        path = folder / f"{day}.npz"
        if path.exists() or str(day) not in days_known:
            continue
        symbols = universe(daily, stocks, day)
        if not symbols:
            continue
        found: dict[str, list] = {}
        for k in range(0, len(symbols), 100):
            found.update(_bars(symbols[k : k + 100], day, BREADTH_FROM, BREADTH_UNTIL, keys, get))
        closes = np.full((len(symbols), len(minutes)), np.nan, dtype=np.float32)
        opens = np.full(len(symbols), np.nan, dtype=np.float32)
        at = {m: j for j, m in enumerate(minutes)}
        for i, s in enumerate(symbols):
            for row in found.get(s, []):
                t = datetime.fromisoformat(row["t"].replace("Z", "+00:00")).astimezone(ET).time()
                if t in at:
                    closes[i, at[t]] = row["c"]
                    if t == BREADTH_FROM:
                        opens[i] = row["o"]
        before = days_known.index(str(day)) - 1
        prior = daily["close"][[row_of[s] for s in symbols], before]
        partial = path.with_suffix(".part.npz")
        np.savez_compressed(partial, symbols=np.array(symbols), closes=closes, opens=opens,
                            prior_close=prior.astype(np.float32))  # fmt: skip
        partial.replace(path)
        kept += 1
        if kept % 50 == 0:
            log(f"  breadth: {kept} days kept, to {day}")
    return kept


# --- economic releases: what came out against what was expected, from the headlines ---

RELEASE = re.compile(r"^(?P<name>.*?)\s*(?P<actual>[-+]?\$?[\d.,]+)\s*(?P<unit>[%KMBkT]?)\s*"
                     r"[Vv][Ss]\.?\s*(?P<est>[-+]?\$?[\d.,]+)\s*[%KMBkT]?\s*"
                     r"(Est|Expected|Consensus|Exp)", re.I)  # fmt: skip
MONTHS = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\b"
                    r"|\b(19|20)\d\d\b|\bq[1-4]\b", re.I)  # fmt: skip
HIGH_IMPACT = re.compile(r"cpi|ppi|pce|nonfarm|payroll|unemployment rate|hourly earnings|"
                         r"retail sales|gdp|jobless claims|ism|jolts|michigan|consumer confidence",
                         re.I)  # fmt: skip
RELEASES_FROM = date(2016, 1, 1)  # the headlines' history, only for each series' usual surprise


def _number(text: str) -> float:
    return float(text.replace("$", "").replace(",", "").replace("+", ""))


def series_of(name: str) -> str:
    """A release's series from its headline's name: without its country, month or year, and
    with its measure (MoM, YoY, QoQ) kept."""
    s = name.lower()
    s = re.sub(r"^(the\s+)?(usa|u\.s\.|us)\s+", "", s)
    s = MONTHS.sub(" ", s)
    s = re.sub(r"\bfor\b|\bprior\b|[():;,]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def releases(data_dir: Path, first: date = RELEASES_FROM, last: date | None = None,
             extra: list[dict] | None = None) -> list[dict]:  # fmt: skip
    """Every headline giving a release's number against its estimate, oldest first: when it
    can first be known (news_history.usable_from), its series, the actual and the estimate.
    `extra`: a morning's own stories, not kept yet."""
    from spy0dte import news_history

    last = last or datetime.now(UTC).date()
    out, seen = [], set()
    day = first
    while day <= last + timedelta(days=1):
        told = news_history.load(data_dir, day) if day <= last else list(extra or [])
        for story in told:
            m = RELEASE.match((story.get("headline") or "").strip())
            if not m:
                continue
            try:
                actual, est = _number(m["actual"]), _number(m["est"])
            except ValueError:
                continue
            if actual > 0 and est > 0 and max(actual, est) / min(actual, est) > 50:
                # one written in thousands, the other not ("1.718K vs 1,659K")
                small = min(actual, est) * 1000
                if max(actual, est) / small < 50:
                    actual, est = (small, est) if actual < est else (actual, small)
                else:
                    continue
            series = series_of(m["name"])
            usable = news_history.usable_from(story)
            key = (series, usable.date())
            if not series or key in seen:  # the same release told twice
                continue
            seen.add(key)
            out.append({"at": usable.timestamp(), "series": series, "actual": actual, "est": est,
                        "high": bool(HIGH_IMPACT.search(series))})  # fmt: skip
        day += timedelta(days=1)
    out.sort(key=lambda r: r["at"])
    usual: dict[str, list[float]] = {}
    for r in out:  # each surprise against the same series' earlier surprises only
        past = usual.setdefault(r["series"], [])
        miss = r["actual"] - r["est"]
        spread = float(np.std(past)) if len(past) >= 6 else None
        z = miss / spread if spread else None
        r["z"] = z if z is None or abs(z) <= 10 else None  # beyond that, a misread headline
        if r["z"] is not None or len(past) < 6:
            past.append(miss)
    return out


# --- the dealers' positioning, from the whole chain ---

YEAR_HOURS = 24 * 365


def _parts(symbols: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Each option symbol's expiry (as a date string), whether it's a call, and its strike."""
    s = symbols.astype(str).tolist()
    expiry = np.array([f"20{x[3:5]}-{x[5:7]}-{x[7:9]}" for x in s])
    calls = np.array([x[9] == "C" for x in s])
    strikes = np.array([int(x[10:]) / 1000 for x in s])
    return expiry, calls, strikes


def _bs(spot, strike, years, vol, calls):
    from scipy.special import ndtr

    root = vol * np.sqrt(years)
    d1 = (np.log(spot / strike) + 0.5 * vol * vol * years) / root
    d2 = d1 - root
    call = spot * ndtr(d1) - strike * ndtr(d2)
    return np.where(calls, call, call - spot + strike), d1


def implied_vol(price, spot, strike, years, calls) -> np.ndarray:
    """Black and Scholes' volatility for each option's price (no rates: the options here are
    weeks out at most for what matters), by halving; NaN where the price is below its worth
    at expiry or the time is gone."""
    lo, hi = np.full(price.shape, 0.01), np.full(price.shape, 5.0)
    for _ in range(60):
        mid = (lo + hi) / 2
        value, _ = _bs(spot, strike, years, mid, calls)
        high = value > price
        hi, lo = np.where(high, mid, hi), np.where(high, lo, mid)
    vol = (lo + hi) / 2
    intrinsic = np.where(calls, np.maximum(spot - strike, 0), np.maximum(strike - spot, 0))
    return np.where((price > intrinsic + 1e-3) & (years > 0) & (vol < 4.9), vol, np.nan)


def _gamma(spot, strike, years, vol):
    root = vol * np.sqrt(years)
    d1 = (np.log(spot / strike) + 0.5 * vol * vol * years) / root
    return np.exp(-0.5 * d1 * d1) / (np.sqrt(2 * np.pi) * spot * root)


def positioning(data_dir: Path, day: date, before: date, spot: float) -> dict:
    """The dealers' gamma before `day`'s open, from its open interest (the contracts held at
    the end of `before`) and `before`'s end-of-day prices, at `spot` (`before`'s close). The
    sign follows the usual assumption (dealers long the calls, short the puts the public holds),
    which is measured here, not trusted."""
    from spy0dte import thetadata

    held, priced = thetadata.load_chain(data_dir, day), thetadata.load_chain(data_dir, before)
    if held is None or priced is None:
        return {}
    quotes = zip(priced["bid"].tolist(), priced["ask"].tolist(), strict=True)
    price_of = dict(zip(priced["symbols"].tolist(), quotes, strict=True))
    oi = held["open_interest"].astype(float)
    keep = oi > 0
    symbols, oi = held["symbols"][keep], oi[keep]
    expiry, calls, strikes = _parts(symbols)
    alive = expiry >= str(day)
    symbols, oi, expiry, calls, strikes = (x[alive] for x in (symbols, oi, expiry, calls, strikes))
    bid = np.array([price_of.get(s, (np.nan, np.nan))[0] for s in symbols.tolist()])
    ask = np.array([price_of.get(s, (np.nan, np.nan))[1] for s in symbols.tolist()])
    mid = np.where((ask > 0) & (bid >= 0), (bid + ask) / 2, np.nan)
    ends = np.array([(datetime.combine(date.fromisoformat(e), time(16), ET)
                      - datetime.combine(before, time(16), ET)).total_seconds() / 3600
                     for e in expiry.tolist()]) / YEAR_HOURS  # fmt: skip
    vol = implied_vol(mid, spot, strikes, ends, calls)
    for e in set(expiry.tolist()):  # an option without a usable price takes its expiry's median
        same = expiry == e
        if np.isfinite(vol[same]).any():
            vol[same & ~np.isfinite(vol)] = np.nanmedian(vol[same])
    usable = np.isfinite(vol)
    opens = datetime.combine(day, time(9, 30), ET)
    left = np.array([(datetime.combine(date.fromisoformat(e), time(16), ET) - opens)
                     .total_seconds() / 3600 for e in expiry.tolist()]) / YEAR_HOURS  # fmt: skip
    sign = np.where(calls, 1.0, -1.0)

    def net(at: float, which=usable) -> float:
        g = _gamma(at, strikes[which], left[which], vol[which])
        return float(np.nansum(sign[which] * oi[which] * g * 100 * at * at * 0.01))

    out = {"gex": net(spot) / 1e9, "gex_0dte": net(spot, usable & (expiry == str(day))) / 1e9}
    grid = spot * np.linspace(0.95, 1.05, 101)
    curve = np.array([net(s) for s in grid])
    crossings = np.nonzero(np.diff(np.sign(curve)))[0]
    if len(crossings):
        flips = grid[crossings]
        out["flip_distance"] = float((spot - flips[np.argmin(abs(flips - spot))]) / spot)
    out["gex_slope"] = float((curve[55] - curve[45]) / 1e9)  # how fast it changes near the price
    call_oi, put_oi = oi[calls].sum(), oi[~calls].sum()
    out["put_call_oi"] = float(put_oi / call_oi) if call_oi else None
    near = abs(strikes / spot - 1) <= 0.02
    out["oi_near_share"] = float(oi[near].sum() / oi.sum())
    today = usable & (expiry == str(day))
    if today.any():  # the market's price, at the close before, of today's move
        atm = strikes[today][np.argmin(abs(strikes[today] - spot))]
        both = today & (strikes == atm) & np.isfinite(mid)
        if both.sum() == 2:
            out["straddle_before"] = float(mid[both].sum() / spot)
        out["iv_today"] = float(np.nanmedian(vol[today & (abs(strikes / spot - 1) <= 0.005)]))
    month = usable & (abs(ends * 365 - 30) <= 10)
    if month.any():
        atm_iv = np.nanmedian(vol[month & (abs(strikes / spot - 1) <= 0.01)])
        put_iv = np.nanmedian(vol[month & ~calls & (abs(strikes / spot - 0.95) <= 0.01)])
        out["skew_month"] = float(put_iv - atm_iv)
        out["iv_month"] = float(atm_iv)
    week = usable & (ends * 365 >= 5) & (ends * 365 <= 9)
    if week.any() and month.any():
        out["iv_week_vs_month"] = float(np.nanmedian(vol[week & (abs(strikes / spot - 1) <= 0.01)])
                                        / out["iv_month"])  # fmt: skip
    vol_before = priced["volume"].astype(float)
    _, p_calls, _ = _parts(priced["symbols"])
    if vol_before[p_calls].sum():
        out["put_call_volume_before"] = float(vol_before[~p_calls].sum()
                                              / vol_before[p_calls].sum())  # fmt: skip
    return out


# --- each day's facts, from when each was known ---

TIMES = (time(9, 45), time(10, 0), time(10, 30), time(11, 0))  # and before the open
AVERAGE_OF = 14
OTHERS = ("HYG", "IWM", "TLT", "IEF", "UUP", "SMH", "XLF")


def _cboe_closes(data_dir: Path) -> dict[str, dict[date, float]]:
    from spy0dte.trend_why import _cboe

    folder = data_dir / history.HISTORY_DIR / "cboe"
    out = {"VIX": _cboe(folder / "VIX.csv", "CLOSE"), "VIX1D_OPEN": _cboe(folder / "VIX1D.csv",
                                                                          "OPEN")}  # fmt: skip
    for name in CBOE_NAMES:  # the last column is the close (VVIX's and SKEW's only one)
        out[name] = _cboe_any(folder / f"{name}.csv")
    return out


def _cboe_any(path: Path) -> dict[date, float]:
    import csv

    out = {}
    if path.exists():
        with path.open() as f:
            reader = csv.reader(f)
            next(reader, None)
            for row in reader:
                try:
                    m, d, y = row[0].split("/")
                    out[date(int(y), int(m), int(d))] = float(row[-1])
                except (ValueError, IndexError):
                    continue
    return out


def _ffill(a: np.ndarray) -> np.ndarray:
    """Each stock's last traded close at each minute (NaN until its first trade)."""
    out = a.copy()
    for j in range(1, out.shape[1]):
        gap = np.isnan(out[:, j])
        out[gap, j] = out[gap, j - 1]
    return out


def _breadth(data_dir: Path, day: date, spy_side_at: dict) -> dict:
    path = data_dir / BREADTH / f"{day}.npz"
    if not path.exists():
        return {}
    with np.load(path, allow_pickle=False) as z:
        closes, opens, prior = _ffill(z["closes"]), z["opens"], z["prior_close"]
    out = {}
    for t in TIMES:
        k = int((datetime.combine(day, t) - datetime.combine(day, BREADTH_FROM)).seconds / 60)
        last = closes[:, k - 1]
        ok = np.isfinite(last) & np.isfinite(opens) & (opens > 0)
        if ok.sum() < 100:
            continue
        name = t.strftime("%H%M")
        since_open = last[ok] / opens[ok] - 1
        out[f"above_open_{name}"] = float((since_open > 0).mean())
        good_prior = ok & np.isfinite(prior) & (prior > 0)
        out[f"above_prior_{name}"] = float((last[good_prior] > prior[good_prior]).mean())
        steps = np.diff(closes[:, :k], axis=1)
        tick = (np.nansum(steps > 0, axis=0) - np.nansum(steps < 0, axis=0)) / ok.sum()
        out[f"tick_last5_{name}"] = float(tick[-5:].mean())
        out[f"tick_total_{name}"] = float(tick.sum())
        out[f"tick_up_share_{name}"] = float((tick > 0).mean())
        side = spy_side_at.get(t, 1)
        out[f"agree_{name}"] = float((np.sign(since_open) == side).mean())
        out[f"breadth_size_{name}"] = abs(out[f"above_open_{name}"] - 0.5)
        out[f"dispersion_{name}"] = float(np.std(since_open))
    return out


def _breadth_before(daily: dict, stocks: set[str], day: date) -> dict:
    """Before the open, from the day's stocks' daily candles: how many are above their 20- and
    50-day averages, the day before's advancers, and new 20-day highs against lows."""
    days = daily["days"].tolist()
    if str(day) not in days:
        return {}
    i = days.index(str(day))
    if i < 52:
        return {}
    chosen = set(universe(daily, stocks, day))
    rows = np.array([s in chosen for s in daily["symbols"].tolist()])
    close = daily["close"][rows][:, i - 51 : i]  # the 51 days before
    high, low = daily["high"][rows][:, i - 21 : i], daily["low"][rows][:, i - 21 : i]
    last = close[:, -1]
    with np.errstate(all="ignore"):
        return {
            "above_20d": float(np.nanmean(last > np.nanmean(close[:, -20:], axis=1))),
            "above_50d": float(np.nanmean(last > np.nanmean(close[:, -50:], axis=1))),
            "advancers_before": float(np.nanmean(close[:, -1] > close[:, -2])),
            "highs_less_lows": float(np.nanmean(high[:, -1] >= np.nanmax(high[:, :-1], axis=1))
                                     - np.nanmean(low[:, -1] <= np.nanmin(low[:, :-1], axis=1))),
        }  # fmt: skip


def _early(data_dir: Path, day: date) -> dict[str, list]:
    path = data_dir / EARLY / f"{day}.json.gz"
    return json.loads(gzip.decompress(path.read_bytes())) if path.exists() else {}


def _et(row: dict) -> datetime:
    return datetime.fromisoformat(row["t"].replace("Z", "+00:00")).astimezone(ET)


def _straddle(data_dir: Path, day: date, at: time, spot: float) -> float | None:
    """The same-day at-the-money straddle's midpoint at `at`, as a share of `spot`."""
    from spy0dte import thetadata

    kept = thetadata.load_minutes(data_dir, day)
    if kept is None:
        return None
    symbols, minutes, quotes = kept
    stamp = datetime.combine(day, at, ET).timestamp()
    cols = np.nonzero(minutes == stamp)[0]
    if not len(cols):
        return None
    expiry, calls, strikes = _parts(np.array(symbols))
    today = expiry == str(day)
    if not today.any():
        return None
    atm = strikes[today][np.argmin(abs(strikes[today] - spot))]
    pair = np.nonzero(today & (strikes == atm))[0]
    q = quotes[pair, cols[0]]
    if len(pair) != 2 or (q[:, :2] <= 0).any():
        return None
    return float(q[:, :2].sum() / 200 / spot)


def _third_friday(year: int, month: int) -> date:
    d = date(year, month, 15)
    return d + timedelta(days=(4 - d.weekday()) % 7)


def calendar_of(day: date) -> dict:
    """What the calendar says of `day`, all known long before: option expirations, VIX's, the
    quarter's end, the month's first day, the Fed's meeting days and its quiet period, the day
    after a market holiday."""
    from spy0dte.trend_why import EVENTS

    opex = _third_friday(day.year, day.month)
    nxt = date(day.year + day.month // 12, day.month % 12 + 1, 1)
    vix_exp = _third_friday(nxt.year, nxt.month) - timedelta(days=30)  # a Wednesday
    prev = day - timedelta(days=1)
    while not holidays.is_trading_day(prev):
        prev -= timedelta(days=1)
    nxt_day = day + timedelta(days=1)
    while not holidays.is_trading_day(nxt_day):
        nxt_day += timedelta(days=1)
    fomc = sorted(EVENTS["fed"])
    upcoming = [m for m in fomc if m >= day]
    blackout = False
    if upcoming:  # from the second Saturday before the meeting to the day after it
        m = upcoming[0]
        saturdays = [m - timedelta(days=k) for k in range(1, 20)
                     if (m - timedelta(days=k)).weekday() == 5]  # fmt: skip
        blackout = len(saturdays) >= 2 and day >= saturdays[1]
    if any(m == prev for m in fomc):
        blackout = True
    return {"opex": int(day == opex), "quad_witching": int(day == opex and day.month % 3 == 0),
            "vix_expiry": int(day == vix_exp), "first_of_month": int(prev.month != day.month),
            "quarter_end": int(day.month % 3 == 0 and nxt_day.month != day.month),
            "fed_tomorrow": int(nxt_day in EVENTS["fed"]),
            "fed_yesterday": int(prev in EVENTS["fed"]), "fed_quiet": int(blackout),
            "after_holiday": int((day - prev).days > (3 if day.weekday() == 0 else 1))}  # fmt: skip


def _release_facts(found: list[dict], day: date, since: float, opens: time = time(9, 30),
                   scheduled_until: time | None = None) -> dict:  # fmt: skip
    """The day's economic releases: how many, and the biggest surprise (in its series' usual
    surprises) of the important ones, known before the open and by 10:30 and 11:00. Their
    number counts the whole day's (scheduled, so known ahead), or for the morning forecast only
    those out by `scheduled_until` (the headlines don't say what's coming)."""
    end = datetime.combine(day, time(16), ET).timestamp()
    today = [r for r in found if since <= r["at"] < end]
    counted = today
    if scheduled_until is not None:
        cut = datetime.combine(day, scheduled_until, ET).timestamp()
        counted = [r for r in today if r["at"] < cut]
    out = {"releases_high_today": sum(r["high"] for r in counted)}
    for name, at in (("before", opens), ("1030", time(10, 30)), ("1100", time(11, 0))):
        cut = datetime.combine(day, at, ET).timestamp()
        known = [abs(r["z"]) for r in today if r["at"] < cut and r["high"] and r["z"] is not None]
        key = "release_surprise" + ("" if name == "before" else f"_{name}")
        out[key] = max(known) if known else 0.0
    return out


def _subject_facts(data_dir: Path, day: date, since: datetime, until_at: time = time(9, 25),
                   extra: list[dict] | None = None) -> dict:  # fmt: skip
    """Overnight stories (from the close before to 9:25, each from 5 minutes after it was
    published) about each of trend_why's subjects."""
    from spy0dte import news_history
    from spy0dte.trend_why import SUBJECTS

    stories = list(extra or [])  # a morning's own, fetched then
    for k in (3, 2, 1, 0):
        stories += news_history.load(data_dir, day - timedelta(days=k))
    seen: set = set()
    stories = [s for s in stories if not (s.get("id") in seen or seen.add(s.get("id")))]
    until = datetime.combine(day, until_at, ET)
    counts = dict.fromkeys(SUBJECTS, 0)
    out = {"overnight_news": 0}
    opens = datetime.combine(day, time(9, 30), ET)
    for t in TIMES:
        out[f"news_since_open_{t.strftime('%H%M')}"] = 0
    for s in stories:
        known = news_history.usable_from(s)
        if since <= known < until:
            out["overnight_news"] += 1
            text = f"{s.get('headline') or ''} {s.get('summary') or ''}".lower()
            for subject, pattern in SUBJECTS.items():
                counts[subject] += bool(re.search(pattern, text))
        for t in TIMES:
            if opens <= known < datetime.combine(day, t, ET):
                out[f"news_since_open_{t.strftime('%H%M')}"] += 1
    return out | {f"news_{k}": v for k, v in counts.items()}


def _megacaps(daily: dict, stocks: set[str], day: date) -> dict:
    """At the open: how far the most traded stocks opened from their closes (earnings and other
    news of the biggest companies)."""
    days = daily["days"].tolist()
    if str(day) not in days:
        return {}
    i = days.index(str(day))
    top = universe(daily, stocks, day)[:100]
    if len(top) < 50:
        return {}
    row_of = {s: k for k, s in enumerate(daily["symbols"].tolist())}
    rows = [row_of[s] for s in top]
    with np.errstate(all="ignore"):
        gaps = np.abs(daily["open"][rows, i] / daily["close"][rows, i - 1] - 1)
    gaps = np.where(np.isfinite(gaps), gaps, 0)
    return {"megacap_gap_max": float(gaps[:10].max()), "megacap_gap_mean": float(gaps[:10].mean()),
            "stocks_gapping": float((gaps > 0.02).mean())}  # fmt: skip


def _world(data_dir: Path, day: date, until: time = time(9, 30),
           found: dict | None = None) -> dict[str, float]:  # fmt: skip
    """Each overnight fund's move from its close the day before to its last trade before
    `until` (from `found`, a morning's own, or the kept file)."""
    if found is None:
        path = data_dir / WORLD / f"{day}.json.gz"
        if not path.exists():
            return {}
        found = json.loads(gzip.decompress(path.read_bytes()))
    out = {}
    for symbol, rows in found.items():
        closes = [r for r in rows if _et(r).date() < day and _et(r).time() < time(16)]
        pre = [r for r in rows if _et(r).date() == day and _et(r).time() < until]
        if closes and pre:
            out[symbol] = pre[-1]["c"] / closes[-1]["c"] - 1
    return out


def option_flow(data_dir: Path, day: date, spot: float, iv: float | None) -> dict:
    """Who bought and sold the same-day options in the morning, by the minute: each minute's
    trades set against that minute's quote (at or above the ask's side of the midpoint, a buyer;
    below it, a seller), weighted by each option's delta and gamma at one volatility for the day
    (`iv`, the at-the-money one at 9:31). For each time of `TIMES`: the public's net delta
    bought (in SPY shares, against the morning's whole volume) and net gamma bought (customers
    buying gamma leaves dealers short it), and the share of the volume in calls."""
    from scipy.special import ndtr

    from spy0dte import thetadata

    traded, quoted = thetadata.load_volume(data_dir, day), thetadata.load_minutes(data_dir, day)
    if traded is None or quoted is None or not iv:
        return {}
    t_symbols, t_minutes, trades, _ = traded
    q_symbols, q_minutes, quotes = quoted
    at_q = {s: i for i, s in enumerate(q_symbols)}
    rows = [i for i, s in enumerate(t_symbols) if s in at_q and s[3:9] == f"{day:%y%m%d}"]
    if not rows:
        return {}
    q_rows = [at_q[t_symbols[i]] for i in rows]
    col_of = {int(m): j for j, m in enumerate(q_minutes.tolist())}
    cols = [col_of.get(int(m)) for m in t_minutes.tolist()]
    keep = [k for k, c in enumerate(cols) if c is not None]
    if not keep:
        return {}
    vol = trades[rows][:, keep, 0].astype(float)
    vwap = trades[rows][:, keep, 2].astype(float)
    q = quotes[q_rows][:, [cols[k] for k in keep]].astype(float)
    bid, ask = q[:, :, 0], q[:, :, 1]
    mid = (bid + ask) / 2
    good = (vol > 0) & (bid >= 0) & (ask > 0) & (vwap > 0)
    side = np.where(good, np.sign(vwap - mid), 0.0)
    _, calls, strikes = _parts(np.array([t_symbols[i] for i in rows]))
    minute_times = t_minutes[keep]
    close = datetime.combine(day, time(16), ET).timestamp()
    years = np.maximum(close - minute_times, 60) / 3600 / YEAR_HOURS
    root = iv * np.sqrt(years)[None, :]
    d1 = (np.log(spot / strikes)[:, None] + 0.5 * iv * iv * years[None, :]) / root
    delta = np.where(calls[:, None], ndtr(d1), ndtr(d1) - 1)
    gamma = np.exp(-0.5 * d1 * d1) / (np.sqrt(2 * np.pi) * spot * root)
    out = {}
    for t in TIMES:
        until = datetime.combine(day, t, ET).timestamp()
        now = (minute_times + 60 <= until)[None, :]
        v = np.where(now, vol, 0)
        total = v.sum()
        if not total:
            continue
        k = t.strftime("%H%M")
        out[f"flow_delta_{k}"] = float((side * v * delta).sum() / total)
        out[f"flow_gamma_{k}"] = float((side * v * gamma).sum() * spot / total)
        out[f"flow_calls_{k}"] = float(v[calls].sum() / total)
        out[f"flow_bought_{k}"] = float((np.where(side > 0, v, 0)).sum() / total)
    return out


CUTS = {"pre": time(9, 30), "news": time(9, 25)}  # the pre-market and news, until these
# ...and for the morning forecast, made about 9:12: Alpaca's free minutes come 15 minutes late
LIVE_CUTS = {"pre": time(8, 55), "news": time(9, 10), "scheduled": time(9, 10)}


def facts_of(data_dir: Path, first: date, last: date, log=print, live_cuts: bool = False,
             today: tuple[date, dict] | None = None) -> list[dict]:  # fmt: skip
    """Each trading day from `first` to `last`: its type and size and shape (from the whole
    session), and its facts, each named for when it was known. With `live_cuts`, the pre-market
    and the news only until `LIVE_CUTS`, as a morning forecast has them. With `today` (a day and
    its morning's fetched "early", "world" and "news"), only that day's facts known before its
    open, as the last row."""
    from spy0dte import seasonality
    from spy0dte.trend_why import EVENTS, _at, _session, _trend

    cboe = _cboe_closes(data_dir)
    daily, stocks = _daily(data_dir), _stock_symbols(data_dir)
    found_releases = releases(data_dir, RELEASES_FROM, last,  # each series' usual, from 2016
                              today[1].get("news") if today else None)  # fmt: skip
    world_past: dict[str, list[float]] = {s: [] for s in WORLD_SYMBOLS}
    past: list[dict] = []
    rows = []
    day = first - timedelta(days=45)
    others_past: dict[str, list[float]] = {s: [] for s in OTHERS}
    cuts = LIVE_CUTS if live_cuts else CUTS

    def before_open(row: dict, day: date, avg: float, live: dict | None = None):
        """`row`'s facts known before `day`'s open; returns the day before and the pre-market."""
        extra = live.get("news", []) if live else []
        before = past[-1]
        # before the open: recent days (the usual volatility forecast) and their shapes
        row["size_1d"] = before["range"] / avg
        row["size_5d"] = sum(p["range"] for p in past[-5:]) / 5 / avg
        row["size_22d"] = sum(p["range"] for p in past[-22:]) / 22 / avg
        row["shape_1d"] = before["shape"]
        row["shape_5d"] = sum(p["shape"] for p in past[-5:]) / 5
        row["trends_10d"] = sum(p["trend"] != 0 for p in past[-10:])
        row["inside_day"] = int(before["high"] <= past[-2]["high"]
                                and before["low"] >= past[-2]["low"])  # fmt: skip
        row["range_pct_before"] = before["range"] / before["close"]
        prior_day = before["day"]
        vix = cboe["VIX"].get(prior_day)
        row["vix"] = vix
        for name in ("VIX9D", "VIX3M", "VVIX", "SKEW"):
            v = cboe[name].get(prior_day)
            row[name.lower()] = v
        row["vix9d_vs_vix"] = row["vix9d"] / vix if vix and row["vix9d"] else None
        row["vix3m_vs_vix"] = row["vix3m"] / vix if vix and row["vix3m"] else None
        v1d = cboe["VIX1D_OPEN"].get(day)
        row["vix1d_open_vs_vix"] = v1d / vix if v1d and vix else None
        # the expected daily move against recent days' ranges
        row["vix_move_vs_size"] = (vix / 100 / 252**0.5 * before["close"] / avg
                                   if vix else None)  # fmt: skip
        # the scheduled news and the calendar (trend_why's, made the same way)
        for name, days in EVENTS.items():
            row[name] = int(day in days)
        row["weekday"] = day.weekday()
        row["turn_of_month"] = int(seasonality.turn_of_month(day))
        row["prior_nr7"] = int(before["range"] <= min(p["range"] for p in past[-7:]))
        row.update(_breadth_before(daily, stocks, day))
        row.update(positioning(data_dir, day, prior_day, before["close"]))
        prior_close = datetime.combine(prior_day, time(16), ET)
        row.update(calendar_of(day))
        row.update(_release_facts(found_releases, day, prior_close.timestamp(), cuts["news"],
                                  cuts.get("scheduled")))  # fmt: skip
        row.update(_subject_facts(data_dir, day, prior_close, cuts["news"], extra))
        row.update(_megacaps(daily, stocks, day))
        moved = _world(data_dir, day, cuts["pre"], live.get("world") if live else None)
        biggest = 0.0
        for s, change in moved.items():
            usual = world_past[s][-AVERAGE_OF:]
            if len(usual) >= 10:
                scaled = change / (sum(usual) / len(usual))
                row[f"overnight_{s.lower()}"] = scaled
                biggest = max(biggest, abs(scaled))
            world_past[s].append(abs(change) or 1e-4)
        row["overnight_biggest"] = biggest if moved else None
        # how the day before ended
        row["last_hour_before"] = before["last_hour"] / avg
        row["close_place_before"] = before["close_place"]
        v_before = [cboe["VIX"][d] for d in sorted(cboe["VIX"]) if d <= prior_day][-2:]
        row["vix_change_before"] = v_before[-1] - v_before[0] if len(v_before) == 2 else None
        # the pre-market and the open
        early = live["early"] if live else _early(data_dir, day)
        pre = [r for r in early.get("SPY", []) if _et(r).time() < cuts["pre"]]
        if pre:
            row["pre_range"] = (max(r["h"] for r in pre) - min(r["l"] for r in pre)) / avg
            row["pre_volume"] = sum(r["v"] for r in pre)
            row["pre_move"] = (pre[-1]["c"] - before["close"]) / avg
        vols = [p.get("pre_volume") for p in past[-AVERAGE_OF:] if p.get("pre_volume")]
        if pre and len(vols) >= 10:
            row["pre_volume_rel"] = row["pre_volume"] / (sum(vols) / len(vols))
        return before, early

    while day <= last:
        if today is not None and day == today[0]:  # a morning, before its session exists
            ranges = [p["range"] for p in past[-AVERAGE_OF:]]
            row = {"day": str(day), "usual_range": sum(ranges) / len(ranges)}
            before_open(row, day, row["usual_range"], today[1])
            return [row]
        if not holidays.is_trading_day(day) or history.early_close(day):
            day += timedelta(days=1)
            continue
        bars = _session(history.spy_minutes(data_dir, day)[1])
        others = {s: _session(history.load_minutes(data_dir, s, day, history.ALPACA))
                  for s in OTHERS}  # fmt: skip
        if len(bars) < 380:
            day += timedelta(days=1)
            continue
        o, c = bars[0].open, bars[-1].close
        hi, lo = max(b.high for b in bars), min(b.low for b in bars)
        ranges = [p["range"] for p in past[-AVERAGE_OF:]]
        avg = sum(ranges) / len(ranges) if ranges else None
        size = (hi - lo) / avg if avg else None
        trend = _trend(o, hi, lo, c, size is not None and size >= 1) if size else 0
        row = None
        if day >= first and len(past) >= 22:
            row = {"day": str(day), "trend": trend, "size": size,
                   "shape": abs(c - o) / (hi - lo) if hi > lo else 0.0,
                   "type": "trend" if trend else "choppy" if size >= 1 else "quiet"}  # fmt: skip
            before, early = before_open(row, day, avg)
            row["up"] = int(c > o)  # what came: never a fact
            row["gap"] = (o - before["close"]) / avg
            row["gap_size"] = abs(row["gap"])
            row["open_outside"] = int(o > before["high"] or o < before["low"])
            row["straddle_open"] = _straddle(data_dir, day, time(9, 31), o)
            if row["straddle_open"]:
                row["straddle_vs_size"] = row["straddle_open"] * o / avg
            # through the morning
            sides = {}
            vixy = [r for r in early.get("VIXY", []) if _et(r).time() >= time(9, 30)]
            for t in TIMES:
                k = t.strftime("%H%M")
                so_far = _at(bars, t)
                price = so_far[-1].close
                h, low_ = max(b.high for b in so_far), min(b.low for b in so_far)
                move = price - o
                side = 1 if move >= 0 else -1
                sides[t] = side
                row[f"move_size_{k}"] = abs(move) / avg
                row[f"rest_{k}"] = (c - price) * side / avg  # what came after: never a fact
                row[f"range_{k}"] = (h - low_) / avg
                row[f"efficiency_{k}"] = abs(move) / (h - low_) if h > low_ else 0.0
                row[f"broke_prior_{k}"] = int(h > before["high"] if side > 0
                                              else low_ < before["low"])  # fmt: skip
                vol_now = sum(b.volume for b in so_far)
                vols = [p["volume"][t] for p in past[-AVERAGE_OF:]]
                row[f"rel_volume_{k}"] = vol_now / (sum(vols) / len(vols))
                pv = v = 0.0
                on_side = counted = 0
                for b in so_far:
                    v += b.volume
                    pv += b.volume * (b.high + b.low + b.close) / 3
                    if b.end.astimezone(ET).time() > time(9, 35) and v:
                        counted += 1
                        on_side += (b.close - pv / v) * side > 0
                row[f"one_sided_{k}"] = on_side / counted if counted else None
                if row.get("straddle_open"):
                    expected = row["straddle_open"] * o
                    row[f"move_vs_straddle_{k}"] = abs(move) / expected
                    row[f"range_vs_straddle_{k}"] = (h - low_) / expected
                    now = _straddle(data_dir, day, t, price)
                    if now:  # the straddle left, against what time alone would leave of it
                        hours_left = (datetime.combine(day, time(16))
                                      - datetime.combine(day, t)).seconds / 3600  # fmt: skip
                        row[f"straddle_held_{k}"] = (now / row["straddle_open"]
                                                     / (hours_left / 6.5) ** 0.5)  # fmt: skip
                agree = 0
                for s in OTHERS:
                    m = _at(others[s], t)
                    usual = others_past[s][-AVERAGE_OF:]
                    if m and usual:
                        change = (m[-1].close - others[s][0].open) / others[s][0].open
                        row[f"{s.lower()}_{k}"] = change / (sum(usual) / len(usual))
                        if s in ("HYG", "IWM", "SMH", "XLF"):
                            agree += change * side > 0
                row[f"risk_agree_{k}"] = agree
                v_now = [r for r in vixy if _et(r).time() < t]
                if vixy and v_now:
                    row[f"vixy_{k}"] = (v_now[-1]["c"] / vixy[0]["o"] - 1) * side
            row.update(_breadth(data_dir, day, sides))
            iv = row.get("iv_today")
            if not iv and row.get("straddle_open"):  # the straddle's own: 0.8 times σ√t
                iv = row["straddle_open"] / (0.8 * (6.5 / YEAR_HOURS) ** 0.5)
            flow = option_flow(data_dir, day, o, iv)
            for t in TIMES:  # also in the way SPY had moved by then
                k = t.strftime("%H%M")
                if f"flow_delta_{k}" in flow:
                    flow[f"flow_delta_with_move_{k}"] = flow[f"flow_delta_{k}"] * sides[t]
            row.update(flow)
            rows.append(row)
            if len(rows) % 50 == 0:
                log(f"  {len(rows)} days' facts, to {day}")
        warm_pre = None
        if row is None:  # warming up: the usual sizes the facts are measured against
            for s, change in _world(data_dir, day, cuts["pre"]).items():
                world_past[s].append(abs(change) or 1e-4)
            pre = [r for r in _early(data_dir, day).get("SPY", []) if _et(r).time() < cuts["pre"]]
            warm_pre = sum(r["v"] for r in pre) if pre else None
        at_three = [b for b in bars if b.end.astimezone(ET).time() <= time(15, 0)]
        past.append({"day": day, "range": hi - lo, "close": c, "high": hi, "low": lo,
                     "last_hour": c - at_three[-1].close if at_three else 0.0,
                     "close_place": (c - lo) / (hi - lo) if hi > lo else 0.5,
                     "shape": abs(c - o) / (hi - lo) if hi > lo else 0.0, "trend": trend,
                     "volume": {t: sum(b.volume for b in _at(bars, t)) for t in TIMES},
                     "pre_volume": row.get("pre_volume") if row else warm_pre})  # fmt: skip
        for s in OTHERS:
            if others[s]:
                others_past[s].append(abs(others[s][-1].close / others[s][0].open - 1) or 1e-4)
        day += timedelta(days=1)
    return rows


# --- how well they tell ---

TARGETS = ("day", "trend", "size", "shape", "type", "up", "usual_range")
AT_OPEN = ("gap", "gap_size", "open_outside", "straddle_open", "straddle_vs_size",
           "vix1d_open_vs_vix", "megacap_gap_max", "megacap_gap_mean",
           "stocks_gapping")  # fmt: skip
STAGES = ("before", "open") + tuple(t.strftime("%H%M") for t in TIMES)
FIRST_TEST, REFIT = 120, 21  # days of training before the first test; days between refits
FLAG_SHARES = (0.1, 0.2, 0.3)


def stage_of(name: str) -> str:
    """When a fact is known: "before" the open, at the "open", or at a time of the morning."""
    tail = name.rsplit("_", 1)[-1]
    if tail.isdigit() and len(tail) == 4:
        return tail
    return "open" if name in AT_OPEN else "before"


def facts_known(rows: list[dict], stage: str) -> list[str]:
    known = STAGES[: STAGES.index(stage) + 1]
    names = sorted({k for r in rows for k, v in r.items()
                    if k not in TARGETS and not k.startswith("rest_")
                    and not isinstance(v, (str, dict, list))})  # fmt: skip
    return [n for n in names if stage_of(n) in known]


def _matrix(rows, names):
    return np.array([[np.nan if r.get(n) is None else float(r[n]) for n in names] for r in rows])


def alone(rows: list[dict]) -> dict:
    """Each fact by itself: how well it sorts trend days (AUC) and how it goes with the day's
    size and shape (Spearman), the bar raised for every fact tried."""
    from scipy.stats import mannwhitneyu, spearmanr

    names = facts_known(rows, STAGES[-1])
    tried = len(names)
    out = {}
    trend = np.array([r["trend"] != 0 for r in rows])
    size = np.array([r["size"] for r in rows])
    shape = np.array([r["shape"] for r in rows])
    x = _matrix(rows, names)
    for j, n in enumerate(names):
        ok = np.isfinite(x[:, j])
        if ok.sum() < 100 or len(set(x[ok, j].tolist())) < 2:
            continue
        yes, no = x[ok & trend, j], x[ok & ~trend, j]
        if len(yes) < 10:
            continue
        test = mannwhitneyu(yes, no)
        out[n] = {"stage": stage_of(n), "days": int(ok.sum()),
                  "auc": round(test.statistic / (len(yes) * len(no)), 3),
                  "beyond_luck": bool(test.pvalue * tried < 0.05),
                  "with_size": round(float(spearmanr(x[ok, j], size[ok]).statistic), 3),
                  "with_shape": round(float(spearmanr(x[ok, j], shape[ok]).statistic),
                                      3)}  # fmt: skip
    return {"tried": tried, "facts": out}


def _model(kind: str, task: str):
    from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import LogisticRegression, Ridge
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    if kind == "linear":
        last = (LogisticRegression(C=0.05, max_iter=5000) if task != "size"
                else Ridge(alpha=10.0))  # fmt: skip
        return make_pipeline(SimpleImputer(strategy="median"), StandardScaler(), last)
    settings = {"max_depth": 3, "learning_rate": 0.05, "max_iter": 150, "min_samples_leaf": 20,
                "l2_regularization": 1.0}  # fmt: skip
    if task == "size":
        return HistGradientBoostingRegressor(**settings)
    return HistGradientBoostingClassifier(**settings)


def _strongest(x: np.ndarray, y: np.ndarray, cols: np.ndarray, keep: int) -> np.ndarray:
    """Of `cols`, the `keep` that go with `y` most strongly on these (training) days alone,
    by rank correlation."""
    from scipy.stats import spearmanr

    strength = []
    for j in cols:
        ok = np.isfinite(x[:, j])
        r = spearmanr(x[ok, j], y[ok]).statistic if len(set(x[ok, j].tolist())) > 1 else 0
        strength.append(0 if np.isnan(r) else abs(r))
    return cols[np.argsort(strength)[::-1][:keep]]


def walk(rows: list[dict], names: list[str], task: str, kind: str,
         keep: int | None = None) -> list:  # fmt: skip
    """Each day from the `FIRST_TEST`th on, forecast by a model fitted on the days before only
    (refitted every `REFIT` days): a trend day's chance ("trend"), the three types' chances
    ("type"), or the day's size, logged ("size")."""
    x = _matrix(rows, names)
    if task == "trend":
        y = np.array([int(r["trend"] != 0) for r in rows])
    elif task == "up":
        y = np.array([int(r["up"]) for r in rows])
    elif task == "type":
        y = np.array([("quiet", "choppy", "trend").index(r["type"]) for r in rows])
    elif task.startswith("rest_"):
        y = np.array([r[task] for r in rows])
    else:
        y = np.log(np.array([r["size"] for r in rows]))
    regress = task == "size" or task.startswith("rest_")
    out: list = [None] * len(rows)
    for start in range(FIRST_TEST, len(rows), REFIT):
        seen = np.isfinite(x[:start]).sum(axis=0)  # facts the training days have enough of
        cols = np.nonzero(seen >= 30)[0]
        if keep:  # chosen on the training days alone, so the test days stay unseen
            target = (y[:start] == 2) if task == "type" else y[:start]
            cols = _strongest(x[:start], target, cols, keep)
        model = _model(kind, "size" if regress else task).fit(x[:start, cols], y[:start])
        test = slice(start, min(start + REFIT, len(rows)))
        if regress:
            out[test] = model.predict(x[test, cols]).tolist()
        elif task in ("trend", "up"):
            out[test] = model.predict_proba(x[test, cols])[:, 1].tolist()
        else:
            out[test] = model.predict_proba(x[test, cols]).tolist()
    return out


def scores(rows: list[dict], chances: list) -> dict:
    """A trend-day forecast's record on the days it forecast."""
    from sklearn.metrics import roc_auc_score

    tested = [(c, int(r["trend"] != 0)) for c, r in zip(chances, rows, strict=True)
              if c is not None]  # fmt: skip
    p = np.array([c for c, _ in tested])
    y = np.array([t for _, t in tested])
    trained_rate = np.mean([r["trend"] != 0 for r in rows[:FIRST_TEST]])
    brier = float(np.mean((p - y) ** 2))
    plain = float(np.mean((trained_rate - y) ** 2))
    out = {"days": len(y), "trend_days": int(y.sum()), "auc": round(float(roc_auc_score(y, p)), 3),
           "brier_skill": round(1 - brier / plain, 3)}  # fmt: skip
    order = np.argsort(-p)
    for share in FLAG_SHARES:
        top = order[: max(1, round(share * len(y)))]
        caught = int(y[top].sum())
        share_caught = round(caught / y.sum(), 3)
        out[f"top_{round(share * 100)}pct"] = {
            "flagged": len(top),
            "trend": caught,
            "of_trend_days": share_caught,
        }
    bins = np.clip((p * 10).astype(int), 0, 9)
    out["calibration"] = {f"{b * 10}-{b * 10 + 10}%": [int((bins == b).sum()),
                                                      round(float(y[bins == b].mean()), 3)]
                          for b in range(10) if (bins == b).any()}  # fmt: skip
    return out


def pays(rows: list[dict], chances: list, stage: str, replayed: dict[str, dict]) -> dict:
    """What the trend-followers made on the days a forecast flagged most strongly, entering
    only from `stage`'s time in the move's way ("all" day from the open, for "before" and
    "open"), against as many of the forecast's days at random (each day's result less the
    average day's), with a cautious end raised for the shares and stages tried."""
    from scipy.stats import norm

    key = stage if stage not in ("before", "open") else "all"
    tested = [(c, sum(v[2] for v in replayed[r["day"]]["results"][key].values()), r["trend"] != 0)
              for c, r in zip(chances, rows, strict=True)
              if c is not None and r["day"] in replayed]  # fmt: skip
    if len(tested) < 50:
        return {}
    p = np.array([c for c, _, _ in tested])
    pnl = np.array([v for _, v, _ in tested])
    trend = np.array([t for _, _, t in tested])
    out = {"days": len(p), "per_day_all": round(float(pnl.mean()), 2),
           "per_trend_day": round(float(pnl[trend].mean()), 2),
           "per_other_day": round(float(pnl[~trend].mean()), 2)}  # fmt: skip
    gain, loss = pnl[trend].mean(), -pnl[~trend].mean()
    out["break_even_share"] = round(float(loss / (gain + loss)), 3) if gain + loss > 0 else None
    tried = len(FLAG_SHARES) * len(STAGES)
    z = norm.ppf(1 - 0.05 / tried)
    order = np.argsort(-p)
    for share in FLAG_SHARES:
        top = order[: max(2, round(share * len(p)))]
        less = pnl[top] - pnl.mean()
        low = less.mean() - z * less.std(ddof=1) / len(top) ** 0.5
        out[f"top_{round(share * 100)}pct"] = {
            "days": len(top), "trend_share": round(float(trend[top].mean()), 3),
            "per_day": round(float(pnl[top].mean()), 2),
            "against_random": round(float(less.mean()), 2), "cautious_end": round(float(low), 2),
            "green": round(float((pnl[top] > 0).mean()), 3)}  # fmt: skip
    return out


REGIME_FACTS = ("gex", "gex_0dte", "flip_distance", "straddle_vs_size", "vix9d_vs_vix",
                "size_5d", "pre_range", "vix", "above_open_1000", "tick_total_1000")  # fmt: skip


def regimes(rows: list[dict]) -> dict:
    """For a few facts, the days in each fifth of it: how many were trend, choppy and quiet
    days, and their average size and shape (to read, not to judge)."""
    out = {}
    for name in REGIME_FACTS:
        have = [r for r in rows if r.get(name) is not None]
        if len(have) < 100:
            continue
        have.sort(key=lambda r: r[name])
        fifths = [have[k * len(have) // 5 : (k + 1) * len(have) // 5] for k in range(5)]
        out[name] = [{"from": round(float(g[0][name]), 4), "to": round(float(g[-1][name]), 4),
                      "days": len(g),
                      "trend": round(sum(r["type"] == "trend" for r in g) / len(g), 3),
                      "choppy": round(sum(r["type"] == "choppy" for r in g) / len(g), 3),
                      "size": round(float(np.mean([r["size"] for r in g])), 3),
                      "shape": round(float(np.mean([r["shape"] for r in g])), 3)}
                     for g in fifths]  # fmt: skip
    return out


FORECAST_STAGES = ("before", "open", "1030")
FORECASTS = Path("research") / "day-forecasts.json"


def forecasts(rows: list[dict]) -> tuple[list[dict], dict]:
    """Every tested day's forecast, as it would have been made at each of `FORECAST_STAGES`
    from the days before only: the chances of a quiet, choppy and trend day, of SPY closing
    above its open, and the day's size; and how honest each kind of chance was (of the days
    given about 40%, how many came true)."""
    days = [{"day": r["day"], "type": r["type"], "size": round(r["size"], 3), "up": r["up"]}
            for r in rows]  # fmt: skip
    honest = {}
    for stage in FORECAST_STAGES:
        names = facts_known(rows, stage)
        types = walk(rows, names, "type", "linear", 8)
        size = walk(rows, names, "size", "linear", 8)
        up = walk(rows, names, "up", "linear", 8)
        for d, t, s, u in zip(days, types, size, up, strict=True):
            if t is not None:
                d[stage] = {"quiet": round(t[0], 3), "choppy": round(t[1], 3),
                            "trend": round(t[2], 3), "size": round(float(np.exp(s)), 3),
                            "up": round(u, 3)}  # fmt: skip
        tested = [d for d in days if stage in d]
        by_kind = {}
        for kind in ("quiet", "choppy", "trend", "up"):
            p = np.array([d[stage][kind] for d in tested])
            y = np.array([(d["type"] == kind) if kind != "up" else d["up"] for d in tested])
            bins = np.clip((p * 10).astype(int), 0, 9)
            by_kind[kind] = {f"{b * 10}-{b * 10 + 10}%": [int((bins == b).sum()),
                                                         round(float(y[bins == b].mean()), 3)]
                             for b in range(10) if (bins == b).any()}  # fmt: skip
        honest[stage] = by_kind
    return days, honest


def judge(rows: list[dict], log=print, replayed: dict | None = None) -> dict:
    out = {"days": len(rows), "trend_days": sum(r["trend"] != 0 for r in rows),
           "types": {t: sum(r["type"] == t for r in rows) for t in ("trend", "choppy", "quiet")},
           "alone": alone(rows), "stages": {}}  # fmt: skip
    sizes = np.log(np.array([r["size"] for r in rows]))

    def size_r2(guess):
        tested = [(g, s) for g, s in zip(guess, sizes, strict=True) if g is not None]
        g, s = np.array(tested).T
        plain = np.mean((s - sizes[:FIRST_TEST].mean()) ** 2)
        return round(float(1 - np.mean((s - g) ** 2) / plain), 3)

    har = ["size_1d", "size_5d", "size_22d"]
    out["size_har"] = size_r2(walk(rows, har, "size", "linear"))
    out["size_har_vix"] = size_r2(walk(rows, har + ["vix_move_vs_size", "vix1d_open_vs_vix"],
                                       "size", "linear"))  # fmt: skip
    out["move_alone"] = {}
    for at in TIMES:
        k = at.strftime("%H%M")
        chances = walk(rows, [f"move_size_{k}"], "trend", "linear")
        out["move_alone"][k] = scores(rows, chances)
        if replayed:
            out["move_alone"][k]["pays"] = pays(rows, chances, k, replayed)
    out["regimes"] = regimes(rows)
    for stage in STAGES:
        names = facts_known(rows, stage)
        found = {"facts": len(names)}
        for kind, keep in (("linear", 8), ("boosted", 8), ("linear_all", None)):
            model_kind = "linear" if kind.startswith("linear") else "boosted"
            chances = walk(rows, names, "trend", model_kind, keep)
            found[kind] = scores(rows, chances)
            if replayed:
                found[kind]["pays"] = pays(rows, chances, stage, replayed)
            guess = walk(rows, names, "size", model_kind, keep)
            found[kind]["size_r2"] = size_r2(guess)
            types = walk(rows, names, "type", model_kind, keep)
            got = [(t, ("quiet", "choppy", "trend").index(r["type"]))
                   for t, r in zip(types, rows, strict=True) if t is not None]  # fmt: skip
            base = np.bincount([("quiet", "choppy", "trend").index(r["type"])
                                for r in rows[:FIRST_TEST]], minlength=3) / FIRST_TEST  # fmt: skip
            loss = -np.mean([np.log(max(t[k], 1e-6)) for t, k in got])
            plain = -np.mean([np.log(max(base[k], 1e-6)) for _, k in got])
            found[kind]["types_skill"] = round(float(1 - loss / plain), 3)
            found[kind]["types_right"] = round(float(np.mean([np.argmax(t) == k
                                                              for t, k in got])), 3)  # fmt: skip
        if stage not in ("before", "open"):  # what came after, in the move's direction
            rest = np.array([r[f"rest_{stage}"] for r in rows])
            for kind in ("linear", "boosted"):
                guess = walk(rows, names, f"rest_{stage}", kind, 8)
                tested = [(g, v) for g, v in zip(guess, rest, strict=True) if g is not None]
                g, v = np.array(tested).T
                top = v[np.argsort(-g)[: len(g) // 5]]
                found[kind]["rest"] = {
                    "r2": round(float(1 - np.mean((v - g) ** 2)
                                      / np.mean((v - rest[:FIRST_TEST].mean()) ** 2)), 3),
                    "all_days": round(float(v.mean()), 3),
                    "top_fifth": round(float(top.mean()), 3),
                    "top_fifth_positive": round(float((top > 0).mean()), 3),
                }  # fmt: skip
        from sklearn.metrics import roc_auc_score

        ups = walk(rows, names, "up", "linear", 8)
        got = [(u, r["up"]) for u, r in zip(ups, rows, strict=True) if u is not None]
        found["up_auc"] = round(float(roc_auc_score([y for _, y in got], [u for u, _ in got])), 3)
        out["stages"][stage] = found
        log(
            f"  {stage}: {len(names)} facts; trend AUC {found['linear']['auc']} (linear), "
            f"{found['boosted']['auc']} (boosted); size R2 {found['linear']['size_r2']}"
        )
    return out


# --- whether it pays: the trend-followers, entering only after a time, the move's way ---

REPLAYED = Path("research") / "day-types-replay"
FOLLOWERS = Path("research") / "trend-followers-explore.json"  # chosen on 2023-2024 alone


def after(strategy, at: time, side: int):
    """`strategy`, but entering only from `at` (its candle's end) and only in `side`'s way."""
    import types

    enter = strategy._enter

    def entering(self, setup, candle, snap, ctx) -> None:
        if candle.end.astimezone(ET).time() >= at and setup.direction == side:
            enter(setup, candle, snap, ctx)

    strategy._enter = types.MethodType(entering, strategy)
    return strategy


def replay_day(data_dir: Path, day: date, names: list[str]) -> dict | None:
    """Each strategy's [trades, wins, net P&L, fees] on `day` at real prices, all day ("all")
    and entering only from each time of `TIMES` in the way SPY had moved by then; None if the
    day can't be replayed."""
    from spy0dte import dte, exits, real_prices
    from spy0dte.backtest import FreshEachDay, run_many

    found = dte.prices(data_dir, day, 0)
    built = real_prices.day_events(data_dir, day, None, prices=found) if found else None
    if built is None:
        return None
    events, have_vix, _ = built
    context = real_prices._context(data_dir, day)
    minutes = history.session(history.spy_minutes(data_dir, day)[1])
    sides = {}
    for t in TIMES:
        so_far = [b for b in minutes if b.end.astimezone(ET).time() <= t]
        sides[t] = 1 if so_far[-1].close >= minutes[0].open else -1
    these = [n for n in names if have_vix or not history.reads_vix(n)]

    def maker(name: str, at: time | None):
        make = exits.maker(name, exits.RR_FALLBACK)
        return make if at is None else (lambda: after(make(), at, sides[at]))

    keys = [None, *TIMES]
    pairs = [(n, t) for t in keys for n in these]
    results = run_many(events, [FreshEachDay(maker(n, t)) for n, t in pairs], **context)
    out: dict[str, dict] = {("all" if t is None else t.strftime("%H%M")): {} for t in keys}
    for (n, t), r in zip(pairs, results, strict=True):
        out["all" if t is None else t.strftime("%H%M")][n] = [
            len(r.trades), sum(x.pnl > 0 for x in r.trades), round(r.net_pnl, 2),
            round(r.total_fees, 2)]  # fmt: skip
    return {"day": str(day), "sides": {t.strftime("%H%M"): s for t, s in sides.items()},
            "results": out}  # fmt: skip


def _replay_one(data_dir: Path, day: date, names: list[str]):
    try:
        return day, replay_day(data_dir, day, names)
    except Exception as e:  # one bad day mustn't stop the rest
        return day, {"error": f"{type(e).__name__}: {e}"}


def replay(data_dir: Path, first: date, last: date, log=print, processes: int = 4) -> int:
    from concurrent.futures import ProcessPoolExecutor
    from multiprocessing import get_context

    from spy0dte import morning

    names = json.loads((data_dir / FOLLOWERS).read_text())
    folder = data_dir / REPLAYED
    folder.mkdir(parents=True, exist_ok=True)
    days = [d for d in morning.days_in(data_dir, (first, last))
            if not (folder / f"{d}.json").exists()]  # fmt: skip
    log(f"Replaying {len(names)} trend-followers on {len(days)} days...")
    kept = 0
    with ProcessPoolExecutor(processes, mp_context=get_context("spawn")) as pool:
        for day, found in pool.map(_replay_one, [data_dir] * len(days), days,
                                   [names] * len(days), chunksize=2):  # fmt: skip
            if not found or "error" in found:
                log(f"  {day}: {found and found['error']}")
                continue
            (folder / f"{day}.json").write_text(json.dumps(found))
            kept += 1
            if kept % 50 == 0:
                log(f"  {kept} of {len(days)} days replayed, to {day}")
    return kept


# --- the largest holdings: their pre-market, and how much of the morning's move is theirs ---


def _mega_day(data_dir: Path, day: date) -> dict[str, list[tuple]]:
    """The largest holdings' minutes on `day`, each (minute's start in New York time, open,
    high, low, close, volume)."""
    path = data_dir / MEGACAPS / f"{day}.json.gz"
    if not path.exists():
        return {}
    found = json.loads(gzip.decompress(path.read_bytes()))
    out = {}
    for symbol, rows in found.items():
        out[symbol] = [(datetime.combine(day, time.fromisoformat(r[0]), UTC).astimezone(ET).time(),
                        *r[1:]) for r in rows]  # fmt: skip
    return out


def splits_of(data_dir: Path, first: date, last: date) -> dict[str, dict[str, float]]:
    """Each largest holding's stock splits, found from its own prices: a day that opens near a
    whole multiple (2 or more) below the close before (NVIDIA's 10 for 1 on 2024-06-10)."""
    found: dict[str, dict[str, float]] = {}
    closes: dict[str, float] = {}
    day = first
    while day <= last:
        for s, ms in _mega_day(data_dir, day).items():
            if not ms:
                continue
            if s in closes:
                ratio = closes[s] / ms[0][1]
                whole = round(ratio)
                if whole >= 2 and abs(ratio - whole) / ratio < 0.06:
                    found.setdefault(s, {})[str(day)] = float(whole)
            regular = [m for m in ms if m[0] < time(16, 0)]
            if regular:
                closes[s] = regular[-1][4]
        day += timedelta(days=1)
    return found


def _spy_value(daily: dict, holdings: list[dict], on: str,
               later: Callable[[str], float] = lambda s: 1.0) -> float | None:  # fmt: skip
    """What SPY's holdings were worth at `on`'s close, at today's share counts (the stocks in
    the daily candles: nearly all of them), each price divided by `later`, the splits since."""
    days = daily["days"].tolist()
    if on not in days:
        return None
    i = days.index(on)
    row_of = {s: k for k, s in enumerate(daily["symbols"].tolist())}
    value = 0.0
    for h in holdings:
        k = row_of.get(h["ticker"]) or row_of.get(h["ticker"].replace(".", " "))
        if k is not None and np.isfinite(daily["close"][k, i]):
            value += h["shares"] * float(daily["close"][k, i]) / later(h["ticker"])
    return value or None


def megacap_facts(data_dir: Path, rows: list[dict], cut: time = time(9, 30), log=print) -> None:
    """Adds to each row the largest holdings' facts, each from when it was known: before the
    open, their weighted pre-market move against SPY's usual range, the biggest one's move (an
    earnings reaction), how many moved 3% or more, how far apart they moved, and their
    pre-market trading against the 14 days before; and by each time of `TIMES`, the share of
    SPY's move since the open that is theirs, how much of their weight moved SPY's way, and
    how the 10 largest moved against the other stocks of the day's 500 (breadth)."""
    holdings = [h for h in json.loads((data_dir / HOLDINGS).read_text())["holdings"]
                if h.get("shares")]  # fmt: skip
    shares = dict(megacaps(data_dir))
    top10 = [s for s, _ in megacaps(data_dir)[:10]]
    daily = _daily(data_dir)
    days_known = daily["days"].tolist()
    by_day = {r["day"]: r for r in rows}
    ordered = sorted(by_day)
    prev_close: dict[str, float] = {}
    pre_volumes: list[float] = []
    first = date.fromisoformat(ordered[0]) - timedelta(days=30)
    day = first
    last = date.fromisoformat(ordered[-1])
    splits = splits_of(data_dir, first, max(last, date.fromisoformat(HOLDINGS_AS_OF)))
    reacting_on: dict[str, list[str]] = {}
    tonight: dict[str, list[str]] = {}
    if (data_dir / MEGACAP_NEWS).is_dir():
        for s, reports in earnings_dates(data_dir).items():
            for made in reports:
                at = datetime.fromisoformat(made)
                reacting_on.setdefault(str(reaction_day(at)), []).append(s)
                if at.time() >= time(16, 0):  # after the close: scheduled, so known that morning
                    tonight.setdefault(str(at.date()), []).append(s)

    def later_splits(s: str, on: date) -> float:
        """How many of today's shares one share was on `on` (the splits after it)."""
        return float(np.prod([f for d, f in splits.get(s, {}).items() if d > str(on)] or [1.0]))

    while day <= last:
        if not holidays.is_trading_day(day):
            day += timedelta(days=1)
            continue
        minutes = _mega_day(data_dir, day)
        for s, factor in ((s, f.get(str(day))) for s, f in splits.items()):
            if factor and s in prev_close:  # the close before a split, in the shares after it
                prev_close[s] /= factor
        row = by_day.get(str(day))
        before = days_known[days_known.index(str(day)) - 1] if str(day) in days_known else None
        total = (_spy_value(daily, holdings, before, lambda s, on=day: later_splits(s, on))
                 if (row and before) else None)  # fmt: skip
        if row is not None and minutes and prev_close and total:
            # at today's share counts: a share before a split is several of today's
            weight = {s: shares[s] * prev_close[s] / later_splits(s, day) / total
                      for s in shares if s in prev_close}  # fmt: skip
            pre_move, dollars = {}, 0.0
            for s in weight:
                pre = [m for m in minutes.get(s, []) if m[0] < cut]
                if pre:
                    pre_move[s] = pre[-1][4] / prev_close[s] - 1
                    dollars += sum(m[4] * m[5] for m in pre)
            reacting = reacting_on.get(str(day), [])
            row["mega_reported_overnight"] = len(reacting)
            row["mega_reported_weight"] = sum(weight.get(s, 0) + (weight.get("GOOG", 0)
                                                                  if s == "GOOGL" else 0)
                                              for s in reacting)  # fmt: skip
            row["mega_report_tonight"] = len(tonight.get(str(day), []))
            usual = row.get("range_pct_before")  # the day before's range, as a share of price
            # the 14 days' usual range, as a share of the price: the day before's over its size
            spy_usual = usual / row["size_1d"] if usual and row.get("size_1d") else None
            if pre_move and spy_usual:
                moved = sum(weight[s] * r for s, r in pre_move.items())
                row["mega_pre_move"] = moved / spy_usual
                row["mega_pre_size"] = abs(moved) / spy_usual
                biggest = [abs(pre_move[s]) for s in top10 if s in pre_move]
                row["mega_pre_biggest"] = max(biggest) if biggest else None
                row["pre_moves"] = {s: round(pre_move[s], 5) for s in top10 if s in pre_move}
                row["mega_pre_big_movers"] = sum(abs(r) >= 0.03 for r in pre_move.values())
                w = np.array([weight[s] for s in pre_move])
                r = np.array(list(pre_move.values()))
                mean = (w * r).sum() / w.sum()
                row["mega_pre_spread"] = float(np.sqrt((w * (r - mean) ** 2).sum() / w.sum()))
                if len(pre_volumes) >= 10:
                    row["mega_pre_volume_rel"] = dollars / np.mean(pre_volumes[-AVERAGE_OF:])
            # through the morning, from the open
            opens = {s: next((m[1] for m in minutes.get(s, []) if m[0] >= time(9, 30)), None)
                     for s in weight}  # fmt: skip
            breadth = data_dir / BREADTH / f"{day}.npz"
            spread_closes = None
            if breadth.exists():
                with np.load(breadth, allow_pickle=False) as z:
                    names = z["symbols"].tolist()
                    spread_closes, spread_opens = _ffill(z["closes"]), z["opens"]
            spy = history.session(history.spy_minutes(data_dir, day)[1])
            for t in TIMES:
                k = t.strftime("%H%M")
                so_far = [b for b in spy if b.end.astimezone(ET).time() <= t]
                if not so_far or not spy_usual:
                    continue
                spy_move = so_far[-1].close / spy[0].open - 1
                side = 1 if spy_move >= 0 else -1
                contribution = with_spy = held = 0.0
                for s, w in weight.items():
                    now = [m for m in minutes.get(s, []) if time(9, 30) <= m[0] < t]
                    if now and opens[s]:
                        r = now[-1][4] / opens[s] - 1
                        contribution += w * r
                        held += w
                        with_spy += w * (r * side > 0)
                row[f"mega_move_{k}"] = contribution * side / spy_usual  # the giants, SPY's way
                if abs(spy_move) > 0.1 * spy_usual:  # a move to share out
                    row[f"mega_share_{k}"] = float(np.clip(contribution / spy_move, -2, 3))
                if held:
                    row[f"mega_agree_{k}"] = with_spy / held
                if spread_closes is not None:
                    j = int((datetime.combine(day, t) - datetime.combine(day, BREADTH_FROM))
                            .seconds / 60) - 1  # fmt: skip
                    ret = spread_closes[:, j] / spread_opens - 1
                    big = np.array([n in top10 for n in names])
                    rest = ret[~big & np.isfinite(ret)]
                    tops = ret[big & np.isfinite(ret)]
                    if len(rest) > 100 and len(tops) >= 5:
                        row[f"top10_vs_rest_{k}"] = float((tops.mean() - rest.mean()) * side
                                                          / spy_usual)  # fmt: skip
        # the day's closes and pre-market trading, for the next day
        for s, ms in minutes.items():
            regular = [m for m in ms if m[0] < time(16, 0)]
            if regular:
                prev_close[s] = regular[-1][4]
        if minutes:
            pre_volumes.append(sum(m[4] * m[5] for ms in minutes.values() for m in ms
                                   if m[0] < cut))  # fmt: skip
        day += timedelta(days=1)


MEGACAP_NEWS = Path(history.HISTORY_DIR) / "news-megacaps"  # out of the safe copy: refetchable


def fetch_megacap_news(data_dir: Path, first: date, last: date, keys=None, get=None,
                       log=print) -> int:  # fmt: skip
    """The 10 largest holdings' stories from Alpaca's news (Benzinga's), one file a day by UTC
    date: each story's id, time, headline and symbols."""
    from spy0dte import news_history

    keys = keys or history.alpaca_keys()
    get = get or history._alpaca_get
    symbols = ",".join(s for s, _ in megacaps(data_dir)[:10])
    folder = data_dir / MEGACAP_NEWS
    folder.mkdir(parents=True, exist_ok=True)
    kept = 0
    day = first
    while day <= last:
        path = folder / f"{day}.json.gz"
        if not path.exists():
            query = {"symbols": symbols, "start": f"{day}T00:00:00Z",
                     "end": f"{day + timedelta(days=1)}T00:00:00Z", "limit": 50, "sort": "asc",
                     "include_content": "false"}  # fmt: skip
            found = []
            while True:
                data = _ask(f"{news_history.URL}?{urllib.parse.urlencode(query)}", keys, get)
                found += [[s.get("id"), s.get("created_at"), s.get("headline"), s.get("symbols")]
                          for s in data.get("news") or []]  # fmt: skip
                if not data.get("next_page_token"):
                    break
                query["page_token"] = data["next_page_token"]
            partial = path.with_suffix(".part")
            partial.write_bytes(gzip.compress(json.dumps(found).encode()))
            partial.replace(path)
            kept += 1
            if kept % 100 == 0:
                log(f"  the largest holdings' news: {kept} days kept, to {day}")
        day += timedelta(days=1)
    return kept


REPORTED = re.compile(r"\b(Q[1-4]|first[- ]quarter|second[- ]quarter|third[- ]quarter|"
                      r"fourth[- ]quarter|fiscal)\b.*\b(EPS|earnings|results|revenue|sales)\b",
                      re.I)  # fmt: skip
REPORT_VERBS = re.compile(r"\b(reports?|posts?|beats?|miss(es)?|tops?|reported|delivers?|"
                          r"exceeds?|surpass(es)?|falls? short)\b", re.I)  # fmt: skip


FLASH = re.compile(r"\bEPS\b.*(Est|Estimate|Consensus)", re.I)  # "EPS $2.32 Beats $2.29 Est."


def earnings_dates(data_dir: Path) -> dict[str, list[str]]:
    """When each of the 10 largest holdings reported its quarter, from its headlines: the first
    "reports Q3 EPS..." kind of story about it alone, a report at most every 60 days, as the
    time it came out (New York time)."""
    top10 = [s for s, _ in megacaps(data_dir)[:10]]
    found: dict[str, list[datetime]] = {s: [] for s in top10 if s != "GOOG"}
    for path in sorted((data_dir / MEGACAP_NEWS).glob("*.json.gz")):
        for _, made, headline, symbols in json.loads(gzip.decompress(path.read_bytes())):
            if not headline or not symbols or not REPORTED.search(headline):
                continue
            if not REPORT_VERBS.search(headline) or not FLASH.search(headline):
                continue
            mine = sorted({"GOOGL" if s == "GOOG" else s for s in symbols if s in top10})
            if len(mine) != 1 or len(symbols) > 3:  # about one company, not a roundup
                continue
            at = datetime.fromisoformat(made.replace("Z", "+00:00")).astimezone(ET)
            s = mine[0]
            if not found[s] or (at - found[s][-1]).days > 60:
                found[s].append(at)
    return {s: [t.isoformat() for t in ts] for s, ts in found.items()}  # GOOGL: Alphabet


def reaction_day(reported: datetime) -> date:
    """The first session to trade on a report: the same day before the open, else the next."""
    day = reported.date()
    if reported.time() >= time(9, 30):
        day += timedelta(days=1)
    while not holidays.is_trading_day(day):
        day += timedelta(days=1)
    return day


MEGACAP_FILE = Path("research") / "day-types-megacaps.json"
REACTION = 0.04  # a largest holding 4% or more from its close before the open: a reaction


def _fifths(rows: list[dict], name: str) -> list[dict]:
    have = sorted((r for r in rows if r.get(name) is not None), key=lambda r: r[name])
    if len(have) < 100:
        return []
    groups = [have[k * len(have) // 5 : (k + 1) * len(have) // 5] for k in range(5)]
    return [{"from": round(float(g[0][name]), 4), "to": round(float(g[-1][name]), 4),
             "days": len(g), **{t: round(sum(r["type"] == t for r in g) / len(g), 3)
                                for t in ("trend", "choppy", "quiet")},
             "size": round(float(np.mean([r["size"] for r in g])), 3)}
            for g in groups]  # fmt: skip


def megacap_study(data_dir: Path, log=print) -> dict:
    """What SPY's largest holdings say of the day, on the explore years only (2023-2024): each
    of their facts alone and in the models beside every other fact; the mornings one of the 10
    largest was reacting (to its earnings, mostly); narrow moves against broad ones; and each of
    the 10 largest's own pre-market move against SPY's day."""
    from scipy.stats import spearmanr

    kept = json.loads((data_dir / FILE).read_text())
    rows = kept["rows"]
    megacap_facts(data_dir, rows, log=log)
    out: dict = {"days": len(rows)}
    single = alone(rows)["facts"]
    out["alone"] = {n: f for n, f in single.items() if n.startswith(("mega_", "top10_"))}
    out["tried"] = alone(rows)["tried"]
    out["models"] = {}
    for stage in STAGES:
        names = facts_known(rows, stage)
        without = [n for n in names if not n.startswith(("mega_", "top10_"))]
        found = {}
        for label, these in (("without", without), ("with", names)):
            chances = walk(rows, these, "trend", "linear", 8)
            types = walk(rows, these, "type", "linear", 8)
            got = [(t[0], r["type"] == "quiet") for t, r in zip(types, rows, strict=True)
                   if t is not None]  # fmt: skip
            from sklearn.metrics import roc_auc_score

            guess = walk(rows, these, "size", "linear", 8)
            sizes = np.log(np.array([r["size"] for r in rows]))
            tested = [(g, s) for g, s in zip(guess, sizes, strict=True) if g is not None]
            g, s = np.array(tested).T
            found[label] = {
                "trend_auc": scores(rows, chances)["auc"],
                "quiet_auc": round(float(roc_auc_score([q for _, q in got], [p for p, _ in got])),
                                   3),
                "size_r2": round(float(1 - np.mean((s - g) ** 2)
                                       / np.mean((s - sizes[:FIRST_TEST].mean()) ** 2)), 3),
            }  # fmt: skip
        out["models"][stage] = found
        log(f"  {stage}: {found}")
    # the mornings one of the 10 largest was 4% or more from its close
    top10 = [s for s, _ in megacaps(data_dir)[:10]]
    reacting = [r for r in rows if (r.get("mega_pre_biggest") or 0) >= REACTION]
    calm = [r for r in rows if r.get("mega_pre_biggest") is not None
            and r["mega_pre_biggest"] < REACTION]  # fmt: skip

    def mix(group):
        if not group:
            return {}
        return {"days": len(group),
                **{t: round(sum(r["type"] == t for r in group) / len(group), 3)
                   for t in ("trend", "choppy", "quiet")},
                "size": round(float(np.mean([r["size"] for r in group])), 3)}  # fmt: skip

    out["reaction_mornings"] = {"reacting": mix(reacting), "others": mix(calm),
                                "days": [r["day"] for r in reacting]}  # fmt: skip
    out["earnings"] = {
        "reported_overnight": mix([r for r in rows if r.get("mega_reported_overnight")]),
        "none_overnight": mix([r for r in rows if r.get("mega_reported_overnight") == 0]),
        "report_tonight": mix([r for r in rows if r.get("mega_report_tonight")]),
        "none_tonight": mix([r for r in rows if r.get("mega_report_tonight") == 0]),
        "two_or_more_overnight": mix([r for r in rows
                                      if (r.get("mega_reported_overnight") or 0) >= 2]),
    }  # fmt: skip
    out["fifths"] = {n: _fifths(rows, n) for n in
                     ("mega_pre_size", "mega_pre_spread", "mega_pre_volume_rel",
                      "mega_share_1000", "mega_share_1030", "mega_agree_1030",
                      "top10_vs_rest_1030")}  # fmt: skip
    # each of the 10 largest: its own pre-market move against SPY's day, and its reaction days
    each = {}
    for s in top10:
        had = [(abs(r["pre_moves"][s]), r) for r in rows if s in (r.get("pre_moves") or {})]
        if len(had) < 100:
            continue
        moves = np.array([m for m, _ in had])
        each[s] = {"with_size": round(float(spearmanr(moves, [r["size"] for _, r in had])
                                            .statistic), 3),
                   "with_shape": round(float(spearmanr(moves, [r["shape"] for _, r in had])
                                             .statistic), 3),
                   "reacting": mix([r for m, r in had if m >= REACTION])}  # fmt: skip
    out["each"] = each
    path = data_dir / MEGACAP_FILE
    path.write_text(json.dumps(out, indent=1, default=float))
    return out


# --- the morning forecast: the chances, each trading morning about 9:12, for the app ---
#
# Made from facts the bot can always get (not the ThetaData chain, which ends with its plan,
# nor the stocks' daily candles): the recent days, Cboe's VIX family, the calendar, the news and
# economic releases, the pre-market and markets abroad until 8:55 (Alpaca's free minutes come
# 15 minutes late). The same facts_of builds the training days and the morning, with the same
# cut times. It's information only: nothing trades on it.

LIVE_FACTS = Path("research") / "day-facts-live.json"  # every day's facts, with LIVE_CUTS
MODEL = Path("models") / "day-forecast.pkl"
FORECASTS_DIR = Path("forecasts")
LIVE_FROM = date(2023, 1, 1)
LIVE_EXCLUDED = ("gex", "gex_0dte", "flip_distance", "gex_slope", "put_call_oi", "oi_near_share",
                 "straddle_before", "iv_today", "skew_month", "iv_month", "iv_week_vs_month",
                 "put_call_volume_before", "above_20d", "above_50d", "advancers_before",
                 "highs_less_lows")  # fmt: skip
MORNING_FROM = time(9, 12)


def live_names(rows: list[dict]) -> list[str]:
    return [n for n in facts_known(rows, "before") if n not in LIVE_EXCLUDED]


def keep_live(data_dir: Path, today: date | None = None, log=print) -> str:
    """The evening's part: the new days' facts (with the morning's cut times) added to the
    kept ones, each forecast day's outcome added to its file, and the morning model fitted
    again on every day so far."""
    import pickle

    today = today or datetime.now(ET).date()
    path = data_dir / LIVE_FACTS
    rows = json.loads(path.read_text()) if path.exists() else []
    last_kept = date.fromisoformat(rows[-1]["day"]) if rows else None
    end = today - timedelta(days=1)  # a day's news (by UTC date) is whole the evening after
    start = (last_kept + timedelta(days=1)) if last_kept else LIVE_FROM
    if start <= end:
        warm = start - timedelta(days=60) if last_kept else start
        fresh = [r for r in facts_of(data_dir, warm, end, log=lambda s: None, live_cuts=True)
                 if r["day"] >= str(start)]  # fmt: skip
        rows += fresh
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(rows))
    for r in rows[-30:]:  # what came, beside what was forecast
        f = data_dir / FORECASTS_DIR / f"{r['day']}.json"
        if f.exists():
            made = json.loads(f.read_text())
            if "came" not in made:
                made["came"] = {"type": r["type"], "size": round(r["size"], 3), "up": r["up"]}
                f.write_text(json.dumps(made, indent=1))
    names = live_names(rows)
    model = {"names": names, "trained_through": rows[-1]["day"], "days": len(rows)}
    x = _matrix(rows, names)
    seen = np.isfinite(x).sum(axis=0)
    usable = np.nonzero(seen >= 30)[0]
    targets = {"type": np.array([("quiet", "choppy", "trend").index(r["type"]) for r in rows]),
               "size": np.log(np.array([r["size"] for r in rows])),
               "up": np.array([int(r["up"]) for r in rows])}  # fmt: skip
    for task, y in targets.items():
        cols = _strongest(x, (y == 2) if task == "type" else y, usable, 8)
        fitted = _model("linear", "size" if task == "size" else task).fit(x[:, cols], y)
        model[task] = {"cols": cols.tolist(), "fitted": fitted}
    days, honest = forecasts_live(rows, names)
    model["honest"] = honest
    target = data_dir / MODEL
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(pickle.dumps(model))
    return f"the morning forecast fitted on {len(rows)} days, to {rows[-1]['day']}"


def forecasts_live(rows: list[dict], names: list[str]) -> tuple[list, dict]:
    """How honest the morning forecast's chances have been, walk-forward on the kept days."""
    types = walk(rows, names, "type", "linear", 8)
    honest = {}
    for k, kind in enumerate(("quiet", "choppy", "trend")):
        got = [(t[k], r["type"] == kind) for t, r in zip(types, rows, strict=True)
               if t is not None]  # fmt: skip
        p = np.array([g for g, _ in got])
        y = np.array([c for _, c in got])
        bins = np.clip((p * 5).astype(int), 0, 4)  # fifths: 0-20%, 20-40%...
        honest[kind] = {f"{b * 20}-{b * 20 + 20}%": [int((bins == b).sum()),
                                                    round(float(y[bins == b].mean()), 3)]
                        for b in range(5) if (bins == b).any()}  # fmt: skip
    return types, honest


def morning_data(data_dir: Path, day: date, keys=None, get=None) -> dict:
    """What the morning has fetched itself, never kept as a day's file (a day's files are kept
    whole, in the evening): the pre-market, markets abroad overnight, and the day's news."""
    from spy0dte import news_history

    keys = keys or history.alpaca_keys()
    get = get or history._alpaca_get
    early = _bars(list(EARLY_SYMBOLS), day, EARLY_FROM, LIVE_CUTS["pre"], keys, get)
    before = day - timedelta(days=1)
    while not holidays.is_trading_day(before):
        before -= timedelta(days=1)
    query = {"symbols": ",".join(WORLD_SYMBOLS), "timeframe": "1Min",
             "start": _stamp(before, time(15, 55)), "end": _stamp(day, LIVE_CUTS["pre"]),
             "limit": 10_000, "adjustment": "raw", "feed": "sip"}  # fmt: skip
    world: dict[str, list] = {}
    while True:
        data = _ask(f"{history.ALPACA_URL}?{urllib.parse.urlencode(query)}", keys, get)
        for symbol, rows in (data.get("bars") or {}).items():
            world.setdefault(symbol, []).extend(rows)
        if not data.get("next_page_token"):
            break
        query["page_token"] = data["next_page_token"]
    news = []
    d = before
    while d <= day:
        if d == day or not (data_dir / news_history.FOLDER / f"{d}.jsonl").exists():
            news += list(news_history.stories(d, keys, get))
        d += timedelta(days=1)
    return {"early": early, "world": world, "news": news}


def forecast_morning(data_dir: Path, now: datetime | None = None, morning: dict | None = None,
                     log=print) -> dict | None:  # fmt: skip
    """The day's forecast, kept in forecasts/DAY.json: the chances of a quiet, choppy and trend
    day, of closing above the open, and the day's expected size (against the 14 days before,
    and in SPY's dollars). None if there's no model yet, or it's been made."""
    import pickle

    now = now or datetime.now(ET)
    day = now.date()
    out_path = data_dir / FORECASTS_DIR / f"{day}.json"
    if out_path.exists() or not (data_dir / MODEL).exists():
        return None
    model = pickle.loads((data_dir / MODEL).read_bytes())
    fetch_cboe(data_dir, log=lambda s: None)
    morning = morning if morning is not None else morning_data(data_dir, day)
    rows = facts_of(data_dir, day - timedelta(days=60), day, log=lambda s: None,
                    live_cuts=True, today=(day, morning))  # fmt: skip
    row = rows[-1]
    x = _matrix([row], model["names"])
    found = {}
    for task in ("type", "size", "up"):
        cols = model[task]["cols"]
        fitted = model[task]["fitted"]
        found[task] = (fitted.predict(x[:, cols])[0] if task == "size"
                       else fitted.predict_proba(x[:, cols])[0])  # fmt: skip
    usual = row.get("usual_range")
    size = float(np.exp(found["size"]))
    known = [model["names"][c] for c in model["type"]["cols"]]
    out = {"day": str(day), "made_at": now.isoformat(),
           "chances": {k: round(float(p), 3) for k, p in zip(("quiet", "choppy", "trend"),
                                                            found["type"], strict=True)},
           "up": round(float(found["up"][1]), 3), "size": round(size, 3),
           "usual_range": round(usual, 2) if usual else None,
           "range_dollars": round(size * usual, 2) if usual else None,
           "leans_on": {n: (None if row.get(n) is None else round(float(row[n]), 4))
                        for n in known},
           "missing": [n for n in model["names"] if row.get(n) is None],
           "trained_through": model["trained_through"], "trained_days": model["days"],
           "honest": model["honest"]}  # fmt: skip
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, indent=1))
    log(f"Today's forecast: {out['chances']}, size {size:.2f}")
    return out


# --- the check, once (docs/DAY-TYPES.md, "The check", written before it ran) ---

CHECK_FILE = Path("research") / "day-types-check.json"
FLAG_SHARE = 0.3  # the 30% of days least likely quiet
FLAG_MEMORY = 250  # trading days whose chances set the cutoff
Z_ONE_SIDED = 1.645


def flags(chances: list) -> list:
    """For each day with a chance (of not being quiet), whether it's at or above the 70th
    percentile of the chances given on the `FLAG_MEMORY` days before it (None: no chance, or
    too few days before)."""
    out: list = [None] * len(chances)
    for i, c in enumerate(chances):
        before = [x for x in chances[max(0, i - FLAG_MEMORY) : i] if x is not None]
        if c is not None and len(before) >= 100:
            out[i] = bool(c >= np.quantile(before, 1 - FLAG_SHARE))
    return out


def _cautious(values: np.ndarray) -> float:
    return float(values.mean() - Z_ONE_SIDED * values.std(ddof=1) / len(values) ** 0.5)


def check(data_dir: Path, log=print) -> dict:
    """The check, once: refused if it has been run before."""
    from scipy.stats import mannwhitneyu

    from spy0dte import morning, the_one

    path = data_dir / CHECK_FILE
    if path.exists():
        raise RuntimeError(f"The check has been run (kept in {path}); it is never run again.")
    first, last = the_one.CHECK
    rows = facts_of(data_dir, the_one.EXPLORE[0], last, log=log)
    names = facts_known(rows, "before")
    types = walk(rows, names, "type", "linear", 8)
    not_quiet = [None if t is None else 1 - t[0] for t in types]
    flagged = flags(not_quiet)
    replayable = {str(d) for d in morning.days_in(data_dir, (first, last))}
    replayed = {p.stem: json.loads(p.read_text()) for p in (data_dir / REPLAYED).glob("*.json")}
    everyone = {}
    for p in (data_dir / "morning" / "first").glob("*.json"):
        found = json.loads(p.read_text())
        everyone[found["day"]] = sum(v[2] for v in found["results"]["all"].values())
    days = []
    for r, t, f in zip(rows, types, flagged, strict=True):
        if str(first) <= r["day"] <= str(last) and r["day"] in replayable and t is not None:
            if r["day"] not in replayed or f is None:
                continue
            pnl = sum(v[2] for v in replayed[r["day"]]["results"]["all"].values())
            days.append({"day": r["day"], "type": r["type"], "quiet": round(t[0], 4),
                         "flagged": f, "followers": round(pnl, 2),
                         "everyone": everyone.get(r["day"])})  # fmt: skip
    pnl = np.array([d["followers"] for d in days])
    on = np.array([d["flagged"] for d in days])
    half = len(days) // 2
    halves = [float(pnl[:half][on[:half]].mean()), float(pnl[half:][on[half:]].mean())]
    quiet = np.array([d["type"] == "quiet" for d in days])
    p_quiet = np.array([d["quiet"] for d in days])
    test = mannwhitneyu(p_quiet[quiet], p_quiet[~quiet], alternative="greater")
    trained = np.mean([r["type"] == "quiet" for r in rows if r["day"] < str(first)])
    skill = 1 - np.mean((p_quiet - quiet) ** 2) / np.mean((trained - quiet) ** 2)
    found = {
        "days": len(days), "flagged": int(on.sum()),
        "flagged_quiet_share": round(float(quiet[on].mean()), 3),
        "per_flagged_day": round(float(pnl[on].mean()), 2),
        "cautious": round(_cautious(pnl[on]), 2),
        "per_day_all": round(float(pnl.mean()), 2),
        "against_random": round(float((pnl[on] - pnl.mean()).mean()), 2),
        "against_random_cautious": round(_cautious(pnl[on] - pnl.mean()), 2),
        "halves": [round(h, 2) for h in halves],
        "total_flagged": round(float(pnl[on].sum()), 2), "total_all": round(float(pnl.sum()), 2),
        "green_flagged": round(float((pnl[on] > 0).mean()), 3),
        "quiet_auc": round(float(test.statistic / (quiet.sum() * (~quiet).sum())), 3),
        "quiet_p": float(test.pvalue), "quiet_brier_skill": round(float(skill), 3),
    }  # fmt: skip
    every = [d["everyone"] for d in days if d["everyone"] is not None]
    every_on = [d["everyone"] for d in days if d["everyone"] is not None and d["flagged"]]
    if every and every_on:
        found["everyone_per_flagged_day"] = round(float(np.mean(every_on)), 2)
        found["everyone_per_day_all"] = round(float(np.mean(every)), 2)
    found["passed"] = bool(found["cautious"] > 0 and found["against_random_cautious"] > 0
                           and min(halves) > 0 and found["quiet_p"] < 0.05
                           and found["quiet_brier_skill"] > 0)  # fmt: skip
    kept = {"made": datetime.now(UTC).isoformat(), "first": str(first), "last": str(last),
            "found": found, "days": days}  # fmt: skip
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(kept, indent=1))
    return found


EARNINGS_CHECK_FILE = Path("research") / "day-types-check-earnings.json"
Z_RAISED = 1.96  # the check years' second rule: 97.5% one-sided


def check_earnings(data_dir: Path) -> dict:
    """The second check, once (docs/DAY-TYPES.md, "A second check"): the trend-followers on
    the 10 largest holdings' earnings mornings. Refused if run before."""
    from scipy.stats import fisher_exact

    from spy0dte import morning, the_one

    path = data_dir / EARNINGS_CHECK_FILE
    if path.exists():
        raise RuntimeError(f"The check has been run (kept in {path}); it is never run again.")
    first, last = the_one.CHECK
    mornings = {str(reaction_day(datetime.fromisoformat(m)))
                for reports in earnings_dates(data_dir).values() for m in reports}  # fmt: skip
    replayed = {p.stem: json.loads(p.read_text()) for p in (data_dir / REPLAYED).glob("*.json")}
    replayable = [str(d) for d in morning.days_in(data_dir, (first, last))]
    # each day's type, as the first check named it (facts_of's: against the 14 days before)
    typed = {d["day"]: d["type"] for d in json.loads((data_dir / CHECK_FILE).read_text())["days"]}
    days = [{"day": day, "earnings": day in mornings, "type": typed[day],
             "followers": round(sum(v[2] for v in replayed[day]["results"]["all"].values()), 2)}
            for day in replayable if day in replayed and day in typed]  # fmt: skip
    pnl = np.array([d["followers"] for d in days])
    on = np.array([d["earnings"] for d in days])
    half = len(days) // 2

    def cautious(v):
        return float(v.mean() - Z_RAISED * v.std(ddof=1) / len(v) ** 0.5)

    trend = np.array([d["type"] == "trend" for d in days])
    quiet = np.array([d["type"] == "quiet" for d in days])
    a, b = int(trend[on].sum()), int(trend[~on].sum())
    p = fisher_exact([[a, int(on.sum()) - a], [b, int((~on).sum()) - b]],
                     alternative="greater")[1]  # fmt: skip
    halves = [float(pnl[:half][on[:half]].mean()), float(pnl[half:][on[half:]].mean())]
    found = {
        "days": len(days), "earnings_mornings": int(on.sum()),
        "per_morning": round(float(pnl[on].mean()), 2), "cautious": round(cautious(pnl[on]), 2),
        "per_day_all": round(float(pnl.mean()), 2),
        "against_random": round(float((pnl[on] - pnl.mean()).mean()), 2),
        "against_random_cautious": round(cautious(pnl[on] - pnl.mean()), 2),
        "halves": [round(h, 2) for h in halves], "green": round(float((pnl[on] > 0).mean()), 3),
        "trend_share": round(a / int(on.sum()), 3),
        "trend_share_others": round(b / int((~on).sum()), 3),
        "quiet_share": round(float(quiet[on].mean()), 3),
        "quiet_share_others": round(float(quiet[~on].mean()), 3),
        "trend_p": float(p),
    }  # fmt: skip
    found["passed"] = bool(found["cautious"] > 0 and found["against_random_cautious"] > 0
                           and min(halves) > 0 and p < 0.025)  # fmt: skip
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"made": datetime.now(UTC).isoformat(), "found": found,
                                "days": days}, indent=1))  # fmt: skip
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--since", type=date.fromisoformat, default=date(2022, 11, 1))
    parser.add_argument("--until", type=date.fromisoformat, default=None)
    parser.add_argument("--replay", action="store_true", help="the trend-followers, 2023-2024")
    parser.add_argument("--check", action="store_true", help="the check, once (2025-2026)")
    parser.add_argument("--check-earnings", action="store_true", help="the second check, once")
    parser.add_argument("--morning", action="store_true", help="today's forecast, for the app")
    parser.add_argument("--keep", action="store_true", help="the evening's part: refit it")
    args = parser.parse_args()
    log = lambda s: print(s, flush=True)  # noqa: E731
    if args.fetch:
        until = args.until or datetime.now(ET).date() - timedelta(days=1)
        fetch_cboe(args.data, log=log)
        log(f"{fetch_early(args.data, args.since, until, log=log)} days of pre-market kept.")
        log(f"{fetch_world(args.data, args.since, until, log=log)} days of overnight kept.")
        log(f"{fetch_breadth(args.data, args.since, until, log=log)} days of breadth kept.")
        return
    from spy0dte import the_one

    if args.check:
        log(json.dumps(check(args.data, log=log), indent=1))
        return
    if args.check_earnings:
        log(json.dumps(check_earnings(args.data), indent=1))
        return
    if args.morning:
        made = forecast_morning(args.data, log=log)
        if made is None:
            log("No morning forecast: made already, or no model yet (the evening run fits it).")
        return
    if args.keep:
        log(keep_live(args.data, log=log))
        return
    first, last = the_one.EXPLORE
    if args.replay:
        log(f"{replay(args.data, first, last, log=log)} days replayed.")
        return
    rows = facts_of(args.data, first, last, log=log)
    replayed = {p.stem: json.loads(p.read_text()) for p in (args.data / REPLAYED).glob("*.json")}
    judged = judge(rows, log=log, replayed=replayed)
    days, honest = forecasts(rows)
    judged["forecasts_honest"] = honest
    (args.data / FORECASTS).write_text(json.dumps(days, indent=1))
    path = args.data / FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"made": datetime.now(UTC).isoformat(), "first": str(first),
                                "last": str(last), "judged": judged, "rows": rows},
                               indent=1, default=str))  # fmt: skip
    log(f"Kept in {path}.")


if __name__ == "__main__":
    main()
