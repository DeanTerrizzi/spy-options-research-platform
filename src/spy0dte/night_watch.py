"""The futures through the night (2026-11-17: the owner's "both" to keeping each night's futures
and to being told when they move sharply overnight; docs/BIG-MOVE-DAYS.md, Looking 24/7).

Two jobs, neither of which trades or changes a trade:

- **Keeping** (`keep`, the evening run's step "keep the night's futures"): the one-minute candles
  of `PRODUCTS`, each its most traded month, from tastytrade (read only), into
  data/futures/DAY.csv. A day's file holds what led into that trading day and the day itself:
  from the 4 PM before it to its own 4 PM (`span`). tastytrade gives 8,000 candles a request
  (`CAP`, about five and a half days of minutes), so a night not kept within that is gone. A
  product goes into a day once, and only when its candles reach back over the whole of it; a
  product added to the list is added to the days kept before while tastytrade still has them.
- **Watching** (`tick`, on the backup recorder: every `EVERY` from 4:05 PM to 9:10 AM while
  futures trade, `due`): S&P 500 and Nasdaq futures against the last 4 PM, and the owner's
  phone is told when they cross a level (`FIRST_LEVEL`, then every `STEP` beyond) or move
  `JOLT` within half an hour, each once a night, with the market headlines first seen in the
  hour before. The levels were set from the 37 recorded nights' own range (2026-09-28 to
  11-16), never from trade results: S&P futures reached 1% from the close on about 1 night in
  7, Nasdaq futures 2% on about 1 in 12, and S&P futures' biggest half hour passed 0.75% on
  about 1 in 10. A headline alone is never an alert: the futures say whether it moved the market.

    uv run python -m spy0dte.night_watch --keep    # keep the nights not kept yet
    uv run python -m spy0dte.night_watch --tick    # look at the futures now (if it's the night)
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

from spy0dte.holidays import (
    is_trading_day,
    last_close,
    next_trading_day,
    previous_trading_day,
)
from spy0dte.models import ET

FOLDER = "futures"  # data/futures/DAY.csv: a recording, copied off the disk with the rest
STATE = "night-watch"  # data/night-watch/DAY.json: what the watch saw and said, by night
# The world's markets that trade through the night, every one tastytrade gives candles for
# that bears on SPY's day (2026-11-17, the owner: "use as much data from around the world and
# in the US as possible"; Japan's Nikkei futures aren't offered). Stocks: S&P 500, Nasdaq-100,
# Russell 2000, Dow. Volatility: VIX. Treasuries: 2-, 5-, 10- and 30-year, ultra bond.
# Currencies: yen, euro, pound, Australian, Canadian dollar, franc, peso. Metals: gold,
# silver, copper, platinum. Energy: oil, natural gas, gasoline, heating oil. Crypto: bitcoin,
# ether. Grains: corn, soybeans, wheat.
PRODUCTS = ("ES", "NQ", "RTY", "YM", "VX", "ZT", "ZF", "ZN", "ZB", "UB",
            "6J", "6E", "6B", "6A", "6C", "6S", "6M", "GC", "SI", "HG", "PL",
            "CL", "NG", "RB", "HO", "BTC", "ETH", "ZC", "ZS", "ZW")  # fmt: skip
WATCHED = ("ES", "NQ")
NAMES = {"ES": "S&P 500 futures", "NQ": "Nasdaq futures"}
CAP = 8000  # candles a request
REACH = timedelta(days=6)  # what tastytrade still has, about 5½ days, and a little more
CLOSE = time(16)
WATCH_FROM, WATCH_UNTIL = time(16, 5), time(9, 10)  # (the recorder records from 9:20)
EVERY = timedelta(minutes=5)
FIRST_LEVEL = {"ES": 1.0, "NQ": 2.0}  # % from the last 4 PM
STEP = 1.0
JOLT = 0.75  # % in S&P futures within JOLT_SPAN
JOLT_SPAN = timedelta(minutes=30)
NEWS_SPAN = timedelta(hours=1)
TITLE = "SPY bot: futures overnight"
HEADER = ["symbol", "contract", "start", "open", "high", "low", "close", "volume"]

Bar = tuple[datetime, float, float, float, float]  # start (UTC), open, high, low, close


def span(day: date) -> tuple[datetime, datetime]:
    """What leads into a trading day and the day itself: the 4 PM before it to its own 4 PM."""
    return (datetime.combine(previous_trading_day(day), CLOSE, ET),
            datetime.combine(day, CLOSE, ET))  # fmt: skip


def day_of(start: datetime) -> date:
    """The trading day whose span holds a candle starting at `start`."""
    local = start.astimezone(ET)
    d = local.date()
    if is_trading_day(d) and local.time() < CLOSE:
        return d
    return next_trading_day(d)


def futures_open(now: datetime) -> bool:
    """CME's stock index futures trade Sunday 6 PM to Friday 5 PM (New York), with a break from
    5 to 6 PM each day."""
    local = now.astimezone(ET)
    weekday, t = local.weekday(), local.time()
    if weekday == 5 or (weekday == 4 and t >= time(17)) or (weekday == 6 and t < time(18)):
        return False
    return not time(17) <= t < time(18)


def night_of(now: datetime) -> date | None:
    """While it's the night (4:05 PM to 9:10 AM, or a day the market's closed), the trading
    day it leads into; otherwise None."""
    local = now.astimezone(ET)
    d = local.date()
    if not is_trading_day(d):
        return next_trading_day(d)
    if local.time() < WATCH_UNTIL:
        return d
    if local.time() >= WATCH_FROM:
        return next_trading_day(d)
    return None


def _state_path(data_dir: Path, day: date) -> Path:
    return data_dir / STATE / f"{day}.json"


def load_state(data_dir: Path, day: date) -> dict:
    try:
        return json.loads(_state_path(data_dir, day).read_text())
    except (OSError, ValueError):
        return {"day": str(day), "sent": [], "told": []}


def due(data_dir: Path, now: datetime) -> bool:
    """Whether the watch should look now: the night, futures trading, and EVERY since it last
    looked (a little less, so a look taken a few seconds late isn't skipped)."""
    day = night_of(now)
    if day is None or not futures_open(now):
        return False
    last = load_state(data_dir, day).get("tried_at")  # (a look that failed counts too)
    return last is None or now - datetime.fromisoformat(last) >= EVERY - timedelta(seconds=40)


# --- what's said ---


def reference(bars: list[Bar], at: datetime) -> float | None:
    """The price at `at` (the last session's close): the last candle starting before it, if
    within the hour before."""
    before = [b for b in bars if b[0] < at]
    if not before or before[-1][0] < at - timedelta(hours=1):
        return None
    return before[-1][4]


def levels_crossed(product: str, move: float) -> list[str]:
    """Every level a move (in %) has reached: "ES-1", "ES-2"... or "NQ+2"."""
    keys, level = [], FIRST_LEVEL[product]
    while abs(move) >= level - 1e-9:
        keys.append(f"{product}{'+' if move > 0 else '-'}{level:g}")
        level += STEP
    return keys


def jolt(bars: list[Bar]) -> float | None:
    """S&P futures' move (in %) over the last JOLT_SPAN, if the market traded through it."""
    if len(bars) < 2:
        return None
    last = bars[-1]
    past = [b for b in bars if b[0] <= last[0] - JOLT_SPAN]
    if not past or past[-1][0] < last[0] - JOLT_SPAN - timedelta(minutes=5):
        return (
            None  # (a gap, such as the weekend's, isn't a jolt: it's in the move since the close)
        )
    return (last[4] / past[-1][4] - 1) * 100


def news(bars: dict[str, list[Bar]], prices: dict[str, float | None], sent: set[str]) -> dict:
    """What's new to tell: {"moves": {product: %}, "jolt": % or None, "new": [keys]}."""
    moves = {p: round((bars[p][-1][4] / prices[p] - 1) * 100, 2)
             for p in WATCHED if bars.get(p) and prices.get(p)}  # fmt: skip
    new = [k for p, m in moves.items() for k in levels_crossed(p, m) if k not in sent]
    j = jolt(bars.get("ES", []))
    if j is not None and abs(j) >= JOLT and "jolt" not in sent:
        new.append("jolt")
    return {"moves": moves, "jolt": None if j is None else round(j, 2), "new": new}


def _signed(move: float) -> str:
    return f"{'up' if move > 0 else 'down'} {abs(move):.1f}%"


def _clock(moment: datetime) -> str:
    return moment.astimezone(ET).strftime("%I:%M %p").lstrip("0").replace(":00", "")


def message(found: dict, close_day: date, now: datetime, heads: list[str],
            close: str = "4 PM") -> str:  # fmt: skip
    """The words for the phone, the moves counted from `close` on `close_day`."""
    when = now.astimezone(ET).strftime("%I:%M %p").lstrip("0")
    since = (
        "yesterday's"
        if close_day == now.astimezone(ET).date() - timedelta(days=1)
        else ("today's" if close_day == now.astimezone(ET).date() else f"{close_day:%A}'s")
    )
    moves = found["moves"]
    parts = [f"{NAMES[p]} are {_signed(m)}" for p, m in moves.items()]
    text = f"At {when}, {' and '.join(parts)} since {since} {close} close."
    if "jolt" in found["new"] and found["jolt"] is not None:
        text += f" S&P futures moved {_signed(found['jolt'])} in the last half hour."
    if heads:
        text += " In the news in the last hour: " + "; ".join(heads) + "."
    else:
        text += " No market headline in the last hour."
    return text + " (Only news: nothing trades on it.)"


# --- fetching (tastytrade, read only) ---


async def _fetch(products: tuple[str, ...], since: datetime, wait: float) -> dict:
    from tastytrade import DXLinkStreamer, Session
    from tastytrade.dxfeed import Candle
    from tastytrade.instruments import Future

    from spy0dte.recorder import load_env

    load_env()
    rows: dict[tuple[str, int], list] = {}
    async with Session() as session, DXLinkStreamer(session) as streamer:
        symbols = {}
        for product in products:
            found = await Future.get(session, product_codes=[product])
            found = found if isinstance(found, list) else [found]
            live = [f for f in found if f.expiration_date >= date.today()]
            front = next((f for f in live if f.active_month), None) or min(
                live, key=lambda f: f.expiration_date
            )  # the most traded month, which rolls before the nearest expires
            symbols[front.streamer_symbol] = (product, front.symbol)
        await streamer.subscribe_candle(list(symbols), "1m", start_time=since,
                                        extended_trading_hours=True)  # fmt: skip
        loop = asyncio.get_running_loop()
        last_new = [loop.time()]

        async def listen() -> None:
            async for c in streamer.listen(Candle):
                if not c.open:
                    continue
                product, contract = next(v for s, v in symbols.items()
                                         if c.event_symbol.startswith(s))  # fmt: skip
                key = (product, c.time)
                if key not in rows:
                    last_new[0] = loop.time()
                rows[key] = [product, contract, c.time, float(c.open), float(c.high),
                             float(c.low), float(c.close), float(c.volume or 0)]  # fmt: skip

        task = asyncio.create_task(listen())
        began = loop.time()
        while loop.time() - began < wait:
            await asyncio.sleep(1)
            if rows and loop.time() - last_new[0] > 5:
                break  # the history is in: only the live minute is still changing
        task.cancel()
    out: dict[str, tuple[str, list[list]]] = {}
    for row in sorted(rows.values(), key=lambda r: (r[0], r[2])):
        out.setdefault(row[0], (row[1], []))[1].append(row)
    return out


def fetch_minutes(products: tuple[str, ...], since: datetime, wait: float = 240) -> dict:
    """{product: (contract, [[product, contract, start ms, open, high, low, close, volume]])}."""
    return asyncio.run(_fetch(products, since, wait))


def _bars(rows: list[list]) -> list[Bar]:
    return [(datetime.fromtimestamp(r[2] / 1000, UTC), r[3], r[4], r[5], r[6]) for r in rows]


# --- the watch ---


def tick(data_dir: Path, now: datetime | None = None, fetch=None, send=None, log=print) -> dict:
    """Look at the futures once, and tell the owner what's new (`news`). Keeps what it saw
    in data/night-watch/DAY.json. Returns that."""
    from spy0dte import big_move_days as bm

    now = now or datetime.now(ET)
    day = night_of(now)
    if day is None or not futures_open(now):
        return {}
    state = load_state(data_dir, day) | {"tried_at": now.isoformat()}
    path = _state_path(data_dir, day)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=1))
    closed = last_close(day)  # 1 PM after a half day: there's no 4 PM price then
    got = (fetch or fetch_minutes)(WATCHED, closed - timedelta(minutes=30))
    bars = {p: _bars(rows) for p, (_, rows) in got.items()}
    prices = {p: reference(bars.get(p, []), closed) for p in WATCHED}
    found = news(bars, prices, set(state["sent"]))
    if found["new"]:
        heads = bm.market_headlines(bm.headlines(data_dir, now - NEWS_SPAN, now), most=3)
        heads = [h.split(" ", 2)[-1] for h in heads]  # (without the day and time)
        text = message(found, closed.date(), now, heads, _clock(closed))
        if send is None:
            from spy0dte.notify import notify as send
        send(TITLE, text)
        state["sent"] += found["new"]
        state["told"].append({"at": now.isoformat(), "message": text})
        log(text)
    state |= {"checked_at": now.isoformat(), "moves": found["moves"], "jolt": found["jolt"],
              "reference": prices}  # fmt: skip
    path.write_text(json.dumps(state, indent=1))
    return state


# --- the keeping ---


def last_complete(now: datetime) -> date:
    """The latest trading day whose span is over."""
    local = now.astimezone(ET)
    d = local.date()
    if is_trading_day(d) and local.time() >= time(16, 1):
        return d
    return previous_trading_day(d)


def _kept(path: Path) -> list[list[str]]:
    with path.open(newline="") as f:
        return list(csv.reader(f))[1:]


def keep(data_dir: Path, now: datetime | None = None, fetch=None, log=print) -> str:
    """Each trading day whose span is over and whose candles tastytrade still has, into
    data/futures/DAY.csv, and to a day already kept the products added to `PRODUCTS` since.
    A product's candles go into a day only when they reach over the whole of its span, and a
    product kept in a day is never written again. Returns what it did, in a few words."""
    now = now or datetime.now(ET)
    folder = data_dir / FOLDER
    last = last_complete(now)
    days, d = [], day_of(now - REACH)
    while d <= last:
        days.append(d)
        d = next_trading_day(d)
    have = {d: {r[0] for r in _kept(folder / f"{d}.csv")} if (folder / f"{d}.csv").exists()
            else set() for d in days}  # fmt: skip
    wanting = [d for d in days if not set(PRODUCTS) <= have[d]]
    if not wanting:
        return "nothing new to keep"
    since = span(wanting[0])[0]
    got = (fetch or fetch_minutes)(PRODUCTS, since)
    if not got:
        return "no candles came"
    added: dict[date, dict[str, list[list]]] = {}
    for product, (_, rows) in got.items():
        # A product that hit the cap only reaches back to its first candle
        reach = datetime.fromtimestamp(rows[0][2] / 1000, UTC) if len(rows) >= CAP else since
        for r in rows:
            d = day_of(datetime.fromtimestamp(r[2] / 1000, UTC))
            if d in wanting and product not in have[d] and span(d)[0] >= reach:
                added.setdefault(d, {}).setdefault(product, []).append(r)
    new_days, more = [], []
    for d in sorted(added):
        path = folder / f"{d}.csv"
        (more if path.exists() else new_days).append(d)
        rows = _kept(path) if path.exists() else []
        for product_rows in added[d].values():
            rows += [[r[0], r[1], datetime.fromtimestamp(r[2] / 1000, UTC).isoformat(),
                      *(str(v) for v in r[3:])] for r in product_rows]  # fmt: skip
        folder.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(".part")
        with part.open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(HEADER)
            w.writerows(sorted(rows, key=lambda r: (r[0], r[2])))
        part.replace(path)
    missing = [p for p in PRODUCTS if p not in got]
    words = (f"kept {len(new_days)} day{'s' if len(new_days) != 1 else ''} of futures"
             + (f" ({new_days[0]} to {new_days[-1]})" if new_days else ""))  # fmt: skip
    if more:
        words += f"; added markets to {len(more)} kept before"
    if missing:
        words += f"; none came for {', '.join(missing)}"
    log(words)
    return words


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--keep", action="store_true")
    parser.add_argument("--tick", action="store_true")
    parser.add_argument("--data", default="data")
    args = parser.parse_args()
    data_dir = Path(args.data)
    if args.keep:
        keep(data_dir)
    if args.tick:
        tick(data_dir, log=lambda line: print(f"[night watch] {line}"))


if __name__ == "__main__":
    main()
