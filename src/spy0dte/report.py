"""How paper trading has gone so far, day by day, from the fills in `data/paper/`.

uv run spy0dte-report             # one line per day
uv run spy0dte-report --trades    # every buy and sell, with money spent and P&L
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from spy0dte.engine import Trade, TradingEngine
from spy0dte.fees import FeeModel
from spy0dte.models import CONTRACT_MULTIPLIER, ET, Side
from spy0dte.paper import FillLog
from spy0dte.risk import RiskGuard, RiskLimits
from spy0dte.sim_broker import SimBroker
from spy0dte.strategy import describe_option


class _NoStrategy:
    def on_quote(self, quote, ctx) -> None: ...
    def on_bar(self, bar, ctx) -> None: ...
    def on_fill(self, fill, ctx) -> None: ...


@dataclass(frozen=True, slots=True)
class DayResult:
    day: date
    net_pnl: float  # realized, after fees
    fees: float
    trades: list[Trade]
    still_open: bool

    @property
    def wins(self) -> int:
        return sum(t.pnl > 0 for t in self.trades)


def day_result(fill_log: FillLog, day: date) -> DayResult:
    """Replay one day's saved fills to rebuild its trades and profit."""
    broker = SimBroker(FeeModel())  # fees come from the saved fills, not this model
    engine = TradingEngine(_NoStrategy(), broker, RiskGuard(RiskLimits()))
    engine.restore(fill_log.load(day), day)
    return DayResult(
        day,
        broker.realized_pnl - broker.total_fees,
        broker.total_fees,
        engine.trades,
        any(p.qty for p in broker.positions.values()),
    )


def format_report(results: list[DayResult]) -> str:
    if not results:
        return "No paper trading days yet. Fills are saved in data/paper/ as the bot trades."
    lines = [f"{'Day':<12}{'Trades':>7}{'Wins':>6}{'Fees':>10}{'Net P&L':>11}{'Running':>11}"]
    running = 0.0
    for r in results:
        running += r.net_pnl
        note = "  (position left open)" if r.still_open else ""
        lines.append(
            f"{r.day!s:<12}{len(r.trades):>7}{r.wins:>6}{r.fees:>10,.2f}"
            f"{r.net_pnl:>11,.2f}{running:>11,.2f}{note}"
        )
    trades = [t for r in results for t in r.trades]
    wins = [t.pnl for t in trades if t.pnl > 0]
    losses = [t.pnl for t in trades if t.pnl <= 0]
    green_days = sum(r.net_pnl > 0 for r in results)
    totals = f"Days: {len(results)} ({green_days} profitable)   Trades: {len(trades)}"
    if trades:
        totals += f"   Win rate: {len(wins) / len(trades):.0%}"
    lines += ["", totals]
    if wins:
        lines.append(f"Average win: ${sum(wins) / len(wins):,.2f}")
    if losses:
        lines.append(f"Average loss: ${sum(losses) / len(losses):,.2f}")
    lines.append(f"Total after fees: ${running:,.2f}")
    return "\n".join(lines)


def format_trades(fill_log: FillLog, day: date) -> str:
    """Every fill of one day, with the money spent or received and each trade's result."""
    lines = [f"{day}"]
    held: dict[str, int] = {}
    cash: dict[str, float] = {}  # premium paid (negative) or received, minus fees, per trade
    for f in fill_log.load(day):
        amount = f.price * f.qty * CONTRACT_MULTIPLIER
        signed = f.qty if f.side is Side.BUY else -f.qty
        held[f.symbol] = held.get(f.symbol, 0) + signed
        cash[f.symbol] = cash.get(f.symbol, 0.0) + (-amount if signed > 0 else amount) - f.fees
        action = "BUY " if f.side is Side.BUY else "SELL"
        money = f"spent ${amount:,.2f}" if f.side is Side.BUY else f"received ${amount:,.2f}"
        line = (
            f"  {f.ts.astimezone(ET):%H:%M:%S}  {action} {f.qty} {describe_option(f.symbol):<14}"
            f" at ${f.price:.2f}  {money:<18} fees ${f.fees:.2f}"
        )
        if held[f.symbol] == 0:
            line += f"   -> trade P&L ${cash.pop(f.symbol):,.2f}"
        lines.append(line)
    if len(lines) == 1:
        lines.append("  no trades")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Summarize paper trading results.")
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--trades", action="store_true", help="list every buy and sell")
    parser.add_argument("--day", type=date.fromisoformat, help="only this day, e.g. 2026-09-28")
    args = parser.parse_args()
    logs = strategy_logs(args.data)
    if not logs:
        print(format_report([]))
    for name, fill_log in logs.items():
        days = [d for d in fill_log.days() if args.day is None or d == args.day]
        print(f"=== {name} ===")
        if args.trades:
            for d in days:
                print(format_trades(fill_log, d) + "\n")
        print(format_report([day_result(fill_log, d) for d in days]) + "\n")


def strategy_logs(data_dir: Path) -> dict[str, FillLog]:
    """Each strategy's paper fills, from the folders in `data_dir/paper/`."""
    paper = data_dir / "paper"
    folders = sorted(p for p in paper.iterdir() if p.is_dir()) if paper.exists() else []
    return {p.name: FillLog(p) for p in folders}


if __name__ == "__main__":
    main()
