"""The Calculator page: what a sum of money would have become trading the strategies chosen, over
the days chosen (2026-11-17, at the owner's asking: "put in a certain amount of money ... see how
much I would've made depending on the timespan ... pick the strategies, or select all or none").

Two sources, both already kept:

- the replay at real option prices (`replay_book`): every replayable strategy on every day since
  2023 through the bot's own engine, limits, fees and fills, at each option's real bid and ask by
  the minute. These are the Big & ordinary days page's days (day_kinds.py), and the evening run
  adds each new one;
- the bot's own paper trading (`paper_book`): each strategy's fills, finished sessions only.

Each trade there is one contract, after fees. The calculator multiplies it by the contracts asked
for, the same on every trade or growing and shrinking with the account (`sized`: set each morning
from the balance the evening before, at most `MOST_CONTRACTS`). The strategies chosen trade from
one pot of money, each as it traded in its own account, and every trade has to be paid for when
it opens (`calculate`; 2026-11-20, the owner: "I put in $1 ... that doesn't seem possible"): an
option bought ties up what it cost and a credit spread its width, until it closes; one the free
cash can't pay for is bought in fewer contracts, or not at all. What a trade cost: in paper
trading, its own fill; in the replay, which keeps only results, the at-the-money option's ask that
minute (`atm_costs`, from the options' real prices) times what the strategy's own paper fills paid
against it (`cost_scales`: a far-out option costs a fraction of it, one in the money more), both
kept nightly in `COSTS_FILE` by `keep_costs`. Once the balance is gone, or it has lost `stop_after`
in all (the most the owner would lose, Ready for real money's number), the account stops trading
for good (`stopped`).

A risk budget (2026-11-28, from a ChatGPT review the owner shared: "test risk budgets around
0.5%-1% of account equity per trade. If even one contract violates that limit, the bot should skip
the trade"): when one is asked for (`risk_share`), a trade may risk at most that share of the
balance the evening before. What a contract risks is what it ties up: an option's cost (all it can
lose) and a credit spread's width (a little more than it can lose). A trade gets as many contracts
as fit; one where a single contract is over it is skipped (`over_budget`).

Each strategy is shown two ways (2026-11-21, after the owner found "weird values"): what its trades
added to this account (`account`: the ones the money paid for, at the contracts it could pay for),
which add up to the account's result, and what it made on its own, money no object.

It only reads and describes days gone. Choosing strategies by their results on the same days you
look at always looks good, so each strategy also carries its result over as many trading days
just before (`before`): what choosing by the past would have chosen. It changes no trade.
"""

from __future__ import annotations

import csv
import json
import os
import statistics
from bisect import bisect_left
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from functools import cache
from pathlib import Path

from spy0dte.models import ET

SOURCES = {"replay": "Replay at real option prices", "paper": "Paper trading"}
SPANS = {"1m": 1, "3m": 3, "6m": 6, "ytd": None, "1y": 12, "2y": 24, "all": None}
MOST_CONTRACTS = 100  # a trade's most, growing: a bigger order would move the option's price
MOST_AMOUNT = 100_000_000
SESSION_OVER = time(16, 5)  # a paper trading day counts once its session is over
OPEN = time(9, 30)
COSTS_FILE = Path("research") / "calculator" / "option-costs.json"  # derived: rebuilt nightly
COSTS_METHOD = 2  # raise when how a minute's cost is worked out changes (2: real quotes only)
SCALE_FROM = 5  # paper buys a strategy needs before its own prices scale the estimate
SCALE_RANGE = (0.1, 3.0)  # (a scale beyond these would be a bad fill, not a price)


@dataclass(frozen=True, slots=True)
class Book:
    """One source's trades: each day's, as (strategy index, opened, closed, pnl, cost), the
    times in minutes from the open, the result one contract's after fees, and the cost what one
    contract tied up while open, in dollars (None: not known)."""

    source: str
    names: list[str]
    days: list[str]  # ISO days, in order
    trades: dict[str, list[tuple[int, float, float, float, float | None]]]


# --- the sources ---


def replay_book(data_dir: Path) -> Book:
    """Every day the replay at real option prices has kept, as the Big & ordinary days page
    reads it (day_kinds.kept: the evening's own replay of a day, else once_a_day's)."""
    from spy0dte import day_kinds, once_a_day

    stems: set[str] = set()
    for folder in (data_dir / once_a_day.DAYS, data_dir / day_kinds.DAYS):
        if folder.is_dir():
            stems |= {p.stem for p in folder.glob("*.json")}
    names: list[str] = []
    index: dict[str, int] = {}
    days, trades = [], {}
    costs, scales = load_costs(data_dir), load_scales(data_dir)
    for stem in sorted(stems):
        try:
            day = date.fromisoformat(stem)
        except ValueError:
            continue
        found = day_kinds.kept(data_dir, day) if day >= day_kinds.SINCE else None
        if not found or "trades" not in found:
            continue
        local = []
        for name in found["names"]:
            if name not in index:
                index[name] = len(names)
                names.append(name)
            local.append(index[name])
        days.append(stem)
        minute_costs = costs.get(stem)
        day_trades = []
        for k, opened, closed, pnl in found["trades"]:
            name = names[local[k]]
            width = spread_width(name)
            if width:
                cost = width * 100  # a credit spread: its width, at most what it can lose
            elif minute_costs:
                cents = minute_costs[min(max(int(opened), 0), len(minute_costs) - 1)]
                # cents a share are dollars a contract; times what this strategy's options cost
                cost = round(cents * scales.get(name, 1.0), 2) if cents > 0 else None
            else:
                cost = None
            day_trades.append((local[k], opened, closed, pnl, cost))
        trades[stem] = day_trades
    return Book("replay", names, days, trades)


@cache
def spread_width(name: str) -> float | None:
    """A credit spread's width in dollars (what one can lose, at most, less its credit); None
    for a strategy that buys options."""
    from spy0dte.strategies import STRATEGIES

    try:
        s = STRATEGIES[name]().s
    except Exception:  # noqa: BLE001  (a retired name, or one that can't be built)
        return None
    return float(getattr(s, "width", 0) or 0) or None if s.style == "spread" else None


def _paid(symbol: str, opened: datetime, fills: list) -> float | None:
    """What one contract of a paper trade tied up: an option's price paid, a spread's width."""
    if "/" in symbol:
        legs: dict[str, list[float]] = {}
        for leg in symbol.split("/"):
            legs.setdefault(leg[-9], []).append(int(leg[-8:]) / 1000)
        width = max((max(k) - min(k) for k in legs.values() if len(k) > 1), default=0.0)
        return width * 100 or None
    paid = [
        f.price for f in fills if f.symbol == symbol and f.ts == opened and f.side.value == "buy"
    ]
    return round(paid[0] * 100, 2) if paid else None


def _counted(day: date, now: datetime) -> bool:
    """A paper trading day counts once its session is over."""
    local = now.astimezone(ET)
    return day < local.date() or (day == local.date() and local.time() >= SESSION_OVER)


def _minutes(ts: datetime, day: date) -> float:
    return round((ts.astimezone(ET) - datetime.combine(day, OPEN, ET)).total_seconds() / 60, 1)


def paper_book(data_dir: Path, now: datetime) -> Book:
    """Every strategy's paper trades on every finished session, from its saved fills."""
    from spy0dte.report import day_result, strategy_logs

    names: list[str] = []
    days: set[str] = set()
    trades: dict[str, list] = {}
    for name, fills in sorted(strategy_logs(data_dir).items()):
        k = None
        for path in sorted((data_dir / "paper" / name).glob("*.csv")):
            try:
                day = date.fromisoformat(path.stem)
            except ValueError:
                continue
            if not _counted(day, now):
                continue
            if k is None:
                k = len(names)
                names.append(name)
            days.add(str(day))
            filled = fills.load(day)
            for t in day_result(fills, day).trades:
                trades.setdefault(str(day), []).append(
                    (k, _minutes(t.opened, day), _minutes(t.closed, day), round(t.pnl, 2),
                     _paid(t.symbol, t.opened, filled))
                )  # fmt: skip
    ordered = sorted(days)
    return Book("paper", names, ordered, {d: trades.get(d, []) for d in ordered})


def _folder_mark(folder: Path, keep=lambda name: True) -> tuple[int, int]:
    """How many files a folder holds and when the newest changed: a cheap sign it changed."""
    try:
        entries = [e for e in os.scandir(folder) if keep(e.name)]
    except OSError:
        return (0, 0)
    return (len(entries), max((e.stat().st_mtime_ns for e in entries), default=0))


def _mark(data_dir: Path, source: str, now: datetime) -> tuple:
    if source == "replay":
        from spy0dte import day_kinds, once_a_day

        costs = data_dir / COSTS_FILE
        return (_folder_mark(data_dir / once_a_day.DAYS), _folder_mark(data_dir / day_kinds.DAYS),
                costs.stat().st_mtime_ns if costs.exists() else 0)  # fmt: skip

    def finished(name: str) -> bool:  # today's fills change all day: not until it's over
        try:
            return name.endswith(".csv") and _counted(date.fromisoformat(name[:-4]), now)
        except ValueError:
            return False

    paper = data_dir / "paper"
    folders = sorted(p for p in paper.iterdir() if p.is_dir()) if paper.is_dir() else []
    return tuple((p.name, _folder_mark(p, finished)) for p in folders)


_books: dict[tuple[str, str], tuple[tuple, Book]] = {}


def book(data_dir: Path, source: str, now: datetime | None = None) -> Book:
    """A source's trades, read again only when its files have changed."""
    if source not in SOURCES:
        raise ValueError(f"no source called {source!r}: choose from {', '.join(SOURCES)}")
    now = now or datetime.now(ET)
    mark, key = _mark(data_dir, source, now), (str(data_dir), source)
    held = _books.get(key)
    if held and held[0] == mark:
        return held[1]
    found = replay_book(data_dir) if source == "replay" else paper_book(data_dir, now)
    _books[key] = (mark, found)
    return found


# --- what an option cost ---


def atm_costs(data_dir: Path, day: date) -> list[int] | None:
    """Each minute of `day`'s session (391, from 9:30), in cents a share: the at-the-money
    option's ask, the dearer of the call and the put at the strike where their middles are
    nearest, from the options' real prices (ThetaData's, else the bot's own recording). Only a
    real quote counts, a bid and an ask not far above it: the opening minute's and a gap's stub
    quotes (no bid, an ask of $20 or $37) aren't prices. A minute with no quote takes the nearest
    one's. None without prices."""
    import numpy as np

    from spy0dte import the_one

    found = the_one.option_minutes(data_dir, day)
    if not found:
        return None
    symbols, _minutes_of_day, quotes = found
    by_strike: dict[int, dict[str, int]] = {}
    for i, symbol in enumerate(symbols):
        by_strike.setdefault(int(symbol[-8:]), {})[symbol[-9]] = i
    pairs = [(c["C"], c["P"]) for _, c in sorted(by_strike.items()) if "C" in c and "P" in c]
    if not pairs:
        return None
    calls, puts = np.array([c for c, _ in pairs]), np.array([p for _, p in pairs])
    cb, ca = quotes[calls, :, 0].astype(float), quotes[calls, :, 1].astype(float)
    pb, pa = quotes[puts, :, 0].astype(float), quotes[puts, :, 1].astype(float)

    def real(bid, ask):  # a bid, and an ask at most twice it and 20 cents
        return (bid > 0) & (ask >= bid) & (ask <= 2 * bid + 20)

    quoted = real(cb, ca) & real(pb, pa)
    gap = np.where(quoted, np.abs((cb + ca) - (pb + pa)), np.inf)
    nearest, columns = gap.argmin(axis=0), np.arange(gap.shape[1])
    cost = np.maximum(ca[nearest, columns], pa[nearest, columns])
    known = np.isfinite(gap[nearest, columns])
    if not known.any():
        return None
    where = np.flatnonzero(known)
    take = where[np.abs(columns[:, None] - where[None, :]).argmin(axis=1)]  # the nearest known
    return [int(round(c)) for c in cost[take]]


def _kept_costs(data_dir: Path) -> dict:
    try:
        found = json.loads((data_dir / COSTS_FILE).read_text())
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) and found.get("method") == COSTS_METHOD else {}


def load_costs(data_dir: Path) -> dict[str, list[int]]:
    return _kept_costs(data_dir).get("days", {})


def load_scales(data_dir: Path) -> dict[str, float]:
    return _kept_costs(data_dir).get("scales", {})


def cost_scales(data_dir: Path, costs: dict[str, list[int]], now: datetime | None = None
                ) -> dict[str, float]:  # fmt: skip
    """What each strategy's options cost against the estimate: the middle of what its paper
    buys paid over the at-the-money option's ask that minute, for a strategy with `SCALE_FROM`
    at least (a far-out lotto option costs a fraction of it, one in the money more). It sets
    only what a trade ties up, never a result."""
    found = paper_book(data_dir, now or datetime.now(ET))
    ratios: dict[str, list[float]] = {}
    for day, trades in found.trades.items():
        minutes = costs.get(day)
        if not minutes:
            continue
        for k, opened, _closed, _pnl, cost in trades:
            name = found.names[k]
            if not cost or spread_width(name):  # (a spread ties up its width, not a price)
                continue
            ask = minutes[min(max(int(opened), 0), len(minutes) - 1)]
            if ask > 0:
                ratios.setdefault(name, []).append(cost / ask)
    low, high = SCALE_RANGE
    return {
        name: round(min(high, max(low, statistics.median(r))), 3)
        for name, r in sorted(ratios.items())
        if len(r) >= SCALE_FROM
    }


def keep_costs(data_dir: Path, log=print, now: datetime | None = None) -> str:
    """The evening's part: the at-the-money option's cost by the minute for every replayed day
    not yet kept, and each strategy's own prices against it (`COSTS_FILE`), so the page needn't
    read each day's quotes."""
    from spy0dte import day_kinds, once_a_day

    held = _kept_costs(data_dir)
    kept, scales_before = held.get("days", {}), held.get("scales", {})
    stems = sorted({p.stem for folder in (data_dir / once_a_day.DAYS, data_dir / day_kinds.DAYS)
                    for p in folder.glob("????-??-??.json")})  # fmt: skip
    added = 0
    for stem in stems:
        if stem in kept:
            continue
        try:
            costs = atm_costs(data_dir, date.fromisoformat(stem))
        except Exception as e:  # noqa: BLE001  one day's trouble mustn't stop the rest
            log(f"{stem}: {type(e).__name__}: {e}")
            continue
        if costs:
            kept[stem] = costs
            added += 1
    scales = cost_scales(data_dir, kept, now)
    if added or scales != scales_before:
        path = data_dir / COSTS_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(".part")
        part.write_text(json.dumps({"method": COSTS_METHOD, "days": kept, "scales": scales},
                                   separators=(",", ":")))  # fmt: skip
        part.replace(path)
    return (f"the options' costs kept for {added} more day{'s' * (added != 1)} ({len(kept)} in "
            f"all); {len(scales)} strategies priced by their own fills")  # fmt: skip


# --- SPY held instead ---

RECORDED_DAILY = Path("daily") / "SPY.csv"  # the recorder's daily candles


def _research_daily() -> Path:
    from spy0dte import swing_ideas

    return swing_ideas.DAILY_FILE  # SPY's sessions from Alpaca's minutes, since 2016


_session_prices: dict[tuple[str, str], tuple[float, float] | None] = {}


def spy_prices(data_dir: Path, days: list[str]) -> dict[str, tuple[float, float]]:
    """SPY's open and close on each of `days`: from the research's daily file (Alpaca's minutes,
    the replay's own), else the recorder's daily candles, else that day's own minutes."""
    found: dict[str, tuple[float, float]] = {}
    for path, key in ((data_dir / RECORDED_DAILY, "date"), (data_dir / _research_daily(), "day")):
        try:
            with open(path, newline="") as f:
                for row in csv.DictReader(f):
                    try:
                        found[row[key]] = (float(row["open"]), float(row["close"]))
                    except (KeyError, TypeError, ValueError):
                        continue
        except OSError:
            continue
    out = {d: found[d] for d in days if d in found}
    for day in (d for d in days if d not in found):
        cache = (str(data_dir), day)
        if cache not in _session_prices:
            from spy0dte import history

            try:
                _, bars = history.spy_minutes(data_dir, date.fromisoformat(day))
                bars = history.session(bars)
            except (OSError, ValueError):
                bars = []
            _session_prices[cache] = (bars[0].open, bars[-1].close) if bars else None
        if _session_prices[cache]:
            out[day] = _session_prices[cache]
    return out


# --- the reckoning ---


def sized(contracts: int, grow: bool, balance: float, amount: float) -> int:
    """Contracts a trade: as asked; or, growing with the account, as many for each `amount` in
    it the evening before (rounded, at least 1, at most MOST_CONTRACTS)."""
    if not grow:
        return contracts
    return max(1, min(MOST_CONTRACTS, int(contracts * balance / amount + 0.5)))


def _months_back(day: date, months: int) -> date:
    year, month = day.year, day.month - months
    while month <= 0:
        month += 12
        year -= 1
    last = (date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)).day
    return date(year, month, min(day.day, last))


def _said(day: str) -> str:
    """A day as the page says it: 2026-11-19 as Nov 19, 2026."""
    d = date.fromisoformat(day)
    return f"{d:%b} {d.day}, {d.year}"


def span_of(days: list[str], span: str, first: str | None = None, last: str | None = None
            ) -> tuple[str, str]:  # fmt: skip
    """The first and last day asked for: a span back from the last day kept (or `last`), or the
    days given (`span` "custom"; one left out is the first or last kept, and the days between
    may be none)."""
    for given, which in ((first, "first"), (last, "last")):
        if given:
            try:
                date.fromisoformat(given)
            except ValueError:
                said = f"the {which} day ({given}) isn't a date like 2026-11-19"
                raise ValueError(said) from None
    if span == "custom":
        start = first or (min(days[0], last) if last else days[0])
        end = last or max(days[-1], start)
    else:
        end = last or days[-1]
        if span == "all":
            start = days[0]
        elif span == "ytd":
            start = f"{end[:4]}-01-01"
        elif span in SPANS:
            start = str(_months_back(date.fromisoformat(end), SPANS[span]) + timedelta(days=1))
        else:
            raise ValueError(f"no span called {span!r}: choose from {', '.join(SPANS)} or custom")
    if start > end:
        raise ValueError(f"the first day ({_said(start)}) is after the last ({_said(end)})")
    return start, end


def _totals(found: Book, days: list[str], contracts: int) -> dict[int, list]:
    out: dict[int, list] = {}
    for day in days:
        for k, _opened, _closed, pnl, _cost in found.trades.get(day, ()):
            t = out.setdefault(k, [0, 0, 0.0])
            t[0] += 1
            t[1] += pnl > 0
            t[2] += pnl * contracts
    return out


def account_day(trades: list[tuple], cash: float, size: int, budget: float | None = None) -> dict:
    """One day's trades from one pot of money, in the order they opened: each bought in `size`
    contracts, or as many as the free cash can pay for (none: skipped), its cost tied up until
    it closes. A trade whose cost isn't known costs what the day's known ones usually did; with
    none known it isn't checked. Opening before closing in the same minute: the most it needed.
    With a `budget` (dollars a trade may risk), a trade gets as many contracts as fit in it, and
    one where a single contract is over it is skipped (`over_budget`), before the cash is asked.
    `each` is every strategy's part, by its index: [trades taken, skipped, bought in fewer
    contracts, what they made]."""
    known = [t[4] for t in trades if t[4]]
    usual = statistics.median(known) if known else None
    moments = sorted([(t[1], 0, i) for i, t in enumerate(trades)]
                     + [(t[2], 1, i) for i, t in enumerate(trades)])  # fmt: skip
    held: dict[int, tuple[int, float]] = {}
    taken: list[tuple[tuple, int]] = []
    each: dict[int, list] = {}
    skipped = cut = over = 0
    tied = most_tied = most_share = 0.0
    most_open = most_contracts = 0
    for _, closing, i in moments:
        t = trades[i]
        if closing:
            if i in held:
                n, cost = held.pop(i)
                cash += n * (cost + t[3])
                tied -= n * cost
            continue
        cost = t[4] or usual or 0.0
        part = each.setdefault(t[0], [0, 0, 0, 0.0])
        fits = size if budget is None or not cost else min(size, int(budget // cost))
        if fits <= 0:
            over += 1
            part[1] += 1
            continue
        n = fits if not cost else min(fits, int(max(cash, 0) // cost))
        if n <= 0:
            skipped += 1
            part[1] += 1
            continue
        cut += n < size
        part[0] += 1
        part[2] += n < size
        part[3] += n * t[3]
        cash -= n * cost
        held[i] = (n, cost)
        taken.append((t, n))
        tied += n * cost
        if tied > most_tied:  # and how much of what it had then that was
            most_tied, most_share = tied, tied / (tied + cash) if tied + cash > 0 else 1.0
        most_open = max(most_open, len(held))
        most_contracts = max(most_contracts, sum(n for n, _ in held.values()))
    return {
        "taken": taken,
        "pnl": round(sum(n * t[3] for t, n in taken), 2),
        "skipped": skipped,
        "over_budget": over,
        "cut": cut,
        "most_tied": round(most_tied, 2),
        "most_share": round(most_share, 4),
        "most_open": most_open,
        "most_contracts": most_contracts,
        "costs": [t[4] for t in trades if t[4]],
        "each": each,
    }


def too_small_from(rows: list[list], typical: float | None) -> str | None:
    """The day from which the balance stayed under what an option usually cost, to the end
    (a cheap one now and then aside); None if it ended with enough."""
    if not rows or not typical or rows[-1][2] >= typical:
        return None
    for i in range(len(rows) - 1, -1, -1):
        if rows[i][2] >= typical:
            return rows[i + 1][0]
    return rows[0][0]


def calculate(found: Book, chosen: set[str], amount: float, first: str, last: str,
              contracts: int = 1, grow: bool = False,
              spy: dict[str, tuple[float, float]] | None = None,
              stop_after: float | None = None,
              risk_share: float | None = None) -> dict:  # fmt: skip
    """The account through each day from `first` to `last`, trading `chosen` from `amount`, until
    it's empty or has lost `stop_after` in all (checked at each day's close; a most to lose of
    all it has or more is the same as none), each trade risking at most `risk_share` of the
    balance the evening before (None: no budget)."""
    days = [d for d in found.days if first <= d <= last]
    picked = {k for k, name in enumerate(found.names) if name in chosen}
    balance, rows = float(amount), []
    months: dict[str, list] = {}
    years: dict[str, dict] = {}
    high, high_day = balance, None  # None: the start, before the first day
    drop = {"amount": 0.0, "share": 0.0, "high": None, "low": None, "back": None}
    drop_high = None  # the balance the worst drop fell from, until it's back
    under = {"days": 0, "from": None, "to": None, "back": False}
    since_high = 0
    lowest = {"balance": balance, "day": None}
    stopped = None  # {"day", "why": "empty" or "limit"}
    floor = max(0.0, amount - stop_after) if stop_after else 0.0
    trades = won = skipped = cut = over_budget = 0
    busiest = {"positions": 0, "contracts": 0, "day": None}
    tied_up = {"amount": 0.0, "share": 0.0, "day": None}
    usual: list[int] = []
    sizes: list[int] = []
    costs: list[float] = []
    parts: dict[int, list] = {}  # each strategy's part of this account, as account_day's `each`
    # the same strategies, money no object (every trade at the contracts asked): where the account
    # would have been with all it needed, and its worst fall from a high on the way
    free = free_high = float(amount)
    free_drop = 0.0
    base = spy[days[0]][0] if spy and days and days[0] in spy else None
    held = float(amount) if base else None
    held_high, held_drop = held or 0.0, {"amount": 0.0, "share": 0.0}

    for day in days:
        before = balance
        size = 0 if stopped else sized(contracts, grow, balance, amount)
        chosen_trades = [t for t in found.trades.get(day, ()) if t[0] in picked]
        free += sum(t[3] for t in chosen_trades) * contracts
        free_high = max(free_high, free)
        free_drop = max(free_drop, free_high - free)
        wanted = chosen_trades if size else []
        budget = None if risk_share is None else max(balance, 0.0) * risk_share
        paid = account_day(wanted, balance, size, budget)
        mine = [t for t, _ in paid["taken"]]
        pnl = paid["pnl"]
        balance = round(balance + pnl, 2)
        share = 1.0  # of what the day's trades made that the account kept
        if not stopped and balance <= floor:
            stopped = {"day": day, "why": "limit" if balance > 0 else "empty"}
            if balance < 0:  # an option bought can't lose more than was paid for it
                share = before / -pnl
                balance, pnl = 0.0, round(-before, 2)
        for k, (n, missed, fewer, its) in paid["each"].items():
            part = parts.setdefault(k, [0, 0, 0, 0.0])
            part[0] += n
            part[1] += missed
            part[2] += fewer
            part[3] += its * share
        trades += len(mine)
        won += sum(t[3] > 0 for t in mine)
        skipped += paid["skipped"]
        over_budget += paid["over_budget"]
        cut += paid["cut"]
        costs += [c for c in paid["costs"] if c]
        if mine:
            sizes.append(size)
            usual.append(paid["most_open"])
            if paid["most_open"] > busiest["positions"]:
                busiest = {"positions": paid["most_open"], "contracts": paid["most_contracts"],
                           "day": day}  # fmt: skip
            if paid["most_tied"] > tied_up["amount"]:
                tied_up = {"amount": paid["most_tied"], "share": paid["most_share"], "day": day}
        # the worst drop from a high, and the longest wait for a new one
        if balance > high:
            high, high_day, since_high = balance, day, 0
        else:
            since_high += 1
            if since_high > under["days"]:
                under = {"days": since_high, "from": high_day, "to": day, "back": False}
            if high - balance > drop["amount"]:
                fell = high - balance
                drop = {"amount": round(fell, 2), "share": round(fell / high, 4),
                        "high": high_day, "low": day, "back": None}  # fmt: skip
                drop_high = high
        if (
            drop_high is not None
            and drop["back"] is None
            and day != drop["low"]
            and balance >= drop_high
        ):
            drop["back"] = day
        if under["to"] and since_high == 0 and not under["back"] and under["to"] < day:
            under["back"] = True  # the longest wait ended with a new high
        if balance < lowest["balance"]:
            lowest = {"balance": balance, "day": day}
        if size or (stopped and stopped["day"] == day):  # (once stopped, months are empty)
            month = months.setdefault(day[:7], [0.0, 0])
            month[0] += pnl
            month[1] += len(mine)
            year = years.setdefault(day[:4], {"start": before, "pnl": 0.0, "trades": 0})
            year["pnl"] += pnl
            year["trades"] += len(mine)
            year["end"] = balance
        if base and day in spy:
            held = round(amount * spy[day][1] / base, 2)
            held_high = max(held_high, held)
            if held_high - held > held_drop["amount"]:
                held_drop = {"amount": round(held_high - held, 2),
                             "share": round((held_high - held) / held_high, 4)}  # fmt: skip
        rows.append([day, pnl, balance, len(mine), size, held])

    made = round(balance - amount, 2)
    every = _totals(found, days, contracts)
    start = bisect_left(found.days, days[0]) if days else 0
    earlier_days = found.days[max(0, start - len(days)) : start]
    earlier = _totals(found, earlier_days, contracts)
    strategies = []
    for k, name in enumerate(found.names):
        n, w, pnl = every.get(k, (0, 0, 0.0))
        taken, missed, fewer, its = parts.get(k, (0, 0, 0, 0.0))
        strategies.append({
            "name": name,
            "trades": n,  # on its own, as "won", "pnl" and "before": money no object
            "won": round(w / n, 3) if n else None,
            "pnl": round(pnl, 2),
            "before": round(earlier[k][2], 2) if k in earlier else 0.0 if earlier_days else None,
            # what its trades did in this account: None if it isn't chosen
            "account": {"trades": taken, "skipped": missed, "cut": fewer, "pnl": round(its, 2)}
            if k in picked
            else None,
        })  # fmt: skip
    best = max(rows, key=lambda r: r[1]) if rows else None
    worst = min(rows, key=lambda r: r[1]) if rows else None
    return {
        "first": days[0] if days else first,
        "last": days[-1] if days else last,
        "chosen": len(picked),
        "summary": {
            "amount": amount,
            "balance": balance,
            "made": made,
            "share": round(made / amount, 4),
            "days": len(days),
            "traded_days": sum(1 for r in rows if r[3]),
            "green": sum(1 for r in rows if r[1] > 0),
            "red": sum(1 for r in rows if r[1] < 0),
            "per_day": round(made / len(days), 2) if days else None,
            "best": {"day": best[0], "pnl": best[1]} if best and best[1] > 0 else None,
            "worst": {"day": worst[0], "pnl": worst[1]} if worst and worst[1] < 0 else None,
            "trades": trades,
            "won": round(won / trades, 3) if trades else None,
            "per_trade": round(made / trades, 2) if trades else None,
            "drop": drop,
            "under": under,
            "lowest": lowest,
            "stopped": stopped,
            "stop_after": stop_after,
            "most_open": busiest,
            "tied_up": tied_up,
            "skipped": skipped,
            "over_budget": over_budget,
            "risk_share": risk_share,
            "cut": cut,
            "typical_cost": round(statistics.median(costs), 2) if costs else None,
            "cheapest_cost": round(min(costs), 2) if costs else None,
            "too_small_from": too_small_from(rows, statistics.median(costs) if costs else None)
            if skipped
            else None,
            "usual_open": round(statistics.median(usual)) if usual else 0,
            "free": {"made": round(free - amount, 2), "drop": round(free_drop, 2)},
            "contracts": {
                "asked": contracts,
                "grow": grow,
                "least": min(sizes) if sizes else contracts,
                "most": max(sizes) if sizes else contracts,
            },  # fmt: skip
            "spy": None
            if held is None
            else {
                "balance": held,
                "made": round(held - amount, 2),
                "share": round((held - amount) / amount, 4),
                "drop": held_drop,
            },  # fmt: skip
        },
        "days": rows,
        "months": {m: [round(v[0], 2), v[1]] for m, v in months.items()},
        "years": {
            y: {
                "start": round(v["start"], 2),
                "end": round(v["end"], 2),
                "pnl": round(v["pnl"], 2),
                "trades": v["trades"],
            }
            for y, v in years.items()
        },  # fmt: skip
        "before": {
            "days": len(earlier_days),
            "first": earlier_days[0] if earlier_days else None,
            "last": earlier_days[-1] if earlier_days else None,
        },  # fmt: skip
        "strategies": strategies,
    }


def page(data_dir: Path, source: str = "replay", amount: float = 10_000, span: str = "1y",
         first: str | None = None, last: str | None = None, contracts: int = 1,
         grow: bool = False, only: list[str] | None = None, leave: list[str] | None = None,
         stop_after: float | None = None, risk: float | None = None,
         now: datetime | None = None) -> dict:  # fmt: skip
    """What the Calculator page shows for what it asked. `only` names the strategies chosen
    (empty: none); else every one but those in `leave`. `risk` is the most a trade may risk, in
    percent of the account (None: no budget). A ValueError is the asker's mistake."""
    if not 0 < amount <= MOST_AMOUNT:
        raise ValueError(f"the starting money has to be more than $0 and at most ${MOST_AMOUNT:,}")
    if not 1 <= contracts <= MOST_CONTRACTS:
        raise ValueError(f"contracts a trade go from 1 to {MOST_CONTRACTS}")
    if stop_after is not None and not stop_after > 0:
        raise ValueError("the most to lose has to be more than $0 (or left empty: never)")
    if risk is not None and not 0 < risk <= 100:
        raise ValueError("the most to risk a trade goes from just over 0% to 100% (or empty: any)")
    from spy0dte.readiness import limits

    found = book(data_dir, source, now)
    out = {"source": source, "sources": SOURCES, "spans": list(SPANS),
           "most_contracts": MOST_CONTRACTS, "limits": limits(data_dir)}  # fmt: skip
    if not found.days:
        return out | {"kept": None}
    start, end = span_of(found.days, span, first, last)
    chosen = set(only) if only is not None else set(found.names) - set(leave or ())
    days = [d for d in found.days if start <= d <= end]
    result = calculate(found, chosen, amount, start, end, contracts, grow,
                       spy_prices(data_dir, days), stop_after,
                       None if risk is None else risk / 100)  # fmt: skip
    # every day kept, too: the page's calendar offers only those
    kept = {"first": found.days[0], "through": found.days[-1], "days": len(found.days),
            "strategies": len(found.names), "dates": list(found.days)}  # fmt: skip
    return out | {"kept": kept, "span": span} | result
