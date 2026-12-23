"""Taking the other side in the auctions (docs/AUCTION-FADE.md, its plan written first; 2026-12-22,
the owner: "extensive research on this bot ... possibly find an edge"). At the opening and the
closing auction a small order pays no spread, and some people have to trade whatever the price is.
`open` waits there with limit orders each morning, far from where a stock should open, and is out
at the close; `close` does the same at the closing auction and is out at the next open. `miss`, the
second round, goes by the last trade before 4:00: how far the closing auction itself lands off it.

The stocks are night_and_day.py's: the 1,000 most traded of the month before, gone companies
included. Each fill is hedged with SPY. `explore` runs a round's versions on 2023-2024; `check`
runs what got there once, on 2020-2022 and 2025-2026. It only measures: nothing here trades.

    uv run python -m spy0dte.auction_fade --fetch explore | check
    uv run python -m spy0dte.auction_fade --explore 1 | 2
    uv run python -m spy0dte.auction_fade --check
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import threading
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from functools import cached_property, partial
from pathlib import Path

import numpy as np

from spy0dte import history, in_play
from spy0dte import night_and_day as nd
from spy0dte.models import ET
from spy0dte.the_one import SEC_FEE, TAF

FOLDER = Path("research") / "auction-fade"
PRICES = Path(history.HISTORY_DIR) / history.ALPACA / "auction-fade"  # fetchable again
EXPLORE = (date(2023, 1, 1), date(2024, 12, 31))
CHECK = ((date(2020, 1, 1), date(2022, 12, 31)), (date(2025, 1, 1), nd.LAST))

SESSIONS, LEAST = 20, 15  # how far back "usual" looks, and the fewest it's worked out from
LEAST_DOLLARS = 100_000.0  # an auction that traded less doesn't count
MOST = 1 / 20  # of the day's money in one fill
COST = nd.COST  # of the money, on every purchase and every sale, the stock's and SPY's
BORROW = nd.BORROW  # a year, on what's short overnight
BEFORE_OPEN = time(9, 27)  # SPY's price then is what a stock's fair open goes by
NEWS_BY = time(9, 22)  # a story takes five minutes to be of use, as the bot's do
# At 3:49 the closing orders go in: the New York Stock Exchange stops taking them at 3:50.
LATE = time(15, 45), time(15, 48, 59)  # where its last price before then is looked for
LAST = time(15, 55), time(15, 59, 59)  # and before 4:00, for `miss`
LEAST_AWAY = 0.001  # `miss` never waits closer than this: in and out cost about half of it
LEFT_OUT = (date(2023, 1, 24),)  # NYSE's opening auctions failed and it cancelled the trades
WINDOWS = {"late": LATE, "last": LAST}
BATCH = 300  # symbols a request

OPEN, CLOSE, MISS = "open", "close", "miss"
AUCTION = {OPEN: OPEN, CLOSE: CLOSE, MISS: CLOSE}
# Each version: the rule, how many usual moves away the limits are, only stocks without news.
VERSIONS = {
    "open, 1": (OPEN, 1.0, False),
    "open, 2": (OPEN, 2.0, False),
    "open, 3": (OPEN, 3.0, False),
    "open, 1, no news": (OPEN, 1.0, True),
    "open, 2, no news": (OPEN, 2.0, True),
    "open, 3, no news": (OPEN, 3.0, True),
    "close, 2": (CLOSE, 2.0, False),
    "close, 3": (CLOSE, 3.0, False),
    "miss, 2": (MISS, 2.0, False),
    "miss, 3": (MISS, 3.0, False),
    "miss, 5": (MISS, 5.0, False),
}
ROUNDS = {1: [v for v in VERSIONS if VERSIONS[v][0] != MISS],
          2: [v for v in VERSIONS if VERSIONS[v][0] == MISS]}  # fmt: skip
EXPLORED = {1: "explore.json", 2: "explore-2.json"}


def _path(data_dir: Path, name: str) -> Path:
    return data_dir / PRICES / name


# --- the data ---


def biggest(prints: list[dict]) -> tuple[float, float]:
    """An auction's price and dollars, by the print with the most shares, which is the stock's
    own exchange's."""
    best = max(prints, key=lambda a: a.get("s") or 0, default=None)
    if not best or not best.get("p"):
        return math.nan, 0.0
    return float(best["p"]), float(best["p"]) * float(best.get("s") or 0)


def names_of(stocks: nd.Stocks, k: int) -> list[str]:
    """The stocks traded in the `k`th month: the most traded of the month before."""
    return [stocks.raw.symbols[i] for i in nd.universe(stocks.raw, stocks.months[k - 1].columns)]


def _month_file(data_dir: Path, what: str, key: tuple[int, int]) -> Path:
    return _path(data_dir, f"{what}/{key[0]}-{key[1]:02d}.npz")


def fetch_auctions(data_dir: Path, stocks: nd.Stocks, k: int, keys=None, get=None) -> None:
    """Both auctions, price and dollars, of a month's stocks and SPY, to the next month's first
    session, where its last night ends."""
    path = _month_file(data_dir, "auctions", stocks.months[k].key)
    if path.exists():
        return
    names = names_of(stocks, k) + ["SPY"]
    columns = stocks.months[k].columns
    days = [stocks.raw.days[j] for j in columns]
    if columns[-1] + 1 < len(stocks.raw.days):
        days.append(stocks.raw.days[columns[-1] + 1])
    got = nd.auction_prints(names, days[0], days[-1], keys, get)
    table = np.full((4, len(names), len(days)), np.nan)
    for i, s in enumerate(names):
        for j, d in enumerate(days):
            if a := got.get(s, {}).get(d):
                table[:, i, j] = *biggest(a["o"]), *biggest(a["c"])
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(path, symbols=np.array(names), days=np.array([str(d) for d in days]),
                        open=table[0], open_dollars=table[1], close=table[2],
                        close_dollars=table[3])  # fmt: skip


def fetch_late(data_dir: Path, stocks: nd.Stocks, k: int, keys=None, get=None,
               what: str = "late") -> None:  # fmt: skip
    """Each stock's last price before 3:49 (or, for "last", before 4:00) on every day of a month,
    for the month's own stocks and the next month's (which look back into it)."""
    path, window = _month_file(data_dir, what, stocks.months[k].key), WINDOWS[what]
    if path.exists():
        return
    keys = in_play._keys(keys)
    names = set(names_of(stocks, k + 1))
    if k:
        names |= set(names_of(stocks, k))
    symbols = sorted(names)
    days = [stocks.raw.days[j] for j in stocks.months[k].columns]
    place = {s: i for i, s in enumerate(symbols)}
    table = np.full((len(symbols), len(days)), np.nan)
    for j, d in enumerate(days):
        if history.early_close(d):
            continue  # it closes at 1 PM: there's no 3:49
        for n in range(0, len(symbols), BATCH):
            query = in_play._query(symbols[n : n + BATCH], "1Min",
                                   *(in_play._at(d, t) for t in window))  # fmt: skip
            for page in in_play.bars_pages(query, keys, get):
                for s, bars in page.items():
                    if bars:  # in order, so the last page's last bar stands
                        table[place[s], j] = bars[-1]["c"]
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(path, symbols=np.array(symbols), days=np.array([str(d) for d in days]),
                        price=table)  # fmt: skip


def fetch_spy(data_dir: Path, spans: Iterable[tuple[date, date]], keys=None, get=None) -> None:
    """SPY's last price before 9:27 each morning of the spans, and its daily candles as traded and
    adjusted for its dividends."""
    keys = in_play._keys(keys)
    for adjustment in ("raw", "all"):
        path = _path(data_dir, f"spy-{adjustment}.npz")
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            in_play.save_daily(path, nd.fetch_candles(["SPY"], nd.FIRST, nd.LAST, adjustment, keys,
                                                      get, log=lambda _: None))  # fmt: skip
    path = _path(data_dir, "spy-before-open.json")
    kept = json.loads(path.read_text()) if path.exists() else {}
    for first, last in spans:
        for year in range(first.year, last.year + 1):
            a, b = max(first, date(year, 1, 1)), min(last, date(year, 12, 31))
            if any(str(a) <= d <= str(b) for d in kept):
                continue
            query = in_play._query(
                ["SPY"], "1Min", in_play._at(a, time(4)), nd._latest(b, time(9, 30))
            )
            for page in in_play.bars_pages(query, keys, get):
                for bar in page.get("SPY") or []:
                    t = datetime.fromisoformat(bar["t"].replace("Z", "+00:00")).astimezone(ET)
                    if t.time() < BEFORE_OPEN:  # a bar is named for the minute it starts
                        kept[str(t.date())] = bar["c"]
    path.write_text(json.dumps(kept))


def fetch(data_dir: Path, spans: list[tuple[date, date]], keys=None, get=None, log=print) -> None:
    stocks = nd.load_stocks(data_dir)
    fetch_spy(data_dir, spans, keys, get)
    log("  SPY kept")
    ks = nd.traded_months(stocks, spans)
    jobs: list[tuple] = [(fetch_auctions, k) for k in ks]
    for what in WINDOWS:
        back = sorted({m for n in ks for m in (n - 1, n)})
        jobs += [(partial(fetch_late, what=what), k) for k in back]
    done, lock = [0], threading.Lock()

    def one(job) -> None:
        job[0](data_dir, stocks, job[1], keys, get)
        with lock:
            done[0] += 1
            if done[0] % 10 == 0 or done[0] == len(jobs):
                log(f"  {done[0]} of {len(jobs)} months' files")

    with ThreadPoolExecutor(in_play.WORKERS) as pool:
        list(pool.map(one, jobs))


def new_names(data_dir: Path) -> dict[str, str]:
    """{a company's old symbol: its last one}: the news was tagged with the symbol of the time."""
    raw = nd.load_candles(nd._path(data_dir, "traded.npz"))
    lasts = [int(np.flatnonzero(row > 0)[-1]) if (row > 0).any() else -1 for row in raw.close]
    out: dict[str, str] = {}
    for month in nd.months(raw.days):
        seen: dict[bytes, int] = {}
        close, volume = raw.close[:, month.columns], raw.volume[:, month.columns]
        for r in np.flatnonzero((volume > 0).sum(axis=1) >= nd.LEAST_SESSIONS):
            other = seen.setdefault(close[r].tobytes() + volume[r].tobytes(), int(r))
            if other != r:
                old, new = sorted((other, int(r)), key=lambda i: lasts[i])
                out[raw.symbols[old]] = raw.symbols[new]
    return out | {"SIVB": "SIVBQ", "FRC": "FRCB"}


def with_news(data_dir: Path, mornings: Iterable[tuple[date, date]],
              renamed: dict[str, str]) -> dict[date, set[str]]:  # fmt: skip
    """{morning: the stocks with a story of their own, tagged with them alone, since the last
    session's close and before 9:22}, for each (last session, morning)."""
    kept: dict[date, list[tuple[datetime, str]]] = {}
    out: dict[date, set[str]] = {}
    for before, day in mornings:
        closed = time(13) if history.early_close(before) else time(16)
        start, end = in_play._at(before, closed), in_play._at(day, NEWS_BY)
        days = [before + timedelta(days=n) for n in range((day - before).days + 1)]
        kept = {d: kept[d] if d in kept else _stories(data_dir, d) for d in days}
        names = {s for d in days for at, s in kept[d] if start <= at < end}
        for _ in range(3):  # a company can have changed its symbol more than once
            names = {renamed.get(s, s) for s in names}
        out[day] = names
    return out


def _stories(data_dir: Path, day: date) -> list[tuple[datetime, str]]:
    from spy0dte import stock_news

    return [(datetime.fromisoformat(story["created_at"].replace("Z", "+00:00")), tags[0])
            for story in stock_news.load_news(data_dir, day) or []
            if len(tags := story.get("symbols") or []) == 1]  # fmt: skip


# --- a month's trades ---


@dataclass(frozen=True)
class Fill:
    day: date  # of the auction it filled in
    symbol: str
    side: int  # 1 bought, -1 sold short
    gross: float  # after the hedge and before costs, as a share of its money
    cost: float


class Market:
    """The stocks' and SPY's daily candles, and how much each stock's nights usually vary."""

    def __init__(self, stocks: nd.Stocks, spy_raw: in_play.Daily, spy_all: in_play.Daily,
                 before_open: dict[date, float]) -> None:  # fmt: skip
        self.stocks, self.before_open = stocks, before_open
        days = stocks.raw.days
        self.spy = {
            name: _aligned(d.days, getattr(d, field)[0], days)
            for name, d, field in (("close", spy_raw, "close"), ("adj open", spy_all, "open"),
                                   ("adj close", spy_all, "close"))
        }  # fmt: skip

    @cached_property
    def event(self) -> np.ndarray:
        """What each day's prices are multiplied by to be in the terms of the day before: one, but
        for a split or a dividend."""
        f = self.stocks.factor
        with np.errstate(invalid="ignore", divide="ignore"):
            change = f[:, 1:] / f[:, :-1]
        change = np.where(np.isfinite(change) & (np.abs(change - 1) >= nd.EVENT), change, 1.0)
        return np.hstack([np.ones((len(f), 1)), change])

    @cached_property
    def last_close(self) -> np.ndarray:
        """Each stock's last close in each day's own terms (nothing where it didn't trade)."""
        close = self.stocks.raw.close.astype(np.float64)
        out = np.full(close.shape, np.nan)
        out[:, 1:] = close[:, :-1] / self.event[:, 1:]
        return out

    @cached_property
    def spy_night(self) -> np.ndarray:
        out = np.full(len(self.stocks.raw.days), np.nan)
        out[1:] = self.spy["adj open"][1:] / self.spy["adj close"][:-1] - 1
        return out

    @cached_property
    def usual_night(self) -> np.ndarray:
        """How much each stock's nights varied, less SPY's, over the sessions before each day."""
        with np.errstate(invalid="ignore", divide="ignore"):
            nights = self.stocks.raw.open / self.last_close - 1 - self.spy_night
        return varied(nights)

    def spy_moved(self, j: int) -> float | None:
        """SPY's move from its last close to 9:27, its dividend allowed for."""
        price = self.before_open.get(self.stocks.raw.days[j])
        if price is None or not j:
            return None
        close, adj = self.spy["close"], self.spy["adj close"]
        event = (adj[j] / close[j]) / (adj[j - 1] / close[j - 1])
        event = event if abs(event - 1) >= nd.EVENT else 1.0
        moved = price * event / close[j - 1] - 1
        return float(moved) if math.isfinite(moved) else None


def _aligned(have: list[date], values: np.ndarray, days: list[date]) -> np.ndarray:
    place = dict(zip(have, values.astype(np.float64), strict=True))
    return np.array([place.get(d, np.nan) for d in days])


def varied(moves: np.ndarray) -> np.ndarray:
    """Each row's standard deviation over the `SESSIONS` columns before each one, from at least
    `LEAST` of them."""
    out = np.full(moves.shape, np.nan)
    for j in range(1, moves.shape[1]):
        back = moves[:, max(0, j - SESSIONS) : j]
        there = np.isfinite(back)
        n = there.sum(axis=1)
        ok = n >= LEAST
        if ok.any():
            x = np.where(there, back, 0.0)[ok]
            mean = x.sum(axis=1) / n[ok]
            square = (np.where(there[ok], back[ok] - mean[:, None], 0.0) ** 2).sum(axis=1)
            out[ok, j] = np.sqrt(square / (n[ok] - 1))
    return out


@dataclass
class Month:
    """A month's auctions: `prices` as night_and_day.py follows a trade through them, and the
    dollars each auction traded."""

    k: int
    names: list[str]
    prices: nd.Prices
    open_dollars: np.ndarray
    close_dollars: np.ndarray


def load_month(data_dir: Path, stocks: nd.Stocks, k: int) -> Month:
    with np.load(_month_file(data_dir, "auctions", stocks.months[k].key)) as f:
        names = [str(s) for s in f["symbols"]]
        opened, closed = f["open"], f["close"]
        open_dollars, close_dollars = f["open_dollars"], f["close_dollars"]
    columns = stocks.months[k].columns
    reach = columns + ([columns[-1] + 1] if opened.shape[1] > len(columns) else [])
    opens, closes = {}, {}
    for i, s in enumerate(names):
        o, c = opened[i].copy(), closed[i].copy()
        if (row := stocks.row.get(s)) is not None:
            low, high = (getattr(stocks.raw, q)[row, reach] for q in ("low", "high"))
            for mine, daily in (
                (o, stocks.raw.open[row, reach]),
                (c, stocks.raw.close[row, reach]),
            ):
                # A print outside the day's own range is an error in the data: the candle's price
                # is for getting out, and an order never fills on it (its dollars are nothing).
                wrong = ~((mine >= low * 0.999) & (mine <= high * 1.001))
                dollars = open_dollars if mine is o else close_dollars
                dollars[i][wrong] = 0.0
                mine[:] = np.where(wrong, daily, mine)
                mine[~(daily > 0)] = np.nan
        opens[s], closes[s] = o, c
    prices = nd.Prices(stocks, columns, opens, closes, 1.0)
    return Month(k, names[:-1], prices, open_dollars, close_dollars)


def _fees(stock_price: float, spy_price: float) -> float:
    """Two auctions for the stock and two trades of SPY, and the fees on the one sale of each."""
    return 4 * COST + 2 * SEC_FEE + TAF * (1 / stock_price + 1 / spy_price)


def at_the_open(market: Market, month: Month, j: int, away: float,
                left_out: set[str] = frozenset()) -> list[Fill]:  # fmt: skip
    """The fills of a morning's limit orders, out at that day's close. `left_out` had news."""
    p, column = month.prices, month.prices.columns[j]
    day, moved = market.stocks.raw.days[column], market.spy_moved(column)
    spy = p.day("SPY", j)
    if day in LEFT_OUT or moved is None or spy is None:
        return []
    out = []
    for i, s in enumerate(month.names):
        row, price = market.stocks.row[s], p.open[s][j]
        fair = market.last_close[row, column] * (1 + moved)
        usual = market.usual_night[row, column]
        if s in left_out or not month.open_dollars[i, j] >= LEAST_DOLLARS:
            continue
        side = beyond(price, fair, away * usual)
        if side and (made := p.day(s, j)) is not None:
            out.append(Fill(day, s, side, side * (made - spy), _fees(price, p.open["SPY"][j])))
    return out


def beyond(price: float, fair: float, away: float) -> int:
    """1 if an auction's price is under the limit to buy, -1 if it's over the one to sell short,
    and 0 if neither filled (or there was no order)."""
    if not (fair > 0 and away > 0 and price > 0):
        return 0
    return 1 if price < fair * (1 - away) else -1 if price > fair * (1 + away) else 0


def at_the_close(market: Market, month: Month, j: int, away: float, late: np.ndarray,
                 finish: np.ndarray, least: float = 0.0) -> list[Fill]:  # fmt: skip
    """The fills of an afternoon's limit orders, out at the next open. `late` is each stock's
    price at 3:49 that day (or its last before 4:00), `finish` how much the auction usually varies
    from it, and `least` the closest a limit waits."""
    p, column = month.prices, month.prices.columns[j]
    days = market.stocks.raw.days
    spy = p.night("SPY", j)
    if spy is None or history.early_close(days[column]) or days[column + 1] in LEFT_OUT:
        return []
    # One of the two is short overnight: the stock, or SPY behind a stock that was bought.
    borrowed = BORROW * (days[column + 1] - days[column]).days / 365
    out = []
    for i, s in enumerate(month.names):
        price = p.close[s][j]
        if not month.close_dollars[i, j] >= LEAST_DOLLARS:
            continue
        # A stock with too few sessions behind it has no usual, so no order (NaN stays NaN).
        side = beyond(price, late[i], np.maximum(away * finish[i], least))
        if side and (made := p.night(s, j)) is not None:
            cost = _fees(price, p.close["SPY"][j]) + borrowed
            out.append(Fill(days[column], s, side, side * (made - spy), cost))
    return out


class Late:
    """The prices at 3:49 (or, for "last", the last before 4:00), and how much the move from there
    to the closing auction usually varies."""

    def __init__(self, data_dir: Path, stocks: nd.Stocks, months: Iterable[int],
                 what: str = "late") -> None:  # fmt: skip
        shape = (len(stocks.raw.symbols), len(stocks.raw.days))
        self.price = np.full(shape, np.nan)
        for k in sorted({m for n in months for m in (n - 1, n)}):
            path = _month_file(data_dir, what, stocks.months[k].key)
            if path.exists():
                with np.load(path) as f:
                    rows = [stocks.row[str(s)] for s in f["symbols"]]
                    self.price[np.ix_(rows, stocks.months[k].columns)] = f["price"]
        with np.errstate(invalid="ignore", divide="ignore"):
            self.finish = varied(stocks.raw.close / self.price - 1)


# --- judging ---


def day_result(fills: list[Fill], net: bool = True) -> float:
    """A day's result on its money, in hundredths of a percent: split equally among its fills, none
    getting more than `MOST` of it."""
    share = min(MOST, 1 / len(fills)) if fills else 0.0
    return 1e4 * share * sum(f.gross - (f.cost if net else 0.0) for f in fills)


def one_side(fills: dict[date, list[Fill]], side: int) -> dict | None:
    """What the buys, or the shorts, made each before costs: averaged by day, then over the days."""
    each = [1e4 * statistics.fmean(v) for f in fills.values()
            if (v := [x.gross for x in f if x.side == side])]  # fmt: skip
    if len(each) < 2:
        return None
    mean, se = statistics.fmean(each), statistics.stdev(each) / math.sqrt(len(each))
    return {"fills": sum(x.side == side for f in fills.values() for x in f),
            "a fill": round(mean, 2), "t": round(mean / se, 2) if se else None}  # fmt: skip


def run(data_dir: Path, spans: list[tuple[date, date]], z: float,
        versions: Iterable[str] = tuple(VERSIONS)) -> dict:  # fmt: skip
    """Every version over the spans' months, and the results each is judged by."""
    stocks = nd.load_stocks(data_dir)
    before = json.loads(_path(data_dir, "spy-before-open.json").read_text())
    market = Market(stocks, nd.load_candles(_path(data_dir, "spy-raw.npz")),
                    nd.load_candles(_path(data_dir, "spy-all.npz")),
                    {date.fromisoformat(d): p for d, p in before.items()})  # fmt: skip
    ks = nd.traded_months(stocks, spans)
    late, last = (Late(data_dir, stocks, ks, what) for what in WINDOWS)
    days = stocks.raw.days
    mornings = [(days[c - 1], days[c]) for k in ks for c in stocks.months[k].columns]
    news = with_news(data_dir, mornings, new_names(data_dir))
    versions = list(versions)
    fills: dict[str, dict[date, list[Fill]]] = {v: {} for v in versions}
    for k in ks:
        month = load_month(data_dir, stocks, k)
        rows = [stocks.row[s] for s in month.names]
        for j, column in enumerate(month.prices.columns):
            if column + 1 >= len(days):
                continue  # the data's last day has no morning after it
            day = days[column]
            for v in versions:
                rule, away, quiet = VERSIONS[v]
                if rule == OPEN:
                    got = at_the_open(market, month, j, away, news[day] if quiet else frozenset())
                else:
                    by, least = (last, LEAST_AWAY) if rule == MISS else (late, 0.0)
                    got = at_the_close(market, month, j, away, by.price[rows, column],
                                       by.finish[rows, column], least)  # fmt: skip
                fills[v][day] = got
    return {v: judged(fills[v], spans, z) for v in versions}


def judged(fills: dict[date, list[Fill]], spans: list[tuple[date, date]], z: float) -> dict:
    days = sorted(fills)
    net = [day_result(fills[d]) for d in days]
    each = [f for d in days for f in fills[d]]
    return nd.judged(net, days, spans, z) | {
        "worst fall": nd._fall(net),
        "years": {str(y): round(statistics.fmean([v for v, d in zip(net, days, strict=True)
                                                  if d.year == y]), 2)
                  for y in sorted({d.year for d in days})},
        "described": {
            "fills a day": round(len(each) / len(days), 1),
            "days without a fill": sum(not fills[d] for d in days),
            "money at work": round(statistics.fmean(min(1, MOST * len(fills[d])) for d in days), 3),
            "before costs": nd.described([day_result(fills[d], net=False) for d in days], days,
                                         spans),
            "cost of a fill": round(1e4 * statistics.fmean(f.cost for f in each), 2)
            if each else None,
            "buys, before costs": one_side(fills, 1),
            "shorts, before costs": one_side(fills, -1),
        },
    }  # fmt: skip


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


def finalists(found: dict) -> list[str]:
    """The versions that got there, one an auction: the one with the highest t-statistic."""
    out = []
    for auction in (OPEN, CLOSE):
        there = [v for v in found if AUCTION[VERSIONS[v][0]] == auction and found[v]["passes"]]
        if there:
            out.append(max(there, key=lambda v: found[v]["t"]))
    return out


def tried(of: int) -> int:
    """How many versions had been tried on the exploring years by the end of a round."""
    return sum(len(ROUNDS[r]) for r in ROUNDS if r <= of)


def explore(data_dir: Path, of: int = 1) -> dict:
    """A round's versions on the exploring years, its bar counting the rounds before it."""
    _still_open(data_dir)
    z = statistics.NormalDist().inv_cdf(1 - 0.05 / tried(of))
    years = [(date(y, 1, 1), date(y, 12, 31)) for y in (2023, 2024)]
    found = run(data_dir, years, z, ROUNDS[of])
    return _keep(data_dir, EXPLORED[of], {"finalists": finalists(found), "versions": found})


def check(data_dir: Path) -> dict:
    """The versions that got there, once, on the years kept apart."""
    if _file(data_dir, "check.json").exists():
        raise SystemExit("Already checked: a check runs once (data/research/auction-fade).")
    if not all(_file(data_dir, name).exists() for name in EXPLORED.values()):
        raise SystemExit("Run --explore 1 and --explore 2 first.")
    rounds = [json.loads(_file(data_dir, name).read_text()) for name in EXPLORED.values()]
    chosen = finalists({v: r["versions"][v] for r in rounds for v in r["finalists"]})
    kept = {"run": str(datetime.now(ET).date()), "finalists": chosen}
    if not chosen:
        return _keep(data_dir, "check.json", kept)
    z = statistics.NormalDist().inv_cdf(1 - 0.05 / len(chosen))
    found = run(data_dir, list(CHECK), z)
    beside = {v: {k: x for k, x in r.items() if k not in ("passes", "low")}
              for v, r in found.items() if v not in chosen}  # fmt: skip
    return _keep(data_dir, "check.json",
                 kept | {"judged": {v: found[v] for v in chosen}, "described": beside})  # fmt: skip


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--fetch", choices=("explore", "check"))
    parser.add_argument("--explore", type=int, choices=tuple(ROUNDS))
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.fetch:
        _still_open(args.data)
        fetch(args.data, [EXPLORE] if args.fetch == "explore" else list(CHECK),
              log=lambda line: print(line, flush=True))  # fmt: skip
    if args.explore:
        print(json.dumps(explore(args.data, args.explore), indent=1))
    if args.check:
        print(json.dumps(check(args.data), indent=1))


if __name__ == "__main__":
    main()
