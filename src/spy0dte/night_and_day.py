"""Night and day: many stocks, two crowds (docs/NIGHT-AND-DAY.md, its plan written first;
2026-12-22, the owner: "extensive research on this bot ... possibly find an edge"). A published
pattern (Lou, Polk and Skouras, "A tug of war", 2019): stocks whose price rose most overnight last
month go on rising overnight and slipping back by day, because different people trade at the open
and at the close. `RULES` are the paper's four, each a hundred stocks a side, traded at the real
opening and closing auctions' prices with their costs.

The stocks are every US company of the time, not only today's survivors: Alpaca's list and every
symbol the news was tagged with (`candidates`). `explore` runs the rules on 2023-2024; `check` runs
the ones that got there once, on 2020-2022 and 2025-2026. It only measures: nothing here trades.

    uv run python -m spy0dte.night_and_day --stocks         # the list and its daily candles
    uv run python -m spy0dte.night_and_day --auctions explore | check
    uv run python -m spy0dte.night_and_day --explore | --check
"""

from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import threading
import time as clock
import urllib.parse
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path

import numpy as np

from spy0dte import history, in_play
from spy0dte.models import ET
from spy0dte.the_one import SEC_FEE, TAF

FOLDER = Path("research") / "night-and-day"
PRICES = Path(history.HISTORY_DIR) / history.ALPACA / "night-and-day"  # fetchable again
FIRST, LAST = date(2019, 11, 29), date(2026, 12, 22)  # December 2019 is ranked first
EXPLORE = (date(2023, 1, 1), date(2024, 12, 31))
CHECK = ((date(2020, 1, 1), date(2022, 12, 31)), (date(2025, 1, 1), LAST))
AUCTIONS_URL = "https://data.alpaca.markets/v2/stocks/auctions"

STOCKS = 1000  # the most traded of a month
LEAST_PRICE = 5.0
LEAST_SESSIONS = 15
SIDE = 100  # stocks held on each side: the paper's tenth
STRONGEST = 20  # described beside it
COST = 0.0001  # of the money, on every purchase and every sale
BORROW = 0.03  # a year, on what's short overnight
EVENT = 0.0008  # a price change by a split or dividend smaller than this is rounding
# Half the spread near the close and just after the open, in hundredths of a percent, by the dollars
# a stock trades a day (the scanner's quotes of 1,300 stocks, 2026-11-16 to 12-22): what crossing
# it costs an account that can't use the auctions. Described only.
HALF_SPREADS = ((500e6, 1.7, 10.4), (100e6, 2.5, 22.4), (30e6, 2.9, 36.2), (0.0, 4.4, 68.0))

NIGHT, DAY = "night", "day"
# Each rule: ranked by the month's overnight or daytime returns, held by night or by day, and
# whether the top tenth is the side bought.
RULES = {
    "night after nights": (NIGHT, NIGHT, True),
    "day after nights": (NIGHT, DAY, False),
    "night after days": (DAY, NIGHT, False),
    "day after days": (DAY, DAY, True),
}
ALSO_STOCKS = ("ANSS", "CBOE")  # Ansys (a fund took its symbol in 2026); Cboe (on its own)
# Funds no list names any more (notes on pipelines, volatility and FANG+; Russia, the S&P 500, a
# doubled miner and bitcoin), found by reading the names of all that were ever traded that much.
NOT_STOCKS = ("AMJ", "ARKB", "FNGA", "FNGB", "IRE", "RSX", "SPLG", "TVIX")
PLAIN = re.compile(r"^[A-Z]{1,5}(\.[AB])?$")  # a share, not a warrant, a unit or a preferred
FUND_NAMES = re.compile(
    r"\b(ETF|ETN|ETP|Fund|Funds|iShares|SPDR|ProShares|Direxion|Index|Bull|Bear|2X|3X|1\.5X|Ultra\w*|"
    r"VelocityShares|MicroSectors|GraniteShares|YieldMax|Roundhill|Grayscale|QQQ|Bitcoin Trust|"
    r"Gold Trust|Silver Trust|Futures|VIX)\b"
)


# --- the list ---


def _path(data_dir: Path, name: str) -> Path:
    return data_dir / PRICES / name


def fetch_listed(data_dir: Path, keys=None, get=None) -> dict[str, dict]:
    """Everything Alpaca lists or has listed, by symbol: its name and exchange (an active listing
    before an old one)."""
    keys, get = in_play._keys(keys), get or history._alpaca_get
    found: dict[str, dict] = {}
    for status in ("inactive", "active"):
        url = f"{in_play.TRADING_API}/v2/assets?status={status}&asset_class=us_equity"
        for a in in_play._get_retrying(url, keys, get, clock.sleep):
            if status == "active" or a["exchange"] != "OTC" or a["symbol"] not in found:
                found[a["symbol"]] = {"name": a.get("name") or "", "exchange": a["exchange"]}
    path = _path(data_dir, "listed.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(found))
    return found


def tagged(data_dir: Path) -> set[str]:
    """Every symbol the kept news was tagged with (stock_news.py's stories, 2020 on)."""
    from spy0dte import stock_news

    out: set[str] = set()
    for path in sorted((data_dir / stock_news.NEWS).glob("*.jsonl.gz")):
        for story in stock_news.load_news(data_dir, date.fromisoformat(path.name[:10])) or []:
            out.update(story.get("symbols") or ())
    return out


def fund(listing: dict | None) -> bool:
    """Whether a listing is a fund, by its name or an exchange that lists little else."""
    if listing is None:
        return False  # gone from every list: a company, as far as the news says
    return listing["exchange"] in ("ARCA", "BATS") or bool(FUND_NAMES.search(listing["name"]))


def candidates(listed: dict[str, dict], tags: Iterable[str]) -> list[str]:
    """The stocks to look at: those listed on an exchange, and those the news was tagged with that
    aren't there any more. A fund is left out."""
    on = {s for s, a in listed.items() if a["exchange"] in in_play.EXCHANGES}
    return sorted(s for s in (on | set(tags) | set(ALSO_STOCKS)) - set(NOT_STOCKS)
                  if PLAIN.match(s) and (s in ALSO_STOCKS or not fund(listed.get(s))))  # fmt: skip


# --- the daily candles ---


def _latest(day: date, when: time) -> datetime:
    """That time, or the latest the free plan gives: a quarter of an hour ago."""
    return min(in_play._at(day, when), datetime.now(ET) - history.ALPACA_LATEST)


def fetch_candles(symbols: list[str], first: date, last: date, adjustment: str, keys=None,
                  get=None, log=print) -> in_play.Daily:  # fmt: skip
    """Daily candles for many stocks, a hundred a request, several requests at once."""
    keys = in_play._keys(keys)
    rows: dict[str, dict[date, list[float]]] = {}
    lock, done = threading.Lock(), [0]
    start, end = in_play._at(first, time(0)), _latest(last, time(23, 59))
    batches = [symbols[k : k + in_play.DAILY_BATCH]
               for k in range(0, len(symbols), in_play.DAILY_BATCH)]  # fmt: skip

    def one(batch: list[str]) -> None:
        query = in_play._query(batch, "1Day", start, end) | {"adjustment": adjustment}
        for page in in_play.bars_pages(query, keys, get):
            with lock:
                for symbol, bars in page.items():
                    mine = rows.setdefault(symbol, {})
                    for b in bars:
                        mine[in_play._day_of(b)] = [b["o"], b["h"], b["l"], b["c"], b["v"]]
        with lock:
            done[0] += 1
            if done[0] % 20 == 0 or done[0] == len(batches):
                log(f"  {adjustment} candles: {done[0]} of {len(batches)} batches")

    with ThreadPoolExecutor(in_play.WORKERS) as pool:
        list(pool.map(one, batches))
    return in_play._assemble(rows)


def load_candles(path: Path) -> in_play.Daily:
    with np.load(path) as f:
        days = [date.fromisoformat(str(d)) for d in f["days"]]
        return in_play.Daily([str(s) for s in f["symbols"]], days, f["open"], f["high"],
                             f["low"], f["close"], f["volume"])  # fmt: skip


def joined(parts: list[in_play.Daily], symbols: Iterable[str], first: date,
           last: date) -> in_play.Daily:  # fmt: skip
    """Several files' candles as one, for `symbols` from `first` to `last` (a later part's wins).
    A candle with no volume is no session: some carry a halted stock's last price for years."""
    symbols = sorted(set(symbols) & {s for p in parts for s in p.symbols})
    days = sorted({d for p in parts for d in p.days if first <= d <= last})
    row, column = {s: i for i, s in enumerate(symbols)}, {d: j for j, d in enumerate(days)}
    table = np.full((5, len(symbols), len(days)), np.nan, dtype=np.float32)
    for p in parts:
        have = [(k, row[s]) for k, s in enumerate(p.symbols) if s in row]
        when = [(k, column[d]) for k, d in enumerate(p.days) if d in column]
        if not have or not when:
            continue
        here, there = np.array(have).T, np.array(when).T
        for q, name in enumerate(("open", "high", "low", "close", "volume")):
            new = getattr(p, name)[np.ix_(here[0], there[0])]
            old = table[q][np.ix_(here[1], there[1])]
            table[q][np.ix_(here[1], there[1])] = np.where(np.isnan(new), old, new)
    table[:, ~(table[4] > 0)] = np.nan
    return in_play.Daily(symbols, days, *table)


def without_doubles(raw: in_play.Daily) -> in_play.Daily:
    """A company that changed its symbol is there under both, with the same candles: only the one
    that went on trading is kept."""
    lasts = [int(np.flatnonzero(row > 0)[-1]) if (row > 0).any() else -1 for row in raw.close]
    out: set[int] = set()
    for month in months(raw.days):
        seen: dict[bytes, int] = {}
        close, volume = raw.close[:, month.columns], raw.volume[:, month.columns]
        for r in np.flatnonzero((volume > 0).sum(axis=1) >= LEAST_SESSIONS):
            if int(r) in out:
                continue
            key = close[r].tobytes() + volume[r].tobytes()
            other = seen.setdefault(key, int(r))
            if other != r:
                gone, stays = sorted((other, int(r)), key=lambda k: lasts[k])
                out.add(gone)
                seen[key] = stays
    return only(raw, [s for i, s in enumerate(raw.symbols) if i not in out])


def only(candles: in_play.Daily, symbols: Iterable[str]) -> in_play.Daily:
    keep = set(symbols)
    rows = [i for i, s in enumerate(candles.symbols) if s in keep]
    return in_play.Daily([candles.symbols[i] for i in rows], candles.days,
                         *(getattr(candles, k)[rows]
                           for k in ("open", "high", "low", "close", "volume")))  # fmt: skip


def much_traded(raw: in_play.Daily) -> list[str]:
    """The stocks that could ever be among a month's most traded: five million dollars a day."""
    out = set()
    for month in months(raw.days):
        dollars = np.nan_to_num(raw.close[:, month.columns].astype(np.float64)
                                * raw.volume[:, month.columns])  # fmt: skip
        out.update(np.flatnonzero(np.median(dollars, axis=1) >= 5e6).tolist())
    return [raw.symbols[i] for i in sorted(out)]


def fetch_stocks(data_dir: Path, keys=None, get=None, log=print) -> None:
    """The list, and the daily candles, as traded and adjusted, of every stock that was ever among
    a month's most traded."""
    from spy0dte import stock_news

    listed = fetch_listed(data_dir, keys, get)
    names = candidates(listed, tagged(data_dir))
    if not _path(data_dir, "traded.npz").exists():  # every stock ever traded much
        old = stock_news.load_daily(data_dir)
        have = set(old.symbols)
        log(f"{len(names)} stocks to look at, {len(have & set(names))} already kept")
        parts = [old,
                 fetch_candles([s for s in names if s not in have], FIRST, LAST, "raw", keys, get,
                               log),
                 fetch_candles([s for s in names if s in have], old.days[-1], LAST, "raw", keys,
                               get, log)]  # fmt: skip
        every = joined(parts, names, FIRST, LAST)
        in_play.save_daily(_path(data_dir, "traded.npz"), only(every, much_traded(every)))
    raw = without_doubles(only(load_candles(_path(data_dir, "traded.npz")), names))
    chosen = {raw.symbols[i] for m in months(raw.days)[1:] for i in universe(raw, m.columns)}
    in_play.save_daily(_path(data_dir, "raw.npz"), only(raw, chosen))
    log(f"{len(chosen)} were among the {STOCKS} most traded of some month")
    path = _path(data_dir, "adjusted.npz")
    kept = [load_candles(path)] if path.exists() else []
    more = sorted(chosen - {s for p in kept for s in p.symbols})
    if more:
        kept.append(fetch_candles(more, FIRST, LAST, "all", keys, get, log))
    in_play.save_daily(path, joined(kept, chosen, FIRST, LAST))


# --- the months and the ranking ---


@dataclass(frozen=True)
class Month:
    key: tuple[int, int]
    columns: list[int]  # its sessions' places among the days


def months(days: list[date]) -> list[Month]:
    out: dict[tuple[int, int], list[int]] = {}
    for j, d in enumerate(days):
        out.setdefault((d.year, d.month), []).append(j)
    return [Month(k, v) for k, v in sorted(out.items())]


def universe(raw: in_play.Daily, columns: list[int]) -> np.ndarray:
    """The rows of the month's stocks: the most traded by its middle day's dollars, at `LEAST_PRICE`
    or more on its last session, traded on at least `LEAST_SESSIONS` of them."""
    close, volume = raw.close[:, columns].astype(np.float64), raw.volume[:, columns]
    dollars = np.nan_to_num(close * volume)
    traded = (dollars > 0).sum(axis=1)
    ok = (traded >= LEAST_SESSIONS) & (np.nan_to_num(close[:, -1]) >= LEAST_PRICE)
    middle = np.where(ok, np.median(dollars, axis=1), 0.0)
    order = np.argsort(-middle, kind="stable")[:STOCKS]
    return np.sort(order[middle[order] > 0])


def month_returns(raw: in_play.Daily, adjusted: in_play.Daily, rows: np.ndarray,
                  columns: list[int]) -> tuple[np.ndarray, np.ndarray]:  # fmt: skip
    """Each stock's overnight and daytime return over a month: the days' own open-to-close changes
    multiplied together, and what's left of its change from the month before's last close."""
    o, c = raw.open[rows][:, columns].astype(np.float64), raw.close[rows][:, columns]
    with np.errstate(invalid="ignore", divide="ignore"):
        daytime = np.nanprod(np.where(o > 0, c / o, np.nan), axis=1)
        place = {s: i for i, s in enumerate(adjusted.symbols)}
        mine = np.array([place.get(raw.symbols[r], -1) for r in rows])
        closes = np.where(mine[:, None] >= 0, adjusted.close[mine], np.nan).astype(np.float64)
        end, before = closes[:, columns[-1]], closes[:, columns[0] - 1]
        overnight = end / before / daytime
    return overnight - 1, daytime - 1


def ranked(raw: in_play.Daily, adjusted: in_play.Daily, month: Month) -> dict[str, list[str]]:
    """The month's stocks from the lowest to the highest, by night and by day."""
    rows = universe(raw, month.columns)
    out = {}
    for name, values in zip((NIGHT, DAY), month_returns(raw, adjusted, rows, month.columns),
                            strict=True):  # fmt: skip
        good = np.flatnonzero(np.isfinite(values))
        order = good[np.argsort(values[good], kind="stable")]
        out[name] = [raw.symbols[rows[i]] for i in order]
    return out


# --- the auctions ---


def biggest(prints: list[dict] | None) -> float:
    """The price of a day's auction: the print with the most shares, which is the stock's own
    exchange's (the others print a few shares for form)."""
    best = max(prints or [], key=lambda a: a.get("s") or 0, default=None)
    return float(best["p"]) if best and best.get("p") else float("nan")


def auction_prints(symbols: list[str], first: date, last: date, keys=None,
                   get=None) -> dict[str, dict[date, dict[str, list[dict]]]]:  # fmt: skip
    """{symbol: {day: its opening ("o") and closing ("c") auctions' prints}}."""
    keys, get = in_play._keys(keys), get or history._alpaca_get
    out: dict[str, dict[date, dict[str, list[dict]]]] = {}
    for k in range(0, len(symbols), in_play.DAILY_BATCH):
        query = {"symbols": ",".join(symbols[k : k + in_play.DAILY_BATCH]), "feed": "sip",
                 "start": in_play._stamp(in_play._at(first, time(4))), "limit": 10_000,
                 "end": in_play._stamp(_latest(last, time(20)))}  # fmt: skip
        while True:
            url = f"{AUCTIONS_URL}?{urllib.parse.urlencode(query)}"
            data = in_play._get_retrying(url, keys, get, clock.sleep)
            for symbol, days in (data.get("auctions") or {}).items():
                mine = out.setdefault(symbol, {})
                for d in days:  # a day can be split over two pages
                    day = mine.setdefault(date.fromisoformat(d["d"]), {"o": [], "c": []})
                    for end in ("o", "c"):
                        day[end] += d.get(end) or []
            if not (token := data.get("next_page_token")):
                break
            query["page_token"] = token
    return out


def fetch_auctions(symbols: list[str], first: date, last: date, keys=None,
                   get=None) -> dict[str, dict[date, tuple[float, float]]]:  # fmt: skip
    """{symbol: {day: (opening auction's price, closing auction's)}}."""
    return {s: {d: (biggest(a["o"]), biggest(a["c"])) for d, a in days.items()}
            for s, days in auction_prints(symbols, first, last, keys, get).items()}  # fmt: skip


def _auctions_path(data_dir: Path, key: tuple[int, int]) -> Path:
    return _path(data_dir, f"auctions/{key[0]}-{key[1]:02d}.npz")


@dataclass
class Stocks:
    """What the study knows of its stocks: their candles, as traded and adjusted, and the months;
    and SPY's dividends by the day it opened without them."""

    raw: in_play.Daily
    adjusted: in_play.Daily
    months: list[Month]
    paid: dict[date, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.row = {s: i for i, s in enumerate(self.raw.symbols)}
        # What a price is multiplied by to allow for the splits and dividends since.
        place = {s: i for i, s in enumerate(self.adjusted.symbols)}
        same = [place.get(s, -1) for s in self.raw.symbols]
        when = {d: j for j, d in enumerate(self.adjusted.days)}
        cols = [when.get(d, -1) for d in self.raw.days]
        theirs = self.adjusted.close[np.ix_(same, cols)].astype(np.float64)
        theirs[np.array(same) < 0] = np.nan
        with np.errstate(invalid="ignore", divide="ignore"):
            self.factor = theirs / self.raw.close

    def ranking(self, k: int) -> dict[str, list[str]]:
        """The ranking the `k`th month is traded by: the month before's."""
        return ranked(self.raw, self.adjusted, self.months[k - 1])

    def crossing(self, k: int, symbol: str) -> float:
        """What a purchase at one end of the day and a sale at the other cost by crossing the
        spread, by how much the stock traded in the month before, in hundredths of a percent."""
        columns, row = self.months[k - 1].columns, self.row[symbol]
        dollars = np.nan_to_num(self.raw.close[row, columns].astype(np.float64)
                                * self.raw.volume[row, columns])  # fmt: skip
        middle = float(np.median(dollars))
        return next(near + after for least, near, after in HALF_SPREADS if middle >= least)


def load_stocks(data_dir: Path) -> Stocks:
    from spy0dte import forced_flows

    raw = load_candles(_path(data_dir, "raw.npz"))
    paid = {d: v.dividend for d, v in forced_flows.load(data_dir, "SPY").items() if v.dividend}
    return Stocks(raw, load_candles(_path(data_dir, "adjusted.npz")), months(raw.days), paid)


def traded_months(stocks: Stocks, spans: Iterable[tuple[date, date]]) -> list[int]:
    """The places of the months in the spans that have a month before them to be ranked by."""
    spans = list(spans)
    return [k for k, m in enumerate(stocks.months) if k and any(
        a <= date(m.key[0], m.key[1], 1) <= b for a, b in spans)
        and stocks.months[k - 1].columns[0] > 0]  # fmt: skip


def sides(ranking: list[str], top_bought: bool, most: int = SIDE) -> tuple[list[str], list[str]]:
    """The stocks bought and the ones sold short: the ranking's two ends."""
    low, high = ranking[:most], ranking[-most:]
    return (high, low) if top_bought else (low, high)


def fetch_month(data_dir: Path, stocks: Stocks, k: int, keys=None, get=None) -> None:
    """The auctions of the stocks held in a month (by any rule) and SPY's, to the next month's
    first session, where its last night ends."""
    path = _auctions_path(data_dir, stocks.months[k].key)
    if path.exists():
        return
    by = stocks.ranking(k)
    names = sorted({s for r in by.values() for s in r[:SIDE] + r[-SIDE:]}) + ["SPY"]
    columns = stocks.months[k].columns
    days = [stocks.raw.days[j] for j in columns]
    if columns[-1] + 1 < len(stocks.raw.days):
        days.append(stocks.raw.days[columns[-1] + 1])
    got = fetch_auctions(names, days[0], days[-1], keys, get)
    table = np.full((2, len(names), len(days)), np.nan)
    for i, s in enumerate(names):
        for j, d in enumerate(days):
            table[:, i, j] = got.get(s, {}).get(d, (np.nan, np.nan))
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(path, symbols=np.array(names), days=np.array([str(d) for d in days]),
                        open=table[0], close=table[1])  # fmt: skip


def fetch_all_auctions(data_dir: Path, spans, keys=None, get=None, log=print) -> None:
    stocks = load_stocks(data_dir)
    todo = [k for k in traded_months(stocks, spans)
            if not _auctions_path(data_dir, stocks.months[k].key).exists()]  # fmt: skip
    with ThreadPoolExecutor(in_play.WORKERS) as pool:
        for n, _ in enumerate(pool.map(
                lambda k: fetch_month(data_dir, stocks, k, keys, get), todo), 1):  # fmt: skip
            if n % 6 == 0 or n == len(todo):
                log(f"  auctions: {n} of {len(todo)} months")


# --- what the stocks made ---


@dataclass
class Prices:
    """A month's opening and closing prices: the auctions', or the daily candle's where a stock
    had none. SPY's are the auctions' alone."""

    stocks: Stocks
    columns: list[int]
    open: dict[str, np.ndarray]
    close: dict[str, np.ndarray]
    printed: float  # the share of the prices that are auctions'
    crossing: dict[str, float] = field(default_factory=dict)  # see Stocks.crossing

    def night(self, symbol: str, j: int) -> float | None:
        """From the close of the month's `j`th session to the stock's next open, splits and
        dividends allowed for; None if it didn't trade that evening. A stock that never opened
        again went the way `GONE` says."""
        close = self.close[symbol][j]
        if not close > 0:
            return None
        if j + 1 < len(self.open[symbol]) and self.open[symbol][j + 1] > 0:
            opened, then = self.open[symbol][j + 1], self.columns[j] + 1
        else:  # halted, or gone: its next open, whenever that was
            if (row := self.stocks.row.get(symbol)) is None:
                return None
            later = self.stocks.raw.open[row, self.columns[j] + 1 :]
            if not (found := np.flatnonzero(later > 0)).size:
                last = self.columns[j] + 1 >= len(self.stocks.raw.days)
                return None if last else GONE.get(symbol, 0.0)
            opened, then = float(later[found[0]]), self.columns[j] + 1 + int(found[0])
        if symbol == "SPY":
            opened += self.stocks.paid.get(self.stocks.raw.days[then], 0.0)
        return opened * self._event(symbol, self.columns[j], then) / close - 1

    def _event(self, symbol: str, before: int, then: int) -> float:
        """What a price at `then` is multiplied by to be in the terms of `before`: one, but for a
        split or a dividend between."""
        if (row := self.stocks.row.get(symbol)) is None:
            return 1.0
        change = self.stocks.factor[row, then] / self.stocks.factor[row, before]
        return float(change) if np.isfinite(change) and abs(change - 1) >= EVENT else 1.0

    def day(self, symbol: str, j: int) -> float | None:
        o, c = self.open[symbol][j], self.close[symbol][j]
        return c / o - 1 if o > 0 and c > 0 else None


# What became of a stock that never traded again while it was held. A merger paid out what it last
# sold for, and a company that changed its symbol went on (0, the rule for one not named here: all
# 78 were read by name before any result). These three failed, and their shares were worth nothing,
# or next to it, when they next changed hands: Silicon Valley Bank, Signature and First Republic,
# under the symbols Alpaca files them by.
GONE: dict[str, float] = {"SIVBQ": -1.0, "SBNY": -1.0, "FRCB": -1.0}


def ended(stocks: Stocks, k: int, names: Iterable[str]) -> dict[str, str]:
    """The stocks held in a month whose candles stop there for good, and what that counted as."""
    columns, last, out = stocks.months[k].columns, len(stocks.raw.days) - 1, {}
    for s in names:
        if (row := stocks.row.get(s)) is None:
            continue
        j = int(np.flatnonzero(stocks.raw.close[row] > 0)[-1])
        if j < last and columns[0] <= j <= columns[-1]:
            out[s] = f"{stocks.raw.days[j]}, {'lost' if s in GONE else 'paid out'}"
    return out


def prices_of(data_dir: Path, stocks: Stocks, k: int) -> Prices:
    with np.load(_auctions_path(data_dir, stocks.months[k].key)) as f:
        names, opened, closed = [str(s) for s in f["symbols"]], f["open"], f["close"]
    columns = stocks.months[k].columns
    reach = columns + ([columns[-1] + 1] if opened.shape[1] > len(columns) else [])
    opens, closes, printed, wanted = {}, {}, 0, 0
    for i, s in enumerate(names):
        o, c = opened[i].copy(), closed[i].copy()
        if (row := stocks.row.get(s)) is not None:
            for mine, daily in (
                (o, stocks.raw.open[row, reach]),
                (c, stocks.raw.close[row, reach]),
            ):
                there = daily > 0
                printed += int((there & (mine > 0)).sum())
                wanted += int(there.sum())
                mine[:] = np.where(mine > 0, mine, daily)
                mine[~there] = np.nan  # no session for it: a stray print is no price
        opens[s], closes[s] = o, c
    crossing = {s: stocks.crossing(k, s) for s in names if s in stocks.row}
    return Prices(stocks, columns, opens, closes, printed / wanted if wanted else 0.0, crossing)


@dataclass(frozen=True)
class Session:
    """One night's or day's result, in hundredths of a percent of the money on one side."""

    day: date  # the evening it began, or the day
    bought: float
    sold: float  # what the stocks sold short did (their rise is a loss)
    cost_bought: float
    cost_sold: float
    spy: float
    names: int
    crossing: float  # what both sides cost by crossing the spread

    @property
    def crossed(self) -> float:
        """After its costs, trading across the spread instead of in the auctions."""
        return self.net + 1e4 * 4 * COST - self.crossing

    @property
    def gross(self) -> float:
        return self.bought - self.sold

    @property
    def net(self) -> float:
        return self.gross - self.cost_bought - self.cost_sold

    @property
    def bought_against_spy(self) -> float:
        """The bought side alone, after its costs, less SPY over the same hours."""
        return self.bought - self.cost_bought - self.spy


def sessions(p: Prices, ranking: dict[str, list[str]], rule: str,
             most: int = SIDE) -> list[Session]:  # fmt: skip
    """A rule's every night, or day, of a month."""
    by, held, top_bought = RULES[rule]
    bought, sold = sides(ranking[by], top_bought, most)
    days, out = p.stocks.raw.days, []
    for j, column in enumerate(p.columns):
        move = p.night if held == NIGHT else p.day
        got = [[(m, p.close[s][j], p.crossing.get(s, 0.0)) for s in side
                if (m := move(s, j)) is not None] for side in (bought, sold)]  # fmt: skip
        spy = move("SPY", j)
        if not got[0] or not got[1] or spy is None:
            continue
        # A purchase and a sale each, and the fees on the sale; the borrowing overnight.
        fees = [2 * COST + SEC_FEE + TAF * statistics.fmean(1 / price for _, price, _ in side)
                for side in got]  # fmt: skip
        if held == NIGHT:
            fees[1] += BORROW * (days[column + 1] - days[column]).days / 365
        out.append(Session(days[column], *(1e4 * statistics.fmean(m for m, *_ in side)
                                           for side in got), 1e4 * fees[0], 1e4 * fees[1],
                           1e4 * spy, len(got[0]) + len(got[1]),
                           sum(statistics.fmean(c for *_, c in side) for side in got)))  # fmt: skip
    return out


# --- judging ---


def judged(values: list[float], days: list[date], spans: list[tuple[date, date]],
           z: float) -> dict:  # fmt: skip
    """The average session, its cautious end, each span's average, and whether it passes: the
    cautious end above zero and money made in every span."""
    mean = statistics.fmean(values)
    se = statistics.stdev(values) / math.sqrt(len(values))
    each = [statistics.fmean([v for v, d in zip(values, days, strict=True) if a <= d <= b])
            for a, b in spans]  # fmt: skip
    return {
        "n": len(values), "mean": round(mean, 2), "low": round(mean - z * se, 2),
        "t": round(mean / se, 2), "spans": [round(e, 2) for e in each],
        "sharpe": round(mean / statistics.stdev(values) * math.sqrt(252), 2),
        "up": round(sum(v > 0 for v in values) / len(values), 3),
        "passes": bool(mean - z * se > 0 and min(each) > 0),
    }  # fmt: skip


def described(values: list[float], days: list[date], spans: list[tuple[date, date]]) -> dict:
    """The same, for what's only described: no cautious end and no verdict."""
    found = judged(values, days, spans, 0.0)
    return {k: v for k, v in found.items() if k not in ("low", "passes")}


def _fall(values: list[float]) -> float:
    """The largest fall from a high of the running total, in percent of one side's money."""
    run = np.concatenate([[0.0], np.cumsum(values)]) / 100
    return round(float((run - np.maximum.accumulate(run)).min()), 1)


def run(data_dir: Path, rules: Iterable[str], spans: list[tuple[date, date]], z: float) -> dict:
    """Each rule over the spans' months: judged after costs, and what's described beside it."""
    stocks = load_stocks(data_dir)
    rules = list(rules)
    kept: dict[str, list[Session]] = {r: [] for r in rules}
    strongest: dict[str, list[Session]] = {r: [] for r in rules}
    printed, stopped = [], {}
    for k in traded_months(stocks, spans):
        p, ranking = prices_of(data_dir, stocks, k), stocks.ranking(k)
        printed.append(p.printed)
        stopped |= ended(stocks, k, p.open)
        for r in rules:
            kept[r] += sessions(p, ranking, r)
            strongest[r] += sessions(p, ranking, r, STRONGEST)
    out: dict = {"auction prices": round(statistics.fmean(printed), 4),
                 "ended while held": stopped, "rules": {}}  # fmt: skip
    for r in rules:
        days = [s.day for s in kept[r]]

        def told(values: list[float], when: list[date] = days) -> dict:
            return described(values, when, spans)

        net = [s.net for s in kept[r]]
        years = sorted({d.year for d in days})
        out["rules"][r] = judged(net, days, spans, z) | {
            "worst fall": _fall(net),
            "years": {str(y): round(statistics.fmean([v for v, d in zip(net, days, strict=True)
                                                      if d.year == y]), 2) for y in years},
            "described": {
                "before costs": told([s.gross for s in kept[r]]),
                "costs": round(statistics.fmean(s.cost_bought + s.cost_sold for s in kept[r]), 2),
                "crossing the spread": told([s.crossed for s in kept[r]]),
                "bought side against SPY": told([s.bought_against_spy for s in kept[r]]),
                "sold side against SPY": told([s.spy - s.sold - s.cost_sold for s in kept[r]]),
                f"{STRONGEST} strongest": told([s.net for s in strongest[r]],
                                               [s.day for s in strongest[r]]),
            },
            "names": round(statistics.fmean(s.names for s in kept[r]), 1),
        }  # fmt: skip
    return out


def _file(data_dir: Path, name: str) -> Path:
    return data_dir / FOLDER / name


def _keep(data_dir: Path, name: str, found: dict) -> dict:
    path = _file(data_dir, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(found, indent=1))
    return found


def _still_open(data_dir: Path) -> None:
    if _file(data_dir, "check.json").exists():
        raise SystemExit("The check has run: what it was made from stays as it was.")


def explore(data_dir: Path) -> dict:
    _still_open(data_dir)
    z = statistics.NormalDist().inv_cdf(1 - 0.05 / len(RULES))
    years = [(date(y, 1, 1), date(y, 12, 31)) for y in (2023, 2024)]
    found = run(data_dir, RULES, years, z)
    found["finalists"] = [r for r in RULES if found["rules"][r]["passes"]]
    return _keep(data_dir, "explore.json", found)


def check(data_dir: Path) -> dict:
    """The rules that got there, once, on the years kept apart."""
    if _file(data_dir, "check.json").exists():
        raise SystemExit("Already checked: a check runs once (data/research/night-and-day).")
    if not _file(data_dir, "explore.json").exists():
        raise SystemExit("Run --explore first.")
    finalists = json.loads(_file(data_dir, "explore.json").read_text())["finalists"]
    if not finalists:
        return _keep(data_dir, "check.json", {"run": str(datetime.now(ET).date()), "finalists": []})
    z = statistics.NormalDist().inv_cdf(1 - 0.05 / len(finalists))
    found = {"run": str(datetime.now(ET).date()), "finalists": finalists}
    return _keep(data_dir, "check.json", found | run(data_dir, finalists, list(CHECK), z))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--stocks", action="store_true")
    parser.add_argument("--auctions", choices=("explore", "check"))
    parser.add_argument("--explore", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()

    def log(line: str) -> None:
        print(line, flush=True)

    if args.stocks or args.auctions:
        _still_open(args.data)
    if args.stocks:
        fetch_stocks(args.data, log=log)
    if args.auctions:
        spans = [EXPLORE] if args.auctions == "explore" else list(CHECK)
        fetch_all_auctions(args.data, spans, log=log)
    if args.explore:
        print(json.dumps(explore(args.data), indent=1))
    if args.check:
        print(json.dumps(check(args.data), indent=1))


if __name__ == "__main__":
    main()
