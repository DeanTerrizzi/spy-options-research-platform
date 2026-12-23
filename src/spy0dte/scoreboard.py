"""Every strategy's result on each recorded day, from backtests, saved so each day is run once.

Results go in `data/scoreboard/YYYY-MM-DD.json`, stamped with a fingerprint of the bot's
code: when the code changes (a strategy's rules may have), those days are run again. A day
still in progress is never saved. The same runs save every trade's facts at entry and its
result (`data/ml/records/`), which machine learning learns from (ml.py).

    uv run spy0dte-scoreboard            # fill in any missing days and show the totals
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
from datetime import date, datetime, time
from multiprocessing import get_context
from pathlib import Path

from spy0dte.models import ET

SCOREBOARD_DIR = "scoreboard"
CODE_DIR = Path(__file__).parent
# Code that can't change a backtest's trades (reports, the app, the service, the picker),
# left out of the fingerprint so editing it doesn't throw the saved results away.
NOT_TRADING = {
    "__init__.py", "backup.py", "conditions.py", "cost_ideas.py", "costs.py", "coverage.py",
    "daily.py", "databento_book.py", "dte.py", "morning.py", "deans_search.py", "sell_search.py",
    "news_history.py",
    "trend_why.py", "day_types.py", "event_study.py", "factors.py", "factor_sources.py",
    "odds.py", "event_odds.py", "tv_tuning.py", "tv_pairs.py", "tv_combos.py", "big_days.py",
    "giveback.py", "breakeven.py", "exit_choices.py", "once_a_day.py", "ema_vwap_rsi.py",
    "online_ideas.py", "swing_ideas.py", "worth_holding.py", "skip_entries.py",
    "day_kinds.py", "pair_combos.py", "stock_news.py", "scanner.py",
    "surprise_days.py",
    "big_move_days.py", "night_watch.py", "level_watch.py", "foreign_markets.py",
    "futures_morning.py",
    "premarket_volume.py",
    "edge.py", "far_options.py", "fear.py", "in_play.py", "indicator_search.py", "retest_search.py",
    "changes.py", "fresh_years.py", "history.py", "holidays.py", "ml.py", "moves.py",
    "nightly.py", "notify.py",
    "opinions.py", "order_book.py", "book_filter.py", "qqq.py", "debit_spreads.py", "overlap.py",
    "evening_summary.py", "strike_ladder.py", "overnight_session.py", "exits_live.py",
    "night_study.py", "day_review.py", "wider_desk.py", "forced_flows.py",
    "night_and_day.py", "published_patterns.py", "auction_fade.py", "month_end.py",
    "switching.py",
    "overnight.py", "paper.py",
    "picker.py", "portfolio.py", "premium.py", "public_copy.py",
    "quality.py", "readiness.py", "reconcile.py", "report.py", "report_card.py", "research.py",
    "real_prices.py", "reward_risk.py",
    "safe_copy.py", "shares_desk.py", "sit_out.py", "swing.py", "swing_picks.py", "thetadata.py",
    "scoreboard.py", "synthetic.py", "the_one.py", "timeframe_study.py", "timeframes.py",
    "timeofday.py", "weekly.py",
    "winners.py",
}  # fmt: skip


@dataclass(frozen=True, slots=True)
class DayScore:
    trades: int
    wins: int
    pnl: float  # net, after fees
    fees: float
    max_drawdown: float


def code_version() -> str:
    """A fingerprint of the code that decides trades: it changes whenever any of it does."""
    from spy0dte import custom

    digest = hashlib.sha1()
    digest.update(custom.fingerprint(custom.data_dir()))  # strategies built in the app
    for path in sorted(CODE_DIR.glob("*.py")):
        if path.name in NOT_TRADING:
            continue
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


def _path(data_dir: Path, day: date) -> Path:
    return data_dir / SCOREBOARD_DIR / f"{day}.json"


def _load(data_dir: Path, day: date, version: str) -> dict[str, DayScore] | None:
    path = _path(data_dir, day)
    if not path.exists():
        return None
    data = json.loads(path.read_text())
    if data.get("code") != version:
        return None
    return {name: DayScore(**score) for name, score in data["results"].items()}


def load_saved(data_dir: Path) -> dict[date, dict[str, DayScore]]:
    """Every saved day's results for the current code, without running anything."""
    version = code_version()
    table = {}
    for path in sorted((data_dir / SCOREBOARD_DIR).glob("*.json")):
        day = date.fromisoformat(path.stem)
        if (saved := _load(data_dir, day, version)) is not None:
            table[day] = saved
    return table


def finished(day: date, now: datetime) -> bool:
    """Whether `day`'s trading is over, so its results are final."""
    local = now.astimezone(ET)
    return day < local.date() or (day == local.date() and local.time() >= time(16, 5))


def workers() -> int:
    """Processes to score with: most of this Mac's cores, leaving some for everything else."""
    return max(1, min(6, (os.cpu_count() or 2) - 2))


def run_day(
    data_dir: Path, day: date, names: list[str], processes: int | None = None
) -> dict[str, DayScore]:
    """Backtest the strategies over one recorded day, as the live bot would have traded it."""
    return run_day_records(data_dir, day, names, processes)[0]


def run_day_records(
    data_dir: Path, day: date, names: list[str], processes: int | None = None
) -> tuple[dict[str, DayScore], list[dict]]:
    """The day's scores, and each trade's facts at entry with its result (for machine
    learning). Strategies don't affect each other, so they're split across `processes` (by
    default `workers()`), each replaying the day for its share."""
    processes = workers() if processes is None else processes
    if processes <= 1 or len(names) < 2 * processes:
        return _run_day(data_dir, day, names)
    shares = [names[i::processes] for i in range(processes)]  # mixes slow and quick ones
    merged: dict[str, DayScore] = {}
    records: list[dict] = []
    with ProcessPoolExecutor(processes, mp_context=get_context("spawn")) as pool:
        for part, found in pool.map(_run_day, [data_dir] * processes, [day] * processes, shares):
            merged |= part
            records += found
    order = {name: i for i, name in enumerate(names)}
    records.sort(key=lambda r: (order[r["strategy"]], r["opened"]))
    return {name: merged[name] for name in names}, records


def day_context(data_dir: Path, day: date) -> dict:
    """What a day's backtest knows besides prices, as the live bot knew it: the calendar,
    headlines, history, briefings, option flows, related markets and order flow, and early
    closes (run_many's arguments)."""
    from spy0dte.backtest import FEE_MODELS, early_closes
    from spy0dte.flows import load_flows
    from spy0dte.headlines import HeadlineStore, load_headlines
    from spy0dte.market import daily_history
    from spy0dte.markets import load_markets
    from spy0dte.news import load_events
    from spy0dte.overnight import load_briefings

    return {
        "fees": FEE_MODELS["tastytrade"],
        "early_closes": early_closes(data_dir),
        "news": load_events(data_dir),
        "headlines": HeadlineStore(load_headlines(data_dir)),
        "daily": daily_history(data_dir),
        "briefings": load_briefings(data_dir),
        "flows": load_flows(data_dir, [day]),
        "markets": load_markets(data_dir, [day]),
    }


def _run_day(data_dir: Path, day: date, names: list[str]) -> tuple[dict[str, DayScore], list[dict]]:
    from spy0dte import exits
    from spy0dte.backtest import FreshEachDay, load_day, run_many
    from spy0dte.ml import records_of

    chosen = exits.in_force(data_dir, day)  # the exits the day traded with, as live
    wrapped = [FreshEachDay(exits.maker(name, chosen.get(name))) for name in names]
    results = run_many(load_day(data_dir, day), wrapped, **day_context(data_dir, day))
    scores = {
        name: DayScore(
            len(r.trades),
            sum(t.pnl > 0 for t in r.trades),
            round(r.net_pnl, 2),
            round(r.total_fees, 2),
            round(r.max_drawdown, 2),
        )
        for name, r in zip(names, results, strict=True)
    }
    records = [
        {
            "strategy": r.strategy,
            "opened": r.opened.isoformat(),
            "closed": r.closed.isoformat() if r.closed else None,
            "symbol": r.symbol,
            "features": r.features,
            "pnl": round(r.pnl, 2),
        }  # fmt: skip
        for r in records_of(names, wrapped, results)
    ]
    return scores, records


def scores(
    data_dir: Path, days: list[date], now: datetime | None = None, log=print
) -> dict[date, dict[str, DayScore]]:
    """Each day's results for every strategy, running (and saving) the days not yet done."""
    from spy0dte.ml import has_records, save_records
    from spy0dte.strategies import STRATEGIES

    now = now or datetime.now(ET)
    version = code_version()
    names = list(STRATEGIES)
    table = {}
    for day in days:
        saved = _load(data_dir, day, version)
        if saved is not None and set(saved) == set(names) and has_records(data_dir, day, version):
            table[day] = saved
            continue
        log(f"Backtesting {len(names)} strategies on {day}...")
        table[day], records = run_day_records(data_dir, day, names)
        if finished(day, now):
            path = _path(data_dir, day)
            path.parent.mkdir(parents=True, exist_ok=True)
            results = {n: asdict(s) for n, s in table[day].items()}
            path.write_text(json.dumps({"code": version, "results": results}, indent=1))
            save_records(data_dir, day, version, records)
    return table


def format_scoreboard(table: dict[date, dict[str, DayScore]]) -> str:
    if not table:
        return "No recorded days yet."
    names = sorted({n for day in table.values() for n in day})
    rows = []
    for name in names:
        days = [table[d][name] for d in table if name in table[d]]
        pnl = sum(s.pnl for s in days)
        rows.append(
            (
                pnl,
                name,
                sum(s.trades for s in days),
                sum(s.wins for s in days),
                sum(s.pnl > 0 for s in days),
                sum(s.trades > 0 for s in days),
                max((s.pnl for s in days), default=0.0),
                min((s.pnl for s in days), default=0.0),
            )
        )
    width = max(len("Strategy"), *(len(n) for n in names)) + 2
    lines = [
        f"{len(table)} days: {min(table)} to {max(table)}",
        "",
        f"{'Strategy':<{width}}{'Net P&L':>10}{'Trades':>8}{'Win %':>7}{'Green days':>12}"
        f"{'Best day':>10}{'Worst day':>11}",
    ]
    for pnl, name, trades, wins, green, active, best, worst in sorted(rows, reverse=True):
        rate = f"{wins / trades:.0%}" if trades else "-"
        lines.append(
            f"{name:<{width}}{pnl:>10,.2f}{trades:>8}{rate:>7}{f'{green}/{active}':>12}"
            f"{best:>10,.2f}{worst:>11,.2f}"
        )
    lines.append("\nGreen days = days it made money / days it traded.")
    return "\n".join(lines)


def main() -> None:
    from spy0dte.backtest import recorded_days

    parser = argparse.ArgumentParser(description="Every strategy's result on each recorded day.")
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    table = scores(args.data, recorded_days(args.data))
    print(format_scoreboard(table))


if __name__ == "__main__":
    main()
