"""A stock's own news (docs/STOCK-NEWS.md, its plan written first; 2026-11-15, the owner: "see if
we can trade certain tickers based on news, still trading options ... we're more focused on the
ticker's individual news that affects them").

When a company has news of its own and its stock jolts, does buying its options the jolt's way
(`follow`) or against it (`fade`) make money at the real bid and ask, after fees?

- The stocks (`universe`): each day, from the 20 sessions before it only, listed stocks
  (in_play.stock) closing at least $10 on average volume of at least 1,000,000 shares; a stock's
  typical move is its 14-day average true range (ATR).
- Its own news: a story on Alpaca's feed tagged with that one stock, known 5 minutes after it's
  published (news_history.DELAY). Each stock's first moment of the day (`moments`): overnight (a
  story from the close before to 9:25 AM, decided at 9:35) or in the session (9:30 AM to 2:50 PM,
  decided at the first whole minute 5 minutes after it). A jolt: a move of at least a quarter of
  the ATR in the session, or half of it overnight (`JOLT`). The kind of news from its headline
  (`KINDS`, words fixed before looking).
- The trade (`trade`): the option nearest the money in the nearest expiration after the day
  (within 45 days), $1,000 of it, no trade if its spread is over 10% of its midpoint; bought at the
  worse ask of the decision minute's quote and the next one's, sold at the worse bid of the two;
  the stop R (the jolt's size) away in the stock, the target 2R or none (`EXITS`), out at 3:55 PM.
  64 versions (`versions`).

Judged by day as real_prices.py judges a strategy, at the bar for 64 (`TRIED`), both halves up and
30 trades at least. Explored on 2023-2024 (`explore`); the finalists checked once on 2025-01-01 to
2026-11-04 (`check`, refused once run, never looking at those days if there are none); a version
that passes goes to 2020-2022 once (`holdout`). It only measures: nothing here trades.

The data, 2020 to 2026-11-13 (`fetch`): every story (data/history/news-stocks/), every listed
stock's daily candles and the minutes of every stock with news (data/history/alpaca/news-stocks/,
Alpaca's), and ThetaData's option quotes by the minute for each (data/thetadata/stocks/): the
stocks that jolted first, then the rest (`--rest`), the exploring years first, since ThetaData's
subscription ends about 2026-12-10 and bought data can't be fetched again.

    uv run python -m spy0dte.stock_news --fetch     # the downloads, the exploring years first
    uv run python -m spy0dte.stock_news --explore
    uv run python -m spy0dte.stock_news --check     # once

The second round (2026-11-16, written first): the same trades in $10,000 of the stock's shares
(`share_trade`), and the option trades of only the 50 stocks with the most dollars traded
(`biggest`); 80 versions, judged at the bar for 144 (`MORE_TRIED`), explored and checked once the
same way (`--more-explore`, `--more-check`).
"""

from __future__ import annotations

import argparse
import bisect
import csv
import gzip
import json
import math
import re
import statistics
import urllib.parse
import warnings
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from io import StringIO
from pathlib import Path

import numpy as np

from spy0dte import history, holidays, in_play
from spy0dte.models import ET

METHOD = 1  # raise when what's tested or how it's priced changes
FOLDER = Path("research") / "stock-news"
EXPLORE_FILE = FOLDER / "explore.json"
CHECK_FILE = FOLDER / "check.json"
HOLDOUT_FILE = FOLDER / "holdout.json"
NEWS = Path(history.HISTORY_DIR) / "news-stocks"
STOCKS = Path(history.HISTORY_DIR) / history.ALPACA / "news-stocks"
DAILY_FILE = STOCKS / "daily.npz"
OPTIONS = Path("thetadata") / "stocks"
EXPIRATIONS_FILE = OPTIONS / "expirations.json"

FIRST, LAST = date(2020, 1, 1), date(2026, 11, 13)
DAILY_FROM = date(2019, 11, 1)  # 20 sessions before FIRST, and more
EXPLORE = (date(2023, 1, 1), date(2024, 12, 31))
CHECK = (date(2025, 1, 1), date(2026, 11, 4))
HOLDOUT = (date(2020, 1, 1), date(2022, 12, 31))
AFTER = (date(2026, 11, 5), LAST)
FETCH_ORDER = (EXPLORE, CHECK, AFTER, HOLDOUT)
MOST_MISSING = 0.02  # of a stretch's sessions without their data: the check waits for the rest

NEWS_URL = "https://data.alpaca.markets/v1beta1/news"
KEPT = ("id", "created_at", "updated_at", "headline", "summary", "source", "symbols")
DELAY = timedelta(minutes=5)  # news_history.DELAY: a story is known this long after it's out

MIN_PRICE = 10.0
MIN_VOLUME = 1_000_000
SESSIONS = 20
ATR_DAYS = 14

OPEN = time(9, 30)
OVERNIGHT_UNTIL = time(9, 25)
SESSION_UNTIL = time(14, 50)
OVERNIGHT_DECIDED = 5  # minutes after 9:30: decided at 9:35 from the first five candles
OUT_AT = 385  # minutes after 9:30: 3:55 PM
MINUTES = 391  # quotes 9:30 to 4 PM, a minute apart
JOLT = {"overnight": 0.5, "session": 0.25}  # of the ATR

KINDS = (
    ("earnings", ("eps", "earnings", "revenue", "sales $", "quarterly results")),
    ("guidance", ("guidance", "outlook", "sees fy", "sees q", "raises fy", "lowers fy")),
    (
        "rating",
        ("upgrade", "downgrade", "initiates coverage", "price target", "maintains", "reiterates"),
    ),  # fmt: skip
    ("health", ("fda", "phase 1", "phase 2", "phase 3", "trial", "clinical")),
    ("deal", ("acquire", "acquisition", "merger", "to buy", "buyout", "takeover")),
    ("offering", ("offering", "private placement", "shelf")),
)
OTHER = "other"
KIND_NAMES = tuple(k for k, _ in KINDS) + (OTHER,)

RULES = ("follow", "fade")
MOMENTS = ("overnight", "session")
NEWS_KINDS = ("all",) + KIND_NAMES
EXITS = {"held": None, "2:1": 2.0}  # the target in R
BUDGET = 1000.0  # dollars of option a trade
MAX_CONTRACT = 2000.0  # dollars: no trade if one contract costs more
MAX_SPREAD = 0.10  # of the midpoint
MAX_DAYS_OUT = 45
STRIKES_BEYOND = 3  # strikes kept beyond the day's low and high, each side
MIN_TRADES = 30
THETA_WORKERS = 2  # the Value plan's requests at once
NO_DATA = 472  # ThetaData's answer for nothing there


def versions() -> list[tuple[str, str, str, str]]:
    return [(r, m, k, e) for r in RULES for m in MOMENTS for k in NEWS_KINDS for e in EXITS]


TRIED = len(versions())  # 64


def name_of(v: tuple[str, str, str, str]) -> str:
    rule, moment, kind, exit_name = v
    return f"{rule} {moment} {kind} {exit_name}"


def kind_of(headline: str) -> str:
    text = headline.lower()
    for kind, words in KINDS:
        if any(re.search(r"(?<![a-z0-9])" + re.escape(w), text) for w in words):
            return kind
    return OTHER


# --- the news ---


def _news_path(data_dir: Path, day: date) -> Path:
    return data_dir / NEWS / f"{day}.jsonl.gz"


def fetch_news_day(data_dir: Path, day: date, keys, get=None, wait=None) -> int:
    """Every story published on `day` (by UTC date), kept. Returns how many."""
    import time as clock

    get, wait = get or history._alpaca_get, wait or clock.sleep
    query = {"start": f"{day}T00:00:00Z", "end": f"{day + timedelta(days=1)}T00:00:00Z",
             "limit": 50, "sort": "asc", "include_content": "false"}  # fmt: skip
    found = []
    while True:
        url = f"{NEWS_URL}?{urllib.parse.urlencode(query)}"
        data = in_play._get_retrying(url, keys, get, wait)
        found += [{k: s.get(k) for k in KEPT} for s in data.get("news") or []]
        token = data.get("next_page_token")
        if not token:
            break
        query["page_token"] = token
    path = _news_path(data_dir, day)
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_suffix(".tmp")
    with gzip.open(scratch, "wt") as f:
        for s in found:
            f.write(json.dumps(s) + "\n")
    scratch.replace(path)
    return len(found)


def load_news(data_dir: Path, day: date) -> list[dict] | None:
    path = _news_path(data_dir, day)
    if not path.exists():
        return None
    with gzip.open(path, "rt") as f:
        return [json.loads(line) for line in f if line.strip()]


def fetch_news(data_dir: Path, days: list[date], keys=None, get=None, log=print,
               workers: int = 3) -> int:  # fmt: skip
    keys = in_play._keys(keys)
    todo = [d for d in days if not _news_path(data_dir, d).exists()]
    if not todo:
        return 0
    with ThreadPoolExecutor(workers) as pool:
        for n, _ in enumerate(pool.map(lambda d: fetch_news_day(data_dir, d, keys, get), todo), 1):
            if n % 50 == 0 or n == len(todo):
                log(f"News: {n} of {len(todo)} days.")
    return len(todo)


def _calendar(first: date, last: date) -> list[date]:
    return [first + timedelta(days=k) for k in range((last - first).days + 1)]


def _sessions(first: date, last: date) -> list[date]:
    return [d for d in _calendar(first, last)
            if holidays.is_trading_day(d) and not history.early_close(d)]  # fmt: skip


def _news_days(day: date) -> list[date]:
    """The UTC dates that hold `day`'s stories, from the close before."""
    return _calendar(holidays.previous_trading_day(day), day)


# --- the stocks ---


def fetch_daily(data_dir: Path, keys=None, get=None, log=print) -> in_play.Daily:
    """Every listed stock's daily candles, DAILY_FROM to LAST, as traded (in_play.py's)."""
    keys = in_play._keys(keys)
    if not (data_dir / in_play.ASSETS).exists():
        in_play.fetch_assets(data_dir, keys, get)
    symbols = in_play.symbols_of(data_dir)
    rows: dict[str, dict[date, list[float]]] = {}
    start, end = in_play._at(DAILY_FROM, time(0)), in_play._at(LAST, time(23, 59))
    for k in range(0, len(symbols), in_play.DAILY_BATCH):
        query = in_play._query(symbols[k : k + in_play.DAILY_BATCH], "1Day", start, end)
        for page in in_play.bars_pages(query, keys, get):
            for symbol, bars in page.items():
                mine = rows.setdefault(symbol, {})
                for b in bars:
                    mine[in_play._day_of(b)] = [b["o"], b["h"], b["l"], b["c"], b["v"]]
        if (k // in_play.DAILY_BATCH) % 10 == 9 or k + in_play.DAILY_BATCH >= len(symbols):
            done = min(k + in_play.DAILY_BATCH, len(symbols))
            log(f"Daily candles: {done} of {len(symbols)} stocks.")
    daily = in_play._assemble(rows)
    in_play.save_daily(data_dir / DAILY_FILE, daily)
    return daily


def load_daily(data_dir: Path) -> in_play.Daily | None:
    path = data_dir / DAILY_FILE
    if not path.exists():
        return None
    with np.load(path) as f:
        days = [date.fromisoformat(str(d)) for d in f["days"]]
        return in_play.Daily([str(s) for s in f["symbols"]], days, f["open"], f["high"],
                             f["low"], f["close"], f["volume"])  # fmt: skip


@dataclass(frozen=True)
class Stock:
    close: float  # the session before's
    atr: float


def universe(daily: in_play.Daily, day: date) -> dict[str, Stock]:
    """The stocks traded on `day`, from the sessions before it only."""
    j = bisect.bisect_left(daily.days, day)
    if j < SESSIONS + 1:
        return {}
    close, volume = daily.close[:, j - SESSIONS : j], daily.volume[:, j - SESSIONS : j]
    high, low = daily.high[:, j - ATR_DAYS : j], daily.low[:, j - ATR_DAYS : j]
    before = daily.close[:, j - ATR_DAYS - 1 : j - 1]
    with np.errstate(invalid="ignore"):
        true_range = np.fmax(high - low, np.fmax(np.abs(high - before), np.abs(low - before)))
        atr = true_range.mean(axis=1)
        ok = (~np.isnan(close).any(axis=1) & (volume.mean(axis=1) >= MIN_VOLUME)
              & (close[:, -1] >= MIN_PRICE) & (atr > 0))  # fmt: skip
    return {daily.symbols[i]: Stock(float(close[i, -1]), float(atr[i])) for i in np.flatnonzero(ok)}


@dataclass(frozen=True)
class Moment:
    symbol: str
    moment: str  # overnight or session
    published: datetime  # New York time
    kind: str
    headline: str
    story: int | str | None

    def decided(self) -> int:
        """Minutes after 9:30 of the decision: candles ended by then are known."""
        if self.moment == "overnight":
            return OVERNIGHT_DECIDED
        usable = self.published + DELAY
        whole = usable.replace(second=0, microsecond=0)
        if whole < usable:
            whole += timedelta(minutes=1)
        return (whole.hour * 60 + whole.minute) - (OPEN.hour * 60 + OPEN.minute)


def _published(story: dict) -> datetime:
    return datetime.fromisoformat(story["created_at"].replace("Z", "+00:00")).astimezone(ET)


def moments(day: date, stocks: dict[str, Stock], stories: list[dict]) -> list[Moment]:
    """Each stock's first moment of `day`: an overnight one if it had one, else its first in the
    session."""
    before = holidays.previous_trading_day(day)
    since = datetime.combine(before, time(13) if history.early_close(before) else time(16), ET)
    overnight_until = datetime.combine(day, OVERNIGHT_UNTIL, ET)
    session_from = datetime.combine(day, OPEN, ET)
    session_until = datetime.combine(day, SESSION_UNTIL, ET)
    first: dict[str, Moment] = {}
    for story in stories:
        symbols = story.get("symbols") or []
        if len(symbols) != 1 or symbols[0] not in stocks:
            continue
        try:
            at = _published(story)
        except (KeyError, ValueError, AttributeError):
            continue
        if since <= at <= overnight_until:
            moment = "overnight"
        elif session_from <= at <= session_until:
            moment = "session"
        else:
            continue
        headline = story.get("headline") or ""
        found = Moment(symbols[0], moment, at, kind_of(headline), headline, story.get("id"))
        held = first.get(found.symbol)
        if held is None or (held.moment, held.published) > (found.moment, found.published):
            first[found.symbol] = found  # "overnight" sorts before "session"
    return sorted(first.values(), key=lambda m: (m.published, m.symbol))


def _minutes_path(data_dir: Path, day: date) -> Path:
    return data_dir / STOCKS / "minutes" / f"{day}.csv.gz"


def _last_close(candles: list, upto: int) -> float | None:
    for k in range(min(upto, len(candles) - 1), -1, -1):
        if candles[k] is not None:
            return candles[k][3]
    return None


@dataclass(frozen=True)
class Jolt:
    moment: Moment
    decided: int  # minutes after 9:30
    at_news: float  # the stock's price when the story came out
    price: float  # at the decision
    atr: float

    @property
    def move(self) -> float:
        return self.price - self.at_news

    @property
    def size(self) -> float:
        return abs(self.move) / self.atr


def jolt_of(m: Moment, stock: Stock, candles: list) -> Jolt | None:
    """The move by the decision, whether or not it's a jolt; None without the prices."""
    decided = m.decided()
    price = _last_close(candles, decided - 1)
    if m.moment == "overnight":
        at_news = stock.close
    else:
        minutes = (m.published - datetime.combine(m.published.date(), OPEN, ET)).total_seconds()
        ended = int(minutes // 60) - 1  # the last candle ended by the story's time
        if ended >= 0:
            at_news = _last_close(candles, ended)
        else:
            at_news = next((c[0] for c in candles if c is not None), None)
    if price is None or at_news is None:
        return None
    return Jolt(m, decided, at_news, price, stock.atr)


def is_jolt(j: Jolt) -> bool:
    return j.move != 0 and j.size >= JOLT[j.moment.moment]


def fetch_minutes(data_dir: Path, day: date, symbols: list[str], keys=None, get=None) -> None:
    in_play.fetch_minutes(data_dir, day, sorted(set(symbols)), keys, get,
                          path=_minutes_path(data_dir, day))  # fmt: skip


def load_minutes(data_dir: Path, day: date) -> dict[str, list] | None:
    return in_play.load_minutes(data_dir, day, path=_minutes_path(data_dir, day))


# --- the options ---


def _theta_get(path: str, params: dict) -> str:
    from spy0dte import thetadata

    return thetadata._get(path, params)


def _theta_text(get: Callable, path: str, params: dict) -> str:
    import urllib.error

    try:
        return get(path, params)
    except urllib.error.HTTPError as e:
        if e.code == NO_DATA or e.code == 404:
            return ""
        raise


def expirations_of(data_dir: Path, symbols: list[str], get: Callable = _theta_get) -> dict:
    """Each stock's option expirations, as ThetaData lists them (kept, asked once a stock)."""
    path = data_dir / EXPIRATIONS_FILE
    try:
        kept = json.loads(path.read_text())
    except (OSError, ValueError):
        kept = {}
    missing = [s for s in symbols if s not in kept]
    for symbol in missing:
        text = _theta_text(get, "/v3/option/list/expirations", {"symbol": symbol, "format": "csv"})
        found = []
        for row in csv.DictReader(StringIO(text)):
            try:
                found.append(str(date.fromisoformat(row["expiration"].strip().strip('"'))))
            except (KeyError, AttributeError, ValueError):
                continue
        kept[symbol] = sorted(found)
    if missing:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(kept))
    return kept


def expiration_for(listed: list[str], day: date) -> date | None:
    """The nearest expiration after `day` (never one expiring that day), within 45 days."""
    for text in listed:
        expires = date.fromisoformat(text)
        if expires > day:
            return expires if (expires - day).days <= MAX_DAYS_OUT else None
    return None


def _cents(value: str) -> int:
    return round(float(value) * 100)


Quotes = tuple[np.ndarray, np.ndarray]  # bid, ask by the minute


def option_quotes(symbol: str, day: date, expires: date, low: float, high: float,
                  get: Callable = _theta_get) -> dict[str, Quotes]:  # fmt: skip
    """`symbol`'s options of `expires` by the minute on `day` (9:30 to 4 PM), the strikes from
    STRIKES_BEYOND below the day's low to as many above its high: {option: (bid, ask)}, cents,
    -1 where not quoted."""
    from spy0dte.thetadata import symbol_of

    text = _theta_text(get, "/v3/option/history/quote", {
        "symbol": symbol, "expiration": f"{expires:%Y%m%d}", "strike": "*", "right": "both",
        "date": f"{day:%Y%m%d}", "interval": "1m", "format": "csv"})  # fmt: skip
    rows: dict[str, list] = {}
    strikes: set[float] = set()
    for row in csv.DictReader(StringIO(text)):
        try:
            strike = float(row["strike"])
            stamp = datetime.fromisoformat(row["timestamp"].strip('"'))
            k = (stamp.hour * 60 + stamp.minute) - (OPEN.hour * 60 + OPEN.minute)
            if not 0 <= k < MINUTES:
                continue
            option = symbol_of(row["symbol"].strip('"'), row["expiration"].strip('"'),
                               row["right"].strip('"'), row["strike"])  # fmt: skip
            bid, ask = _cents(row["bid"]), _cents(row["ask"])
        except (KeyError, TypeError, ValueError):
            continue
        strikes.add(strike)
        rows.setdefault(option, []).append((k, bid, ask, strike))
    ordered = sorted(strikes)
    lo = bisect.bisect_left(ordered, low)
    hi = bisect.bisect_right(ordered, high)
    keep = set(ordered[max(0, lo - STRIKES_BEYOND) : hi + STRIKES_BEYOND])
    found = {}
    for option, quotes in rows.items():
        if quotes[0][3] not in keep:
            continue
        bid = np.full(MINUTES, -1, dtype=np.int32)
        ask = np.full(MINUTES, -1, dtype=np.int32)
        for k, b, a, _ in quotes:
            if a > 0:  # an ask of zero: not quoted (ThetaData's 9:30 rows, before any quote)
                bid[k], ask[k] = max(b, 0), a
        found[option] = (bid, ask)
    return found


def _options_path(data_dir: Path, day: date) -> Path:
    return data_dir / OPTIONS / f"{day}.npz"


def load_options(data_dir: Path, day: date) -> tuple[set[str], dict] | None:
    """(the stocks asked for, {option: (bid, ask)}) of `day`, or None if not fetched."""
    path = _options_path(data_dir, day)
    if not path.exists():
        return None
    with np.load(path) as f:
        asked = {str(s) for s in f["asked"]}
        options = [str(s) for s in f["options"]]
        bid, ask = f["bid"], f["ask"]
    return asked, {o: (bid[k], ask[k]) for k, o in enumerate(options)}


def _save_options(data_dir: Path, day: date, asked: set[str], quotes: dict) -> None:
    path = _options_path(data_dir, day)
    path.parent.mkdir(parents=True, exist_ok=True)
    options = sorted(quotes)
    empty = np.zeros((0, MINUTES), dtype=np.int32)
    bid = np.stack([quotes[o][0] for o in options]) if options else empty
    ask = np.stack([quotes[o][1] for o in options]) if options else empty
    scratch = path.with_name(path.stem + ".tmp.npz")
    np.savez_compressed(scratch, asked=np.array(sorted(asked)), options=np.array(options),
                        bid=bid, ask=ask)  # fmt: skip
    scratch.replace(path)


def fetch_options(data_dir: Path, day: date, wanted: list[str], minutes: dict,
                  get: Callable = _theta_get, workers: int = THETA_WORKERS) -> int:  # fmt: skip
    """The option quotes of the `wanted` stocks on `day`, added to what's kept. Returns how
    many stocks were asked."""
    kept = load_options(data_dir, day)
    asked, quotes = kept if kept else (set(), {})
    todo = [s for s in sorted(set(wanted)) if s not in asked and minutes.get(s)]
    if not todo:
        if kept is None:  # kept even with nothing to ask: the day's been fetched
            _save_options(data_dir, day, asked, quotes)
        return 0
    listed = expirations_of(data_dir, todo, get)

    def one(symbol: str) -> dict:
        expires = expiration_for(listed.get(symbol, []), day)
        candles = [c for c in minutes[symbol] if c is not None]
        if expires is None or not candles:
            return {}
        low, high = min(c[2] for c in candles), max(c[1] for c in candles)
        return option_quotes(symbol, day, expires, low, high, get)

    with ThreadPoolExecutor(workers) as pool:
        for symbol, found in zip(todo, pool.map(one, todo), strict=True):
            asked.add(symbol)
            quotes.update(found)
    _save_options(data_dir, day, asked, quotes)
    return len(todo)


# --- a day's downloads ---


def day_moments(data_dir: Path, daily: in_play.Daily, day: date) -> list[Moment] | None:
    stories = []
    for d in _news_days(day):
        found = load_news(data_dir, d)
        if found is None:
            return None
        stories += found
    return moments(day, universe(daily, day), stories)


def fetch_day(data_dir: Path, daily: in_play.Daily, day: date, keys, rest: bool = False,
              alpaca_get=None, theta_get: Callable = _theta_get) -> str:  # fmt: skip
    """One session's downloads: its news, its moments' minutes, and the option quotes of the
    stocks that jolted (or, with `rest`, of the others)."""
    fetch_news(data_dir, _news_days(day), keys, alpaca_get, log=lambda _: None)
    found = day_moments(data_dir, daily, day)
    if not found:
        return f"{day}: no moments"
    if not _minutes_path(data_dir, day).exists():
        fetch_minutes(data_dir, day, [m.symbol for m in found], keys, alpaca_get)
    minutes = load_minutes(data_dir, day) or {}
    stocks = universe(daily, day)
    jolted = []
    for m in found:
        j = jolt_of(m, stocks[m.symbol], minutes.get(m.symbol) or [])
        if j is not None and is_jolt(j):
            jolted.append(m.symbol)
    wanted = [m.symbol for m in found if m.symbol not in jolted] if rest else jolted
    asked = fetch_options(data_dir, day, wanted, minutes, theta_get)
    return f"{day}: {len(found)} moments, {len(jolted)} jolts, options of {asked} stocks asked"


def fetch(data_dir: Path, rest: bool = False, keys=None, log=print) -> None:
    keys = in_play._keys(keys)
    daily = load_daily(data_dir)
    if daily is None or daily.days[-1] < LAST - timedelta(days=7):
        daily = fetch_daily(data_dir, keys, log=log)
    for first, last in FETCH_ORDER:
        for day in _sessions(first, last):
            try:
                log(fetch_day(data_dir, daily, day, keys, rest))
            except Exception as e:  # one bad day mustn't stop the rest  # noqa: BLE001
                log(f"{day}: {type(e).__name__}: {e}")


# --- the trades ---


def _quoted(quotes: tuple[np.ndarray, np.ndarray], k: int) -> tuple[int, int] | None:
    bid, ask = quotes
    if 0 <= k < MINUTES and ask[k] > 0:
        return int(bid[k]), int(ask[k])
    return None


def _sold_at(quotes: tuple[np.ndarray, np.ndarray], k: int) -> float:
    """Dollars: the worse bid of the exit minute's quote and the next one's; no quote then, the
    first after; none by 4 PM, nothing."""
    for at in range(k, MINUTES):
        first = _quoted(quotes, at)
        if first is None:
            continue
        after = _quoted(quotes, at + 1)
        return min(first[0], after[0] if after else first[0]) / 100
    return 0.0


def pick_option(quotes: dict, symbol: str, price: float, call: bool) -> str | None:
    right = "C" if call else "P"
    found = []
    for option in quotes:
        root = option[:-15]
        if root == symbol and option[-9] == right:
            found.append((abs(int(option[-8:]) / 1000 - price), int(option[-8:]), option))
    return min(found)[2] if found else None


def _exit_minute(j: Jolt, way: int, target_r: float | None, minutes: list) -> tuple[int, str]:
    """When a trade `way` from the decision goes out: the minute after the candle that reached
    its stop (R, the jolt's size, back through the price at the decision) or its target, the stop
    first within a candle; else 3:55 PM."""
    risk = abs(j.move)
    stop = j.price - way * risk
    target = None if target_r is None else j.price + way * target_r * risk
    for k in range(j.decided, OUT_AT):
        c = minutes[k] if k < len(minutes) else None
        if c is None:
            continue
        _, high, low, _ = c
        if (way > 0 and low <= stop) or (way < 0 and high >= stop):
            return k + 1, "stop"
        if target is not None and ((way > 0 and high >= target) or (way < 0 and low <= target)):
            return k + 1, "target"
    return OUT_AT, "3:55"


def trade(j: Jolt, rule: str, target_r: float | None, minutes: list, quotes: dict) -> dict | None:
    """One trade by the plan, or None if the option wasn't there to trade."""
    from spy0dte.the_one import fee

    way = (1 if j.move > 0 else -1) * (1 if rule == "follow" else -1)
    option = pick_option(quotes, j.moment.symbol, j.price, way > 0)
    if option is None:
        return None
    mine = quotes[option]
    at = _quoted(mine, j.decided)
    if at is None or at[0] <= 0:
        return None
    bid, ask = at
    if (ask - bid) / ((ask + bid) / 2) > MAX_SPREAD or ask > MAX_CONTRACT:  # cents a share are
        # dollars a contract
        return None
    after = _quoted(mine, j.decided + 1)
    paid = max(ask, after[1] if after else ask) / 100
    contracts = max(1, math.floor(BUDGET / (paid * 100)))
    out, how = _exit_minute(j, way, target_r, minutes)
    sold = _sold_at(mine, out)
    fees = fee(True, False, contracts) + fee(False, True, contracts)
    pnl = (sold - paid) * 100 * contracts - fees
    return {"symbol": j.moment.symbol, "option": option, "contracts": contracts, "paid": paid,
            "sold": sold, "out": out, "how": how, "pnl": round(pnl, 2),
            "back": round((sold - paid) / paid, 4)}  # fmt: skip


def day_trades(data_dir: Path, daily: in_play.Daily, day: date) -> dict | None:
    """Every version's trades of `day`, and its moments described; None without the data."""
    found = day_moments(data_dir, daily, day)
    minutes = load_minutes(data_dir, day)
    kept = load_options(data_dir, day)
    if found == []:
        return {"day": str(day), "moments": [], "trades": []}
    if found is None or minutes is None or kept is None:
        return None
    asked, quotes = kept
    stocks = universe(daily, day)
    described, trades = [], []
    for m in found:
        candles = minutes.get(m.symbol) or []
        j = jolt_of(m, stocks[m.symbol], candles)
        if j is None:
            continue
        row = {"symbol": m.symbol, "moment": m.moment, "kind": m.kind, "size": round(j.size, 3),
               "jolt": is_jolt(j), "after": _after(j, candles)}  # fmt: skip
        described.append(row)
        if not row["jolt"]:
            continue
        if m.symbol not in asked:
            row["missing"] = True
            continue
        for rule in RULES:
            for exit_name, target_r in EXITS.items():
                done = trade(j, rule, target_r, candles, quotes)
                if done is None:
                    row["skipped"] = True
                    continue
                trades.append({"rule": rule, "moment": m.moment, "kind": m.kind,
                               "exit": exit_name} | done)  # fmt: skip
    return {"day": str(day), "moments": described, "trades": trades}


def _after(j: Jolt, candles: list) -> dict:
    """The stock's move the jolt's way after the decision, in ATRs: 30 and 60 minutes on, and at
    the close."""
    way = 1 if j.move > 0 else -1
    found = {}
    for label, k in (("30m", j.decided + 29), ("60m", j.decided + 59), ("close", MINUTES - 2)):
        price = _last_close(candles, min(k, MINUTES - 2))
        found[label] = None if price is None else round(way * (price - j.price) / j.atr, 3)
    return found


# --- judged ---


def _halves(values: list[float]) -> list[float | None]:
    half = len(values) // 2
    return [round(statistics.fmean(p), 2) if p else None for p in (values[:half], values[half:])]


def _matches(t: dict, v: tuple[str, str, str, str]) -> bool:
    rule, moment, kind, exit_name = v
    return (t["rule"], t["moment"], t["exit"]) == (rule, moment, exit_name) and kind in (
        "all",
        t["kind"],
    )


def judge(days: list[dict], tried: int, names: list[str] | None = None,
          chosen: list[tuple[str | None, tuple]] | None = None) -> dict:  # fmt: skip
    """Each version (`chosen`: (family, version); the first round's, with no family, unless
    given) judged by day at the bar for `tried`."""
    from spy0dte.reward_risk import _judged

    rows = []
    for family, v in chosen if chosen is not None else [(None, v) for v in versions()]:
        name = name_of(v) if family is None else f"{family} {name_of(v)}"
        if names is not None and name not in names:
            continue
        per_day, mine = [], []
        for d in days:
            today = [t["pnl"] for t in d["trades"]
                     if t.get("family") == family and _matches(t, v)]  # fmt: skip
            per_day.append(sum(today))
            mine += today
        row = {"name": name} | _judged(per_day, tried)
        row["halves"] = _halves(per_day)
        up = all(h is not None and h > 0 for h in row["halves"])
        row["makes money"] = bool(row["verdict"] == "helps" and up and len(mine) >= MIN_TRADES)
        row |= {"trades": len(mine), "net": round(sum(mine), 2),
                "per_trade": round(statistics.fmean(mine), 2) if mine else None,
                "won": round(sum(p > 0 for p in mine) / len(mine), 3) if mine else None,
                }  # fmt: skip
        rows.append(row)
    rows.sort(key=lambda r: -r["net"])
    return {"days": len(days), "tried": tried, "versions": rows,
            "finalists": [r["name"] for r in rows if r["makes money"]]}  # fmt: skip


def describe(days: list[dict]) -> dict:
    """By moment and kind of news: how many, how often a jolt carried on, and how the trades
    went."""
    found = {}
    for moment in MOMENTS:
        for kind in NEWS_KINDS:
            rows = [m for d in days for m in d["moments"]
                    if m["moment"] == moment and kind in ("all", m["kind"])]  # fmt: skip
            jolts = [m for m in rows if m["jolt"]]
            part = {"moments": len(rows), "jolts": len(jolts),
                    "missing": sum(bool(m.get("missing")) for m in jolts),
                    "skipped": sum(bool(m.get("skipped")) for m in jolts)}  # fmt: skip
            for label in ("30m", "60m", "close"):
                after = [m["after"][label] for m in jolts if m["after"][label] is not None]
                part[f"carried_{label}"] = (round(sum(a > 0 for a in after) / len(after), 3)
                                            if after else None)  # fmt: skip
                part[f"move_{label}"] = round(statistics.fmean(after), 3) if after else None
            held = [t for d in days for t in d["trades"] if t["moment"] == moment
                    and kind in ("all", t["kind"]) and t["exit"] == "held"]  # fmt: skip
            for rule in RULES:
                mine = [t["back"] for t in held if t["rule"] == rule]
                part[f"{rule}_back"] = round(statistics.fmean(mine), 4) if mine else None
            found[f"{moment} {kind}"] = part
    return found


def _days(data_dir: Path, first: date, last: date, log=print,
          of: Callable | None = None) -> tuple[list[dict], list[str]]:  # fmt: skip
    """Each session's trades (`of`: the first round's day_trades unless given), and the sessions
    without their data."""
    daily = load_daily(data_dir)
    if daily is None:
        raise SystemExit("No daily candles yet: run --fetch first.")
    found, missing = [], []
    for day in _sessions(first, last):
        d = (of or day_trades)(data_dir, daily, day)
        if d is None:
            missing.append(str(day))
        else:
            found.append(d)
    if missing:
        log(f"{len(missing)} sessions without their data, left out.")
    return found, missing


def explore(data_dir: Path, log=print) -> dict:
    days, missing = _days(data_dir, *EXPLORE, log)
    found = judge(days, TRIED) | {"method": METHOD, "missing": missing,
                                  "described": describe(days)}  # fmt: skip
    (data_dir / FOLDER).mkdir(parents=True, exist_ok=True)
    (data_dir / EXPLORE_FILE).write_text(json.dumps(found, indent=1))
    return found


def _described(days: list[dict], missing: list[str]) -> dict:
    return judge(days, TRIED) | {"missing": missing, "described": describe(days)}


def check(data_dir: Path, log=print) -> dict:
    """The finalists once on the checking days, at the bar for their number; and, as the owner
    asked (2026-11-15, before any result), every version described on 2025 to the present.
    Refused once run, and until the data are in."""
    path = data_dir / CHECK_FILE
    if path.exists():
        raise SystemExit(f"The check has run ({path}); it's never run again.")
    finalists = json.loads((data_dir / EXPLORE_FILE).read_text())["finalists"]
    checked, missing = _days(data_dir, *CHECK, log)
    after, after_missing = _days(data_dir, *AFTER, log)
    for stretch, kept, lacking in (("checking", checked, missing), ("after", after, after_missing)):
        if len(lacking) > MOST_MISSING * max(1, len(kept) + len(lacking)):
            raise SystemExit(f"{len(lacking)} of the {stretch} days' sessions lack their data: "
                             "fetch them first (--fetch). The check runs once.")  # fmt: skip
    found = {"method": METHOD, "finalists": finalists, "judged": None, "passed": []}
    if finalists:
        found["judged"] = judge(checked, len(finalists), finalists) | {"missing": missing}
        found["passed"] = found["judged"]["finalists"]
    explored, explore_missing = _days(data_dir, *EXPLORE, log)
    found["described"] = _described(checked, missing)
    found["after"] = _described(after, after_missing)
    found["every_day"] = _described(explored + checked + after,
                                    explore_missing + missing + after_missing)  # fmt: skip
    path.write_text(json.dumps(found, indent=1))
    return found


def holdout(data_dir: Path, log=print) -> dict:
    """The versions that passed the check, once on 2020-2022. Refused once run."""
    path = data_dir / HOLDOUT_FILE
    if path.exists():
        raise SystemExit(f"The holdout has run ({path}); it's never run again.")
    passed = json.loads((data_dir / CHECK_FILE).read_text())["passed"]
    if not passed:
        raise SystemExit("Nothing passed the check: the years kept apart stay unseen.")
    days, missing = _days(data_dir, *HOLDOUT, log)
    found = {"method": METHOD, "passed": passed,
             "judged": judge(days, len(passed), passed) | {"missing": missing}}  # fmt: skip
    path.write_text(json.dumps(found, indent=1))
    return found


# --- the second round: shares, and the biggest stocks' options (2026-11-16, written first) ---

SHARES_BUDGET = 10_000.0  # dollars of the stock a trade
SLIP = 0.001  # of the price, made worse at each fill, a cent at least (no stock quotes kept)
BIGGEST = 50  # the stocks with the most dollars traded a day, over the sessions before
BIG_KINDS = ("all", "earnings")
FAMILIES = ("shares", "biggest")
MORE_EXPLORE_FILE = FOLDER / "more-explore.json"
MORE_CHECK_FILE = FOLDER / "more-check.json"
MORE_HOLDOUT_FILE = FOLDER / "more-holdout.json"


def more_versions() -> list[tuple[str, tuple[str, str, str, str]]]:
    shares = [("shares", v) for v in versions()]
    big = [("biggest", (r, m, k, e)) for r in RULES for m in MOMENTS for k in BIG_KINDS
           for e in EXITS]  # fmt: skip
    return shares + big


MORE_TRIED = TRIED + len(more_versions())  # 144: this round's 80 and the first's 64


def biggest(daily: in_play.Daily, day: date, stocks: dict[str, Stock]) -> set[str]:
    """Of `stocks`, the BIGGEST with the most dollars traded a day (close times volume) over the
    sessions before `day`."""
    j = bisect.bisect_left(daily.days, day)
    if j < SESSIONS + 1:
        return set()
    window = slice(j - SESSIONS, j)
    with warnings.catch_warnings():  # a stock not traded then: no dollars, left out below
        warnings.simplefilter("ignore", RuntimeWarning)
        dollars = np.nanmean(daily.close[:, window] * daily.volume[:, window], axis=1)
    ranked = sorted((-float(dollars[i]), s) for i, s in enumerate(daily.symbols)
                    if s in stocks and not np.isnan(dollars[i]))  # fmt: skip
    return {s for _, s in ranked[:BIGGEST]}


def _share_price(minutes: list, k: int, buying: bool) -> float | None:
    """The worse open of minute `k`'s candle (or the first after it) and the next one's, made
    worse by the slip; None if no candle comes by 4 PM."""
    for at in range(k, MINUTES):
        c = minutes[at] if at < len(minutes) else None
        if c is None:
            continue
        after = minutes[at + 1] if at + 1 < len(minutes) else None
        opens = [c[0]] + ([after[0]] if after is not None else [])
        price = max(opens) if buying else min(opens)
        slip = max(0.01, SLIP * price)
        return price + slip if buying else price - slip
    return None


def share_trade(j: Jolt, rule: str, target_r: float | None, minutes: list) -> dict | None:
    """The trade of `trade`, in $10,000 of the stock: long the way it's bet, short the other;
    None without a candle to fill on."""
    from spy0dte.the_one import share_fee

    way = (1 if j.move > 0 else -1) * (1 if rule == "follow" else -1)
    entry = _share_price(minutes, j.decided, buying=way > 0)
    if entry is None or entry <= 0:
        return None
    shares = math.floor(SHARES_BUDGET / entry)
    if shares < 1:
        return None
    out, how = _exit_minute(j, way, target_r, minutes)
    leave = _share_price(minutes, out, buying=way < 0)
    if leave is None:  # no candle after: the day's last close, slipped
        last = _last_close(minutes, MINUTES - 1)
        leave = last - way * max(0.01, SLIP * last)
    sale = leave if way > 0 else entry  # a short's sale is its entry
    pnl = way * (leave - entry) * shares - share_fee(sale * shares, shares)
    return {"symbol": j.moment.symbol, "side": "long" if way > 0 else "short", "shares": shares,
            "opened": round(entry, 4), "closed": round(leave, 4), "out": out, "how": how,
            "pnl": round(pnl, 2), "back": round(way * (leave - entry) / entry, 5)}  # fmt: skip


def day_more(data_dir: Path, daily: in_play.Daily, day: date) -> dict | None:
    """This round's trades of `day`: every jolt in shares, and the biggest stocks' in options;
    None without the data."""
    found = day_moments(data_dir, daily, day)
    minutes = load_minutes(data_dir, day)
    kept = load_options(data_dir, day)
    if found == []:
        return {"day": str(day), "trades": [], "biggest": 0}
    if found is None or minutes is None or kept is None:
        return None
    asked, quotes = kept
    stocks = universe(daily, day)
    big = biggest(daily, day, stocks)
    trades = []
    for m in found:
        candles = minutes.get(m.symbol) or []
        j = jolt_of(m, stocks[m.symbol], candles)
        if j is None or not is_jolt(j):
            continue
        for rule in RULES:
            for exit_name, target_r in EXITS.items():
                about = {"rule": rule, "moment": m.moment, "kind": m.kind, "exit": exit_name}
                done = share_trade(j, rule, target_r, candles)
                if done is not None:
                    trades.append({"family": "shares"} | about | done)
                if m.symbol in big and m.symbol in asked:
                    done = trade(j, rule, target_r, candles, quotes)
                    if done is not None:
                        trades.append({"family": "biggest"} | about | done)
    return {"day": str(day), "trades": trades, "biggest": len(big)}


def describe_more(days: list[dict]) -> dict:
    """By family, moment and kind, the trades held to 3:55: how many, and the average return and
    result of each rule (and, in shares, of longs and shorts)."""
    found = {}
    for family in FAMILIES:
        for moment in MOMENTS:
            for kind in NEWS_KINDS if family == "shares" else BIG_KINDS:
                held = [t for d in days for t in d["trades"] if t["family"] == family
                        and t["moment"] == moment and kind in ("all", t["kind"])
                        and t["exit"] == "held"]  # fmt: skip
                part = {"trades": len(held)}
                groups = [("rule", r) for r in RULES]
                if family == "shares":
                    groups += [("side", s) for s in ("long", "short")]
                for key, value in groups:
                    mine = [t for t in held if t[key] == value]
                    part[f"{value}_trades"] = len(mine)
                    part[f"{value}_back"] = (round(statistics.fmean(t["back"] for t in mine), 5)
                                             if mine else None)  # fmt: skip
                    part[f"{value}_pnl"] = (round(statistics.fmean(t["pnl"] for t in mine), 2)
                                            if mine else None)  # fmt: skip
                found[f"{family} {moment} {kind}"] = part
    return found


def _judged_more(days: list[dict], missing: list[str]) -> dict:
    return judge(days, MORE_TRIED, chosen=more_versions()) | {
        "missing": missing, "described": describe_more(days)}  # fmt: skip


def explore_more(data_dir: Path, log=print) -> dict:
    days, missing = _days(data_dir, *EXPLORE, log, of=day_more)
    found = _judged_more(days, missing) | {"method": METHOD}
    (data_dir / FOLDER).mkdir(parents=True, exist_ok=True)
    (data_dir / MORE_EXPLORE_FILE).write_text(json.dumps(found, indent=1))
    return found


def check_more(data_dir: Path, log=print) -> dict:
    """This round's finalists once on the checking days, at the bar for their number; and every
    version described on 2025 to the present, as the first round's check does. Refused once run,
    and until the data are in."""
    path = data_dir / MORE_CHECK_FILE
    if path.exists():
        raise SystemExit(f"The check has run ({path}); it's never run again.")
    finalists = json.loads((data_dir / MORE_EXPLORE_FILE).read_text())["finalists"]
    checked, missing = _days(data_dir, *CHECK, log, of=day_more)
    after, after_missing = _days(data_dir, *AFTER, log, of=day_more)
    for stretch, kept, lacking in (("checking", checked, missing), ("after", after, after_missing)):
        if len(lacking) > MOST_MISSING * max(1, len(kept) + len(lacking)):
            raise SystemExit(f"{len(lacking)} of the {stretch} days' sessions lack their data: "
                             "fetch them first (--fetch). The check runs once.")  # fmt: skip
    found = {"method": METHOD, "finalists": finalists, "judged": None, "passed": []}
    if finalists:
        found["judged"] = judge(checked, len(finalists), finalists, more_versions()) | {
            "missing": missing}  # fmt: skip
        found["passed"] = found["judged"]["finalists"]
    explored, explore_missing = _days(data_dir, *EXPLORE, log, of=day_more)
    found["described"] = _judged_more(checked, missing)
    found["after"] = _judged_more(after, after_missing)
    found["every_day"] = _judged_more(explored + checked + after,
                                      explore_missing + missing + after_missing)  # fmt: skip
    path.write_text(json.dumps(found, indent=1))
    return found


def holdout_more(data_dir: Path, log=print) -> dict:
    """A version of this round that passed its check, once on 2020-2022."""
    path = data_dir / MORE_HOLDOUT_FILE
    if path.exists():
        raise SystemExit(f"The holdout has run ({path}); it's never run again.")
    checked = data_dir / MORE_CHECK_FILE
    passed = json.loads(checked.read_text())["passed"] if checked.exists() else []
    if not passed:
        raise SystemExit("Nothing passed its check: 2020-2022 stay unseen.")
    days, missing = _days(data_dir, *HOLDOUT, log, of=day_more)
    judged = judge(days, len(passed), passed, more_versions()) | {"missing": missing}
    found = {"method": METHOD, "passed": passed, "judged": judged}
    path.write_text(json.dumps(found, indent=1))
    return found


def _print_versions(found: dict) -> None:
    for r in found["versions"]:
        mark = "FINALIST" if r["makes money"] else ""
        print(f"{r['name']:46} {r['net']:>11} {r['trades']:>6} {r['per_trade']} "
              f"[{r['low']}, {r['high']}] {r['halves']} {r['verdict']} {mark}")  # fmt: skip
    print("finalists:", found["finalists"])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument(
        "--rest", action="store_true", help="with --fetch: the stocks that didn't jolt"
    )
    parser.add_argument("--news-only", action="store_true", help="every day's news, nothing else")
    parser.add_argument("--explore", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--holdout", action="store_true")
    parser.add_argument("--more-explore", action="store_true", help="the second round, 2023-24")
    parser.add_argument("--more-check", action="store_true", help="the second round's, once")
    parser.add_argument("--more-holdout", action="store_true")
    args = parser.parse_args()
    if args.news_only:
        days = [d for first, last in FETCH_ORDER for d in _calendar(first, last)]
        fetch_news(args.data, days)
    if args.fetch:
        fetch(args.data, args.rest)
    if args.explore:
        _print_versions(explore(args.data))
    if args.check:
        found = check(args.data)
        print("finalists:", found["finalists"], "passed:", found["passed"])
    if args.holdout:
        print(holdout(args.data)["judged"]["finalists"])
    if args.more_explore:
        _print_versions(explore_more(args.data))
    if args.more_check:
        found = check_more(args.data)
        print("finalists:", found["finalists"], "passed:", found["passed"])
    if args.more_holdout:
        print(holdout_more(args.data)["judged"]["finalists"])


if __name__ == "__main__":
    main()
