"""Replay historical quotes through a strategy and report how it would have done."""

from __future__ import annotations

import argparse
import csv
import functools
import heapq
import itertools
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from pathlib import Path

from spy0dte.engine import Rejection, Strategy, Trade, TradingEngine
from spy0dte.fees import TASTYTRADE, TRADIER_PRO, FeeModel
from spy0dte.flows import OptionFlows, load_flows
from spy0dte.headlines import HeadlineStore, load_headlines
from spy0dte.market import DailyHistory, daily_history
from spy0dte.markets import Markets, load_markets
from spy0dte.models import ET, Bar, Fill, Quote, require_aware
from spy0dte.news import EconomicEvent, load_events
from spy0dte.overnight import Briefing, load_briefings
from spy0dte.recorder import LIVE_BAR_DELAY, REGULAR_CLOSE, load_sessions
from spy0dte.risk import RiskGuard, RiskLimits
from spy0dte.sim_broker import SimBroker


def load_quotes_csv(path: str | Path) -> Iterator[Quote]:
    """Read quotes from a CSV with columns `ts,symbol,bid,ask`, in the order recorded.

    `ts` must be ISO 8601 with a UTC offset, e.g. `2026-09-28T10:00:00.250-04:00`. A quote
    stamped earlier than the row before it (the feed sends some with the time they last
    changed) counts from when it was recorded: time never runs backwards, so a backtest
    can't know a quote before the live bot did.
    """
    latest = None
    for row in _rows(path):
        ts = require_aware(datetime.fromisoformat(row["ts"]))
        latest = ts if latest is None or ts > latest else latest
        yield Quote(row["symbol"], latest, float(row["bid"]), float(row["ask"]))


def load_bars_csv(path: str | Path, symbol: str = "SPY") -> Iterator[Bar]:
    """Read bars from a CSV with columns `start,end,open,high,low,close,volume`."""
    for row in _rows(path):
        yield Bar(
            symbol,
            require_aware(datetime.fromisoformat(row["start"])),
            require_aware(datetime.fromisoformat(row["end"])),
            float(row["open"]),
            float(row["high"]),
            float(row["low"]),
            float(row["close"]),
            float(row["volume"]),
        )


def _rows(path: str | Path) -> Iterator[dict[str, str]]:
    """CSV rows, minus a cut-off last line in a file the live bot is still writing."""
    with open(path, "rb") as f:
        size = f.seek(0, 2)
        if size:
            f.seek(-1, 2)
        complete = size == 0 or f.read(1) == b"\n"
    with open(path, newline="") as f:
        previous = None
        for row in csv.DictReader(f):
            if previous is not None:
                yield previous
            previous = row
        if previous is not None and complete:
            yield previous


def load_day(
    data_dir: str | Path, day: date, bar_delay: timedelta = LIVE_BAR_DELAY
) -> Iterator[Quote | Bar]:
    """One recorded day, quotes and SPY bars merged in time order.

    Expects `data_dir/quotes/YYYY-MM-DD.csv` and, optionally, `data_dir/bars/YYYY-MM-DD.csv`.
    Each bar reaches the strategy `bar_delay` after it ends, as it would live.
    """
    data_dir = Path(data_dir)
    name = f"{day:%Y-%m-%d}.csv"
    streams: list[Iterator[Quote | Bar]] = [load_quotes_csv(data_dir / "quotes" / name)]
    if (data_dir / "bars" / name).exists():
        bars = load_bars_csv(data_dir / "bars" / name)
        streams.append(replace(b, available=b.end + bar_delay) for b in bars)
    return heapq.merge(*streams, key=lambda event: event.ts)


def recorded_days(data_dir: str | Path) -> list[date]:
    """Every day that has a quotes file, oldest first."""
    files = sorted((Path(data_dir) / "quotes").glob("*.csv"))
    return [date.fromisoformat(f.stem) for f in files]


@dataclass(slots=True)
class BacktestResult:
    net_pnl: float
    total_fees: float
    trades: list[Trade]
    daily_pnl: dict[date, float]
    rejections: list[Rejection]
    max_drawdown: float  # largest fall in net P&L from a previous high, in dollars
    open_positions: dict[str, int] = field(default_factory=dict)

    @property
    def win_rate(self) -> float:
        if not self.trades:
            return 0.0
        return sum(t.pnl > 0 for t in self.trades) / len(self.trades)

    def summary(self) -> str:
        wins = [t.pnl for t in self.trades if t.pnl > 0]
        losses = [t.pnl for t in self.trades if t.pnl <= 0]
        lines = [
            f"Net P&L (after fees): ${self.net_pnl:,.2f}",
            f"Fees paid:            ${self.total_fees:,.2f}",
            f"Trades:               {len(self.trades)}",
            f"Win rate:             {self.win_rate:.1%}",
            f"Average win:          ${sum(wins) / len(wins):,.2f}" if wins else "",
            f"Average loss:         ${sum(losses) / len(losses):,.2f}" if losses else "",
            f"Max drawdown:         ${self.max_drawdown:,.2f}",
            f"Days traded:          {len(self.daily_pnl)}",
            f"Orders rejected:      {len(self.rejections)}",
        ]
        if self.open_positions:
            lines.append(f"STILL OPEN AT END:    {self.open_positions}")
        return "\n".join(line for line in lines if line)


def run_backtest(
    events: Iterable[Quote | Bar],
    strategy: Strategy,
    limits: RiskLimits | None = None,
    fees: FeeModel | None = None,
    early_closes: Mapping[date, time] | None = None,
    news: Iterable[EconomicEvent] = (),
    headlines: HeadlineStore | None = None,
    daily: DailyHistory | None = None,
    briefings: Mapping[date, Briefing] | None = None,
    flows: OptionFlows | None = None,
    markets: Markets | None = None,
) -> BacktestResult:
    """Run `strategy` over quotes and bars, which must be in time order."""
    [result] = run_many(
        events, [strategy], limits, fees, early_closes, news, headlines, daily, briefings, flows,
        markets,
    )  # fmt: skip
    return result


def run_many(
    events: Iterable[Quote | Bar],
    strategies: list[Strategy],
    limits: RiskLimits | None = None,
    fees: FeeModel | None = None,
    early_closes: Mapping[date, time] | None = None,
    news: Iterable[EconomicEvent] = (),
    headlines: HeadlineStore | None = None,
    daily: DailyHistory | None = None,
    briefings: Mapping[date, Briefing] | None = None,
    flows: OptionFlows | None = None,
    markets: Markets | None = None,
) -> list[BacktestResult]:
    """Run several strategies side by side over one pass through the events, each with its
    own simulated account. `news` is the economic calendar, for the news pause,
    `headlines` the news headlines the bot had collected, and `daily` SPY's daily history."""
    news = list(news)
    engines = [
        TradingEngine(
            s,
            SimBroker(fees),
            RiskGuard(limits or RiskLimits(), early_closes, news),
            headlines,
            daily,
            briefings,
            flows,
            markets,
        )
        for s in strategies
    ]
    peaks = [0.0] * len(engines)
    drawdowns = [0.0] * len(engines)
    last_ts: datetime | None = None
    for event in events:
        if last_ts is not None and event.ts < last_ts:
            raise ValueError(f"quotes out of order: {event.ts} came after {last_ts}")
        last_ts = event.ts
        is_bar = isinstance(event, Bar)
        for i, engine in enumerate(engines):
            if is_bar:
                engine.on_bar(event)
            else:
                engine.on_quote(event)
            net = engine.broker.net_pnl
            peaks[i] = max(peaks[i], net)
            drawdowns[i] = max(drawdowns[i], peaks[i] - net)
    for engine in engines:
        engine.finish()
    return [result_of(e, dd) for e, dd in zip(engines, drawdowns, strict=True)]


class FreshEachDay:
    """Wraps a strategy so it starts every trading day from scratch, as the live bot does.

    The live bot starts each morning with empty indicators and warms them up on the day's
    own candles. Without this, a backtest's indicators would carry over from the previous
    day and let it trade in the first minutes, before the live bot could.
    """

    def __init__(self, factory: Callable[[], Strategy]) -> None:
        self.factory = factory
        self.inner = factory()
        self._day: date | None = None
        self._past_journal: list = []

    @property
    def journal(self) -> list:
        """Every day's entries, for strategies that keep a journal."""
        return self._past_journal + list(getattr(self.inner, "journal", []))

    def _check_day(self, ts: datetime) -> None:
        day = ts.astimezone(ET).date()
        if day != self._day:
            if self._day is not None:
                self._past_journal += getattr(self.inner, "journal", [])
                self.inner = self.factory()
            self._day = day

    def on_quote(self, quote: Quote, ctx: TradingEngine) -> None:
        self._check_day(quote.ts)
        self.inner.on_quote(quote, ctx)

    def on_bar(self, bar: Bar, ctx: TradingEngine) -> None:
        self._check_day(bar.end)
        self.inner.on_bar(bar, ctx)

    def on_fill(self, fill: Fill, ctx: TradingEngine) -> None:
        self.inner.on_fill(fill, ctx)


def result_of(engine: TradingEngine, max_drawdown: float) -> BacktestResult:
    """Summarize a finished run, whether backtest or paper trading."""
    broker = engine.broker
    return BacktestResult(
        net_pnl=broker.net_pnl,
        total_fees=broker.total_fees,
        trades=engine.trades,
        daily_pnl=engine.daily_pnl,
        rejections=engine.rejections,
        max_drawdown=max_drawdown,
        open_positions={s: p.qty for s, p in broker.positions.items() if p.qty},
    )


FEE_MODELS = {"tastytrade": TASTYTRADE, "ibkr": FeeModel(), "tradier": TRADIER_PRO}


def early_closes(data_dir: Path) -> dict[date, time]:
    """Recorded days when the market closed before 4 PM, from `data_dir/sessions.csv`."""
    return {d: close for d, (_, close) in load_sessions(data_dir).items() if close != REGULAR_CLOSE}


def _selected_days(args: argparse.Namespace) -> list[date]:
    days = [
        d
        for d in recorded_days(args.data)
        if (args.start is None or d >= args.start) and (args.end is None or d <= args.end)
    ]
    if not days:
        raise SystemExit(f"No recorded days to test in {args.data / 'quotes'}")
    return days


def _common_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--data", type=Path, default=Path("data"), help="folder holding quotes/ and bars/"
    )
    parser.add_argument("--fees", choices=list(FEE_MODELS), default="tastytrade")
    parser.add_argument("--start", type=date.fromisoformat, help="first day, e.g. 2026-10-01")
    parser.add_argument("--end", type=date.fromisoformat, help="last day, e.g. 2026-10-31")
    parser.add_argument(
        "--no-news-pause",
        action="store_true",
        help="don't pause trading around high-impact economic news",
    )


def _variant_args(parser: argparse.ArgumentParser, side_by_side: bool) -> None:
    """Options that change a setting on every strategy tested."""
    from spy0dte.strategies import HOURS, REGIMES, RISK_PROFILES

    also = "also run every strategy with " if side_by_side else "use "
    parser.add_argument(
        "--risk",
        choices=list(RISK_PROFILES),
        help=f"{also}a risk profile: low (win often, small) or high (win rarely, big)",
    )
    parser.add_argument(
        "--mid",
        action="store_true",
        help=f"{also}entries at the midpoint price instead of the ask",
    )
    parser.add_argument(
        "--htf",
        action="store_true",
        help=f"{also}trades only with the 30-minute trend (skipping those against it or when "
        "it's unclear)",
    )
    parser.add_argument(
        "--chop",
        type=float,
        metavar="X",
        help=f"{also}trades skipped when the Choppiness Index is above X (about 61.8 is sideways)",
    )
    parser.add_argument(
        "--vix",
        type=float,
        metavar="X",
        help=f"{also}calls skipped while VIX rose X (0.02 is 2%%) over 15 minutes, puts while it "
        "fell that much",
    )
    parser.add_argument(
        "--lock",
        type=float,
        metavar="DOLLARS",
        help=f"{also}no new trades once a day that was up DOLLARS gives back half (protecting "
        "green days)",
    )
    parser.add_argument(
        "--breadth",
        action="store_true",
        help=f"{also}trades skipped against the average stock (RSP down on the day for a call, "
        "up for a put)",
    )
    parser.add_argument(
        "--debit",
        type=float,
        metavar="W",
        help=f"{also}debit spreads instead of single options: also sell the option W dollars "
        "further out",
    )
    parser.add_argument(
        "--trail",
        type=float,
        metavar="R",
        help=f"{also}a trailing stop R times the risk behind SPY's best price (0 = none)",
    )
    parser.add_argument("--hours", choices=list(HOURS), help=f"{also}entries only in these hours")
    parser.add_argument(
        "--regime",
        choices=list(REGIMES),
        help=f"{also}entries only on calm (VIX1D well below VIX9D) or stressed days",
    )
    parser.add_argument(
        "--mood",
        type=float,
        metavar="X",
        help=f"{also}trades skipped against the pre-market news mood when it leans at least "
        "X (0 to 1) the other way",
    )
    parser.add_argument(
        "--strike",
        type=int,
        metavar="N",
        help=f"{also}the option N strikes in the money (negative: out of the money; 0: the "
        "nearest)",
    )


def _overrides(args: argparse.Namespace) -> dict:
    """The settings `_variant_args` options change, as `make_strategy` keywords."""
    return {
        "risk": args.risk,
        "trail_r": args.trail,
        "hours": args.hours,
        "mood_filter": args.mood,
        "breadth_filter": True if args.breadth else None,
        "htf_filter": True if args.htf else None,
        "max_chop": args.chop,
        "lock_profit_at": args.lock,
        "vix_filter": args.vix,
        "strike_offset": args.strike,
        "entry_at_mid": True if args.mid else None,
        "debit_width": args.debit,
        "regime": args.regime,
    }


def backtest_strategies(
    names: list[str], args: argparse.Namespace, days: list[date], **overrides
) -> dict[str, BacktestResult]:
    """Backtest the named strategies, with settings overridden as in `make_strategy`."""
    return _backtest({name: (name, overrides) for name in names}, args, days)


def run_strategy(data_dir: Path, name: str, **overrides) -> tuple[list[date], BacktestResult]:
    """Backtest one strategy over every recorded day, with settings overridden as in
    `make_strategy`. Returns the days and the result."""
    days = recorded_days(data_dir)
    if not days:
        return [], BacktestResult(0.0, 0.0, [], {}, [], 0.0)
    args = argparse.Namespace(data=data_dir, fees="tastytrade", no_news_pause=False)
    [result] = _backtest({name: (name, overrides)}, args, days).values()
    return days, result


def run_factory(data_dir: Path, factory) -> tuple[list[date], BacktestResult]:
    """Backtest the strategy `factory()` makes (e.g. one being built in the app) over every
    recorded day. Returns the days and the result."""
    days = recorded_days(data_dir)
    if not days:
        return [], BacktestResult(0.0, 0.0, [], {}, [], 0.0)
    args = argparse.Namespace(data=data_dir, fees="tastytrade", no_news_pause=False)
    [result] = _run_factories({"it": factory}, args, days).values()
    return days, result


def _backtest(
    runs: dict[str, tuple[str, dict]], args: argparse.Namespace, days: list[date]
) -> dict[str, BacktestResult]:
    """One pass over the days for every run: label -> (strategy name, setting overrides)."""
    from spy0dte.strategies import make_strategy

    factories = {
        label: functools.partial(make_strategy, name, **overrides)
        for label, (name, overrides) in runs.items()
    }
    return _run_factories(factories, args, days)


def _run_factories(
    factories: dict, args: argparse.Namespace, days: list[date]
) -> dict[str, BacktestResult]:
    """One pass over the days for every run: label -> a function making the strategy."""
    events = itertools.chain.from_iterable(load_day(args.data, d) for d in days)
    results = run_many(
        events,
        [FreshEachDay(factory) for factory in factories.values()],
        limits=RiskLimits(news_pause=not args.no_news_pause),
        fees=FEE_MODELS[args.fees],
        early_closes=early_closes(args.data),
        news=load_events(args.data),
        headlines=HeadlineStore(load_headlines(args.data)),
        daily=daily_history(args.data),
        briefings=load_briefings(args.data),
        flows=load_flows(args.data, days),
        markets=load_markets(args.data, days),
    )
    return dict(zip(factories, results, strict=True))


def compare_main() -> None:
    """Backtest every strategy over the same days and rank them."""
    from spy0dte.strategies import STRATEGIES, STYLES, style_of

    parser = argparse.ArgumentParser(description="Backtest every strategy and compare them.")
    _common_args(parser)
    parser.add_argument("--style", choices=list(STYLES), help="only scalps, or only day trades")
    _variant_args(parser, side_by_side=True)
    args = parser.parse_args()
    days = _selected_days(args)
    styles = {name: style_of(name) for name in STRATEGIES}
    names = [n for n in STRATEGIES if args.style in (None, styles[n])]
    print(f"Comparing {len(names)} strategies over {len(days)} days: {days[0]} to {days[-1]}\n")
    runs = {name: (name, {}) for name in names}
    overrides = _overrides(args)
    variant = any(v is not None for v in overrides.values())
    if variant:
        runs |= {f"{name} (variant)": (name, overrides) for name in names}
    results = _backtest(runs, args, days)
    for style, title in STYLES.items():
        group = {n: results[n] for n in names if styles[n] == style}
        if group:
            print(f"{title}\n\n{format_comparison(group)}\n")
    if variant:
        changed = {n: results[f"{n} (variant)"] for n in names}
        label = variant_label(**overrides)
        print(format_variant_comparison({n: results[n] for n in names}, changed, label))
        print()
    print(
        "W/L = the average win's size next to the average loss's (reward to risk, as it "
        "turned out).\nProfit f. (profit factor) = total won / total lost; above 1.0 makes "
        "money.\n"
        "Judge strategies on many trades: under ~100, luck can easily swamp skill."
    )


def _average_hold_minutes(result: BacktestResult) -> float:
    if not result.trades:
        return 0.0
    held = sum((t.closed - t.opened).total_seconds() for t in result.trades)
    return held / len(result.trades) / 60


def format_comparison(results: dict[str, BacktestResult]) -> str:
    width = max(len("Strategy"), *(len(name) for name in results)) + 2
    header = (
        f"{'Strategy':<{width}}{'Trades':>7}{'Win %':>7}{'Avg win':>9}{'Avg loss':>10}"
        f"{'W/L':>6}{'Profit f.':>10}{'Avg hold':>10}{'Fees':>9}{'Net P&L':>10}{'Max DD':>9}"
    )
    lines = [header]
    ranked = sorted(results.items(), key=lambda item: item[1].net_pnl, reverse=True)
    for name, r in ranked:
        wins = [t.pnl for t in r.trades if t.pnl > 0]
        losses = [t.pnl for t in r.trades if t.pnl <= 0]
        avg_win = sum(wins) / len(wins) if wins else 0.0
        avg_loss = sum(losses) / len(losses) if losses else 0.0
        factor = f"{sum(wins) / -sum(losses):.2f}" if losses and sum(losses) < 0 else "-"
        hold = f"{_average_hold_minutes(r):.0f} min" if r.trades else "-"
        size = f"{avg_win / -avg_loss:.1f}" if wins and avg_loss < 0 else "-"
        lines.append(
            f"{name:<{width}}{len(r.trades):>7}{r.win_rate:>7.0%}{avg_win:>9,.2f}{avg_loss:>10,.2f}"
            f"{size:>6}{factor:>10}{hold:>10}{r.total_fees:>9,.2f}{r.net_pnl:>10,.2f}"
            f"{r.max_drawdown:>9,.2f}"
        )
    return "\n".join(lines)


def variant_label(
    trail_r: float | None = None,
    hours: str | None = None,
    mood_filter: float | None = None,
    strike_offset: int | None = None,
    risk: str | None = None,
    entry_at_mid: bool | None = None,
    debit_width: float | None = None,
    regime: str | None = None,
    breadth_filter: bool | None = None,
    htf_filter: bool | None = None,
    max_chop: float | None = None,
    lock_profit_at: float | None = None,
    vix_filter: float | None = None,
) -> str:
    """E.g. "trailing 1R, morning hours"."""
    parts = [f"{risk} risk"] if risk else []
    if trail_r is not None:
        parts.append(f"trailing {trail_r:g}R" if trail_r else "no trailing")
    if hours is not None:
        parts.append(f"{hours} hours")
    if mood_filter is not None:
        parts.append(f"mood filter {mood_filter:g}" if mood_filter else "no mood filter")
    if strike_offset is not None:
        where = "in" if strike_offset > 0 else "out of"
        parts.append(
            f"strikes {abs(strike_offset)} {where} the money" if strike_offset else "nearest strike"
        )
    if entry_at_mid:
        parts.append("midpoint entries")
    if debit_width:
        parts.append(f"${debit_width:g}-wide debit spreads")
    if regime:
        parts.append(f"{regime} days only")
    if breadth_filter:
        parts.append("with the average stock only")
    if htf_filter:
        parts.append("with the 30-minute trend only")
    if max_chop:
        parts.append(f"choppiness under {max_chop:g}")
    if lock_profit_at:
        parts.append(f"green days protected from ${lock_profit_at:g}")
    if vix_filter:
        parts.append(f"not against a {vix_filter:.0%} VIX move")
    return ", ".join(parts)


def format_variant_comparison(
    base: dict[str, BacktestResult], changed: dict[str, BacktestResult], label: str
) -> str:
    """Each strategy as it is, next to the same strategy with changed settings."""
    width = max(len("Strategy"), *(len(name) for name in base)) + 2
    lines = [
        f"Side by side: every strategy as it is, and with {label}.",
        "",
        f"{'':<{width}}{'--- as it is ---':>24}   {'--- ' + label + ' ---':>24}",
        f"{'Strategy':<{width}}{'Trades':>7}{'Win %':>7}{'Net P&L':>10}   "
        f"{'Trades':>7}{'Win %':>7}{'Net P&L':>10}{'Change':>10}",
    ]
    ranked = sorted(base, key=lambda n: changed[n].net_pnl - base[n].net_pnl, reverse=True)
    for name in ranked:
        b, t = base[name], changed[name]
        lines.append(
            f"{name:<{width}}{len(b.trades):>7}{b.win_rate:>7.0%}{b.net_pnl:>10,.2f}   "
            f"{len(t.trades):>7}{t.win_rate:>7.0%}{t.net_pnl:>10,.2f}"
            f"{t.net_pnl - b.net_pnl:>+10,.2f}"
        )
    total_base = sum(r.net_pnl for r in base.values())
    total_changed = sum(r.net_pnl for r in changed.values())
    lines.append(
        f"{'ALL':<{width}}{'':>14}{total_base:>10,.2f}   {'':>14}{total_changed:>10,.2f}"
        f"{total_changed - total_base:>+10,.2f}"
    )
    return "\n".join(lines)


def main() -> None:
    from spy0dte.strategies import DEFAULT_STRATEGY, STRATEGIES
    from spy0dte.strategy import describe_option

    parser = argparse.ArgumentParser(description="Backtest a strategy over recorded days.")
    _common_args(parser)
    parser.add_argument("--strategy", choices=list(STRATEGIES), default=DEFAULT_STRATEGY)
    parser.add_argument("--trades", action="store_true", help="list every trade")
    _variant_args(parser, side_by_side=False)
    args = parser.parse_args()

    days = _selected_days(args)
    print(f"Backtesting {args.strategy} over {len(days)} days: {days[0]} to {days[-1]}\n")
    [result] = backtest_strategies([args.strategy], args, days, **_overrides(args)).values()
    print(result.summary())
    print("\nBy day:")
    for day, pnl in result.daily_pnl.items():
        print(f"  {day}  ${pnl:>9,.2f}")
    if args.trades:
        print("\nTrades:")
        for t in result.trades:
            held = (t.closed - t.opened).total_seconds() / 60
            print(
                f"  {t.opened.astimezone(ET):%Y-%m-%d %H:%M:%S}  {describe_option(t.symbol):<14}"
                f"  held {held:4.1f} min  ${t.pnl:>8,.2f}"
            )
