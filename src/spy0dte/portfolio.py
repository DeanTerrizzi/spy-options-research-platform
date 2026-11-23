"""One account: what a single real account would have made following the bot.

Every strategy paper trades in its own account, so their results add up to more than one
account could do: at 9:55 on 9/30 a dozen strategies bought the same call. A real account
is one pot of money, with a limit on what it holds at once. This replays the strategies'
backtested trades (the scoreboard's, each with its open and close) through one account:

- Trades are taken in the order they open. One is skipped when the account already holds
  the same option (a dozen strategies buying one call is one trade, not twelve), when it
  already holds `max_open` positions, or once the day's closed trades have lost
  `max_daily_loss`, the bot's own daily limit.
- Which strategies it follows is chosen for each day from the days before it only
  (walk-forward): every strategy, every one but the report card's losers, or the picker's
  automatic picks (its top 3 by recent results).

Each trade keeps its backtested result: a fill doesn't depend on what else the account
holds (the simulated broker fills against the quotes, not against other orders).

    uv run spy0dte-portfolio [--mode skip-losers] [--max-open 2]
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from pathlib import Path

MODES = {
    "all": "Every strategy",
    "skip-losers": "Every strategy but the report card's losers",
    "picks": "The picker's automatic picks",
}
MAX_OPEN = 2
MAX_DAILY_LOSS = 200.0  # the bot's own (risk.RiskLimits)
ASSUMED_HOLD = timedelta(minutes=10)  # for a trade saved without its close (older records)


@dataclass(frozen=True, slots=True)
class DaySim:
    day: date
    pnl: float  # the account's, after fees
    taken: int
    same_option: int  # skipped: the account already held that option
    full: int  # skipped: it already held `max_open` positions
    loss_limit: int  # skipped: the day's losses had reached the limit
    followed: int  # strategies followed that day
    separately: float  # what those strategies made in accounts of their own


def followed(mode: str, table: dict, day: date, names: list[str]) -> list[str]:
    """The strategies the account follows on `day`, chosen from the days before it only."""
    earlier = {d: table[d] for d in table if d < day}
    if mode == "all":
        return names
    if mode == "skip-losers":
        from spy0dte.report_card import grades

        losers = {g.name for g in grades(earlier, names).values() if g.verdict == "losing"}
        return [n for n in names if n not in losers]
    if mode == "picks":
        from spy0dte.picker import pick
        from spy0dte.strategies import DEFAULT_STRATEGY

        return [n for n in pick(earlier, day, DEFAULT_STRATEGY).strategies if n in names]
    raise ValueError(f"unknown mode {mode}; choose from {list(MODES)}")


def simulate_day(day: date, trades: list, max_open: int, max_daily_loss: float) -> DaySim:
    """One account through one day's trades (ml.TradeRecord: opened, closed, symbol, pnl)."""
    held: list = []  # open positions, as their records
    realized = 0.0
    taken = same = full = limit = 0
    total = 0.0
    for t in sorted(trades, key=lambda t: t.opened):
        still = []
        for p in held:
            if (p.closed or p.opened + ASSUMED_HOLD) <= t.opened:
                realized += p.pnl  # closed before this one opens
            else:
                still.append(p)
        held = still
        if realized <= -max_daily_loss:
            limit += 1
        elif t.symbol and any(p.symbol == t.symbol for p in held):
            same += 1
        elif len(held) >= max_open:
            full += 1
        else:
            held.append(t)
            taken += 1
            total += t.pnl
    return DaySim(day, round(total, 2), taken, same, full, limit, 0, 0.0)


def simulate(
    table: dict, records: list, names: list[str], mode: str = "all",
    max_open: int = MAX_OPEN, max_daily_loss: float = MAX_DAILY_LOSS,
) -> dict:  # fmt: skip
    """The account over every day with backtested trades, and its summary."""
    by_day: dict[date, list] = defaultdict(list)
    for r in records:
        by_day[r.day].append(r)
    days = []
    for day in sorted(by_day):
        chosen = set(followed(mode, table, day, names))
        trades = [r for r in by_day[day] if r.strategy in chosen]
        sim = simulate_day(day, trades, max_open, max_daily_loss)
        separately = round(sum(t.pnl for t in trades), 2)
        days.append(DaySim(**(asdict(sim) | {"followed": len(chosen), "separately": separately})))
    pnls = [d.pnl for d in days]
    running = peak = drawdown = 0.0
    for p in pnls:
        running += p
        peak = max(peak, running)
        drawdown = max(drawdown, peak - running)
    return {
        "mode": mode,
        "label": MODES[mode],
        "max_open": max_open,
        "max_daily_loss": max_daily_loss,
        "days": [asdict(d) | {"day": str(d.day)} for d in days],
        "pnl": round(sum(pnls), 2),
        "per_day": round(sum(pnls) / len(pnls), 2) if pnls else 0.0,
        "green_days": sum(p > 0 for p in pnls),
        "max_drawdown": round(drawdown, 2),
        "best_day": max(pnls, default=0.0),
        "worst_day": min(pnls, default=0.0),
        "taken": sum(d.taken for d in days),
        "same_option": sum(d.same_option for d in days),
        "full": sum(d.full for d in days),
        "loss_limit": sum(d.loss_limit for d in days),
        "separately": round(sum(d.separately for d in days), 2),
        "estimated_holds": sum(1 for r in records if r.closed is None),
    }


def load(data_dir: Path) -> tuple[dict, list]:
    """The scoreboard's days and their backtested trades, for the current code."""
    from spy0dte.conditions import load_all
    from spy0dte.scoreboard import load_saved

    return load_saved(data_dir), load_all(data_dir)


def main() -> None:
    from spy0dte.strategies import STRATEGIES

    parser = argparse.ArgumentParser(description="What one real account would have made.")
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--mode", choices=list(MODES), default="all")
    parser.add_argument("--max-open", type=int, default=MAX_OPEN, help="positions held at once")
    args = parser.parse_args()
    table, records = load(args.data)
    if not records:
        print("No backtested trades for the current code yet: they're saved after the close.")
        return
    s = simulate(table, records, list(STRATEGIES), args.mode, args.max_open)
    print(f"One account, {s['label'].lower()}, at most {s['max_open']} positions at once:\n")
    for d in s["days"]:
        skipped = (
            f"{d['same_option']} same option, {d['full']} account full, "
            f"{d['loss_limit']} past the loss limit"
        )
        print(f"{d['day']}  {d['pnl']:+9,.2f}  {d['taken']:>3} taken; skipped {skipped}")
    print(f"\nIn all {s['pnl']:+,.2f} ({s['per_day']:+,.2f} a day), {s['green_days']} green days "
          f"of {len(s['days'])}, worst drawdown {s['max_drawdown']:,.2f}. The same strategies in "
          f"accounts of their own: {s['separately']:+,.2f}.")  # fmt: skip


if __name__ == "__main__":
    main()
