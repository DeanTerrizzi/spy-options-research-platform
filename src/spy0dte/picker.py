"""Choose which strategies to paper trade, from how they've been doing: judged walk-forward.

Two ways to pick, each tested honestly:

- Recent winners: rank the strategies by net P&L over the last 10 recorded days (from the
  scoreboard), keep those with at least 3 trades and a positive total, take the top 3.
- Similar days: describe each day by what its morning briefing knew (futures overnight,
  SPY's pre-market gap, VIX1D, VIX1D / VIX9D, overnight sentiment, big news due), find the
  7 past days most like today, and take the 3 strategies that did best on those.

With too little history, or nothing positive, it runs the default strategy.

The walk-forward test makes each past day's picks from the days before it only, then
compares that day's results for the picks with running every strategy and with the default
strategy. The similar-days method is used only once it has beaten recent winners over at
least 10 test days. The evening's picks are saved in `data/picks.json`; with similar days,
the paper trader redoes the pick each morning once the briefing is in.

    uv run spy0dte-pick
"""

from __future__ import annotations

import argparse
import json
import math
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from spy0dte.models import ET
from spy0dte.news import EconomicEvent
from spy0dte.overnight import Briefing
from spy0dte.scoreboard import DayScore, finished, load_saved, scores

PICKS_FILE = "picks.json"
MANUAL_FILE = "picks-manual.json"  # chosen by hand in the app: wins over the automatic picks
LOOKBACK_DAYS = 10
TOP = 3
MIN_TRADES = 3
MIN_DAYS = 5
SIMILAR_DAYS = 7  # neighbors to learn from
MIN_SIMILAR_HISTORY = 10  # past days with a briefing needed first
MIN_TEST_DAYS = 10  # before trusting similar days over recent winners


@dataclass(frozen=True, slots=True)
class Picks:
    strategies: list[str]
    through: date | None  # the last day of results they're based on
    reason: str
    method: str = "recent"  # "recent" winners, or "similar" days


def pick(
    table: dict[date, dict[str, DayScore]],
    before: date,
    default: str,
    lookback: int = LOOKBACK_DAYS,
    top: int = TOP,
    min_trades: int = MIN_TRADES,
    min_days: int = MIN_DAYS,
) -> Picks:
    """The strategies to run on `before`, from the days before it only."""
    days = sorted(d for d in table if d < before)[-lookback:]
    if len(days) < min_days:
        return Picks([default], days[-1] if days else None, f"fewer than {min_days} days so far")
    totals: dict[str, float] = {}
    trades: dict[str, int] = {}
    for d in days:
        for name, s in table[d].items():
            totals[name] = totals.get(name, 0.0) + s.pnl
            trades[name] = trades.get(name, 0) + s.trades
    ranked = sorted(
        (n for n in totals if totals[n] > 0 and trades[n] >= min_trades),
        key=lambda n: totals[n],
        reverse=True,
    )[:top]
    if not ranked:
        return Picks([default], days[-1], f"nothing made money over the last {len(days)} days")
    summary = ", ".join(f"{n} ${totals[n]:,.2f}" for n in ranked)
    return Picks(ranked, days[-1], f"best over the last {len(days)} days: {summary}")


@dataclass(frozen=True, slots=True)
class TrialDay:
    day: date
    picks: list[str]
    picked: float  # the picks' P&L that day, per strategy (their average)
    everything: float  # every strategy's average that day
    default: float


def walk_forward(table: dict[date, dict[str, DayScore]], default: str, **rules) -> list[TrialDay]:
    result = []
    for day in sorted(table):
        picks = pick(table, day, default, **rules)
        if picks.strategies == [default] and picks.reason.startswith("fewer"):
            continue
        today = table[day]
        picked = [today[n].pnl for n in picks.strategies if n in today]
        result.append(
            TrialDay(
                day,
                picks.strategies,
                sum(picked) / len(picked) if picked else 0.0,
                sum(s.pnl for s in today.values()) / len(today),
                today[default].pnl if default in today else 0.0,
            )
        )
    return result


def format_walk_forward(test: list[TrialDay]) -> str:
    if not test:
        return (
            f"Not enough days yet: picking needs {MIN_DAYS} days of results before the first "
            "test day."
        )
    lines = [f"{'Day':<12}{'Picks':>9}{'All':>9}{'Default':>9}   Picked", ""]
    for t in test:
        lines.append(
            f"{t.day!s:<12}{t.picked:>9,.2f}{t.everything:>9,.2f}{t.default:>9,.2f}   "
            f"{', '.join(t.picks)}"
        )
    totals = [sum(getattr(t, f) for t in test) for f in ("picked", "everything", "default")]
    lines.append(f"{'Total':<12}{totals[0]:>9,.2f}{totals[1]:>9,.2f}{totals[2]:>9,.2f}")
    lines.append(
        "\nP&L per strategy run: the picks' average, every strategy's average, and the default "
        "strategy.\nPicking works only if 'Picks' beats 'All' over many days."
    )
    return "\n".join(lines)


# --- similar days ---


@dataclass(frozen=True, slots=True)
class DayConditions:
    """What the morning briefing knew about a day."""

    futures: float | None = None  # S&P 500 futures overnight, %
    gap: float | None = None  # SPY before the open vs yesterday's close, %
    vix1d: float | None = None
    term: float | None = None  # VIX1D / VIX9D
    sentiment: float | None = None
    big_news: bool = False  # high-impact economic news due today


# How big a difference counts as "one step" apart, for each condition.
SCALES = {"futures": 0.5, "gap": 0.5, "vix1d": 3.0, "term": 0.15, "sentiment": 0.5}


def day_conditions(
    briefing: Briefing | None, events: Iterable[EconomicEvent], day: date
) -> DayConditions | None:
    if briefing is None:
        return None
    return DayConditions(
        briefing.futures,
        briefing.premarket,
        briefing.vix1d,
        briefing.term,
        briefing.score,
        any(e.day == day and e.impact == "high" for e in events),
    )


def distance(a: DayConditions, b: DayConditions) -> float | None:
    """How different two days' conditions were; None if nothing to compare."""
    steps = [
        ((x - y) / scale) ** 2
        for name, scale in SCALES.items()
        if (x := getattr(a, name)) is not None and (y := getattr(b, name)) is not None
    ]
    if not steps:
        return None
    steps.append(float(a.big_news != b.big_news))
    return math.sqrt(sum(steps) / len(steps))


def similar_pick(
    table: dict[date, dict[str, DayScore]],
    conditions: dict[date, DayConditions],
    today: DayConditions,
    before: date,
    default: str,
    neighbors: int = SIMILAR_DAYS,
    top: int = TOP,
    min_trades: int = 2,
    min_days: int = MIN_SIMILAR_HISTORY,
) -> Picks:
    """The strategies that did best on the past days most like `today`."""
    past = [
        (dist, d)
        for d in table
        if d < before and d in conditions
        and (dist := distance(today, conditions[d])) is not None
    ]  # fmt: skip
    if len(past) < min_days:
        return Picks([default], max(table, default=None), f"fewer than {min_days} days with a "
                     "briefing so far", "similar")  # fmt: skip
    nearest = [d for _, d in sorted(past)[:neighbors]]
    names = {n for d in nearest for n in table[d]}
    average = {
        n: sum(table[d][n].pnl for d in nearest if n in table[d]) / len(nearest) for n in names
    }
    trades = {n: sum(table[d][n].trades for d in nearest if n in table[d]) for n in names}
    ranked = sorted(
        (n for n in names if average[n] > 0 and trades[n] >= min_trades),
        key=lambda n: average[n],
        reverse=True,
    )[:top]
    if not ranked:
        return Picks([default], max(nearest), "nothing made money on similar days", "similar")
    summary = ", ".join(f"{n} ${average[n]:,.2f}/day" for n in ranked)
    return Picks(ranked, max(nearest), f"best on the {len(nearest)} most similar days: {summary}",
                 "similar")  # fmt: skip


def walk_forward_similar(
    table: dict[date, dict[str, DayScore]], conditions: dict[date, DayConditions], default: str
) -> list[TrialDay]:
    result = []
    for day in sorted(table):
        if day not in conditions:
            continue
        picks = similar_pick(table, conditions, conditions[day], day, default)
        if picks.reason.startswith("fewer"):
            continue
        today = table[day]
        picked = [today[n].pnl for n in picks.strategies if n in today]
        result.append(
            TrialDay(
                day,
                picks.strategies,
                sum(picked) / len(picked) if picked else 0.0,
                sum(s.pnl for s in today.values()) / len(today),
                today[default].pnl if default in today else 0.0,
            )
        )
    return result


def choose_method(recent: list[TrialDay], similar: list[TrialDay]) -> str:
    """ "similar" once it beat recent winners over at least MIN_TEST_DAYS common days."""
    by_day = {t.day: t for t in recent}
    common = [t for t in similar if t.day in by_day]
    if len(common) < MIN_TEST_DAYS:
        return "recent"
    similar_total = sum(t.picked for t in common)
    recent_total = sum(by_day[t.day].picked for t in common)
    return "similar" if similar_total > recent_total else "recent"


def past_conditions(data_dir: Path) -> dict[date, DayConditions]:
    from spy0dte.news import load_events
    from spy0dte.overnight import load_briefings

    events = load_events(data_dir)
    return {
        day: c
        for day, b in load_briefings(data_dir).items()
        if (c := day_conditions(b, events, day)) is not None
    }


def morning_picks(data_dir: Path, briefing: Briefing | None, default: str) -> Picks:
    """Today's strategies: any chosen by hand; else the evening's picks, or, when similar
    days has earned it, a fresh pick from this morning's briefing."""
    manual = load_manual(data_dir)
    if manual:
        if trades_everything(data_dir):
            from spy0dte.report_card import losers_to_skip
            from spy0dte.strategies import STRATEGIES

            skipped = losers_to_skip(data_dir, list(STRATEGIES))
            but = f", except {len(skipped)} the report card grades losing" if skipped else ""
            return Picks(manual, None, f"every strategy, chosen in the app{but}", "all")
        return Picks(manual, None, "chosen by hand in the app", "manual")
    saved = load_picks(data_dir) or Picks([default], None, "no picks saved yet")
    if saved.method != "similar" or briefing is None:
        return saved
    from spy0dte.news import load_events

    day = briefing.made_at.astimezone(ET).date()
    today = day_conditions(briefing, load_events(data_dir), day)
    if today is None:
        return saved
    picks = similar_pick(load_saved(data_dir), past_conditions(data_dir), today, day, default)
    return saved if picks.strategies == [default] else picks


def _trading_path(data_dir: Path, day: date) -> Path:
    return data_dir / "logs" / f".trading-{day}.json"


def save_trading(data_dir: Path, day: date, names: list[str]) -> None:
    """Note the strategies the paper trader started `day` with, for the app (they can
    differ from what the picks say now), and its trading code's fingerprint, so its day is
    compared with a backtest only if that ran the same code (reconcile.py)."""
    from spy0dte.scoreboard import code_version

    path = _trading_path(data_dir, day)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"strategies": names, "saved_at": datetime.now(ET).isoformat(), "code": code_version()}
    path.write_text(json.dumps(data))


def load_trading_info(data_dir: Path, day: date) -> dict | None:
    """What `save_trading` noted for `day`: strategies, saved_at, and code (if noted)."""
    path = _trading_path(data_dir, day)
    try:
        return json.loads(path.read_text()) if path.exists() else None
    except ValueError:
        return None


def load_trading(data_dir: Path, day: date) -> list[str] | None:
    """The strategies the paper trader is trading on `day`, if it has started."""
    path = _trading_path(data_dir, day)
    if not path.exists():
        return None
    try:
        return list(json.loads(path.read_text())["strategies"])
    except (ValueError, KeyError):
        return None


def tomorrow_message(data_dir: Path, table: dict, day: date | None, picks: Picks) -> str:
    """The evening's word on what trades next. Strategies chosen in the app win over the
    automatic picks, so then it names them (until 2026-10-26 it named the picks, which
    didn't trade); otherwise the picks, after the day's best of every strategy."""
    chosen = load_manual(data_dir)
    if chosen:
        if trades_everything(data_dir):
            return f"Next: every strategy ({len(chosen)}), as chosen in the app."
        named = ", ".join(chosen[:3]) + (f" and {len(chosen) - 3} more" if len(chosen) > 3 else "")
        return f"Next: the {len(chosen)} you chose in the app ({named})."
    scored = table.get(day, {}) if day else {}
    best = max(scored.items(), key=lambda kv: kv[1].pnl) if scored else None
    today = f"Today's best: {best[0]} ${best[1].pnl:,.2f}. " if best else ""
    return f"{today}Next: {', '.join(picks.strategies)}"


def load_manual(data_dir: Path) -> list[str]:
    """The strategies chosen in the app; with "every strategy" chosen, all of them,
    including any added since (built-in or built in the app)."""
    path = data_dir / MANUAL_FILE
    if not path.exists():
        return []
    data = json.loads(path.read_text())
    if data.get("all"):
        from spy0dte.report_card import losers_to_skip
        from spy0dte.strategies import STRATEGIES

        names = list(STRATEGIES)
        skipped = set(losers_to_skip(data_dir, names))  # the report card's clear losers
        return [n for n in names if n not in skipped]
    return data.get("strategies", [])


def trades_everything(data_dir: Path) -> bool:
    path = data_dir / MANUAL_FILE
    return path.exists() and bool(json.loads(path.read_text()).get("all"))


def save_manual(data_dir: Path, strategies: list[str], everything: bool = False) -> None:
    """Trade these strategies from the next start on (`everything`: every strategy, even
    ones added later); an empty list goes back to automatic."""
    path = data_dir / MANUAL_FILE
    if not strategies and not everything:
        path.unlink(missing_ok=True)
        return
    data = {"strategies": [] if everything else strategies, "made_at": datetime.now(ET).isoformat()}
    path.write_text(json.dumps(data | ({"all": True} if everything else {}), indent=2))


def save_picks(data_dir: Path, picks: Picks) -> None:
    data = asdict(picks) | {
        "through": picks.through.isoformat() if picks.through else None,
        "made_at": datetime.now(ET).isoformat(),
    }
    (data_dir / PICKS_FILE).write_text(json.dumps(data, indent=2))


def load_picks(data_dir: Path) -> Picks | None:
    path = data_dir / PICKS_FILE
    if not path.exists():
        return None
    data = json.loads(path.read_text())
    through = date.fromisoformat(data["through"]) if data.get("through") else None
    return Picks(data["strategies"], through, data["reason"], data.get("method", "recent"))


def evening(data_dir: Path, run, tell=None) -> None:
    """The evening run, step by step: fill the day's gaps, score it, pick tomorrow's
    strategies, then every analysis and the housekeeping. Each step is one of `run`'s
    (nightly.Run), which records it; only the scoring and the picks stop the rest if they
    fail. `tell(title, message)` sends a notification (None: none are sent)."""
    from spy0dte.backtest import recorded_days
    from spy0dte.strategies import DEFAULT_STRATEGY, STRATEGIES

    now = run.started
    # First, this Mac's gaps from the backup recorder (backup.py): the Mac's own data comes first
    with run.step("fill this Mac's gaps from the backup recorder") as said:
        from spy0dte import backup

        filled = backup.evening(data_dir, now)
        said.note(f"{len(filled)} day{'' if len(filled) == 1 else 's'} filled")
    with run.step("score the day for every strategy", must=True) as said:
        days = [d for d in recorded_days(data_dir) if finished(d, now)]  # final results only
        table = scores(data_dir, days, now)
        said.note(f"{len(days)} recorded day{'' if len(days) == 1 else 's'}")
    with run.step("pick tomorrow's strategies", must=True) as said:
        recent = walk_forward(table, DEFAULT_STRATEGY)
        similar = walk_forward_similar(table, past_conditions(data_dir), DEFAULT_STRATEGY)
        print("Walk-forward test: each day's picks made from the days before it only.\n")
        print("Recent winners:\n")
        print(format_walk_forward(recent))
        print("\nSimilar days:\n")
        print(format_walk_forward(similar))
        method = choose_method(recent, similar)
        tomorrow = max(table, default=datetime.now(ET).date())
        picks = pick(table, date.max, DEFAULT_STRATEGY)
        picks = Picks(
            [n for n in picks.strategies if n in STRATEGIES], picks.through, picks.reason, method
        )
        save_picks(data_dir, picks)
        why = (
            "it beat recent winners"
            if method == "similar"
            else f"until similar days beats it over {MIN_TEST_DAYS} test days"
        )
        print(f"\nMethod: {method} ({why}).")
        print(f"Picks for the next trading day after {tomorrow}: {', '.join(picks.strategies)}")
        print(f"  ({picks.reason})")
        if method == "similar":
            print("  (redone in the morning from the day's briefing)")
        own = ", ".join(picks.strategies)
        if chosen := load_manual(data_dir):  # these trade, not the picks
            whom = "every strategy" if trades_everything(data_dir) else f"the {len(chosen)}"
            own = f"{own}; {whom} chosen in the app trade instead"
            print(f"  ({whom} chosen in the app trade instead)")
        said.note(own)
        if tell:
            day = tomorrow if table else None
            tell("SPY bot: tomorrow's strategies", tomorrow_message(data_dir, table, day, picks))

    # From here on nothing can undo the night's picks: each step stands or falls alone.
    with run.step("compare live trading with the backtest"):
        from spy0dte import reconcile

        print("\nLive against the backtest:\n")
        reconcile.update(data_dir, days, table)
    with run.step("grade the strategies"):
        from spy0dte import report_card as rc

        names = list(STRATEGIES)
        print("\nReport card:\n")
        card = rc.grades(table, names)
        print(rc.format_report(card, rc.walk_forward(table, names), rc.skip_mode(data_dir)))
    with run.step("map which strategies make the same trades"):
        from spy0dte import overlap

        print()
        overlap.update(data_dir)
    # Then the exit lab's research and machine learning, which the picks don't depend on.
    with run.step("research exits"):
        from spy0dte.research import update

        update(data_dir, days)
    with run.step("update the machine learning"):
        from spy0dte import ml

        ml.update(data_dir, days)
    with run.step("judge the machine learning's live opinions") as said:
        from spy0dte import opinions

        print()
        found = opinions.update(data_dir)
        if found["recipes"]:
            said.note(opinions.headline(found))
    with run.step("write the weekly review"):  # after Friday's close it's announced
        from spy0dte import weekly

        print("\n" + weekly.headline(weekly.update(data_dir, notify_friday=tell is not None)))
    with run.step("check the data's quality"):
        from spy0dte import quality

        print("\nData quality:\n")
        quality.update(data_dir)
    with run.step("split the paper trades into the idea and its costs"):
        from spy0dte import costs

        print("\nTrading costs:\n")
        costs.update(data_dir)
    with run.step("re-test cheaper ways to trade the day trades") as said:
        from spy0dte import cost_ideas

        print("\nCheaper ways to trade the day trades:\n")
        found = cost_ideas.update(data_dir, days)
        decided = cost_ideas.decide(data_dir, found, datetime.now(ET))  # the first verdict only
        said.note(" ".join(filter(None, (cost_ideas.headline(found), decided))))
        if decided:
            print(decided)
            if tell:
                tell("SPY bot: cheaper fills", decided)
    # Months of SPY's minute candles, and each strategy's entries tested on them
    with run.step("fetch new minute candles") as said:
        from spy0dte import history

        print("\nMinute history:\n")
        try:
            history.update(data_dir)
        except Exception as e:  # noqa: BLE001 - what's saved is tested all the same
            print(f"Couldn't fetch new minutes ({type(e).__name__}: {e}).")
            said.problem(f"{type(e).__name__}: {e}"[:200])
    with run.step("keep the night's futures") as said:  # night_watch.py: a night not kept is gone
        from spy0dte import night_watch

        said.note(night_watch.keep(data_dir, log=lambda line: None))
    with run.step("keep SPY's night (23-hour trading from 12/6)") as said:  # overnight_session.py
        from spy0dte import overnight_session

        said.note(overnight_session.keep(data_dir, now.astimezone(ET).date(), said, now=now))
    with run.step("test every strategy's entries on the minute history"):
        from spy0dte import history

        history.test(data_dir)
        history.note_drift(data_dir)
        print(history.headline(history.save_summary(data_dir)))  # kept for the app
    with run.step("test other targets and trailing stops on the minute history") as said:
        from spy0dte import reward_risk

        print()
        said.note(reward_risk.headline(reward_risk.update(data_dir)))
    with run.step("choose each strategy's exits from its past") as said:  # exits.py trades them
        from spy0dte import reward_risk

        chosen = reward_risk.choose_exits(data_dir, now)
        print(f"\nExits: {chosen}")
        said.note(chosen)
    with run.step("compare the times of day on the minute history") as said:
        from spy0dte import timeofday

        print()
        said.note(timeofday.update(data_dir)["said"])
    with run.step("keep ThetaData's option prices while the plan lasts") as said:
        from spy0dte import thetadata

        print()
        said.note(thetadata.keep_new(data_dir))
    with run.step("replay the strategies at real option prices") as said:
        from spy0dte import real_prices

        print()
        found = real_prices.update(data_dir, most=real_prices.NIGHTLY_MOST)
        said.note(found.get("said", ""))
    with run.step("sort the strategies by big days and ordinary days") as said:
        from spy0dte import day_kinds

        print()
        found = day_kinds.update(data_dir)
        said.note(found["said"])
        if found["troubles"]:
            said.problem(f"Days that couldn't be replayed: {'; '.join(found['troubles'])}")
    with run.step("follow The One's ideas forward") as said:
        from spy0dte import the_one

        print()
        found = the_one.forward(data_dir)
        said.note(" ".join(the_one.said(n, r["judged"], "the days since")
                           for n, r in found.items()))  # fmt: skip
    with run.step("test the swing rules, and keep the swing desk's paper trades") as said:
        from spy0dte import swing

        print()
        try:
            swing.fetch_vix(data_dir)  # yesterday's close, for the rules and the prices
        except Exception as e:  # noqa: BLE001 - the saved history still serves
            said.problem(f"Couldn't fetch VIX from Cboe ({type(e).__name__}: {e})"[:200])
        swing.update(data_dir)  # the rules over the years
        found = swing.update_forward(data_dir)  # at real option prices
        checked = (
            swing.held_check(data_dir, date.fromisoformat(found["through"]))
            if (found["through"])
            else ""
        )  # its own 3:55 PM quotes against the recorder's
        said.note(" ".join(filter(None, [swing.desk_line(found), checked])))
    with run.step("keep the shares desk's paper trades") as said:  # nine dip rules, in shares
        from spy0dte import shares_desk

        said.note(shares_desk.evening(data_dir))  # and its one judgment, the evening it's due
    with run.step("keep the wider desk's paper trades") as said:  # 13 rules, 4 funds, in shares
        from spy0dte import wider_desk

        line, troubles = wider_desk.evening(data_dir)  # each family judged once, when due
        for trouble in troubles:
            said.problem(trouble)
        said.note(line)
    with run.step("keep the month-end Treasuries' paper record") as said:
        from spy0dte import month_end

        line, troubles = month_end.evening(data_dir)  # judged once, at its 60th month
        for trouble in troubles:
            said.problem(trouble)
        said.note(line)
    with run.step("keep the switching account's paper record") as said:
        from spy0dte import switching

        line, troubles = switching.evening(data_dir)  # judged once, at its 500th day
        for trouble in troubles:
            said.problem(trouble)
        said.note(line)
    with run.step("describe every timeframe's patterns") as said:  # the app's card, kept a week
        from spy0dte import timeframes

        said.note(timeframes.update(data_dir))
    with run.step("keep the fear gauge") as said:  # the app's card: information only
        from spy0dte import fear

        said.note(fear.keep(data_dir))
    with run.step("keep the day-before patterns' forward record") as said:
        from spy0dte import timeframe_study

        said.note(timeframe_study.forward(data_dir))  # judged once, at its 250th session
    with run.step("check whether past winners keep winning"):
        from spy0dte import winners

        print("\n" + winners.headline(winners.save(data_dir)))
    with run.step("check what option sellers were paid"):  # the spreads' premise
        from spy0dte import premium

        print("\n" + premium.headline(premium.update(data_dir)))
    with run.step("search the history for an edge"):  # the new day forecast, then scored
        from spy0dte import edge

        print("\n" + edge.headline(edge.update(data_dir)))
    with run.step("fit the morning's day-type forecast") as said:  # day_types.py, for the app
        from spy0dte import day_types, news_history

        print()
        today = now.astimezone(ET).date()
        news_history.fetch(data_dir, log=lambda line: None)  # each whole day (by UTC date)
        day_types.fetch_cboe(data_dir, log=lambda line: None)
        day_types.fetch_early(data_dir, today - timedelta(days=10), today, log=lambda line: None)
        day_types.fetch_world(data_dir, today - timedelta(days=10), today, log=lambda line: None)
        said.note(day_types.keep_live(data_dir, today))
    with run.step("refit the 9:45 big-day flag") as said:  # big_days.py, for the app
        from spy0dte import big_days

        said.note(big_days.keep_live(data_dir, now.astimezone(ET).date(), log=lambda line: None))
    with run.step("price the calculator's options") as said:  # app/calculator.py, for the page
        from spy0dte.app import calculator

        said.note(calculator.keep_costs(data_dir, log=lambda line: None))
    with run.step("set the world's futures against the big-day flag") as said:  # futures_morning
        from spy0dte import futures_morning

        said.note(futures_morning.evening(data_dir))
    with run.step("set SPY's night against the big-day flag") as said:  # night_study.py
        from spy0dte import night_study

        said.note(night_study.evening(data_dir, tell))  # judged once, at its 60th day
    with run.step("score the event cards and add the day's events") as said:  # event_odds.py
        from spy0dte import event_odds

        said.note(event_odds.evening(data_dir, now.astimezone(ET).date(), log=lambda line: None))
    # The backup recorder: did its day arrive? (By now it has had time to catch up.)
    with run.step("check the backup recorder's day") as said:
        from spy0dte import backup

        missing = backup.tell_if_missed(data_dir, tell=tell)
        if missing:
            said.problem(missing)
    with run.step("ask the backup recorder how its machine is") as said:  # heat, power, clock
        from spy0dte import backup

        reading = backup.check_health(data_dir)
        backup.tell_of_health(data_dir, reading, tell)
        if reading is not None:
            wrong = [reading["error"]] if reading.get("error") else reading["troubles"]
            print(f"\nThe backup recorder's machine: {'; '.join(wrong) or backup.well(reading)}.")
            (said.problem if wrong else said.note)("; ".join(wrong) or backup.well(reading))
    with run.step("send the backup recorder its code") as said:  # it runs the same program
        from spy0dte import backup

        sent = backup.sync_code(data_dir)
        if sent:
            print(f"\nThe backup recorder's code: {sent}.")
            fine = sent.startswith(("up to date", "sent", "held back"))
            (said.note if fine else said.problem)(sent)
        if sent and sent.startswith("not updated") and tell:
            tell("SPY bot backup recorder", f"Its code was {sent}.")
    # The day from every side, in words (shown on the Today page, handed to the evening summary)
    with run.step("review the day") as said:  # day_review.py
        from spy0dte import day_review

        said.note(day_review.keep(data_dir, day_review.day_of(now), run.record()))
    with run.step("make the safe copy") as said:  # off this disk, if a place is chosen
        from spy0dte import safe_copy

        written = safe_copy.update(data_dir, notify=tell is not None)
        state = safe_copy.load_state(data_dir)
        if state.get("error"):
            said.problem(state["error"])
        elif state.get("to"):
            said.note(f"{written} zip{'' if written == 1 else 's'} copied")
    with run.step("test that the safe copy can be brought back") as said:  # weekly
        from spy0dte import safe_copy

        tested = safe_copy.verify(data_dir)
        if tested is None:
            said.note("not due: it's tested weekly")
        elif "skipped" in tested:
            said.problem(tested["skipped"])
        elif tested["ok"]:
            said.note(f"{' and '.join(tested['days'])} fetched back and matched")
        else:  # a copy that doesn't come back as it went is the run's business: it's told
            raise safe_copy.DoesntRestore("; ".join(tested["problems"]))
    # Last, so it can say how every other step went: the day in plain English, by Claude
    with run.step("write the evening summary") as said:  # evening_summary.py
        from spy0dte import evening_summary

        evening_summary.evening(data_dir, run.record(), datetime.now(ET), said, tell)


def main() -> None:
    from spy0dte import nightly

    parser = argparse.ArgumentParser(description="Choose which strategies to paper trade.")
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--notify", action="store_true", help="send the picks as a notification")
    args = parser.parse_args()
    tell = None
    if args.notify:
        from spy0dte.notify import notify as tell

    run = nightly.Run(args.data)  # the run's own record, step by step (nightly.py)
    try:
        evening(args.data, run, tell)
    finally:
        seen = run.finish(tell)
        print(f"\nThe evening run: {seen['headline']}")


if __name__ == "__main__":
    main()
