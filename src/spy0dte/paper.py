"""Paper trade the strategy live: real tastytrade data, simulated orders, no real money.

It runs the same engine, risk limits, and simulated broker as the backtest, prints the
indicators at every 1-minute candle and each trade decision, and also records the day's
data like `spy0dte-record` does. If it restarts mid-day, it picks up the day's earlier
trades from `data/paper/`. Start it before the open and leave it running:

    uv run spy0dte-paper
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

from spy0dte import exits
from spy0dte.backtest import FEE_MODELS, result_of
from spy0dte.engine import TradingEngine
from spy0dte.flows import LiveFlows
from spy0dte.headlines import LiveHeadlines, briefing, collect
from spy0dte.market import LiveDailyHistory
from spy0dte.markets import LiveMarkets
from spy0dte.models import ET, Bar, Fill, Quote, Side
from spy0dte.moves import MoveWatcher, SharpMove, possible_reasons, save_move
from spy0dte.news import load_events, refresh_events
from spy0dte.notify import notify
from spy0dte.overnight import load_briefings, morning_briefing
from spy0dte.picker import save_trading
from spy0dte.recorder import (
    REGULAR_CLOSE,
    LiveFeed,
    Recording,
    hold_live_lock,
    live_events,
    run_async,
)
from spy0dte.risk import RiskGuard, RiskLimits
from spy0dte.sim_broker import SimBroker
from spy0dte.strategies import DEFAULT_STRATEGY, STRATEGIES, make_strategy
from spy0dte.strategy import OptionScalper, Snapshot, TradePlan, describe_option

log = logging.getLogger("spy0dte.paper")

# With more strategies than this, a notification for every fill would be a flood: they're
# logged, and the day's result comes as one notification at the close.
FILL_ALERTS_UP_TO = 3


def format_snapshot(s: Snapshot) -> str:
    def num(x: float | None, digits: int = 2) -> str:
        return "  ...  " if x is None else f"{x:.{digits}f}"

    c = s.candle
    trend = ""
    if s.ema_fast is not None and s.ema_slow is not None and s.vwap is not None:
        above = "above" if c.close > s.vwap else "below"
        up = "up" if s.ema_fast > s.ema_slow else "down"
        trend = f" | {above} VWAP, EMAs {up}"
    return (
        f"{c.start.astimezone(ET):%H:%M} candle  SPY {c.close:.2f}  "
        f"VWAP {num(s.vwap)}  EMA9 {num(s.ema_fast)}  EMA21 {num(s.ema_slow)}  "
        f"RSI {num(s.rsi, 1)}  ATR {num(s.atr)}{trend}"
    )


class FillLog:
    """Saves simulated fills to `data/paper/<strategy>/YYYY-MM-DD.csv` and reads them back."""

    HEADER = ["ts", "symbol", "side", "qty", "price", "fees", "order"]

    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def path(self, day: date) -> Path:
        return self.directory / f"{day:%Y-%m-%d}.csv"

    def save(self, fill: Fill) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.path(fill.ts.astimezone(ET).date())
        is_new = not path.exists()
        # The order id ties a spread's legs together; files started before it was saved
        # keep their shorter rows.
        with_order = is_new or path.read_text().split("\n", 1)[0].rstrip().endswith(",order")
        with open(path, "a", newline="") as f:
            writer = csv.writer(f)
            if is_new:
                writer.writerow(self.HEADER)
            row = [fill.ts.isoformat(), fill.symbol, fill.side.value, fill.qty, fill.price]
            writer.writerow([*row, fill.fees, fill.order_id] if with_order else [*row, fill.fees])

    def load(self, day: date) -> list[Fill]:
        path = self.path(day)
        if not path.exists():
            return []
        with open(path, newline="") as f:
            return [
                Fill(
                    r.get("order") or f"restored-{i}",
                    r["symbol"],
                    Side(r["side"]),
                    int(r["qty"]),
                    float(r["price"]),
                    float(r["fees"]),
                    datetime.fromisoformat(r["ts"]),
                )
                for i, r in enumerate(csv.DictReader(f))
            ]

    def days(self) -> list[date]:
        return [date.fromisoformat(p.stem) for p in sorted(self.directory.glob("*.csv"))]

    # Each closed trade's plan (its SPY target and stop) and why it ended, for the app's
    # replay, one JSON object a line in plans-YYYY-MM-DD.jsonl (not .csv: that's the fills).

    def plans_path(self, day: date) -> Path:
        return self.directory / f"plans-{day:%Y-%m-%d}.jsonl"

    def save_plan(self, plan: TradePlan) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        row = {
            "opened": plan.opened.isoformat(), "closed": plan.closed.isoformat(),
            "symbol": plan.symbol, "direction": plan.direction, "target": plan.target,
            "stop": plan.stop, "final_stop": plan.final_stop, "reason": plan.reason,
        }  # fmt: skip
        with open(self.plans_path(plan.opened.astimezone(ET).date()), "a") as f:
            f.write(json.dumps(row) + "\n")

    def load_plans(self, day: date) -> list[dict]:
        path = self.plans_path(day)
        if not path.exists():
            return []
        plans = []
        for line in path.read_text().splitlines():
            try:
                plans.append(json.loads(line))
            except ValueError:
                continue  # a line cut off mid-write
        return plans


class Narrated:
    """Wraps a strategy to report and save its fills, without changing what it does."""

    def __init__(self, strategy: OptionScalper, fills: FillLog, alerts: bool) -> None:
        self.strategy = strategy
        self.fills = fills
        self.alerts = alerts

    def on_quote(self, quote: Quote, ctx: TradingEngine) -> None:
        self.strategy.on_quote(quote, ctx)

    def on_bar(self, bar: Bar, ctx: TradingEngine) -> None:
        self.strategy.on_bar(bar, ctx)

    def on_fill(self, fill: Fill, ctx: TradingEngine) -> None:
        self.fills.save(fill)
        verb = "Bought" if fill.side is Side.BUY else "Sold"
        message = f"{verb} {fill.qty} {describe_option(fill.symbol)} at ${fill.price:.2f}"
        if ctx.position(fill.symbol) == 0 and ctx.trades and ctx.trades[-1].closed == fill.ts:
            message += f". Trade P&L ${ctx.trades[-1].pnl:,.2f}"
        message += f". Day P&L ${ctx.day_pnl:,.2f}"
        log.info("FILLED: %s (fees $%.2f)", message, fill.fees)
        if self.alerts:
            notify(f"SPY bot ({self.strategy.name}, paper)", message)
        plans = getattr(self.strategy, "plans", [])  # a retired strategy's stand-in has none
        noted = len(plans)
        self.strategy.on_fill(fill, ctx)
        for plan in plans[noted:]:  # a trade this fill closed
            try:
                self.fills.save_plan(plan)
            except OSError as e:
                log.warning("Couldn't save a trade's plan for the app: %s", e)


def announce_news(news: list, alerts: bool) -> None:
    """Log today's economic news, and notify about high-impact releases at the day's start."""
    now = datetime.now(ET)
    today = [e for e in news if e.day == now.date() and e.impact in ("high", "medium")]
    if not today:
        log.info("No medium- or high-impact economic news today.")
        return
    log.info("Economic news today: %s", "; ".join(e.describe() for e in today))
    big = [e for e in today if e.impact == "high"]
    if big and alerts and now.time() < time(9, 35):  # once, at the normal morning start
        notify("SPY bot: big economic news today", "; ".join(e.describe() for e in big))


def announce_mood(headlines: LiveHeadlines, alerts: bool) -> None:
    """Log the news mood and latest headlines; notify about the mood at the day's start."""
    now = datetime.now(UTC)
    log.info("News headlines:\n%s", briefing(headlines, now))
    mood = headlines.premarket_mood(now)
    if mood and alerts and now.astimezone(ET).time() < time(9, 35):
        notify("SPY bot: pre-market news", f"Headlines are {mood.describe()}.")


async def explain_move(
    move: SharpMove, out: Path, headlines: LiveHeadlines, news: list, alerts: bool
) -> None:
    """Look for news behind a sudden move, right away and again 5 minutes later (free
    feeds lag). Never lets a problem reach the trading."""
    try:
        shown: set[str] = set()
        for attempt, note in enumerate(("right away", "5 minutes later")):
            if attempt:
                await asyncio.sleep(300)
            await asyncio.to_thread(collect, out)
            now = datetime.now(UTC)
            headlines.refresh(now, force=True)
            reasons = possible_reasons(move, headlines.everything(), news, now)
            save_move(out, move, reasons, note)
            new = [r for r in reasons if r not in shown]
            shown.update(reasons)
            if attempt and not new:
                continue
            text = "; ".join(new) if new else "no headline or scheduled news found yet"
            log.info("SHARP MOVE: %s. Possible reasons (%s): %s", move.describe(), note, text)
            if alerts:
                title = "SPY bot: sharp move" + (" (news update)" if attempt else "")
                notify(title, f"{move.describe()}. {text}")
    except Exception as e:  # noqa: BLE001
        log.warning("Couldn't look up news for a sharp move (%s: %s).", type(e).__name__, e)


@dataclass(slots=True)
class Desk:
    """One strategy's paper trading: its own simulated account and fill log."""

    name: str
    strategy: OptionScalper
    fills: FillLog
    engine: TradingEngine
    peak: float = 0.0
    max_drawdown: float = 0.0
    errors: int = 0  # after one, it stops trading for the day; after two, it's set aside


class Retired:
    """Stands in for a strategy that hit an error: it does nothing, so its account only
    closes what it holds and keeps the day's books."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.journal: list = []

    def on_quote(self, quote: Quote, ctx: TradingEngine) -> None:
        pass

    def on_bar(self, bar: Bar, ctx: TradingEngine) -> None:
        pass

    def on_fill(self, fill: Fill, ctx: TradingEngine) -> None:
        pass


def feed(desk: Desk, event: Quote | Bar) -> None:
    """Pass one event to a strategy's account. An error stops that strategy for the day
    (closing what it holds), never the others or the recording."""
    if desk.errors >= 2:
        return
    try:
        if isinstance(event, Bar):
            desk.engine.on_bar(event)
        else:
            desk.engine.on_quote(event)
        net = desk.engine.broker.net_pnl
        desk.peak = max(desk.peak, net)
        desk.max_drawdown = max(desk.max_drawdown, desk.peak - net)
    except Exception:  # noqa: BLE001 - one strategy's bug mustn't stop the rest
        desk.errors += 1
        if desk.errors == 1:
            log.exception(
                "%s hit an error: it stops trading for today and closes what it holds. "
                "The other strategies carry on.",
                desk.name,
            )
            narrator = desk.engine.strategy
            if isinstance(narrator, Narrated):
                narrator.strategy = Retired(desk.name)  # fills are still saved
            try:
                desk.engine.flatten()
            except Exception:  # noqa: BLE001
                desk.errors = 2
        if desk.errors >= 2:
            log.exception("%s's account hit an error too; it's set aside for today.", desk.name)


def early_close(close_at: datetime) -> time | None:
    """The early close to trade by, from tastytrade's regular close for today: one before 4 PM
    (a half day). One after 4 PM is refused and logged: same-day options expire at 4 PM whatever
    the stock market's hours (a guard for 23-hour trading from 2026-12-06; tastytrade keeps the
    extended hours apart, as `close_at_ext`)."""
    closes = close_at.astimezone(ET).time()
    if closes > REGULAR_CLOSE:
        log.warning("tastytrade says the market closes at %s ET; trading to 4 PM, when the "
                    "options expire.", f"{closes:%H:%M}")  # fmt: skip
        return None
    return closes if closes < REGULAR_CLOSE else None


QUIET, BUSY = 0.8, 0.2  # days moving more than this share of the days before: the fifths


def moved_words(moved: float, more: float, since: date) -> str:
    """SPY's day in a sentence, from `history.how_quiet`: how far it moved, against the days
    since `since`, and for the quietest and busiest fifths what such a day means here."""
    text = f"SPY moved {moved:.2%} from its low to its high, " + (
        f"quieter than {more:.0%} of days since {since.year}"
        if more >= 0.5
        else f"busier than {1 - more:.0%} of days since {since.year}"
    )
    if more >= QUIET:
        text += ": a quiet day, when buying options seldom pays"
    elif more <= BUSY:
        text += ": a busy day, the kind the bot does best on"
    return text + "."


def day_done_message(
    results: list[tuple[str, object]],
    gaps: list[str],
    moved: tuple[float, float, date] | None = None,
) -> str:
    """The close's notification: each strategy's result, or with many, the totals, the
    best, and the worst; and how far SPY moved (`moved`: `history.how_quiet`'s)."""
    data = f"Data gaps: {'; '.join(gaps)}." if gaps else "Data complete."
    if moved:
        data = f"{moved_words(*moved)} {data}"
    if len(results) <= FILL_ALERTS_UP_TO:
        parts = [f"{name} ${r.net_pnl:,.2f} ({len(r.trades)} trades)" for name, r in results]
        return "; ".join(parts) + f". {data}"
    traded = [(name, r) for name, r in results if r.trades]
    total = sum(r.net_pnl for _, r in results)
    trades = sum(len(r.trades) for _, r in results)
    green = sum(r.net_pnl > 0 for _, r in traded)
    text = (
        f"{len(results)} strategies, {trades} trades, ${total:,.2f} in all; "
        f"{green} of {len(traded)} that traded made money."
    )
    if traded:
        best = max(traded, key=lambda nr: nr[1].net_pnl)
        worst = min(traded, key=lambda nr: nr[1].net_pnl)
        text += (
            f" Best {best[0]} ${best[1].net_pnl:,.2f}; worst {worst[0]} ${worst[1].net_pnl:,.2f}."
        )
    return f"{text} {data}"


async def paper_trade(
    strikes_each_side: int,
    out: Path,
    fees: str,
    alerts: bool,
    strategy_names: list[str],
    ml_filter: bool = False,
    auto: bool = False,
    ml_shadow: bool = False,
) -> None:
    error = await asyncio.to_thread(refresh_events, out)
    if error:
        log.warning(error)
    news = load_events(out)
    briefing = await morning_briefing(out)  # also refreshes the daily history files
    headlines = LiveHeadlines(out, datetime.now(UTC))
    daily = LiveDailyHistory(out)
    flows = LiveFlows(out, datetime.now(UTC))
    markets = LiveMarkets(out, datetime.now(UTC))
    briefings = load_briefings(out)
    if auto:
        from spy0dte.picker import morning_picks

        picks = morning_picks(out, briefing, DEFAULT_STRATEGY)
        strategy_names = [n for n in picks.strategies if n in STRATEGIES] or strategy_names
        log.info("Today's strategies (%s): %s. %s", picks.method, strategy_names, picks.reason)
    try:
        save_trading(out, datetime.now(ET).date(), strategy_names)  # for the app
    except OSError as e:
        log.warning("Couldn't note today's strategies for the app: %s", e)
    desks = []
    fill_alerts = alerts and len(strategy_names) <= FILL_ALERTS_UP_TO
    chosen = exits.in_force(out, datetime.now(ET).date())  # as the day's backtests have them
    changed = [n for n in strategy_names if exits.changes(n, chosen.get(n))]
    if changed:
        log.info("Exits chosen from their past: %s", "; ".join(
            f"{n} {chosen[n]['label']}" for n in changed))  # fmt: skip
    if cheaper := [n for n in strategy_names if exits.cheaper(chosen.get(n))]:
        log.info(
            "Switched on by the cheaper ways' verdict (%s): %s",
            ", ".join(f"{k} {v}" for k, v in exits.cheaper(chosen[cheaper[0]]).items()),
            ", ".join(cheaper),
        )
    for name in strategy_names:
        found = chosen.get(name)
        strategy = make_strategy(name, **(exits.changes(name, found) | exits.cheaper(found)))
        fill_log = FillLog(out / "paper" / name)
        engine = TradingEngine(
            Narrated(strategy, fill_log, fill_alerts),
            SimBroker(FEE_MODELS[fees]),
            RiskGuard(RiskLimits(), news=news),
            headlines,
            daily,
            briefings,
            flows,
            markets,
        )
        desks.append(Desk(name, strategy, fill_log, engine))
    log.info(
        "Paper trading %s with simulated orders, each in its own account. No real money is used.",
        ", ".join(strategy_names),
    )
    announce_news(news, alerts)
    announce_mood(headlines, alerts)
    if briefing:
        log.info("Morning briefing:\n%s", briefing.describe())
        if alerts and datetime.now(ET).time() < time(9, 35):
            notify(
                f"SPY bot: overnight sentiment {briefing.label}",
                briefing.describe().splitlines()[1].strip()
                + "; "
                + briefing.describe().splitlines()[2].strip(),
            )
    if ml_shadow and not ml_filter:
        from spy0dte.ml import load_mode

        ml_filter = load_mode(out) == "on"  # turned on in the app
    if ml_shadow and not ml_filter:
        from spy0dte.ml import MODEL_PATH, MLTradeFilter, ShadowFilter

        model_path = out / MODEL_PATH
        if model_path.exists():
            shadow = ShadowFilter(MLTradeFilter.load(model_path), out)
            for desk in desks:
                desk.strategy.trade_filter = shadow
            log.info(
                "ML in shadow mode: the model (trained on %d trades through %s) gives its "
                "opinion on every entry, saved for the app; it blocks none.",
                shadow.model.trade_count,
                shadow.model.trained_through,
            )
        else:
            log.info("ML: no model yet (it trains once enough days are recorded).")
    if ml_filter:
        from spy0dte.ml import MODEL_PATH, MLTradeFilter

        model_path = out / MODEL_PATH
        if model_path.exists():
            model = MLTradeFilter.load(model_path)
            for desk in desks:
                desk.strategy.trade_filter = model
            log.info(
                "ML filter on: trained on %d trades through %s.",
                model.trade_count,
                model.trained_through,
            )
        else:
            log.warning(
                "No ML model at %s yet (run: uv run spy0dte-learn); trading without it.", model_path
            )

    today = datetime.now(ET).date()
    for desk in desks:
        earlier = desk.fills.load(today)
        if not earlier:
            continue
        desk.engine.restore(earlier, today)
        still_open = any(desk.engine.position(s) for s in {f.symbol for f in earlier})
        desk.strategy.restore_day(today, trades=len(desk.engine.trades) + still_open)
        log.info(
            "%s: picked up where today's earlier run left off: %d trades, day P&L $%.2f",
            desk.name,
            len(desk.engine.trades),
            desk.engine.day_pnl,
        )
        if still_open:
            log.info("%s: a position was still open before the restart; closing it.", desk.name)

    def on_connect(feed: LiveFeed) -> None:
        if (closes := early_close(feed.close_at)) is not None:
            for desk in desks:
                desk.engine.guard.set_early_close(feed.today, closes)

    started = datetime.now(UTC)
    catching_up = True
    latest: list[Snapshot] = []

    def show(snapshot: Snapshot) -> None:
        if catching_up:
            latest[:] = [snapshot]
        else:
            log.info(format_snapshot(snapshot))

    desks[0].strategy.on_candle = show  # one strategy shows the chart
    strategy_log = logging.getLogger("spy0dte.strategy")
    recording = Recording(out)
    watcher = MoveWatcher()
    lookups: set[asyncio.Task] = set()
    finished = False
    try:
        async for event in live_events(strikes_each_side, out, on_connect):
            recording.save(event)
            headlines.refresh(datetime.now(UTC))
            daily.refresh(datetime.now(UTC))
            flows.refresh(datetime.now(UTC))
            markets.refresh(datetime.now(UTC))
            was_catching_up = catching_up
            # Bars from before startup replay the morning to warm up the indicators.
            catching_up = isinstance(event, Bar) and event.end < started - timedelta(seconds=15)
            if was_catching_up and not catching_up and latest:
                log.info("Caught up on today's candles. Latest: %s", format_snapshot(latest[0]))
            strategy_log.disabled = catching_up
            for desk in desks:
                feed(desk, event)
            is_bar = isinstance(event, Bar)
            if is_bar and not catching_up and (move := watcher.update(event)):
                task = asyncio.create_task(explain_move(move, out, headlines, news, alerts))
                lookups.add(task)  # keep a reference until it finishes
                task.add_done_callback(lookups.discard)
        finished = True
    finally:
        recording.close()
        results = []
        for desk in desks:
            try:
                desk.engine.finish()
                result = result_of(desk.engine, desk.max_drawdown)
            except Exception:  # noqa: BLE001 - the others' results still count
                log.exception("Couldn't sum up %s's day.", desk.name)
                continue
            results.append((desk.name, result))
            log.info("End of session for %s.\n%s", desk.name, result.summary())
        if finished and alerts:
            from spy0dte.coverage import day_coverage

            close = desks[0].engine.guard.close_at(today).time()
            gaps = day_coverage(out, today).problems(close)
            try:
                from spy0dte.history import how_quiet

                moved = how_quiet(out, today)
            except Exception:  # noqa: BLE001 - the day's message goes without it
                log.exception("Couldn't set SPY's day against the minute history.")
                moved = None
            notify("SPY bot (paper): day done", day_done_message(results, gaps, moved))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--strikes", type=int, default=15, help="strikes to stream on each side of the SPY price"
    )
    parser.add_argument("--out", type=Path, default=Path("data"))
    parser.add_argument("--fees", choices=list(FEE_MODELS), default="tastytrade")
    parser.add_argument(
        "--no-alerts", action="store_true", help="don't show Mac notifications for trades"
    )
    parser.add_argument(
        "--strategy",
        nargs="+",
        choices=list(STRATEGIES),
        default=[DEFAULT_STRATEGY],
        help="one or more strategies, each paper traded in its own account",
    )
    parser.add_argument(
        "--auto",
        action="store_true",
        help="trade the strategies spy0dte-pick chose (data/picks.json)",
    )
    parser.add_argument(
        "--ml-filter", action="store_true", help="let the model from spy0dte-learn vet entries"
    )
    parser.add_argument(
        "--ml-shadow",
        action="store_true",
        help="ask the model about every entry and save its answers, but block none",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")
    lock = hold_live_lock(args.out)  # noqa: F841 - released when the process exits
    run_async(
        paper_trade(
            args.strikes,
            args.out,
            args.fees,
            not args.no_alerts,
            args.strategy,
            args.ml_filter,
            args.auto,
            args.ml_shadow,
        )
    )


if __name__ == "__main__":
    main()
