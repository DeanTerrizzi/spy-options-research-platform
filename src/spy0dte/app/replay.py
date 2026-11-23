"""Trade replay: what one paper trade's option did while the bot held it, and around it.

For a trade picked on the Today page: the option's bid and ask (a spread's price to
close), what closing at each moment would have left after fees, and SPY's price, from a
few minutes before the entry to half an hour after the exit. Also the best and worst the
trade got while open, and what holding on would have made: 5, 15 and 30 minutes later,
and until the close.

It only reads what was recorded (data/paper, data/quotes, data/bars); nothing is
simulated. Closing is valued the way the simulated broker fills: sell at the bid, buy at
the ask, with the trade's own fees.
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from datetime import datetime, time, timedelta
from pathlib import Path

from spy0dte.models import ET, Fill, Side

BEFORE = timedelta(minutes=5)  # shown before the entry
AFTER = timedelta(minutes=30)  # and after the exit
LATER = (5, 15, 30)  # minutes after the exit: what holding on would have made
MAX_POINTS = 2000  # about one per pixel of the chart: a point every 2 s or more
OPEN, CLOSE = time(9, 30), time(16, 0)
MULTIPLIER = 100


def replay(data_dir: Path, day, strategy: str, opened: datetime) -> dict | None:
    """The replay of `strategy`'s trade opened at `opened` (to the second) on `day`, or
    None if there's no such trade."""
    from spy0dte.report import day_result, strategy_logs
    from spy0dte.strategy import describe_option

    log = strategy_logs(data_dir).get(strategy)
    if log is None or not log.path(day).exists():
        return None
    trade = next(
        (t for t in day_result(log, day).trades if abs(t.opened - opened) < timedelta(seconds=1)),
        None,
    )
    if trade is None:
        return None
    symbols = trade.symbol.split("/")
    fills = sorted(
        (f for f in log.load(day) if f.symbol in symbols and trade.opened <= f.ts <= trade.closed),
        key=lambda f: f.ts,
    )
    held_at, legs, entry_cash = _positions(fills)
    fees = sum(f.fees for f in fills)

    session_open = datetime.combine(day, OPEN, tzinfo=ET)
    session_close = datetime.combine(day, CLOSE, tzinfo=ET)
    quotes, recorded = _quotes(data_dir / "quotes" / f"{day}.csv", set(symbols), session_close)
    start = max(trade.opened - BEFORE, session_open).replace(microsecond=0)
    end = min(trade.closed + AFTER, session_close)
    if recorded is not None:
        end = max(min(end, recorded), trade.closed)  # today: only as far as recorded yet
    end = end.replace(microsecond=0) + timedelta(seconds=1 if end.microsecond else 0)
    step = max(1, math.ceil((end - start).total_seconds() / MAX_POINTS))
    grid = [
        start + timedelta(seconds=s) for s in range(0, int((end - start).total_seconds()) + 1, step)
    ]
    if grid[-1] < end:
        grid.append(end)
    exit_at = bisect_left(grid, trade.closed)  # the first point from the exit on

    def value(position: dict[str, int], at: datetime) -> float | None:
        """What closing `position` at `at` gets (negative: costs), in dollars."""
        total = 0.0
        for symbol, qty in position.items():
            quote = _at(quotes.get(symbol), at)
            if quote is None:
                return None
            bid, ask = quote
            total += qty * (bid if qty > 0 else ask)
        return total * MULTIPLIER

    def pnl_if_closed(at: datetime) -> float | None:
        """The trade's result had it been closed at `at`, after all its fees."""
        if at < trade.closed:
            held, cash = held_at(at)
        else:  # after the exit: had it kept what it held going into the exit
            held, cash = legs, entry_cash
        worth = value(held, at)
        return None if worth is None else cash + worth - fees

    bars = _spy(data_dir / "bars" / f"{day}.csv", start, end)
    times = [_chart_time(t) for t in grid]
    during, later, bid, ask, spy = [], [], [], [], []
    single = len(symbols) == 1
    for i, (t, ct) in enumerate(zip(grid, times, strict=True)):
        # While held, what closing then would have made; at the exit, what it did make;
        # after it, what holding on would have made. The lines meet at the exit.
        pnl = trade.pnl if i == exit_at else pnl_if_closed(t) if t >= trade.opened else None
        during.append(_point(ct, pnl if i <= exit_at else None))
        later.append(_point(ct, pnl if i >= exit_at else None))
        if single:
            quote = _at(quotes.get(symbols[0]), t)
            bid.append(_point(ct, quote[0] if quote else None))
            ask.append(_point(ct, quote[1] if quote else None))
        else:
            worth = value(legs, t)
            bid.append(
                _point(ct, None if worth is None else abs(worth) / _contracts(legs) / MULTIPLIER)
            )
        spy.append(_point(ct, _at(bars, t)))

    # Best and worst from every quote change while held, not just the chart's points.
    moments = {trade.opened} | {
        t for s in symbols if s in quotes for t in quotes[s][0] if trade.opened <= t < trade.closed
    }
    results = [(pnl, t) for t in sorted(moments) if (pnl := pnl_if_closed(t)) is not None]
    results.append((trade.pnl, trade.closed))
    best = max(results, key=lambda x: x[0])
    worst = min(results, key=lambda x: x[0])
    closed_at = trade.closed.astimezone(ET)
    after = []
    for minutes in LATER:
        at = trade.closed + timedelta(minutes=minutes)
        if at <= session_close and recorded is not None and at <= recorded:
            after.append({"minutes": minutes, "pnl": _money(pnl_if_closed(at))})
    at_close = None
    last_minute = session_close - timedelta(minutes=1)
    if closed_at < session_close - timedelta(minutes=5) and recorded and recorded >= last_minute:
        at_close = _money(pnl_if_closed(last_minute))

    credit = entry_cash > 0  # received money to open it: a credit spread
    plan = next(
        (
            p
            for p in log.load_plans(day)
            if abs(datetime.fromisoformat(p["opened"]) - trade.opened) < timedelta(seconds=1)
        ),
        None,
    )  # saved by the paper trader from 10/1/2026 on
    return {
        "strategy": strategy,
        "day": str(day),
        "option": describe_option(trade.symbol),
        "legs": [{"option": describe_option(s), "qty": q, "symbol": s} for s, q in legs.items()],
        "contracts": _contracts(legs),
        "credit": credit,
        "opened": trade.opened.astimezone(ET).isoformat(),
        "closed": closed_at.isoformat(),
        "minutes": round((trade.closed - trade.opened).total_seconds() / 60, 1),
        "pnl": _money(trade.pnl),
        "fees": _money(fees),
        "step": step,
        "times": times,
        "during": during,
        "later": later,
        "price": {"bid": bid, "ask": ask if single else [], "label": _price_label(single, credit)},
        "spy": spy,
        "fills": _orders(fills, grid),
        "best": _moment(*best, trade.closed),
        "worst": _moment(*worst, trade.closed),
        "after": after,
        "at_close": at_close,
        "plan": plan and _plan(plan, _at(bars, trade.opened)),
    }


PATH_POINTS = 300  # points on each trade's small chart on the Today page


def trade_paths(data_dir: Path, day, strategy: str, now: datetime | None = None) -> dict | None:
    """Each of `strategy`'s trades on `day`, finished or still open, for the Today page's rows:
    from its entry to its exit (or the latest recorded quote), what closing it would have got
    at each moment, per share, valued as the open positions table values it (the bid for what's
    held, the ask to buy back what's sold); its entry and exit prices; and what closing at each
    moment would have made, before the fees to close. None if it has no fills that day."""
    from spy0dte.app.server import open_legs
    from spy0dte.report import day_result, strategy_logs
    from spy0dte.strategy import describe_option

    log = strategy_logs(data_dir).get(strategy)
    if log is None or not log.path(day).exists():
        return None
    fills = sorted(log.load(day), key=lambda f: f.ts)
    result = day_result(log, day)
    spans = [(t.opened, t.closed, t.symbol.split("/"), t.pnl) for t in result.trades]
    if result.still_open and (legs_open := open_legs(fills)):
        opened = min(leg["opened"] for leg in legs_open.values())
        spans.append((opened, None, list(legs_open), None))
    symbols = {s for span in spans for s in span[2]}
    session_close = datetime.combine(day, CLOSE, tzinfo=ET)
    quotes, recorded = _quotes(data_dir / "quotes" / f"{day}.csv", symbols, session_close)
    latest = min(x for x in (recorded, now, session_close) if x is not None)

    def value(position: dict[str, int], at: datetime) -> float | None:
        total = 0.0
        for symbol, qty in position.items():
            quote = _at(quotes.get(symbol), at)
            if quote is None:
                return None
            total += qty * (quote[0] if qty > 0 else quote[1])
        return total * MULTIPLIER

    trades = []
    for opened, closed, legs_of, pnl in spans:
        own = [f for f in fills if f.symbol in legs_of and opened <= f.ts
               and (closed is None or f.ts <= closed)]  # fmt: skip
        if not own:
            continue
        held_at, legs, entry_cash = _positions(own)
        contracts = _contracts(legs)
        end = closed if closed is not None else max(latest, opened)
        span = (end - opened).total_seconds()
        step = max(1.0, span / PATH_POINTS)
        grid = [opened + timedelta(seconds=step * i) for i in range(int(span / step) + 1)]
        if grid[-1] < end:
            grid.append(end)
        times, price, made = [], [], []
        for at in grid:
            held, cash = held_at(at) if closed is None or at < closed else (legs, entry_cash)
            worth = value(held or legs, at)
            point = _chart_time(at)
            if times and point <= times[-1]:
                continue  # two moments in one second: the chart takes one
            times.append(point)
            per_share = None if worth is None else abs(worth) / contracts / MULTIPLIER
            price.append(_point(point, per_share))
            made.append(_point(point, None if worth is None else cash + worth))
        orders = _orders(own, grid)
        exit_order = orders[-1] if closed is not None and len(orders) > 1 else None
        if exit_order is not None:  # the last point: the exit itself, at its fill
            price[-1] = _point(times[-1], exit_order["price"])
            made[-1] = _point(times[-1], pnl)
        last = next((p for p in reversed(made) if "value" in p), None)
        trades.append({
            "opened": opened.astimezone(ET).isoformat(),
            "closed": closed.astimezone(ET).isoformat() if closed is not None else None,
            "open": closed is None,
            "option": " / ".join(("sold " if q < 0 else "") + describe_option(s)
                                 for s, q in legs.items()),
            "contracts": contracts,
            "credit": entry_cash > 0,
            "entry": round(abs(entry_cash) / contracts / MULTIPLIER, 2),
            "exit": exit_order["price"] if exit_order else None,
            "pnl": _money(pnl) if closed is not None else (last or {}).get("value"),
            "after_fees": closed is not None,
            "fees": _money(sum(f.fees for f in own)),
            "times": times, "price": price, "made": made,
            "fills": [{"time": o["time"], "buy": o["buy"], "price": o["price"], "text": o["text"]}
                      for o in orders],
        })  # fmt: skip
    return {"strategy": strategy, "day": str(day), "trades": trades,
            "recorded": recorded.astimezone(ET).isoformat() if recorded else None}  # fmt: skip


FAR = 20  # risks away: a target this far stands for none (as "no target" exits have it)


def _plan(plan: dict, spot: float | None) -> dict:
    """A trade's plan for the chart, its target None when it had none to speak of."""
    shown = {k: plan[k] for k in ("direction", "target", "stop", "final_stop", "reason")}
    risk = abs(spot - plan["stop"]) if spot is not None else 0.0
    if risk and abs(plan["target"] - spot) > FAR * risk:
        shown["target"] = None  # it rode to its stop, its time limit or the close
    return shown


def _positions(fills: list[Fill]):
    """From a trade's fills: a function giving (held, cash) at any moment during it, plus
    what it held and its cash going into the exit (before its first closing fill). `held`:
    {symbol: contracts, negative if sold}; `cash`: dollars in (+) and out (−), before fees."""
    states: list[tuple[datetime, dict[str, int], float]] = []
    held: dict[str, int] = {}
    cash = 0.0
    legs, entry_cash = None, None
    for f in fills:
        signed = f.qty if f.side is Side.BUY else -f.qty
        now = held.get(f.symbol, 0)
        if legs is None and now and (now > 0) != (signed > 0):
            legs, entry_cash = dict(held), cash
        held[f.symbol] = now + signed
        cash -= signed * f.price * MULTIPLIER
        states.append((f.ts, {s: q for s, q in held.items() if q}, cash))
    if legs is None:  # never closed (still open): what it holds now
        legs, entry_cash = {s: q for s, q in held.items() if q}, cash
    stamps = [s[0] for s in states]

    def held_at(at: datetime) -> tuple[dict[str, int], float]:
        i = bisect_right(stamps, at) - 1
        return ({}, 0.0) if i < 0 else (states[i][1], states[i][2])

    return held_at, legs, entry_cash


def _quotes(path: Path, symbols: set[str], until: datetime):
    """Each symbol's quotes before `until`: {symbol: (times, [(bid, ask)])}, plus how far
    the file is recorded (its last line's time; a quote is only saved when it changes, so
    one symbol's last quote says little). A quote stamped before the one before it counts
    from then, as the loaders do."""
    found: dict[str, tuple[list, list]] = {s: ([], []) for s in symbols}
    latest = None
    last_stamp = ""
    if path.exists():
        with open(path) as f:
            next(f, None)
            for line in f:
                parts = line.rstrip("\n").split(",")
                if len(parts) != 4:
                    continue
                last_stamp = parts[0]
                if parts[1] not in symbols:
                    continue
                try:
                    ts = datetime.fromisoformat(parts[0])
                    bid, ask = float(parts[2]), float(parts[3])
                except ValueError:
                    continue  # a cut-off last line in a file still being written
                if ts >= until:
                    continue
                latest = ts if latest is None or ts > latest else latest
                times, values = found[parts[1]]
                times.append(latest)
                values.append((bid, ask))
    try:
        recorded = datetime.fromisoformat(last_stamp)
    except ValueError:
        recorded = latest
    return {s: v for s, v in found.items() if v[0]}, recorded


def _spy(path: Path, start: datetime, end: datetime):
    """SPY's price through the window, from the 5-second bars' closes: (times, closes)."""
    from spy0dte.backtest import load_bars_csv

    times, closes = [], []
    if path.exists():
        for bar in load_bars_csv(path):
            if bar.end <= start - timedelta(minutes=1) or bar.start > end:
                continue
            times.append(bar.end)
            closes.append(bar.close)
    return times, closes


def _at(series, at: datetime):
    """The latest value of (times, values) at or before `at`, or None."""
    if not series:
        return None
    i = bisect_right(series[0], at) - 1
    return series[1][i] if i >= 0 else None


def _orders(fills: list[Fill], grid: list[datetime]) -> list[dict]:
    """The trade's orders, a spread's legs together: when, bought or sold, at what price
    per share (a spread's net, paid or received), and fees. `time` is the
    first point of the replay's grid from the fill on, for the chart's markers."""
    from spy0dte.strategy import describe_option

    orders: dict[str, list[Fill]] = {}
    for f in fills:
        orders.setdefault(f.order_id, []).append(f)
    out = []
    for group in orders.values():
        first = group[0]
        net = sum((f.price if f.side is Side.BUY else -f.price) * f.qty for f in group)
        contracts = max(f.qty for f in group)
        snapped = grid[min(bisect_left(grid, first.ts), len(grid) - 1)]
        out.append(
            {
                "ts": first.ts.astimezone(ET).isoformat(),
                "time": _chart_time(snapped),
                "buy": net > 0 if len(group) > 1 else first.side is Side.BUY,
                "text": " / ".join(
                    f"{'bought' if f.side is Side.BUY else 'sold'} {describe_option(f.symbol)}"
                    for f in group
                ),
                "contracts": contracts,
                "price": round(abs(net) / contracts, 2),
                "credit": len(group) > 1 and net < 0,  # a spread opened or closed for money in
                "fees": _money(sum(f.fees for f in group)),
            }
        )
    return out


def _moment(pnl: float, at: datetime, exit_at: datetime) -> dict:
    return {"pnl": _money(pnl), "time": _chart_time(at), "exit": at == exit_at}


def _contracts(legs: dict[str, int]) -> int:
    return max((abs(q) for q in legs.values()), default=1)


def _price_label(single: bool, credit: bool) -> str:
    if single:
        return "Option bid and ask"
    return "Cost to close the spread" if credit else "What closing the spread gets"


def _point(t: int, value: float | None) -> dict:
    """A chart point; without a value it holds the time's place (the charts' whitespace)."""
    return {"time": t} if value is None else {"time": t, "value": round(value, 2)}


def _chart_time(ts: datetime) -> int:
    from spy0dte.app.server import _et_seconds

    return _et_seconds(ts)


def _money(x: float | None) -> float | None:
    return None if x is None else round(x, 2)
