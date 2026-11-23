"""The exits each strategy trades with: its own, or ones chosen from its own past.

Every 21 trading days the evening run picks, for each strategy the minute history can follow,
the reward : risk, trailing stop and time limit that did best over all the days before, from
the 24 that reward_risk.py follows every entry to (its `walk`, which tested exactly this over
the years before any of it traded: there it lost about 40% less than the strategies' own
exits, and made none of them a winner beyond luck). Left with their own exits: the spreads,
the strategies built in the app, vwap-pullback (the baseline, kept unchanged), and the ones
that move their own stop as a trade goes (`manage`), since the minute history follows only
the shared trailing stop.

Each choice is kept in data/exits/DAY.json, DAY being the first day it trades, and never
changed once that day has begun. A day's strategies trade the latest choice made for it or
before: live (paper.py) and in every backtest of that day (the scoreboard, the cost ideas, the
machine learning's re-runs), so live and backtest stay alike. A day before the first choice
(2026-10-28) keeps every strategy's own exits.

From 2026-11-09 every strategy is a day trade that exits on its reward : risk (the owner's
choices of 2026-11-06 and 07: "focus less on scalping and more on day trading", and not on how
long a trade is held but on reaching the exit by R:R): its own stop at 1R, a target of 1, 1.5,
2 or 3 times that or none, and nothing else but the 3:45 PM close: no time limit, no trailing
stop. Each strategy the minute history can follow trades the ratio chosen from its own past
(reward_risk.CHOSEN_AMONG); the others, 2:1 (`RR_FALLBACK`), the common one, fixed before
looking. The ones that move their own stops keep doing so, under the target and the close. The
spreads, the strategies built in the app, the baseline and Dean's Strategy (`OWN_EXITS`) keep
their exits. (On 2026-11-07 the owner chose 2:1 for every strategy; on 2026-11-08, before any
day traded it, they asked for each one's own chosen ratio back.)

A cheaper way of trading rides along the same way. On 2026-10-29 the owner asked for buying at
the midpoint to be switched on for the day trades if the cost ideas' verdict says it helps
(cost_ideas.decide, which judges it once). From the day it's on (`switched`), each strategy it
was judged on carries its settings too (`cheaper`), live and in every backtest of those days.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from pathlib import Path

FOLDER = "exits"
OWN = "own"  # a strategy's own target, trailing stop or time limit
NO_TARGET = 100.0  # reward : risk standing for "no target", as the backtest lab has it
ALL_DAY = timedelta(hours=7)  # a time limit past the flatten: held until the bot flattens
STARTS = time(9, 20)  # the bot starts then: a choice made later trades from the next day
BASELINE = "vwap-pullback"  # the first strategy, kept as it is to measure the others against
# Strategies whose exits are their own: the baseline, and Dean's Strategy (the owner's: 1 : 2 in
# dollars on the option, the same risk every day; deans.py)
# Keep their own exits: the baseline, Dean's Strategy (the owner's design), and the paired
# TradingView finalists, whose exits their search chose for the forward test (TRADINGVIEW-PAIRS.md).
PAIRED_FORWARD = ("exhaustion-9-pairs-scalp", "exhaustion-9-pairs-day",
                  "rolling-profile-pairs-scalp", "rolling-profile-pairs-day",
                  "sr-bounce-pairs-scalp", "sr-break-pairs-day")  # fmt: skip
EARLY_MOVES = ("early-move", "early-move-candle")  # their forward test (docs/EARLY-MOVES.md)
OWN_EXITS = (BASELINE, "deans-strategy", *PAIRED_FORWARD, *EARLY_MOVES)
RR_FROM = date(2026, 11, 9)  # every strategy exits on its reward : risk from this day
RR_FALLBACK = {"label": "2:1, held to the close", "target": 2.0, "trail": 0.0, "hold": None}
# A cheaper way of trading, switched on by the cost ideas' first verdict (cost_ideas.decide)
SWITCHED = Path("cost-ideas") / "decision.json"


def _path(data_dir: Path, day: date) -> Path:
    return data_dir / FOLDER / f"{day}.json"


def latest(data_dir: Path, day: date) -> dict | None:
    """The choice in force on `day`: the latest one made for it or before, or None."""
    folder = data_dir / FOLDER
    days = []
    for path in folder.glob("*.json") if folder.exists() else ():
        try:
            days.append(date.fromisoformat(path.stem))
        except ValueError:
            continue
    for found in sorted((d for d in days if d <= day), reverse=True):
        try:
            return json.loads(_path(data_dir, found).read_text())
        except (OSError, ValueError):
            continue
    return None


def switched(data_dir: Path) -> dict | None:
    """The cheaper way of trading the cost ideas' verdict switched on (cost_ideas.decide):
    {"since", "settings", "strategies", ...}; None while none is."""
    try:
        found = json.loads((data_dir / SWITCHED).read_text())
    except (OSError, ValueError):
        return None
    return found if found.get("since") else None


def in_force(data_dir: Path, day: date) -> dict[str, dict]:
    """Each strategy's chosen exit on `day`; a strategy not named keeps its own. From the day a
    cheaper way of trading was switched on (`switched`), each strategy it was judged on carries
    its settings too, under "settings" (`cheaper`)."""
    chosen = latest(data_dir, day)
    found = dict(chosen.get("exits", {})) if chosen else {}
    if (on := switched(data_dir)) and day >= date.fromisoformat(on["since"]):
        for name in on["strategies"]:
            found[name] = {**found.get(name, {}), "settings": dict(on["settings"])}
    if day >= RR_FROM:
        from spy0dte.strategies import STRATEGIES

        for name in STRATEGIES:
            entry = found.get(name, {})
            if reward_risk_only(entry) or not changes(name, RR_FALLBACK):
                continue  # its ratio chosen from its past; or a spread, or the baseline
            kept = {k: v for k, v in entry.items() if k == "settings"}  # a cheaper way stays
            found[name] = {**kept, **RR_FALLBACK}
    return found


def reward_risk_only(chosen: dict | None) -> bool:
    """Whether an exit is a reward : risk alone: a target (or none), no trailing stop, held to
    the close."""
    chosen = chosen or {}
    return (chosen.get("target", OWN) != OWN and chosen.get("trail") == 0.0
            and "hold" in chosen and chosen["hold"] is None)  # fmt: skip


def cheaper(chosen: dict | None) -> dict:
    """The settings of a cheaper way of trading in force for a strategy, {} for none. Unlike an
    exit's, they're for every strategy the way was judged on (the day trades, all of them)."""
    return dict((chosen or {}).get("settings") or {})


def own_stops(strategy) -> bool:
    """Whether a strategy moves its own stop as a trade goes, which the tests don't follow."""
    from spy0dte.strategy import OptionScalper

    return type(strategy).manage is not OptionScalper.manage


def settings_of(chosen: dict | None) -> dict:
    """The strategy settings an exit changes ({} for its own exits): target None is none, a
    time limit None is all day, and "own" leaves that part as the strategy has it."""
    if not chosen:
        return {}
    target, trail, hold = (chosen.get(k, OWN) for k in ("target", "trail", "hold"))
    changes: dict = {}
    if target != OWN:
        changes["fixed_target_r"] = NO_TARGET if target is None else float(target)
    if trail != OWN:
        changes["trail_r"] = float(trail)
    if hold != OWN:
        changes["max_hold"] = ALL_DAY if hold is None else timedelta(minutes=hold)
    return changes


def changes(name: str, chosen: dict | None) -> dict:
    """What `chosen` changes for strategy `name`: nothing for the baseline, for a spread, or for
    one built in the app, whose exits are the owner's. One that moves its own stops took no
    exit before `RR_FROM`; a reward : risk alone it takes but the trailing stop, its own."""
    from spy0dte.custom import PREFIX
    from spy0dte.strategies import STRATEGIES

    if not chosen or name not in STRATEGIES or name.startswith(PREFIX) or name in OWN_EXITS:
        return {}
    strategy = STRATEGIES[name]()
    if strategy.s.style == "spread":
        return {}
    if not own_stops(strategy):
        return settings_of(chosen)
    if not reward_risk_only(chosen):
        return {}
    return {k: v for k, v in settings_of(chosen).items() if k != "trail_r"}


def maker(name: str, chosen: dict | None, **more) -> Callable:
    """A maker of strategy `name` trading the exit `chosen` and any cheaper way in force with
    it, with any `more` settings."""
    from spy0dte.strategies import STRATEGIES

    settings = changes(name, chosen) | cheaper(chosen) | more

    def make():
        strategy = STRATEGIES[name]()
        if settings:
            strategy.s = dataclasses.replace(strategy.s, **settings)
        return strategy

    return make


def first_open_day(now: datetime) -> date:
    """The first trading day the bot hasn't started yet, New York time."""
    from spy0dte.holidays import is_trading_day, next_trading_day
    from spy0dte.models import ET

    local = now.astimezone(ET)
    today = local.date()
    return today if is_trading_day(today) and local.time() < STARTS else next_trading_day(today)


def save(data_dir: Path, day: date, chosen: dict) -> Path:
    """Keep a choice that trades from `day`."""
    path = _path(data_dir, day)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"day": str(day), **chosen}, indent=1))
    return path
