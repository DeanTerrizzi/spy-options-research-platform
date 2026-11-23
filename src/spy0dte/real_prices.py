"""The strategies over the years at real option prices (docs/ROADMAP.md, step 1; 2026-11-06).

Until ThetaData, the years were judged by estimates: the minute history's SPY moves times a
delta less a measured drag (history.py), and an at-the-money option priced by a formula
(reward_risk.py). Here every day since 2023 is replayed through the bot's own engine, risk
limits, fees and fills, fed SPY's minute candles (history.day_events, as the candle test is)
and the real bid and ask of every same-day option near SPY by the minute (`book`): ThetaData's
(thetadata.py, checked against the recordings) up to 2026-11-04, then the bot's own recorded
quotes read the same way, a minute at a time, so it carries on without a subscription.

A minute's quote is the one at that clock time. The bot's feed shows it about a second later
(thetadata.LAG), so it reaches the engine then, and again just after the bot would have acted
on that minute's candle (`SHOWN_AT`): an order on a candle fills at that minute's real price,
never one from later. Exits are checked on SPY at each minute's close, as in the candle test.

Replayed: the strategies the candle test can follow (history.testable), the credit spreads
(which choose their strikes from the real quotes), and each option buyer with the owner's two
ideas for cutting losses (2026-11-05, `VARIANTS`): the stop at half its distance (the shared
`stop_scale`) and the stop moved to the entry price once SPY has gone half the risk its way
(`breakeven`, added here only: the trading code has no such setting). The research replays
follow the strategies' own exits, never the chosen ones (exits.py), so as not to judge the
chooser's choices with its own days.

Rules fixed before any day was replayed (2026-11-06):
- A strategy makes money at real prices when the cautious end of its average day is above
  zero, allowing for every strategy and variant judged (reward_risk._judged's rule, as the
  report card's), and both halves of its days were up.
- A variant is judged against the strategy's own exits by day, all strategies together, for
  the option buyers and by style, allowing for the variants tried.
- The days of 2020-2022 (the fresh years: Mondays, Wednesdays and Fridays had same-day options)
  are a holdout, replayed by hand (`--holdout`), never nightly and never tuned on: a strategy
  that passes on 2023 on is judged there once.
- `fidelity`: on the days the bot recorded every quote, the same strategies replayed from the
  recording (the scoreboard's way) against this minute replay, before either is believed.

It only measures: no trade changes.

    uv run python -m spy0dte.real_prices [--days N] [--holdout] [--fidelity]
"""

from __future__ import annotations

import argparse
import json
import statistics
import types
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime, time, timedelta
from multiprocessing import get_context
from pathlib import Path

from spy0dte import history, thetadata
from spy0dte.models import ET, Quote

METHOD = 1  # raise when what's replayed, how it's priced or what's kept changes
FOLDER = Path("real-prices")
SUMMARY_FILE = FOLDER / "summary.json"
HOLDOUT_FILE = FOLDER / "holdout.json"
FIDELITY_FILE = FOLDER / "fidelity.json"
OWN = "own"
VARIANTS: dict[str, dict] = {  # for the option buyers; the spreads trade only their own way
    OWN: {},
    "half stop": {"stop_scale": 0.5},
    "breakeven": {"breakeven": 0.5},
    "both": {"stop_scale": 0.5, "breakeven": 0.5},
}
HOLDOUT = (date(2020, 1, 1), date(2022, 12, 31))
NIGHTLY_MOST = 40  # days replayed in one evening run, at most (a minute or so a day)
NEAR_SPY = 30.0  # dollars: options further from SPY than this at a minute aren't passed on
FIRST = date(2023, 1, 1)  # the nightly replay's days: the minute history's, from here


def _shown_at() -> tuple[timedelta, timedelta]:
    from spy0dte.recorder import LIVE_BAR_DELAY

    return (timedelta(seconds=thetadata.LAG), LIVE_BAR_DELAY + timedelta(seconds=0.5))


SHOWN_AT = _shown_at()


# --- the prices ---


def book(data_dir: Path, day: date, book_dir: Path | None = None) -> list[tuple]:
    """Every quoted minute of `day`'s same-day options: (minute, symbol, bid, ask), the minute
    in unix seconds. ThetaData's where kept (in `book_dir`, the main data folder), else the
    bot's own recording read a minute at a time; empty without either."""
    kept = thetadata.load_minutes(book_dir or data_dir, day)
    if kept is not None:
        symbols, minutes, quotes = kept
        out = []
        for i, symbol in enumerate(symbols):
            for j, at in enumerate(minutes.tolist()):
                bid, ask = int(quotes[i, j, 0]), int(quotes[i, j, 1])
                if ask > 0:
                    out.append((at, symbol, bid / 100, ask / 100))
        return out
    return _from_recording(book_dir or data_dir, day)


def _from_recording(data_dir: Path, day: date) -> list[tuple]:
    """The bot's own quotes read as ThetaData's are: at each minute, the quote it showed a
    `LAG` after (the one ThetaData's minute matched)."""
    import bisect

    recorded = thetadata.recorded_same_day(data_dir, day)
    if not recorded:
        return []
    start = datetime.combine(day, time(9, 30), tzinfo=ET).timestamp()
    end = datetime.combine(day, history.CLOSE, tzinfo=ET).timestamp()
    out = []
    for symbol, (times, quotes) in recorded.items():
        at = start
        while at <= end:
            i = bisect.bisect_right(times, at + thetadata.LAG) - 1
            if i >= 0 and at + thetadata.LAG - times[i] <= 60 and quotes[i][1] > 0:
                out.append((int(at), symbol, *quotes[i]))
            at += 60
    return out


def day_events(data_dir: Path, day: date, book_dir: Path | None = None,
               prices: list[tuple] | None = None):  # fmt: skip
    """The day as the replay feeds it, and whether it had the VIX family's levels: SPY's
    minutes and the indexes as the candle test has them, with the options' real quotes (`book`'s,
    or `prices` given in its form: dte.py's). None without SPY's minutes or the options'
    prices. To keep it quick, an option's quote is passed on only within `NEAR_SPY` of SPY at
    that minute, and its first showing only when it
    changed (the engine already holds that quote); the showing after the candle, which orders
    fill on, always."""
    source, spy = history.spy_minutes(data_dir, day)
    if not history.usable(spy):
        return None
    prices = book(data_dir, day, book_dir) if prices is None else prices
    if not prices:
        return None
    indexes = history.levels_of(data_dir, day)
    have_vix = all(len(indexes[s]) >= history.NEEDED // 2 for s in history.INDEXES)
    events = history.day_events(spy, indexes)
    spot = {int(b.end.timestamp()): b.close for b in spy}
    sent: dict[str, tuple] = {}
    first, after = SHOWN_AT
    for at, symbol, bid, ask in sorted(prices):
        near = spot.get(at)
        if near is not None and abs(int(symbol[-8:]) / 1000 - near) > NEAR_SPY:
            continue
        stamp = datetime.fromtimestamp(at, ET)
        if sent.get(symbol) != (bid, ask):
            events.append(Quote(symbol, stamp + first, bid, ask))
            sent[symbol] = (bid, ask)
        events.append(Quote(symbol, stamp + after, bid, ask))
    events.sort(key=lambda e: e.ts)
    return events, have_vix, source


# --- what's replayed ---


def replayable(data_dir: Path | None = None) -> list[str]:
    """The candle test's strategies and the credit spreads that need nothing but prices."""
    from spy0dte.strategies import STRATEGIES

    found = set(history.testable(data_dir))
    for name in STRATEGIES:
        strategy = STRATEGIES[name]()
        if strategy.s.style != "spread":
            continue
        module = type(strategy).__module__.rsplit(".", 1)[-1]
        s = strategy.s
        reads_more = (
            module in history.DATA_MODULES
            or getattr(s, "mood_filter", 0)
            or getattr(s, "breadth_filter", False)
            or any(v in history.OTHER_VOTES for v in getattr(s, "indicators", ()))
        )
        if reads_more:
            continue
        found.add(name)
    return sorted(found)


def _with_breakeven(strategy, at_r: float):
    """`strategy`, but once SPY has gone `at_r` risks its way the stop moves to the entry
    price (never back). The research replay's own: the trading code has no such setting."""
    trail = strategy._trail

    def moved(self, pos) -> None:
        trail(pos)
        entry = pos.first_stop + pos.direction * pos.risk
        reached = pos.risk > 0 and (pos.best - entry) * pos.direction >= at_r * pos.risk
        if reached and (entry - pos.stop) * pos.direction > 0:
            pos.stop, pos.trailing = entry, True

    strategy._trail = types.MethodType(moved, strategy)
    return strategy


def maker(name: str, variant: str) -> Callable:
    from spy0dte.strategies import make_strategy

    settings = dict(VARIANTS[variant])
    breakeven = settings.pop("breakeven", None)

    def make():
        strategy = make_strategy(name, **settings)
        return _with_breakeven(strategy, breakeven) if breakeven else strategy

    return make


def _pairs(names: list[str]) -> list[tuple[str, str]]:
    from spy0dte.strategies import STRATEGIES

    out = []
    for name in names:
        spread = STRATEGIES[name]().s.style == "spread"
        out += [(name, v) for v in VARIANTS if not spread or v == OWN]
    return out


def _context(data_dir: Path, day: date) -> dict:
    from spy0dte.backtest import FEE_MODELS
    from spy0dte.news import load_events

    closes = {day: history.EARLY_CLOSE} if history.early_close(day) else {}
    return {"fees": FEE_MODELS["tastytrade"], "early_closes": closes,
            "news": load_events(data_dir), "daily": history._daily(data_dir)}  # fmt: skip


def replay_day(
    data_dir: Path,
    day: date,
    names: list[str],
    book_dir: Path | None = None,
    variants: tuple[str, ...] = tuple(VARIANTS),
):
    """Each strategy and variant's [trades, wins, net P&L, fees] on `day`; None if the day
    can't be replayed. Strategies that read the VIX family sit out a day without its levels."""
    from spy0dte.backtest import FreshEachDay, run_many

    built = day_events(data_dir, day, book_dir)
    if built is None:
        return None
    events, have_vix, source = built
    names = [n for n in names if have_vix or not history.reads_vix(n)]
    pairs = [(n, v) for n, v in _pairs(names) if v in variants]
    results = run_many(events, [FreshEachDay(maker(n, v)) for n, v in pairs],
                       **_context(data_dir, day))  # fmt: skip
    found: dict[str, dict] = {v: {} for v in variants}
    for (name, variant), r in zip(pairs, results, strict=True):
        found[variant][name] = [len(r.trades), sum(t.pnl > 0 for t in r.trades),
                                round(r.net_pnl, 2), round(r.total_fees, 2)]  # fmt: skip
    return {"day": str(day), "source": source, "vix": have_vix, "results": found}


# --- every day, kept ---


def version() -> str:
    from spy0dte.scoreboard import code_version

    return f"{code_version()}-p{METHOD}"


def _path(folder: Path, day: date) -> Path:
    return folder / f"{day}.json"


def load_day(folder: Path, day: date, current: str) -> dict | None:
    try:
        kept = json.loads(_path(folder, day).read_text())
    except (OSError, ValueError):
        return None
    return kept if kept.get("version") == current else None


def _run(data_dir: Path, day: date, names: list[str], book_dir: Path | None):
    try:
        return day, replay_day(data_dir, day, names, book_dir)
    except Exception as e:  # one bad day mustn't stop the rest; it's tried again next time
        return day, {"error": f"{type(e).__name__}: {e}"}


def _replay(data_dir: Path, folder: Path, days: list[date], book_dir: Path | None, log,
            processes: int | None) -> int:  # fmt: skip
    from spy0dte.scoreboard import workers

    current = version()
    todo = [d for d in days if load_day(folder, d, current) is None]
    if not todo:
        return 0
    names = replayable(data_dir if book_dir is None else None)
    log(f"Replaying {len(names)} strategies at real option prices on {len(todo)} days...")
    folder.mkdir(parents=True, exist_ok=True)
    processes = max(1, min(workers() if processes is None else processes, len(todo)))
    done = 0
    args = ([data_dir] * len(todo), todo, [names] * len(todo), [book_dir] * len(todo))
    if processes > 1:
        with ProcessPoolExecutor(processes, mp_context=get_context("spawn")) as pool:
            finished = pool.map(_run, *args, chunksize=4)
            done = _keep(folder, finished, current, log, len(todo))
    else:
        done = _keep(folder, map(_run, *args), current, log, len(todo))
    return done


def _keep(folder: Path, finished, current: str, log, total: int) -> int:
    done = 0
    for n, (day, found) in enumerate(finished, 1):
        if found is None:
            continue
        if "error" in found:
            log(f"  {day}: {found['error']}")
            continue
        found["version"] = current
        _path(folder, day).write_text(json.dumps(found))
        done += 1
        if n % 50 == 0 or n == total:
            log(f"  {n} of {total} days replayed")
    return done


def days_to_replay(data_dir: Path, since: date = FIRST, until: date | None = None) -> list[date]:
    """The minute history's days from `since` with the options' prices."""
    out = []
    for day in history.history_days(data_dir):
        if day < since or (until and day > until) or history.early_close(day):
            continue
        if (data_dir / thetadata.FOLDER / f"{day}.npz").exists() or (
                data_dir / "quotes" / f"{day}.csv").exists():  # fmt: skip
            out.append(day)
    return out


def update(
    data_dir: Path, log=print, processes: int | None = None, most: int | None = None
) -> dict:
    """Replay the days not yet kept (the newest `most` of them, so a night's run stays short:
    the rest follow on later nights), then keep the summary (the nightly step)."""
    current = version()
    todo = [d for d in days_to_replay(data_dir) if load_day(data_dir / FOLDER, d, current) is None]
    if most is not None:
        todo = todo[-most:]
    _replay(data_dir, data_dir / FOLDER, todo, None, log, processes)
    found = summary(data_dir / FOLDER, version())
    found["fidelity"] = _load(data_dir / FIDELITY_FILE)
    found["estimate"] = estimate_against_real(data_dir, data_dir / FOLDER, version())
    (data_dir / SUMMARY_FILE).write_text(json.dumps(found, indent=1))
    log(headline(found))
    return found


def load(data_dir: Path) -> dict:
    """The kept summary for the app (with the holdout's, once replayed), or {}."""
    found = _load(data_dir / SUMMARY_FILE) or {}
    if found and (held := _load(data_dir / HOLDOUT_FILE)):
        found["holdout"] = held
    return found


def _load(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


# --- reading it back ---


def _kept(folder: Path, current: str) -> dict[date, dict]:
    out = {}
    for path in sorted(folder.glob("*.json")):
        try:
            day = date.fromisoformat(path.stem)
        except ValueError:
            continue
        if (found := load_day(folder, day, current)) is not None:
            out[day] = found
    return out


def summary(folder: Path, current: str, judged_names: list[str] | None = None) -> dict:
    """Every kept day: each strategy's verdict at real prices (its own exits), by style; the
    variants against its own exits; and the days by year. `judged_names` limits the
    strategies judged (the holdout judges only those that passed)."""
    from spy0dte.reward_risk import _judged
    from spy0dte.strategies import STRATEGIES

    kept = _kept(folder, current)
    days = sorted(kept)
    out: dict = {"days": len(days), "first": str(days[0]) if days else None,
                 "last": str(days[-1]) if days else None, "method": METHOD}  # fmt: skip
    if not days:
        out["said"] = "No day replayed at real prices yet."
        return out
    names = sorted({n for d in days for n in kept[d]["results"][OWN] if n in STRATEGIES})
    if judged_names is not None:
        names = [n for n in names if n in judged_names]
    style = {n: STRATEGIES[n]().s.style for n in names}
    variants_of = {n: [v for v in VARIANTS if style[n] != "spread" or v == OWN] for n in names}
    tried = sum(len(v) for v in variants_of.values())

    def series(name: str, variant: str) -> list[tuple[date, list]]:
        return [(d, r) for d in days if (r := kept[d]["results"][variant].get(name))]

    strategies = {}
    for name in names:
        row = {"style": style[name]}
        for variant in variants_of[name]:
            s = series(name, variant)
            per_day = [r[2] for _, r in s]
            trades = sum(r[0] for _, r in s)
            judged = _judged(per_day, tried)
            half = len(per_day) // 2
            judged["halves"] = [round(statistics.fmean(p), 2) if p else None
                                for p in (per_day[:half], per_day[half:])]  # fmt: skip
            judged |= {"trades": trades, "wins": sum(r[1] for _, r in s),
                       "per_trade": round(sum(per_day) / trades, 2) if trades else None,
                       "fees": round(sum(r[3] for _, r in s), 2)}  # fmt: skip
            judged["makes money"] = bool(
                judged["verdict"] == "helps" and all(h is not None and h > 0
                                                     for h in judged["halves"]))  # fmt: skip
            row[variant] = judged
        strategies[name] = row
    out["strategies"] = strategies
    out["tried"] = tried
    out["passed"] = sorted(n for n, r in strategies.items() if r[OWN]["makes money"])

    # Each style's day, all its strategies together, and the variants against their own exits
    styles = {}
    buyers = [n for n in names if style[n] != "spread"]
    groups = {"every option buyer": buyers} | {
        s: [n for n in names if style[n] == s] for s in ("scalp", "day", "spread")
    }
    for group, members in groups.items():
        if not members:
            continue
        own = [sum(kept[d]["results"][OWN].get(n, [0, 0, 0.0])[2] for n in members)
               for d in days]  # fmt: skip
        trades = sum(kept[d]["results"][OWN].get(n, [0])[0] for d in days for n in members)
        row = {"strategies": len(members), "trades": trades,
               "per_trade": round(sum(own) / trades, 2) if trades else None,
               "per_day": round(statistics.fmean(own), 2),
               "green": round(sum(v > 0 for v in own) / len(own), 3),
               "worst": round(min(own), 2), "best": round(max(own), 2)}  # fmt: skip
        if group != "spread":
            row["variants"] = {}
            for variant in VARIANTS:
                if variant == OWN:
                    continue
                theirs = [sum(kept[d]["results"][variant].get(n, [0, 0, 0.0])[2]
                              for n in members) for d in days]  # fmt: skip
                judged = _judged([a - b for a, b in zip(theirs, own, strict=True)],
                                 len(VARIANTS) - 1)  # fmt: skip
                judged |= {"per_day_as_is": round(statistics.fmean(theirs), 2),
                           "green": round(sum(v > 0 for v in theirs) / len(theirs), 3),
                           "worst": round(min(theirs), 2)}  # fmt: skip
                row["variants"][variant] = judged
        styles[group] = row
    out["styles"] = styles
    years = {}
    for d in days:
        y = years.setdefault(str(d.year), {"days": 0, "net": 0.0, "trades": 0})
        y["days"] += 1
        for n in buyers:
            r = kept[d]["results"][OWN].get(n)
            if r:
                y["net"] += r[2]
                y["trades"] += r[0]
    out["years"] = {y: {**v, "net": round(v["net"], 2)} for y, v in years.items()}
    out["said"] = said(out)
    return out


def said(found: dict) -> str:
    if not found.get("days"):
        return "No day replayed at real prices yet."
    passed = found.get("passed", [])
    buyers = found.get("styles", {}).get("every option buyer", {})
    words = (f"{found['days']} days ({found['first']} to {found['last']}) replayed at real "
             f"option prices. ")  # fmt: skip
    if buyers:
        words += (
            f"The option buyers together: {_money(buyers['per_trade'])} a trade, "
            f"{_money(buyers['per_day'])} a day, green on {buyers['green']:.0%} of days. "
        )
    spread = found.get("styles", {}).get("spread")
    if spread:
        words += f"The credit spreads together: {_money(spread['per_day'])} a day. "
    words += (f"Strategies that made money by the rule: {', '.join(passed)}." if passed
              else "No strategy made money by the rule.")  # fmt: skip
    return words


def _money(x: float | None) -> str:
    if x is None:
        return "n/a"
    return f"{'+' if x >= 0 else '-'}${abs(x):,.2f}"


def headline(found: dict) -> str:
    return "Real option prices: " + found.get("said", "")


# --- the estimates, set against the real prices ---


def estimate_against_real(data_dir: Path, folder: Path, current: str) -> dict | None:
    """What the minute history's option estimate (reward_risk's, the strategies' own exits,
    after its costs and drag) said a trade made, against this replay at real prices, on the
    same days and strategies, by year: how far the estimates were off."""
    import numpy as np

    from spy0dte import reward_risk

    kept = _kept(folder, current)
    if not kept:
        return None
    cost = history.COST + reward_risk._drag(data_dir)
    rows: dict[str, list[float]] = {}
    for day, found in kept.items():
        path = data_dir / reward_risk.FOLDER / f"{day}.npz"
        if not path.exists():
            continue
        with np.load(path, allow_pickle=False) as saved:
            if saved["results"].shape[1] != reward_risk.AS_IS + 1:
                continue  # followed to other exits (an older METHOD): not yet again
            names = [str(n) for n in saved["names"]]
            results = saved["results"][:, reward_risk.AS_IS]
        real = found["results"][OWN]
        y = rows.setdefault(str(day.year), [0.0, 0, 0.0, 0])
        for name, (gain, trades, _) in zip(names, results, strict=True):
            if name in real and trades:
                y[0] += gain - cost * trades
                y[1] += int(trades)
                y[2] += real[name][2]
                y[3] += real[name][0]
    out = {}
    for year, (est, est_n, real, real_n) in sorted(rows.items()):
        out[year] = {"estimate_per_trade": round(est / est_n, 2) if est_n else None,
                     "real_per_trade": round(real / real_n, 2) if real_n else None,
                     "estimate_trades": est_n, "real_trades": real_n}  # fmt: skip
    return out


# --- before believing it ---


def _both_ways(data_dir: Path, day: date, names: list[str]) -> list[tuple]:
    """(day, strategy, trades and net replayed from the full recording, trades and net
    replayed by the minute) for each strategy, its own exits."""
    from spy0dte.backtest import FreshEachDay, load_day, run_many
    from spy0dte.scoreboard import day_context

    minute = replay_day(data_dir, day, names, variants=(OWN,))
    if minute is None:
        return []
    mine = minute["results"][OWN]
    named = sorted(mine)
    full = run_many(load_day(data_dir, day), [FreshEachDay(maker(n, OWN)) for n in named],
                    **day_context(data_dir, day))  # fmt: skip
    return [(str(day), n, len(r.trades), round(r.net_pnl, 2), mine[n][0], mine[n][2])
            for n, r in zip(named, full, strict=True)]  # fmt: skip


def fidelity(data_dir: Path, days: list[date] | None = None, log=print,
             processes: int | None = None) -> dict:  # fmt: skip
    """On the days the bot recorded every quote, the same strategies (own exits) replayed
    from the recording as the scoreboard does, against this minute replay: per strategy and
    day, how alike the two results are."""
    from spy0dte.scoreboard import workers

    names = replayable(data_dir)
    days = days or [d for d in days_to_replay(data_dir)
                    if (data_dir / "quotes" / f"{d}.csv").exists()]  # fmt: skip
    processes = max(1, min(workers() if processes is None else processes, len(days) or 1))
    pairs: list[tuple] = []
    if processes > 1:
        with ProcessPoolExecutor(processes, mp_context=get_context("spawn")) as pool:
            for part in pool.map(_both_ways, [data_dir] * len(days), days,
                                 [names] * len(days)):  # fmt: skip
                pairs += part
    else:
        for day in days:
            pairs += _both_ways(data_dir, day, names)
    log(f"  compared {len(pairs)} strategy-days on {len(days)} recorded days")
    if not pairs:
        return {"days": 0}
    full_net = [p[3] for p in pairs]
    minute_net = [p[5] for p in pairs]
    full_trades = sum(p[2] for p in pairs)
    minute_trades = sum(p[4] for p in pairs)
    by_day: dict[str, list[float]] = {}
    for p in pairs:
        d = by_day.setdefault(p[0], [0.0, 0.0])
        d[0] += p[3]
        d[1] += p[5]
    return {
        "days": len(by_day),
        "pairs": len(pairs),
        "recorded_per_trade": round(sum(full_net) / full_trades, 2) if full_trades else None,
        "minute_per_trade": round(sum(minute_net) / minute_trades, 2) if minute_trades else None,
        "recorded_trades": full_trades,
        "minute_trades": minute_trades,
        "correlation": round(statistics.correlation(full_net, minute_net), 3)
        if len(pairs) > 2
        else None,
        "same_sign_days": round(
            sum((a > 0) == (b > 0) for a, b in by_day.values()) / len(by_day), 3
        ),  # fmt: skip
        "by_day": {d: [round(a, 2), round(b, 2)] for d, (a, b) in sorted(by_day.items())},
        "by_style": _by_style(pairs),
    }


def _by_style(pairs: list[tuple]) -> dict:
    """For each style: trades and net from the recording, and by the minute."""
    from spy0dte.strategies import STRATEGIES

    out: dict[str, list] = {}
    for _, name, full_trades, full_net, minute_trades, minute_net in pairs:
        row = out.setdefault(STRATEGIES[name]().s.style, [0, 0.0, 0, 0.0])
        row[0] += full_trades
        row[1] += full_net
        row[2] += minute_trades
        row[3] += minute_net
    return {style: {"recorded_trades": a, "recorded_net": round(b, 2), "minute_trades": c,
                    "minute_net": round(d, 2)} for style, (a, b, c, d) in out.items()}  # fmt: skip


def holdout(data_dir: Path, log=print, processes: int | None = None) -> dict:
    """The fresh years' days of 2020-2022 that had same-day options, replayed once, judged
    only for the strategies that passed on 2023 on. By hand, never nightly."""
    from spy0dte import fresh_years

    fresh = data_dir / fresh_years.FOLDER
    days = [d for d in history.history_days(fresh) if HOLDOUT[0] <= d <= HOLDOUT[1]
            and not history.early_close(d)
            and (data_dir / thetadata.FOLDER / f"{d}.npz").exists()]  # fmt: skip
    folder = data_dir / FOLDER / "holdout"
    _replay(fresh, folder, days, data_dir, log, processes)
    main = _load(data_dir / SUMMARY_FILE) or {}
    passed = main.get("passed", [])
    found = summary(folder, version(), judged_names=passed or None)
    found["judged"] = passed
    (data_dir / HOLDOUT_FILE).write_text(json.dumps(found, indent=1))
    log("The holdout years at real prices: " + found.get("said", ""))
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description="The strategies at real option prices.")
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument(
        "--fidelity",
        action="store_true",
        help="first, the minute replay against the recorded days' full one",
    )
    parser.add_argument("--holdout", action="store_true", help="the 2020-2022 days, by hand")
    parser.add_argument("--processes", type=int)
    args = parser.parse_args()
    if args.fidelity:
        found = fidelity(args.data)
        (args.data / FOLDER).mkdir(parents=True, exist_ok=True)
        (args.data / FIDELITY_FILE).write_text(json.dumps(found, indent=1))
        print(json.dumps({k: v for k, v in found.items() if k != "by_day"}, indent=1))
    if args.holdout:
        holdout(args.data, processes=args.processes)
    if not (args.fidelity or args.holdout):
        update(args.data, processes=args.processes)


if __name__ == "__main__":
    main()
