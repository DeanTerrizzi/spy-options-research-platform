"""EMA, VWAP and RSI with $10 exits (2026-11-14, the owner's design; docs/EMA-VWAP-RSI.md, its
plan written before any day was replayed): The One's idea 7.

The owner asked: "let's build it on common, but effective indicators, maybe a main one and then
2 more for confirmation, you can pick them. then it should be either a call or put depending on
the direction. when it get's out, let's try dollar amounts this time, we'll start by having if
the strategy wins $10 then we'll take profit, or if it loses $10 we'll exit the trade. As for
times it'll skip, any time where big news is expected until it's confirmed that a trend may be
set because of it."

How it trades, on the bot's 1-minute candles:
- **The main signal:** the 9 EMA crosses the 21 EMA on the candle that just closed: up for a
  call, down for a put.
- **Two confirmations:** SPY's close on the same side of VWAP, and RSI (14) on the same side
  of 50.
- **The option:** one same-day contract at the strike nearest SPY, bought at the ask.
- **Out:** once its bid is $0.10 over what was paid ($10 a contract) or $0.10 under it, else at
  3:45 PM as every position. Other dollar amounts are explored too (`VERSIONS`).
- **Big news** (`BIG`: the jobs report, CPI, PCE, PPI, retail sales, GDP, ISM, the Fed's
  decision, press conference and minutes): no entries from 15 minutes before it (from the open
  for one before the open) until a trend is confirmed. That's a 5-minute candle closing beyond
  SPY's range of the 15 minutes after the release (the first 15 minutes of the session for one
  before the open); from then on, only trades that way, until the next one.

Every day is replayed through the bot's own engine, limits, fills and fees at real option prices
(real_prices.py's day), every version in its own account. The bot's own news pause (RiskGuard)
pauses around every high-impact release as live. It only measures: nothing trades on it.

    uv run python -m spy0dte.ema_vwap_rsi --explore | --check
"""

from __future__ import annotations

import argparse
import json
import statistics
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from functools import partial
from multiprocessing import get_context
from pathlib import Path

from spy0dte.models import ET, Bar
from spy0dte.strategy import OptionScalper, ScalperSettings, Setup, Snapshot

METHOD = 1  # raise when what's replayed or kept changes
NAME = "ema-vwap-rsi"
WRITTEN = date(2026, 11, 14)
FOLDER = Path("the-one") / NAME
DAYS = FOLDER / "days"
EXPLORE_FILE = FOLDER / "explore.json"
CHECK_FILE = FOLDER / "check.json"
FAR = 1000.0  # SPY dollars: the stop and target in SPY's terms, never reached
BEFORE = timedelta(minutes=15)  # no entries from this long before a big release
RANGE = timedelta(minutes=15)  # SPY's range this long after it, which a trend must break
CONFIRM_MINUTES = 5  # on a candle this long, closing beyond that range
OPEN = time(9, 30)
# The releases that count as big news (event_study.py's families), fixed before any day was
# replayed: the ones that move SPY most in docs/EVENTS.md, and the Fed's.
BIG = ("payrolls", "cpi", "pce", "ppi", "retail sales", "gdp", "ism manufacturing",
       "ism services", "fomc", "fomc presser", "fomc minutes")  # fmt: skip
# Each version: (stop, target) in dollars a contract, and whether the news rule is on. The
# owner's is the first. The last is described only: what the news rule does.
VERSIONS: dict[str, tuple[float, float, bool]] = {
    "$10 / $10": (10, 10, True),
    "$10 stop / $20 target": (10, 20, True),
    "$20 stop / $10 target": (20, 10, True),
    "$20 / $20": (20, 20, True),
    "$25 stop / $50 target": (25, 50, True),
    "$50 / $50": (50, 50, True),
    "$50 stop / $100 target": (50, 100, True),
    "$100 / $100": (100, 100, True),
    "$10 / $10, no news rule": (10, 10, False),
}
OWNERS = "$10 / $10"
DESCRIBED_ONLY = ("$10 / $10, no news rule",)


def tried() -> int:
    """The One's ideas written down, and this one."""
    from spy0dte import the_one

    return the_one.TRIED + (NAME not in the_one.IDEAS)


# --- the news rule ---


def _minutes(t: time) -> int:
    return t.hour * 60 + t.minute


class NewsGate:
    """Which way a trade may go on a day with big news at `times` (New York time), fed every
    1-minute candle: either way before the first one; neither from `BEFORE` it until a
    `CONFIRM_MINUTES` candle closes beyond SPY's range of the `RANGE` after it; then only that
    way, until the next one."""

    def __init__(self, times: list[time]) -> None:
        self.events = []
        for t in sorted(times):
            m = _minutes(t)
            if t < OPEN:  # before the open: from the open, its range the session's first minutes
                self.events.append((_minutes(OPEN), _minutes(OPEN), _minutes(OPEN) + 15))
            else:
                block = m - int(BEFORE.total_seconds() // 60)
                self.events.append((block, m, m + int(RANGE.total_seconds() // 60)))
        self._current: int | None = None
        self.high = self.low = None
        self.way = 0  # the confirmed trend's direction, 0 until then
        self._last_close: float | None = None

    def update(self, bar: Bar) -> None:
        end = bar.end.astimezone(ET)
        m = end.hour * 60 + end.minute
        governing = None
        for k, (block, _at, _until) in enumerate(self.events):
            if m >= block:
                governing = k
        if governing != self._current:
            self._current, self.high, self.low, self.way = governing, None, None, 0
        if governing is None:
            return
        _block, at, until = self.events[governing]
        start = bar.start.astimezone(ET)
        s = start.hour * 60 + start.minute
        if s >= at and m <= until:
            self.high = bar.high if self.high is None else max(self.high, bar.high)
            self.low = bar.low if self.low is None else min(self.low, bar.low)
        elif (not self.way and self.high is not None and m % CONFIRM_MINUTES == 0
              and m - CONFIRM_MINUTES >= until):  # fmt: skip
            if bar.close > self.high:
                self.way = 1
            elif bar.close < self.low:
                self.way = -1

    def allows(self, direction: int) -> bool:
        if self._current is None:
            return True
        return self.way == direction


# --- the strategy ---


@dataclass(frozen=True, slots=True)
class EmaVwapRsiSettings(ScalperSettings):
    style: str = "day"
    max_hold: timedelta = timedelta(hours=7)  # held until 3:45 PM if neither is reached
    premium_stop_dollars: float = 0.10
    premium_target_dollars: float = 0.10
    news_rule: bool = True


class EmaVwapRsi(OptionScalper):
    """The 9 EMA crossing the 21, with SPY on VWAP's side and RSI on 50's agreeing; out at a
    fixed amount in dollars either way; around big news, only once a trend is confirmed."""

    def __init__(self, settings: EmaVwapRsiSettings | None = None, name: str = NAME,
                 news: dict[str, list[str]] | None = None) -> None:  # fmt: skip
        super().__init__(settings or EmaVwapRsiSettings(), name=name)
        self.news = news or {}
        self._gate: NewsGate | None = None
        self._gate_day = None
        self._gap: float | None = None  # the 9 EMA less the 21, a candle back
        self._gap_now: float | None = None

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        if self._gate_day != self._day:
            self._gate_day = self._day
            times = self.news.get(str(self._day), []) if self.s.news_rule else []
            self._gate = NewsGate([time.fromisoformat(t) for t in times])
            self._gap = self._gap_now = None
        self._gate.update(candle)
        self._gap = self._gap_now
        if snap.ema_fast is not None and snap.ema_slow is not None:
            self._gap_now = snap.ema_fast - snap.ema_slow

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        before, now = self._gap, self._gap_now
        if before is None or now is None:
            return None
        direction = 1 if before <= 0 < now else -1 if before >= 0 > now else 0
        if not direction:
            return None
        if (candle.close - snap.vwap) * direction <= 0 or (snap.rsi - 50) * direction <= 0:
            return None
        if self._gate is not None and not self._gate.allows(direction):
            return None
        return Setup(direction, candle.close - direction * FAR, candle.close + direction * FAR)


def make(version: str, news: dict[str, list[str]]) -> EmaVwapRsi:
    stop, target, rule = VERSIONS[version]
    settings = replace(EmaVwapRsiSettings(), premium_stop_dollars=stop / 100,
                       premium_target_dollars=target / 100, news_rule=rule)  # fmt: skip
    return EmaVwapRsi(settings, news=news)


# --- the news, from the record ---


def news_days(data_dir: Path, first: date, last: date) -> dict[str, list[str]]:
    """Each day's big releases (`BIG`), as "HH:MM", New York time."""
    from spy0dte import event_study

    out: dict[str, list[str]] = {}
    for m in event_study.moments(data_dir, first, last):
        if m["family"] in BIG:
            out.setdefault(m["day"], []).append(m["at"])
    return {d: sorted(set(ts)) for d, ts in out.items()}


def pauses(data_dir: Path, first: date, last: date) -> list:
    """The high-impact releases the bot's own news pause stops for: the saved calendar's
    (events.csv, from 2026-09), and before it every release the record marks high and the
    Fed's."""
    from spy0dte import event_study
    from spy0dte.news import EconomicEvent, load_events

    saved = load_events(data_dir)
    covered = {e.when.astimezone(ET).date() for e in saved}
    out = list(saved)
    for m in event_study.moments(data_dir, first, last):
        day = date.fromisoformat(m["day"])
        if day in covered or not (m["high"] or m["family"] in event_study.FED):
            continue
        at = time.fromisoformat(m["at"])
        out.append(EconomicEvent(datetime.combine(day, at, ET), m["family"], "high"))
    return sorted(out, key=lambda e: e.when)


# --- a day ---


def _minute(ts: datetime) -> int:
    local = ts.astimezone(ET)
    return local.hour * 60 + local.minute - (9 * 60 + 30)


def record_day(data_dir: Path, day: date, news: dict[str, list[str]], paused: list,
               names: list[str]) -> dict | None:  # fmt: skip
    """Each version of `names`'s trades on `day`: (opened, closed) in minutes after 9:30 and the
    result after fees. None if the day can't be replayed."""
    from spy0dte.backtest import FreshEachDay, run_many
    from spy0dte.real_prices import _context, day_events

    built = day_events(data_dir, day)
    if built is None:
        return None
    events, _have_vix, source = built
    context = _context(data_dir, day) | {"news": paused}
    results = run_many(events, [FreshEachDay(partial(make, n, news)) for n in names], **context)
    trades = {}
    for n, r in zip(names, results, strict=True):
        trades[n] = [(_minute(t.opened), _minute(t.closed), round(t.pnl, 2))
                     for t in sorted(r.trades, key=lambda t: t.opened)]  # fmt: skip
    return {"day": str(day), "source": source, "news": news.get(str(day), []), "names": names,
            "trades": trades}  # fmt: skip


# --- every day, kept ---


def version() -> str:
    from spy0dte.scoreboard import code_version

    return f"{code_version()}-e{METHOD}"


def _path(data_dir: Path, day: date) -> Path:
    return data_dir / DAYS / f"{day}.json"


def _load(path: Path, current: str, names: list[str]) -> dict | None:
    try:
        kept = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if kept.get("version") != current or not set(names) <= set(kept.get("names", ())):
        return None
    return kept


def _run(data_dir: Path, day: date, news: dict, paused: list, names: list[str]):
    try:
        return day, record_day(data_dir, day, news, paused, names)
    except Exception as e:  # one bad day mustn't stop the rest
        return day, {"error": f"{type(e).__name__}: {e}"}


def record(data_dir: Path, days: list[date], names: list[str], log=print,
           processes: int = 6) -> list[dict]:  # fmt: skip
    """`names` on every day of `days` replayed (once for this code) and kept; what's kept, in
    order."""
    current = version()
    todo = [d for d in days if _load(_path(data_dir, d), current, names) is None]
    if todo:
        log(f"Replaying {len(names)} versions on {len(todo)} days...")
        news = news_days(data_dir, min(todo), max(todo))
        paused = pauses(data_dir, min(todo), max(todo))
        (data_dir / DAYS).mkdir(parents=True, exist_ok=True)
        n = len(todo)
        with ProcessPoolExecutor(processes, mp_context=get_context("spawn")) as pool:
            done = pool.map(_run, [data_dir] * n, todo, [news] * n, [paused] * n, [names] * n)
            for k, (day, found) in enumerate(done, 1):
                if found is not None and "error" in found:
                    log(f"  {day}: {found['error']}")
                elif found is not None:
                    _path(data_dir, day).write_text(json.dumps(found | {"version": current}))
                if k % 50 == 0 or k == n:
                    log(f"  {k} of {n} days")
    return [kept for d in days if (kept := _load(_path(data_dir, d), current, names)) is not None]


# --- judged ---


def results_of(days: list[dict], name: str) -> list[dict]:
    """One version's days as The One judges them: each day's result, $0 on a day it didn't
    trade."""
    out = []
    for d in days:
        trades = d["trades"].get(name, [])
        row = {"day": d["day"], "pnl": round(sum(t[2] for t in trades), 2), "trades": len(trades)}
        if not trades:
            row["skipped"] = "no signal"
        out.append(row)
    return out


def describe(days: list[dict], name: str) -> dict:
    """A version's trades: how many, how they ended, how long they were held, and its days
    with big news against the rest."""
    trades = [t for d in days for t in d["trades"].get(name, [])]
    if not trades:
        return {"trades": 0}
    pnls = [t[2] for t in trades]
    news_day = [sum(t[2] for t in d["trades"].get(name, [])) for d in days if d.get("news")]
    other = [sum(t[2] for t in d["trades"].get(name, [])) for d in days if not d.get("news")]
    return {
        "trades": len(trades),
        "a_trade": round(statistics.fmean(pnls), 2),
        "won": round(sum(p > 0 for p in pnls) / len(pnls), 3),
        "average_win": round(statistics.fmean([p for p in pnls if p > 0] or [0.0]), 2),
        "average_loss": round(statistics.fmean([p for p in pnls if p <= 0] or [0.0]), 2),
        "held_minutes": round(statistics.median(t[1] - t[0] for t in trades), 1),
        "a_day_with_big_news": round(statistics.fmean(news_day), 2) if news_day else None,
        "a_day_without": round(statistics.fmean(other), 2) if other else None,
        "days_with_big_news": len(news_day),
    }


def judge(days: list[dict], bar: int) -> dict:
    from spy0dte import the_one

    out = {}
    for name in VERSIONS:
        out[name] = the_one.judged(results_of(days, name), bar) | {
            "described": describe(days, name)
        }
    return out


def explore(data_dir: Path, log=print, processes: int = 6) -> dict:
    """Every version on the exploring years, as often as wanted. The one for the check is the
    best cautious end among those that pass there (`DESCRIBED_ONLY` never goes)."""
    from spy0dte import the_one

    days = record(data_dir, the_one.days_in(data_dir, the_one.EXPLORE), list(VERSIONS), log,
                  processes)  # fmt: skip
    bar = tried()
    found = {"tried": bar, "days": len(days), "versions": judge(days, bar), "method": METHOD}
    passing = [n for n, j in found["versions"].items()
               if j.get("passed") and n not in DESCRIBED_ONLY]  # fmt: skip
    found["to_check"] = max(passing, key=lambda n: found["versions"][n]["low"], default=None)
    (data_dir / EXPLORE_FILE).parent.mkdir(parents=True, exist_ok=True)
    (data_dir / EXPLORE_FILE).write_text(json.dumps(found, indent=1))
    return found


def check(data_dir: Path, log=print, processes: int = 6) -> dict:
    """The version the explore chose, once, on the checking years. Refused once run."""
    from spy0dte import the_one

    path = data_dir / CHECK_FILE
    if path.exists():
        raise SystemExit(f"The check has run ({path}); it's never run again.")
    if not (data_dir / EXPLORE_FILE).exists():
        raise SystemExit("Nothing has been explored yet: --explore first.")
    chosen = json.loads((data_dir / EXPLORE_FILE).read_text()).get("to_check")
    found: dict = {"checked": chosen, "method": METHOD}
    if chosen:
        days = record(data_dir, the_one.days_in(data_dir, the_one.CHECK), [chosen], log, processes)
        found["judged"] = the_one.judged(results_of(days, chosen), tried())
        found["described"] = describe(days, chosen)
    path.write_text(json.dumps(found, indent=1))
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--explore", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--processes", type=int, default=6)
    args = parser.parse_args()
    if args.explore:
        found = explore(args.data, processes=args.processes)
        print(f"{found['days']} days, bar {found['tried']}; to check: {found['to_check']}")
    if args.check:
        found = check(args.data, processes=args.processes)
        print(f"checked: {found['checked']}: {found.get('judged', {}).get('passed')}")


if __name__ == "__main__":
    main()
