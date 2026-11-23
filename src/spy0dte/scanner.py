"""The scanner (docs/STOCK-NEWS.md, its last part; 2026-11-15, the owner: "a scanner for all stock
market tickers ... trade certain tickers based on news ... more focused on the ticker's individual
news that affects them").

While the bot trades, the service keeps it running in its own process (`daily._scanner_if_due`),
so nothing it does can touch the trading. It only watches and records: it never sends an order.

- At its start, the day's stocks (`stocks_of`): stock_news.py's universe (listed stocks at $10 or
  more trading a million shares a day), from Alpaca's daily candles of the sessions before today,
  kept in data/scanner/universe/DAY.json.
- Every minute (`Scanner.tick`):
  - every new story on Alpaca's news feed, with when it was seen (data/scanner/news/DAY.jsonl);
  - the stocks with news of their own today (`own_news`: a story tagged with that one stock, since
    the close before), each with its first story's moment and kind (stock_news.py's rules);
  - their quotes from tastytrade (data/scanner/stocks/DAY.csv), and for the `MOST` that moved most
    against their ATR, the bid and ask of their options nearest the money (`STRIKES` each side,
    calls and puts) in the nearest expiration after today (data/scanner/options/DAY.csv);
  - the day's list for the app's Scanner page (data/scanner/list/DAY.json).

The recording is the forward record of stock_news.py's question: once ThetaData's subscription
ends, it's the only source of these stocks' option prices.

    uv run python -m spy0dte.scanner --run      # what the service runs; stops at 4:01 PM
"""

from __future__ import annotations

import argparse
import asyncio
import bisect
import csv
import fcntl
import json
import os
import urllib.parse
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

from spy0dte import history, holidays, in_play, stock_news
from spy0dte.models import ET

FOLDER = Path("scanner")
UNIVERSE = FOLDER / "universe"
NEWS = FOLDER / "news"
STOCKS = FOLDER / "stocks"
OPTIONS = FOLDER / "options"
LIST = FOLDER / "list"
LOCK = FOLDER / "scanner.lock"

UNTIL = time(16, 1)
SCANNER_FROM_TEXT = "9:20 AM"  # the service starts it then, while the bot runs (daily.SCANNER_FROM)
EVERY = 60  # seconds
DAILY_DAYS = 45  # calendar days of daily candles fetched for the day's stocks
MOST = 100  # stocks whose options are recorded, those that moved most against their ATR
STRIKES = 2  # strikes each side of the price
CHAINS_A_TICK = 40  # option chains asked for at most each minute
QUOTES_A_REQUEST = 100  # tastytrade's limit
HEADLINES_KEPT = 20  # each stock's stories in the list


def _path(data_dir: Path, folder: Path, day: date, suffix: str) -> Path:
    return data_dir / folder / f"{day}{suffix}"


def _now() -> datetime:
    return datetime.now(ET)


# --- the day's stocks ---


def stocks_of(data_dir: Path, day: date, keys=None, get=None,
              log=print) -> dict[str, stock_news.Stock]:  # fmt: skip
    """The day's stocks, from the sessions before it (kept once worked out)."""
    path = _path(data_dir, UNIVERSE, day, ".json")
    try:
        kept = json.loads(path.read_text())
        return {s: stock_news.Stock(*v) for s, v in kept.items()}
    except (OSError, ValueError, TypeError):
        pass
    keys = in_play._keys(keys)
    if not (data_dir / in_play.ASSETS).exists():
        in_play.fetch_assets(data_dir, keys, get)
    symbols = in_play.symbols_of(data_dir)
    rows: dict[str, dict[date, list[float]]] = {}
    start = in_play._at(day - timedelta(days=DAILY_DAYS), time(0))
    # (Alpaca's free plan gives nothing from the last 15 minutes)
    end = min(in_play._at(day - timedelta(days=1), time(23, 59)), _now() - timedelta(minutes=20))
    for k in range(0, len(symbols), in_play.DAILY_BATCH):
        query = in_play._query(symbols[k : k + in_play.DAILY_BATCH], "1Day", start, end)
        for page in in_play.bars_pages(query, keys, get):
            for symbol, bars in page.items():
                mine = rows.setdefault(symbol, {})
                for b in bars:
                    mine[in_play._day_of(b)] = [b["o"], b["h"], b["l"], b["c"], b["v"]]
    found = stock_news.universe(in_play._assemble(rows), day) if rows else {}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({s: [v.close, v.atr] for s, v in sorted(found.items())}))
    log(f"Scanner: {len(found)} stocks today.")
    return found


# --- the news ---


def since_of(day: date) -> datetime:
    """When the day's news begins: the close of the session before."""
    before = holidays.previous_trading_day(day)
    return datetime.combine(before, time(13) if history.early_close(before) else time(16), ET)


def new_stories(since: datetime, until: datetime, keys, get=None) -> list[dict]:
    """Every story published from `since` to `until`, oldest first."""
    import time as clock

    get = get or history._alpaca_get
    query = {"start": since.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
             "end": until.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "limit": 50,
             "sort": "asc", "include_content": "false"}  # fmt: skip
    found = []
    while True:
        url = f"{stock_news.NEWS_URL}?{urllib.parse.urlencode(query)}"
        data = in_play._get_retrying(url, keys, get, clock.sleep)
        found += [{k: s.get(k) for k in stock_news.KEPT} for s in data.get("news") or []]
        token = data.get("next_page_token")
        if not token:
            return found
        query["page_token"] = token


@dataclass
class Own:
    """A stock with news of its own today."""

    symbol: str
    moment: str  # overnight or session
    published: datetime
    kind: str
    stories: list[dict] = field(default_factory=list)  # {at, headline, kind}, oldest first
    at_news: float | None = None  # its price when its first story came out


def own_news(day: date, stocks: dict, stories: list[dict], now: datetime) -> dict[str, Own]:
    """The stocks with news of their own on `day` by `now`: the first story's moment and kind
    as stock_news.py has them (a story after 2:50 PM counts as news, not as a moment)."""
    since = since_of(day)
    found: dict[str, Own] = {}
    for story in stories:
        symbols = story.get("symbols") or []
        if len(symbols) != 1 or symbols[0] not in stocks:
            continue
        try:
            at = stock_news._published(story)
        except (KeyError, ValueError, AttributeError):
            continue
        if not since <= at <= now:
            continue
        headline = story.get("headline") or ""
        kind = stock_news.kind_of(headline)
        moment = "overnight" if at.time() < time(9, 30) or at.date() < day else "session"
        mine = found.setdefault(symbols[0], Own(symbols[0], moment, at, kind))
        mine.stories.append({"at": at.isoformat(), "headline": headline, "kind": kind})
    for mine in found.values():
        mine.stories.sort(key=lambda s: s["at"])
    return found


# --- quotes ---


def _number(value) -> float | None:
    try:
        found = float(value)
    except (TypeError, ValueError):
        return None
    return found if found == found else None  # NaN: none


def _compact(option: str) -> str:
    """tastytrade's "AAPL  261118C00345000" as the bot writes it, "AAPL261118C00345000"."""
    return option.replace(" ", "")


def near_strikes(strikes: list[tuple[float, str, str]], price: float) -> list[tuple]:
    """The `STRIKES` strikes each side of `price` (and the nearest), as listed."""
    ordered = sorted(strikes)
    k = bisect.bisect_left([s[0] for s in ordered], price)
    return ordered[max(0, k - STRIKES) : k + STRIKES]


def nearest(strikes: list[tuple[float, str, str]], price: float) -> tuple | None:
    return min(strikes, key=lambda s: (abs(s[0] - price), s[0])) if strikes else None


def size_of(own: Own, price: float | None, stock: stock_news.Stock) -> float | None:
    start = stock.close if own.moment == "overnight" else own.at_news
    if price is None or start is None or stock.atr <= 0:
        return None
    return abs(price - start) / stock.atr


def row_of(own: Own, stock: stock_news.Stock, quote: dict | None, chain: tuple | None,
           options: dict[str, dict]) -> dict:  # fmt: skip
    """A stock's line on the app's list."""
    price = (quote or {}).get("last") or (quote or {}).get("mid")
    start = stock.close if own.moment == "overnight" else own.at_news
    size = size_of(own, price, stock)
    row = {
        "symbol": own.symbol, "moment": own.moment, "published": own.published.isoformat(),
        "kind": own.kind, "headline": own.stories[0]["headline"] if own.stories else "",
        "count": len(own.stories), "stories": own.stories[-HEADLINES_KEPT:],
        "prev_close": stock.close, "atr": round(stock.atr, 2), "price": price,
        "bid": (quote or {}).get("bid"), "ask": (quote or {}).get("ask"),
        "volume": (quote or {}).get("volume"),
        "change": None if price is None else round(price / stock.close - 1, 5),
        "since_news": None if price is None or not start else round(price / start - 1, 5),
        "size": None if size is None else round(size, 3),
        "jolt": size is not None and size >= stock_news.JOLT[own.moment],
        "up": None if price is None or start is None else price >= start,
        "expires": None, "call": None, "put": None,
    }  # fmt: skip
    if chain is not None and price is not None:
        expires, strikes = chain
        row["expires"] = str(expires)
        at = nearest(strikes, price)
        if at is not None:
            for right, symbol in (("call", at[1]), ("put", at[2])):
                q = options.get(_compact(symbol))
                row[right] = {"strike": at[0], "option": _compact(symbol),
                              "bid": (q or {}).get("bid"), "ask": (q or {}).get("ask")}  # fmt: skip
    return row


STOCK_FIELDS = ("at", "symbol", "bid", "ask", "last", "volume", "day_high", "day_low", "prev_close")
OPTION_FIELDS = ("at", "option", "bid", "ask", "bid_size", "ask_size", "last", "volume")


def _append(path: Path, fields: tuple[str, ...], rows: list[dict]) -> None:
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with open(path, "a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        if new:
            writer.writeheader()
        writer.writerows(rows)


def _write_json(path: Path, found) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_suffix(".tmp")
    scratch.write_text(json.dumps(found))
    scratch.replace(path)


# --- the minute ---


class Scanner:
    def __init__(self, data_dir: Path, day: date, stocks: dict, keys, session=None,
                 news_get=None) -> None:  # fmt: skip
        self.data_dir, self.day, self.stocks, self.keys = data_dir, day, stocks, keys
        self.session = session
        self.news_get = news_get
        self.stories: list[dict] = []
        self.seen: set = set()
        self.chains: dict[str, tuple | None] = {}  # symbol: (expiration, [(strike, call, put)])
        self.at_news: dict[str, float] = {}
        self._load()

    def _load(self) -> None:
        """What's kept of today already (a scanner started again mid-day)."""
        path = _path(self.data_dir, NEWS, self.day, ".jsonl")
        if path.exists():
            for line in path.read_text().splitlines():
                try:
                    story = json.loads(line)
                except ValueError:
                    continue
                if story.get("id") not in self.seen:
                    self.seen.add(story.get("id"))
                    self.stories.append(story)
        listed = _path(self.data_dir, LIST, self.day, ".json")
        try:
            for row in json.loads(listed.read_text()).get("stocks", []):
                if row.get("moment") == "session" and row.get("at_news"):
                    self.at_news[row["symbol"]] = row["at_news"]
        except (OSError, ValueError, AttributeError):
            pass

    def read_news(self, now: datetime) -> int:
        since = since_of(self.day)
        if self.stories:
            latest = max(stock_news._published(s) for s in self.stories)
            since = max(since, latest - timedelta(minutes=2))  # a little overlap: by id
        fresh = []
        for story in new_stories(since, now + timedelta(minutes=1), self.keys, self.news_get):
            if story.get("id") in self.seen:
                continue
            self.seen.add(story.get("id"))
            story["seen"] = now.astimezone(UTC).isoformat()
            fresh.append(story)
        if fresh:
            path = _path(self.data_dir, NEWS, self.day, ".jsonl")
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a") as f:
                for story in fresh:
                    f.write(json.dumps(story) + "\n")
            self.stories += fresh
        return len(fresh)

    async def _quotes(self, equities: list[str], options: list[str]) -> dict[str, dict]:
        from tastytrade.market_data import get_market_data_by_type

        found: dict[str, dict] = {}
        symbols = [("e", s) for s in equities] + [("o", s) for s in options]
        for k in range(0, len(symbols), QUOTES_A_REQUEST):
            part = symbols[k : k + QUOTES_A_REQUEST]
            data = await get_market_data_by_type(
                self.session,
                equities=[s for t, s in part if t == "e"] or None,
                options=[s for t, s in part if t == "o"] or None,
            )
            for m in data:
                bid, ask = _number(m.bid), _number(m.ask)
                found[_compact(m.symbol)] = {
                    "bid": bid, "ask": ask, "last": _number(m.last),
                    "mid": None if bid is None or ask is None else round((bid + ask) / 2, 4),
                    "volume": _number(m.volume), "day_high": _number(m.day_high_price),
                    "day_low": _number(m.day_low_price), "prev_close": _number(m.prev_close),
                    "bid_size": _number(m.bid_size), "ask_size": _number(m.ask_size),
                }  # fmt: skip
        return found

    async def _chain(self, symbol: str) -> tuple | None:
        from tastytrade.instruments import NestedOptionChain

        try:
            chains = await NestedOptionChain.get(self.session, symbol)
        except Exception:  # noqa: BLE001 - no options listed, say
            return None
        chain = next((c for c in chains if c.root_symbol == symbol), chains[0] if chains else None)
        if chain is None:
            return None
        for e in sorted(chain.expirations, key=lambda e: e.expiration_date):
            if e.expiration_date > self.day:
                if (e.expiration_date - self.day).days > stock_news.MAX_DAYS_OUT:
                    return None
                return e.expiration_date, [(float(s.strike_price), s.call, s.put)
                                           for s in e.strikes]  # fmt: skip
        return None

    async def tick(self, now: datetime | None = None) -> dict:
        now = now or _now()
        fresh = self.read_news(now)
        own = own_news(self.day, self.stocks, self.stories, now)
        quotes = await self._quotes(sorted(own), []) if own else {}
        for symbol, mine in own.items():
            q = quotes.get(symbol) or {}
            price = q.get("last") or q.get("mid")
            if mine.moment == "session" and symbol not in self.at_news and price:
                self.at_news[symbol] = price  # its first price after its story was seen
            mine.at_news = self.at_news.get(symbol)

        def moved(symbol: str) -> float:
            q = quotes.get(symbol) or {}
            found = size_of(own[symbol], q.get("last") or q.get("mid"), self.stocks[symbol])
            return -(found or 0.0)

        followed = sorted(own, key=moved)[:MOST]
        new = [s for s in followed if s not in self.chains][:CHAINS_A_TICK]
        for symbol, chain in zip(new, await asyncio.gather(*(self._chain(s) for s in new)),
                                 strict=True):  # fmt: skip
            self.chains[symbol] = chain
        wanted = []
        for symbol in followed:
            q = quotes.get(symbol) or {}
            price = q.get("last") or q.get("mid")
            if self.chains.get(symbol) and price:
                for _, call, put in near_strikes(self.chains[symbol][1], price):
                    wanted += [call, put]
        options = await self._quotes([], wanted) if wanted else {}
        stamp = now.astimezone(UTC).isoformat()
        _append(_path(self.data_dir, STOCKS, self.day, ".csv"), STOCK_FIELDS,
                [{"at": stamp, "symbol": s} | q for s, q in quotes.items()])  # fmt: skip
        _append(_path(self.data_dir, OPTIONS, self.day, ".csv"), OPTION_FIELDS,
                [{"at": stamp, "option": o} | q for o, q in options.items()])  # fmt: skip
        rows = [row_of(own[s], self.stocks[s], quotes.get(s), self.chains.get(s), options)
                | {"at_news": own[s].at_news} for s in own]  # fmt: skip
        rows.sort(key=lambda r: -(r["size"] or 0))
        found = {"day": str(self.day), "made": stamp, "stocks_today": len(self.stocks),
                 "stories": len(self.stories), "stocks": rows}  # fmt: skip
        _write_json(_path(self.data_dir, LIST, self.day, ".json"), found)
        return {"fresh": fresh, "own": len(own), "options": len(options)}


async def run(data_dir: Path, log=print) -> int:
    """The scanner for the rest of today's session, a tick a minute. Never two at once."""
    from tastytrade import Session

    lock_path = data_dir / LOCK
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock = open(lock_path, "a+")  # noqa: SIM115 - held while running
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return 0  # one runs already
    keys = history.alpaca_keys()
    if keys is None:
        log("Scanner: no Alpaca keys, so no news to scan.")
        return 1
    if not (os.environ.get("TT_SECRET") and os.environ.get("TT_REFRESH")):
        from spy0dte.recorder import load_env

        load_env(Path(".env"))
    day = _now().date()
    stocks = stocks_of(data_dir, day, keys, log=log)
    problems = 0
    async with Session() as session:
        scanner = Scanner(data_dir, day, stocks, keys, session)
        last_said = None
        while _now().time() < UNTIL and _now().date() == day:
            try:
                done = await scanner.tick()
                problems = 0
                if last_said is None or _now() - last_said > timedelta(minutes=30):
                    log(f"Scanner: {done['own']} stocks with news of their own, "
                        f"{done['options']} options recorded.")  # fmt: skip
                    last_said = _now()
            except Exception as e:  # noqa: BLE001 - a bad minute mustn't end the day
                problems += 1
                if problems <= 3 or problems % 30 == 0:
                    log(f"Scanner: {type(e).__name__}: {e}")
            wait = EVERY - (_now().second + _now().microsecond / 1e6) + 5
            await asyncio.sleep(max(5.0, wait))
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    if args.run:
        raise SystemExit(asyncio.run(run(args.data, log=lambda m: print(m, flush=True))))


if __name__ == "__main__":
    main()
