"""Do past winners keep winning? The picker's rule, walked forward over the minute history.

The bot can choose each day's strategies from how they've been doing (`picker.pick`: the 3
that made the most over the last 10 days, among those that made money). Whether that works
takes far more days than the recordings hold, and the minute history has years of them
(`history.py`: each strategy's entries on SPY's candles, as an option's estimated result).
So this replays the picker's rule over those days, each day's picks made from the days
before it only, with the picker's own memory and with longer ones, and asks two things:

- Did the picks make money? Their days are graded as the report card grades a strategy's,
  allowing for how many memories are tried.
- Did the past tell it anything? Past winners are mostly the strategies that trade least
  (the day trades), and what trades less loses less to costs: so the picks beat 3
  strategies picked at random without knowing a thing about entries. The fair comparison
  is trade for trade: the picks against as many trades of the same kind (scalp or day
  trade) picked at random that day, judged by day (`report_card.low_end`).

It inherits the history test's limits: an estimate from SPY's candles, not from option
prices. It can rule a way of picking out; it can't prove one profitable. And it only
judges: no pick is changed by it.

    uv run spy0dte-winners
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from spy0dte import history
from spy0dte.picker import LOOKBACK_DAYS, TOP, pick
from spy0dte.report_card import CONFIDENCE, MIN_TEST_DAYS, Table, grade, low_end
from spy0dte.scoreboard import DayScore

LOOKBACKS = (LOOKBACK_DAYS, 20, 60, 120, 250)  # days of memory: the picker's own, then longer
WINNERS_FILE = Path(history.HISTORY_DIR) / "winners.json"  # the check as last worked out
NOBODY = ""  # in place of the picker's fallback strategy: with no winner, the day is sat out
MOST_PICKED = 5  # the strategies picked most often, listed for each memory


@dataclass(frozen=True, slots=True)
class Trial:
    """One test day: the picks made from the days before it, and how the day went."""

    day: date
    picks: list[str]
    trades: int
    pnl: float  # the picks' result that day
    random: float  # what as many strategies picked at random would have made, on average
    same_kind: float  # ...and as many trades of the same kind (scalp or day trade)


def walk(table: Table, kinds: dict[str, str], lookback: int, top: int = TOP) -> list[Trial]:
    """Every day that has `lookback` days before it: the picker's picks from those days
    only, what the day gave them, and what it gave a pick, and a trade, made at random."""
    days = sorted(table)
    trials = []
    for i in range(lookback, len(days)):
        day, today = days[i], table[days[i]]
        earlier = {d: table[d] for d in days[i - lookback : i]}
        chosen = pick(earlier, day, NOBODY, lookback=lookback, top=top).strategies
        picks = [n for n in chosen if n in today]
        pool: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])  # by kind: P&L, trades
        for name, score in today.items():
            pool[kinds.get(name, "")][0] += score.pnl
            pool[kinds.get(name, "")][1] += score.trades
        typical = sum(s.pnl for s in today.values()) / len(today) if today else 0.0
        same_kind = 0.0
        for name in picks:
            pnl, trades = pool[kinds.get(name, "")]
            if trades:  # each of its trades, at the average trade of its kind that day
                same_kind += today[name].trades * pnl / trades
        trials.append(
            Trial(
                day,
                picks,
                sum(today[n].trades for n in picks),
                round(sum(today[n].pnl for n in picks), 2),
                round(len(picks) * typical, 2),
                round(same_kind, 2),
            )
        )
    return trials


def judge(trials: list[Trial], lookback: int, tried: int, kinds: dict[str, str]) -> dict:
    """A memory's test days as a row: how its picks did (graded as the report card grades,
    allowing for the `tried` memories), what as many random strategies would have made,
    and how far ahead of their own kind the picks were trade for trade, with whether that's
    more than luck."""
    g = grade(str(lookback), [DayScore(t.trades, 0, t.pnl, 0.0, 0.0) for t in trials], tried)
    acted = [t for t in trials if t.picks]
    edges = [t.pnl - t.same_kind for t in acted]
    low = low_end(edges, 1 - (1 - CONFIDENCE) / max(tried, 1))
    picked = Counter(n for t in acted for n in t.picks)
    years: dict[int, list[float]] = defaultdict(list)
    for t in trials:
        years[t.day.year].append(t.pnl)
    return {
        "lookback": lookback,
        "test_days": len(trials),
        "picked_days": len(acted),
        "trades": g.trades,
        "per_day": g.per_day,  # the picks' average day, after costs
        "low": g.low,
        "high": g.high,
        "verdict": g.verdict,
        "random": _mean([t.random for t in trials]),  # as many strategies picked at random
        "edge": _mean(edges),  # a day, ahead of as many trades of the same kind
        "edge_low": None if low is None else round(low, 2),  # its cautious end
        "informed": len(acted) >= MIN_TEST_DAYS and low is not None and low > 0,
        "day_trades": (
            sum(c for n, c in picked.items() if kinds.get(n) == "day") / sum(picked.values())
            if picked
            else None
        ),
        "picked": [[n, round(c / len(acted), 3)] for n, c in picked.most_common(MOST_PICKED)],
        "years": {str(y): round(sum(v) / len(v), 2) for y, v in sorted(years.items())},
    }


def verdict(rules: list[dict], top: int = TOP) -> str:
    """The check in a few sentences: whether the picker's own memory made money, whether its
    picks knew anything, and whether a longer memory did better."""
    judged = [r for r in rules if r["verdict"] != "too early"]
    if not judged or judged[0] is not rules[0]:
        return (
            "Not tested yet: it takes more days of minute candles than the picker looks "
            "back on, plus a few weeks of test days."
        )
    own, longer = judged[0], judged[1:]
    gains = [r for r in judged if r["verdict"] == "promising"]
    if gains:
        best = max(gains, key=lambda r: r["per_day"])
        return (
            f"Yes, as far as candles can tell: the {top} that made the most over the "
            f"{best['lookback']} days before went on to make {_money(best['per_day'])} a day on "
            f"average over {best['test_days']:,} test days, a gain even at the cautious end "
            f"of its range ({_money(best['low'])}), allowing for the {len(rules)} memories "
            "tried. That has earned a test with real option prices, not real money."
        )
    what = f"the {top} that made the most over the {own['lookback']} days before"
    if own["verdict"] == "losing":
        parts = [
            f"No. Over {own['test_days']:,} test days, {what} went on to lose "
            f"${-own['per_day']:,.2f} a day on average; even the optimistic end of its range "
            f"({_money(own['high'])}) is a loss."
        ]
    else:
        parts = [
            f"Not that it shows. Over {own['test_days']:,} test days, {what} went on to make "
            f"{_money(own['per_day'])} a day on average, somewhere between "
            f"{_money(own['low'])} and {_money(own['high'])}: no gain that can be told from luck."
        ]
    ahead = own["per_day"] - own["random"] if own["random"] is not None else 0.0
    if ahead > 0:
        # What's left of that lead trade for trade is the part that isn't just trading less
        less = own["edge"] is None or own["edge"] < ahead / 2
        why = ", mostly by picking strategies that trade less." if less else "."
        parts.append(f"That beat {top} picked at random ({_money(own['random'])}){why}")
    if own["edge"] is not None and own["informed"]:
        short = "pay the costs" if own["verdict"] == "losing" else "show a gain"
        parts.append(
            f"Trade for trade, its picks did beat their own kind by more than luck "
            f"({_money(own['edge'])} a day): the last {own['lookback']} days say a little "
            f"about the next, not enough to {short}."
        )
    elif own["edge"] is not None and abs(own["edge"]) < 0.005:
        parts.append("Trade for trade, they did no better than their own kind.")
    elif own["edge"] is not None:
        side = "ahead" if own["edge"] > 0 else "behind"
        parts.append(
            f"Trade for trade against their own kind they were ${abs(own['edge']):,.2f} a day "
            f"{side}, which could be luck."
        )
    if longer:
        best = max(longer, key=lambda r: r["per_day"])
        parts.append(
            f"A longer memory was no gain either: the best, {best['lookback']} days, came to "
            f"{_money(best['per_day'])} a day."
        )
    return " ".join(parts)


def check(data_dir: Path) -> dict:
    """The picker's rule over every tested day of the minute history, at each memory."""
    from spy0dte.strategies import STRATEGIES

    table = history.day_scores(data_dir)
    names = sorted({n for scores in table.values() for n in scores})
    kinds = {n: STRATEGIES[n]().s.style for n in names}
    rules = [judge(walk(table, kinds, n), n, len(LOOKBACKS), kinds) for n in LOOKBACKS]
    days = sorted(table)
    return {
        "days": len(days),
        "first": str(days[0]) if days else None,
        "last": str(days[-1]) if days else None,
        "strategies": len(names),
        "top": TOP,
        "rules": rules,
        "verdict": verdict(rules),
    }


def _stamp(data_dir: Path) -> str:
    """What the check is made from: all the history's summary is, this code, and the picker's."""
    from spy0dte import picker

    return history.made_from(data_dir, __file__, picker.__file__)


def save(data_dir: Path) -> dict:
    """Work the check out and keep it for the app (seconds, over years of days). Returns it."""
    found = check(data_dir)
    history.keep(data_dir / WINNERS_FILE, _stamp(data_dir), found)
    return found


def load(data_dir: Path) -> dict | None:
    """The kept check, if it's of the days and the code there are now."""
    return history.kept(data_dir / WINNERS_FILE, _stamp(data_dir))


# --- the command ---


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


def _money(x: float | None) -> str:
    return "" if x is None else f"{'−' if x < 0 else '+'}${abs(x):,.2f}"


def headline(found: dict) -> str:
    """The check in a line or two, for the night's log."""
    if not found["days"]:
        return "Past winners: no days of minute candles tested yet."
    return f"Past winners, over {found['days']} days of minute candles: {found['verdict']}"


def format_report(found: dict) -> str:
    if not found["days"]:
        return "No days tested yet: it needs the minute history (`uv run spy0dte-history`)."
    top = found["top"]
    lines = [
        f"Do past winners keep winning? The picker's rule (the {top} that made the most over "
        "the days before, among those that made money), each day's picks made from the days "
        f"before it only, over {found['days']} days of minute candles ({found['first']} to "
        f"{found['last']}).",
        "",
        f"{'Memory':<11}{'Test days':>10}{'Picks, a day':>14}{'Range':>22}  {'Grade':<10}"
        f"{f'{top} at random':>12}{'Trade for trade':>17}",
    ]
    for i, r in enumerate(found["rules"]):
        memory = f"{r['lookback']} days" + ("*" if i == 0 else "")
        span = f"{_money(r['low'])} to {_money(r['high'])}" if r["low"] is not None else ""
        luck = (
            "" if r["edge"] is None else "  more than luck" if r["informed"] else "  could be luck"
        )
        lines.append(
            f"{memory:<11}{r['test_days']:>10}{_money(r['per_day']):>14}{span:>22}  "
            f"{r['verdict']:<10}{_money(r['random']):>12}{_money(r['edge']):>17}{luck}"
        )
    lines += ["* the picker's own memory.", "", found["verdict"], ""]
    lines.append(
        "Trade for trade: the picks' result against as many trades of the same kind (scalp or "
        "day trade) picked at random that day. It takes out the advantage of simply trading "
        f"less, which is most of why past winners beat {top} strategies picked at random."
    )
    own = found["rules"][0]
    if own["picked"]:
        most = ", ".join(f"{name} on {share:.0%} of days" for name, share in own["picked"])
        lines += [
            "",
            f"Picked most with the {own['lookback']}-day memory: {most}. "
            f"{own['day_trades']:.0%} of its picks were day trades.",
        ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Does picking past winners work? The picker's rule over the minute history."
    )
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    print(format_report(save(args.data)))


if __name__ == "__main__":
    main()
