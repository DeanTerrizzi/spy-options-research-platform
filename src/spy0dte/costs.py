"""Where the money goes: each strategy's paper trading split into the idea and its costs.

Every paper fill is set against the option's recorded quote at that moment:

- **At the midpoint:** what the trades would have made buying and selling halfway between
  the bid and the ask, with no fees. That's the idea itself.
- **The spread:** what crossing it cost (buying at the ask, selling at the bid, as the
  simulated broker does and a real market order would).
- **Fees:** commissions and exchange fees, from the fills.

Net = at the midpoint - spread - fees. A strategy green at the midpoint but red after
costs has an edge too small to pay for trading it; one red at the midpoint has none to
speak of. It's the live paper record only, not backtests, and never changes how fills are
priced: it measures them. Options left to expire aren't charged a spread.

Costs are much the same for every trade, so they weigh most where a trade moves least.
Each trade is therefore also placed two ways (`by`): by the option's price going in
(`PRICES`: known at entry, so a setting that can be tested), and by how long it was held
(`HOLDS`: a result, not a choice, since a trade stopped out in a minute is a loser by
definition; it describes, and exits are tested in the exit lab). `moved` is how far a
trade's result at the midpoint was from zero, either way: what the costs are set against.

    uv run spy0dte-costs                 # every strategy, all days
    uv run spy0dte-costs --by-day        # ...and the days

And what each trade made at the midpoint is split by the Greeks (`greek_split`), minute by
minute from its option's recorded quotes and SPY's: what SPY's direction made it (delta), what
the size of SPY's moves added (gamma, the option's curve), what time took (theta: time
decay), what changes in the option's implied volatility did (vega), and what's left
(`other`: the quotes against the model between minutes). The parts add up to what it made at
the midpoint, so with the spread and fees they account for every dollar. A credit spread's
sold legs count against it, so its time decay comes in as a gain. It only measures.

Each finished day is saved in `data/costs/DAY.json`, redone when its fills or quotes
change; the nightly run adds new days, and the Performance page shows them.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from bisect import bisect_right
from datetime import date, datetime, time, timedelta
from pathlib import Path

from spy0dte.models import CONTRACT_MULTIPLIER, ET, Side

COSTS_DIR = "costs"
VERSION = 4  # since 3: each strategy's day split by the Greeks too (`greek_split`)
# Where a trade is placed: by what the option cost a share going in, and by its minutes held
PRICES = (("under $1", 1.0), ("$1 to $2", 2.0), ("$2 to $4", 4.0), ("over $4", None))
SPREADS = "spreads"  # a spread comes in at a credit, not a price: kept apart
HOLDS = (
    ("under 2 minutes", 2),
    ("2 to 5 minutes", 5),
    ("5 to 15 minutes", 15),
    ("15 to 60 minutes", 60),
    ("over an hour", None),
)
PARTS = ("trades", "wins", "net", "fees", "spread", "mid", "moved")
FEW = 30  # trades: fewer in a group, and its averages say little
GREEKS = ("delta", "gamma", "time", "vol", "other")  # a trade's result at the midpoint, split
SPLIT_COSTS = ("spread", "fees", "net")  # ...kept beside it for the same trades
STYLES = (("scalp", "Scalps"), ("day", "Day trades"), ("spread", "Spreads"))


def _quotes(path: Path, symbols: set[str]) -> dict[str, tuple[list[datetime], list[tuple]]]:
    """Each symbol's quotes in recorded order, as (times, [(bid, ask)]). A quote stamped
    before the row before it counts from then, as the loaders do."""
    found: dict[str, tuple[list, list]] = {s: ([], []) for s in symbols}
    latest = None
    if not path.exists():
        return found
    with open(path) as f:
        next(f, None)
        for line in f:
            if not line.endswith("\n"):
                continue  # a cut-off last line
            parts = line[:-1].split(",")
            if len(parts) != 4:
                continue
            try:
                ts = datetime.fromisoformat(parts[0])
            except ValueError:
                continue
            latest = ts if latest is None or ts > latest else latest
            if parts[1] in found:
                times, values = found[parts[1]]
                times.append(latest)
                values.append((float(parts[2]), float(parts[3])))
    return found


def _quote_at(quotes, symbol: str, ts: datetime) -> tuple[float, float] | None:
    times, values = quotes.get(symbol, ([], []))
    i = bisect_right(times, ts) - 1
    return values[i] if i >= 0 else None


def _upto(groups: tuple, value: float) -> str:
    return next(label for label, upto in groups if upto is None or value < upto)


def leg_split(quotes, symbol: str, start: datetime, end: datetime, close_at: datetime,
              end_value: float | None = None) -> dict[str, float] | None:  # fmt: skip
    """How one contract of `symbol`, held from `start` to `end`, changed in value at the
    midpoint, a share, split by the Greeks: at each minute between, from SPY's and the
    option's recorded midpoints and the volatility they imply, first time passing (`time`),
    then SPY's move (`delta` for its straight-line part, `gamma` for the curve's), then the
    implied volatility's change (`vol`); `other` keeps the quotes' own steps from the model's,
    so the parts add up to the change. `end_value` is what it settled at, if it expired.
    None without SPY's quotes or the option's."""
    from spy0dte.models import parse_option_symbol
    from spy0dte.options import SECONDS_PER_YEAR, black_scholes, greeks, implied_vol

    parsed = parse_option_symbol(symbol)
    if parsed is None or not quotes.get("SPY", ([], []))[0] or not quotes.get(symbol, ([], []))[0]:
        return None
    _, right, strike = parsed
    marks = [start]
    minute = start.replace(second=0, microsecond=0) + timedelta(minutes=1)
    while minute < end:
        marks.append(minute)
        minute += timedelta(minutes=1)
    marks.append(end)
    out = dict.fromkeys(GREEKS, 0.0)
    before = None  # (spot, value, years, vol) at the mark before
    vol_known = None
    for i, mark in enumerate(marks):
        spy, option = _quote_at(quotes, "SPY", mark), _quote_at(quotes, symbol, mark)
        if spy is None or option is None:
            continue
        spot = sum(spy) / 2
        value = end_value if end_value is not None and i == len(marks) - 1 else sum(option) / 2
        years = max((close_at - mark).total_seconds(), 0.0) / SECONDS_PER_YEAR
        vol = implied_vol(value, spot, strike, years, right) if years > 0 else None
        if before is not None:
            s0, v0, y0, _ = before
            sigma = vol_known if vol_known is not None else vol
            if sigma is None:
                out["other"] += value - v0
            else:
                start_model = black_scholes(s0, strike, y0, sigma, right)
                timed = black_scholes(s0, strike, years, sigma, right)
                moved = black_scholes(spot, strike, years, sigma, right)
                revalued = black_scholes(spot, strike, years, vol if vol else sigma, right)
                slope = greeks(s0, strike, years, sigma, right).delta * (spot - s0)
                out["time"] += timed - start_model
                out["delta"] += slope
                out["gamma"] += moved - timed - slope
                out["vol"] += revalued - moved
                out["other"] += (value - revalued) - (v0 - start_model)
        before = (spot, value, years, vol)
        vol_known = vol if vol is not None else vol_known
    return out if before is not None else None


def greek_split(trade, fills: list, quotes, close_at: datetime, mid: float) -> dict | None:
    """A trade's result at the midpoint (`mid`, dollars) split by the Greeks, its legs added
    up (a sold leg against it), from its own `fills`: {delta, gamma, time, vol, other}, in
    dollars, `other` taking what the legs' splits leave of `mid`. None if any leg can't be
    split (no quotes for it, or for SPY)."""
    out = dict.fromkeys(GREEKS, 0.0)
    for leg in trade.symbol.split("/"):
        own = sorted((f for f in fills if f.symbol == leg), key=lambda f: f.ts)
        if len(own) < 2:
            return None
        opening, closing = own[0], own[-1]
        settled = closing.price if closing.order_id.startswith("expired-") else None
        parts = leg_split(quotes, leg, opening.ts, closing.ts, close_at, settled)
        if parts is None:
            return None
        sign = (1 if opening.side is Side.BUY else -1) * opening.qty * CONTRACT_MULTIPLIER
        for k in GREEKS:
            out[k] += sign * parts[k]
    out["other"] += mid - sum(out.values())  # what partial fills or a stale quote leave
    return {k: round(v, 2) for k, v in out.items()}


def placed(trade, fills: list, crossed: dict[int, float]) -> tuple[str, str, dict]:
    """Where a trade goes in the breakdowns (by price, by hold), and its own parts: `fills`
    are the trade's own, in order, and `crossed` what each fill paid to cross the spread."""
    fees = sum(f.fees for f in fills)
    spread = sum(crossed.get(id(f), 0.0) for f in fills)
    mid = trade.pnl + fees + spread
    parts = {"trades": 1, "wins": int(trade.pnl > 0), "net": trade.pnl, "fees": fees,
             "spread": spread, "mid": mid, "moved": abs(mid)}  # fmt: skip
    minutes = (trade.closed - trade.opened).total_seconds() / 60
    spread_trade = "/" in trade.symbol or not fills
    price = SPREADS if spread_trade else _upto(PRICES, fills[0].price)
    return price, _upto(HOLDS, minutes), parts


def _add(total: dict, parts: dict) -> None:
    for k in PARTS:
        total[k] = total.get(k, 0) + parts[k]


def day_costs(data_dir: Path, day: date) -> dict[str, dict]:
    """Each strategy's costs on `day`: {name: {trades, net, fees, spread, mid, ..., by}}."""
    from spy0dte.backtest import early_closes
    from spy0dte.report import day_result, strategy_logs

    logs = {n: log for n, log in strategy_logs(data_dir).items() if log.path(day).exists()}
    fills = {name: log.load(day) for name, log in logs.items()}
    symbols = {f.symbol for found in fills.values() for f in found} | {"SPY"}
    quotes = _quotes(data_dir / "quotes" / f"{day}.csv", symbols)
    close_at = datetime.combine(day, early_closes(data_dir).get(day, time(16, 0)), tzinfo=ET)
    out = {}
    for name, found in fills.items():
        result = day_result(logs[name], day)
        spread = 0.0
        priced = off = unquoted = 0
        crossed: dict[int, float] = {}  # each fill's own crossing of the spread, in dollars
        for f in found:
            if f.order_id.startswith("expired-"):
                continue  # settled at its value, no spread crossed
            quote = _quote_at(quotes, f.symbol, f.ts)
            if quote is None:
                unquoted += 1
                continue
            bid, ask = quote
            mid = (bid + ask) / 2
            paid = (f.price - mid) if f.side is Side.BUY else (mid - f.price)
            crossed[id(f)] = paid * f.qty * CONTRACT_MULTIPLIER
            spread += crossed[id(f)]
            priced += 1
            if not bid - 0.005 <= f.price <= ask + 0.005:
                off += 1  # a fill outside the quote: shouldn't happen
        by: dict[str, dict] = {"price": {}, "hold": {}}
        split = {"trades": 0, **dict.fromkeys(GREEKS + SPLIT_COSTS, 0.0)}  # the split trades
        for trade in result.trades:
            legs = set(trade.symbol.split("/"))
            own = [f for f in found if f.symbol in legs and trade.opened <= f.ts <= trade.closed]
            price, hold, parts = placed(trade, own, crossed)
            _add(by["price"].setdefault(price, {}), parts)
            _add(by["hold"].setdefault(hold, {}), parts)
            if (greeks := greek_split(trade, own, quotes, close_at, parts["mid"])) is not None:
                split["trades"] += 1
                for k in GREEKS:
                    split[k] += greeks[k]
                for k in SPLIT_COSTS:
                    split[k] += parts[k]
        for groups in by.values():
            for parts in groups.values():
                parts.update({k: round(v, 2) for k, v in parts.items()})
        net = sum(t.pnl for t in result.trades)
        fees = sum(f.fees for f in found)
        out[name] = {
            "trades": len(result.trades),
            "wins": sum(t.pnl > 0 for t in result.trades),
            "net": round(net, 2),
            "fees": round(fees, 2),
            "spread": round(spread, 2),
            "mid": round(net + fees + spread, 2),
            "fills": priced,
            "off_quote": off,
            "unquoted": unquoted,
            "open": result.still_open,
            "by": by,
            "greeks": {k: round(v, 2) for k, v in split.items()},
        }
    return out


# --- saved, and redone when the day's fills or quotes change ---


def _stamp(data_dir: Path, day: date) -> str:
    digest = hashlib.sha256(f"v{VERSION}".encode())
    paths = [data_dir / "quotes" / f"{day}.csv", *sorted((data_dir / "paper").glob(f"*/{day}.csv"))]
    for path in paths:
        if path.exists():
            info = path.stat()
            digest.update(f"{path}|{info.st_size}|{info.st_mtime_ns}".encode())
    return digest.hexdigest()[:16]


def paper_days(data_dir: Path) -> list[date]:
    days = set()
    for path in (data_dir / "paper").glob("*/*.csv"):
        try:
            days.add(date.fromisoformat(path.stem))
        except ValueError:
            continue
    return sorted(days)


def load(data_dir: Path, day: date) -> dict | None:
    path = data_dir / COSTS_DIR / f"{day}.json"
    try:
        return json.loads(path.read_text()) if path.exists() else None
    except ValueError:
        return None


def update(data_dir: Path, now: datetime | None = None, log=print) -> list[date]:
    """Work out each finished paper day that's new or changed. Returns the days done."""
    from spy0dte.scoreboard import finished

    now = now or datetime.now(ET)
    done = []
    for day in paper_days(data_dir):
        if not finished(day, now):
            continue
        stamp = _stamp(data_dir, day)
        saved = load(data_dir, day)
        if saved and saved.get("stamp") == stamp:
            continue
        strategies = day_costs(data_dir, day)
        path = data_dir / COSTS_DIR / f"{day}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"day": str(day), "stamp": stamp, "strategies": strategies}))
        done.append(day)
        t = _total(strategies.values())
        log(f"{day}: at the midpoint {t['mid']:+,.2f}, spread -{t['spread']:,.2f}, "
            f"fees -{t['fees']:,.2f}, net {t['net']:+,.2f}")  # fmt: skip
    return done


KEYS = ("trades", "wins", "net", "fees", "spread", "mid", "fills", "off_quote", "unquoted")


def _total(rows) -> dict:
    total = dict.fromkeys(KEYS, 0)
    for r in rows:
        for k in KEYS:
            total[k] += r[k]
    return {k: round(v, 2) for k, v in total.items()}


def summary(data_dir: Path, strategy: str | None = None) -> dict:
    """Every saved day, added up: overall, by strategy, and by day."""
    by_strategy: dict[str, list[dict]] = {}
    days = []
    for day in paper_days(data_dir):
        saved = load(data_dir, day)
        if not saved:
            continue
        rows = {n: r for n, r in saved["strategies"].items() if not strategy or n == strategy}
        if not rows:
            continue
        for name, r in rows.items():
            by_strategy.setdefault(name, []).append(r)
        days.append({"day": str(day), **_total(rows.values())})
    strategies = []
    for name, rows in by_strategy.items():
        t = _total(rows)
        if not t["trades"]:
            continue
        strategies.append({"name": name, "days": len(rows), **t, **_per_trade(t)})
    strategies.sort(key=lambda r: r["net"], reverse=True)
    total = _total(days)
    every = [r for rows in by_strategy.values() for r in rows]
    return {
        "greeks": _by_the_greeks(by_strategy),
        "strategy": strategy,
        "total": {**total, **_per_trade(total)},
        "days": days,
        "strategies": strategies,
        "by": {
            "price": _breakdown(every, "price", [label for label, _ in PRICES] + [SPREADS]),
            "hold": _breakdown(every, "hold", [label for label, _ in HOLDS]),
        },
        "few": FEW,
        # green before costs, red after: an edge too small to pay for trading it
        "eaten": [s["name"] for s in strategies if s["mid"] > 0 > s["net"]],
        "green_at_mid": sum(s["mid"] > 0 for s in strategies),
        "green_net": sum(s["net"] > 0 for s in strategies),
    }


def _by_the_greeks(by_strategy: dict[str, list[dict]]) -> list[dict]:
    """The trades split by the Greeks, by style (strategies no longer on the list count only
    in "All"): per trade, each Greek's part, what they add up to at the midpoint, and the
    same trades' spread, fees and net."""
    from spy0dte.strategies import STRATEGIES

    styles = {n: STRATEGIES[n]().s.style for n in by_strategy if n in STRATEGIES}
    totals: dict[str, dict] = {}
    for name, rows in by_strategy.items():
        for r in rows:
            split = r.get("greeks")  # (days saved before the split have none)
            if not split or not split["trades"]:
                continue
            for key in filter(None, (styles.get(name), "all")):
                t = totals.setdefault(key, dict.fromkeys(("trades", *GREEKS, *SPLIT_COSTS), 0.0))
                for k in t:
                    t[k] += split[k]
    out = []
    for key, label in (*STYLES, ("all", "All")):
        if not (t := totals.get(key)):
            continue
        n = t["trades"]
        per = {k: round(t[k] / n, 2) for k in (*GREEKS, *SPLIT_COSTS)}
        per["mid"] = round(sum(t[k] for k in GREEKS) / n, 2)
        out.append({"style": key, "label": label, "trades": int(n), "per_trade": per})
    return out


def _breakdown(rows: list[dict], which: str, labels: list[str]) -> list[dict]:
    """The strategies' days added up by where each trade was placed, in the groups' order;
    per trade: at the midpoint, the costs, the net, and the costs as a share of how far a
    trade's result at the midpoint was from zero (`cost_share`)."""
    out = []
    for label in labels:
        total: dict = {}
        for r in rows:
            parts = r.get("by", {}).get(which, {}).get(label)  # (days saved before have none)
            if parts:
                _add(total, parts)
        n = total.get("trades", 0)
        if not n:
            continue
        costs = total["spread"] + total["fees"]
        out.append(
            {
                "label": label,
                **{k: round(total[k], 2) for k in PARTS},
                "mid_per_trade": round(total["mid"] / n, 2),
                "cost_per_trade": round(costs / n, 2),
                "net_per_trade": round(total["net"] / n, 2),
                "cost_share": round(costs / total["moved"], 3) if total["moved"] else None,
            }
        )
    return out


def _per_trade(t: dict) -> dict:
    n = t["trades"]
    return {
        "mid_per_trade": round(t["mid"] / n, 2) if n else None,
        "cost_per_trade": round((t["spread"] + t["fees"]) / n, 2) if n else None,
    }


def format_summary(s: dict, by_day: bool = False) -> str:
    t = s["total"]
    if not t["trades"]:
        return "No finished paper trading days yet."
    lines = [
        f"{t['trades']:,} paper trades: at the midpoint {t['mid']:+,.2f}, the spread "
        f"-{t['spread']:,.2f}, fees -{t['fees']:,.2f}, net {t['net']:+,.2f}",
        f"Per trade: {t['mid_per_trade']:+.2f} at the midpoint, {t['cost_per_trade']:.2f} in costs",
        f"Strategies green at the midpoint: {s['green_at_mid']} of {len(s['strategies'])}; "
        f"green after costs: {s['green_net']}",
    ]
    if t["off_quote"] or t["unquoted"]:
        lines.append(f"Check: {t['off_quote']} fills outside the quote, {t['unquoted']} unquoted")
    if s["eaten"]:
        lines.append(f"Costs turned these red: {', '.join(s['eaten'])}")
    lines.append("")
    lines.append(f"{'Strategy':<30}{'Trades':>7}{'At mid':>10}{'Spread':>9}{'Fees':>9}{'Net':>10}"
                 f"{'Cost/trade':>12}")  # fmt: skip
    for r in s["strategies"]:
        lines.append(
            f"{r['name']:<30}{r['trades']:>7}{r['mid']:>+10.2f}{-r['spread']:>9.2f}"
            f"{-r['fees']:>9.2f}{r['net']:>+10.2f}{r['cost_per_trade']:>12.2f}"
        )
    for title, which in (("By the option's price", "price"), ("By how long held", "hold")):
        lines.append("")
        lines.append(f"{title:<26}{'Trades':>7}{'At mid':>10}{'Costs':>8}{'Net':>9}  a trade; "
                     "costs against a typical move")  # fmt: skip
        for g in s["by"][which]:
            share = f"{g['cost_share']:.0%}" if g["cost_share"] is not None else "-"
            few = "  (few trades)" if g["trades"] < s["few"] else ""
            lines.append(
                f"{g['label']:<26}{g['trades']:>7}{g['mid_per_trade']:>+10.2f}"
                f"{-g['cost_per_trade']:>8.2f}{g['net_per_trade']:>+9.2f}  {share:>4}{few}"
            )
    if s["greeks"]:
        lines.append("")
        names = {"delta": "Direction (delta)", "gamma": "Size of moves (gamma)",
                 "time": "Time decay (theta)", "vol": "Volatility (vega)", "other": "Other",
                 "mid": "At the midpoint", "spread": "Spread", "fees": "Fees",
                 "net": "Net"}  # fmt: skip
        lines.append(
            f"{'By the Greeks, a trade':<26}" + "".join(f"{g['label']:>12}" for g in s["greeks"])
        )
        for k, title in names.items():
            sign = -1 if k in ("spread", "fees") else 1
            lines.append(
                f"{title:<26}" + "".join(f"{sign * g['per_trade'][k]:>+12.2f}" for g in s["greeks"])
            )
        lines.append(f"{'Trades':<26}" + "".join(f"{g['trades']:>12}" for g in s["greeks"]))
    if by_day:
        lines.append("")
        for d in s["days"]:
            costs = d["spread"] + d["fees"]
            lines.append(
                f"{d['day']}  {d['trades']:>5} trades  at mid {d['mid']:>+10.2f}  "
                f"costs -{costs:,.2f}  net {d['net']:>+10.2f}"
            )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Paper trading's results split into costs.")
    parser.add_argument("--strategy", help="one strategy")
    parser.add_argument("--by-day", action="store_true", help="also each day's totals")
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    update(args.data, log=lambda m: None)
    print(format_summary(summary(args.data, args.strategy), args.by_day))


if __name__ == "__main__":
    main()
