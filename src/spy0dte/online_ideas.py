"""What works for people online (2026-11-14, the owner: "look into what works for people on
online forums such as on the daytrading sub reddit. but it doesn't have to be limited to that";
docs/ONLINE-IDEAS.md, its plan and sources written before any day was replayed).

Five ideas, each The One's, each as its source describes it, scaled from SPX to SPY:
- `orb-credit-spread`: Option Alpha's opening range breakout sold as a credit spread;
- `orb-5-options-cafe`: Options Cafe's 5-minute opening range breakout, bought;
- `iron-fly-145`: Theta Profits' 1:45 PM iron butterfly;
- `signal-spread-10`, `signal-spread-close`: the owner's EMA, VWAP and RSI signal
  (ema_vwap_rsi.py) sold as a credit spread instead of bought.
And, described only, the three held to the close sold at 3:59 PM instead of 3:45.

Every day is replayed once through the bot's own engine at real option prices
(real_prices.py's day), every idea in its own account, and $1 is taken off for every option sold
to open (tastytrade charges it; the bot's fee model doesn't). It only measures.

    uv run python -m spy0dte.online_ideas --explore | --check
"""

from __future__ import annotations

import argparse
import json
import statistics
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from datetime import date, time, timedelta
from functools import partial
from multiprocessing import get_context
from pathlib import Path

from spy0dte.ema_vwap_rsi import NewsGate, news_days, pauses
from spy0dte.models import ET, Bar, SpreadOrder
from spy0dte.options import SECONDS_PER_YEAR, greeks, implied_vol
from spy0dte.spreads import BEARISH, BULLISH, NEUTRAL, CreditSpread, SpreadSettings
from spy0dte.strategy import OptionScalper, ScalperSettings, Setup, Snapshot, closing_order

METHOD = 1  # raise when what's replayed or kept changes
WRITTEN = date(2026, 11, 14)
FOLDER = Path("the-one") / "online-ideas"
DAYS = FOLDER / "days"
EXPLORE_FILE = FOLDER / "explore.json"
CHECK_FILE = FOLDER / "check.json"
FAR = 1000.0  # SPY dollars: a stop or target in SPY's terms that's never reached
SOLD_TO_OPEN = 1.00  # tastytrade's commission on each option sold to open (the_one.py)
NEVER = 1e9  # a spread's stop, as a multiple of its credit, that's never reached
AT_3_59 = timedelta(minutes=1)  # the described ones' sale: a minute before the close


def _local(ts) -> time:
    return ts.astimezone(ET).time()


# --- 1. Option Alpha's opening range breakout, sold ---


class OrbCreditSpread(CreditSpread):
    """SPY's range from 9:30 to 10:30 (at least `MIN_RANGE` of SPY); the first 5-minute candle
    closing beyond it from 10:30 to noon sells the spread on the far side, its sold strike at
    the range's other edge, held to the close. Not on the Fed's decision days."""

    MIN_RANGE = 0.002

    def __init__(self, fed_days: frozenset[str] = frozenset(), name: str = "orb-credit-spread"):
        settings = SpreadSettings(first_entry=time(10, 30), last_entry=time(12, 0), width=2.0,
                                  min_credit_share=0.0, take_profit=1.0, stop_loss=NEVER,
                                  stop_at_short_strike=False,
                                  max_hold=timedelta(hours=7))  # fmt: skip
        super().__init__(settings, name)
        self.fed_days = fed_days
        self._range_day = None
        self._high = self._low = self._edge = None
        self._broke = False

    def ready(self, snap: Snapshot) -> bool:
        return True

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        if self._range_day != self._day:
            self._range_day, self._high, self._low, self._broke = self._day, None, None, False
        if _local(candle.start) >= time(9, 30) and _local(candle.end) <= time(10, 30):
            self._high = candle.high if self._high is None else max(self._high, candle.high)
            self._low = candle.low if self._low is None else min(self._low, candle.low)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        if self._broke or self._high is None or _local(candle.end) <= time(10, 30):
            return None
        if (
            str(self._day) in self.fed_days
            or self._high - self._low < self.MIN_RANGE * candle.close
        ):
            return None
        if candle.close > self._high:
            direction, self._edge = BULLISH, self._low
        elif candle.close < self._low:
            direction, self._edge = BEARISH, self._high
        else:
            return None
        self._broke = True  # the first breakout only, in the window or not
        return Setup(direction, candle.close, candle.close)

    def _chosen_strike(self, right, spot, strikes, ctx) -> float | None:
        if right == "P":
            under = [k for k in strikes if k <= self._edge]
            return max(under) if under else None
        over = [k for k in strikes if k >= self._edge]
        return min(over) if over else None


# --- 2. Options Cafe's 5-minute opening range, bought ---


class OrbFive(OptionScalper):
    """The first 1-minute candle closing beyond SPY's 9:30-9:35 range buys the call (above) or
    put (below) nearest the money; out at +100%, -50% or 3:30 PM. Mondays, Wednesdays and
    Fridays."""

    OUT_AT = time(15, 30)
    DAYS = (0, 2, 4)

    def __init__(self, name: str = "orb-5-options-cafe") -> None:
        settings = ScalperSettings(style="day", first_entry=time(9, 35), max_trades_per_day=1,
                                   premium_target=1.0, premium_stop=0.5,
                                   max_hold=timedelta(hours=7))  # fmt: skip
        super().__init__(settings, name)
        self._range_day = None
        self._high = self._low = None
        self._broke = False

    def ready(self, snap: Snapshot) -> bool:
        return True

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        if self._range_day != self._day:
            self._range_day, self._high, self._low, self._broke = self._day, None, None, False
        if _local(candle.start) >= time(9, 30) and _local(candle.end) <= time(9, 35):
            self._high = candle.high if self._high is None else max(self._high, candle.high)
            self._low = candle.low if self._low is None else min(self._low, candle.low)

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        if self._broke or self._high is None or _local(candle.end) <= time(9, 35):
            return None
        if self._day is None or self._day.weekday() not in self.DAYS:
            return None
        direction = 1 if candle.close > self._high else -1 if candle.close < self._low else 0
        if not direction:
            return None
        self._broke = True
        return Setup(direction, candle.close - direction * FAR, candle.close + direction * FAR)

    def _check_exit(self, ctx) -> None:
        pos = self._pos
        if (pos is not None and pos.exit_id is None and not self._closed(pos, ctx)
                and _local(ctx.now) >= self.OUT_AT):  # fmt: skip
            pos.exit_reason = "3:30 PM"
            pos.exit_id = self._close(pos, ctx)
            return
        super()._check_exit(ctx)


# --- 3. Theta Profits' 1:45 PM iron butterfly ---


class IronFly145(CreditSpread):
    """At 1:45 PM, with VIX under 20 and not on a Wednesday: sell the put nearest SPY and the
    call nearest 40 delta, each with protection $2 out, held to the close. VIX is the day's
    open (`vix_open`, Cboe's daily file: the years' minutes don't have VIX's), known by 9:30."""

    CALL_DELTA = 0.40
    MAX_VIX = 20.0

    def __init__(self, vix_open: dict[str, float] | None = None,
                 name: str = "iron-fly-145") -> None:  # fmt: skip
        settings = SpreadSettings(first_entry=time(13, 45), last_entry=time(13, 50), width=2.0,
                                  min_credit_share=0.0, take_profit=1.0, stop_loss=NEVER,
                                  stop_at_short_strike=False,
                                  max_hold=timedelta(hours=7))  # fmt: skip
        super().__init__(settings, name)
        self.vix_open = vix_open or {}

    def ready(self, snap: Snapshot) -> bool:
        return True

    def find_setup(self, prev: Bar, candle: Bar, snap: Snapshot) -> Setup | None:
        if self._day is None or self._day.weekday() == 2:
            return None
        vix = self.vix_open.get(str(self._day))
        if vix is None or vix >= self.MAX_VIX:
            return None
        return Setup(NEUTRAL, candle.close, candle.close)

    def _chosen_strike(self, right, spot, strikes, ctx) -> float | None:
        if not strikes:
            return None
        if right == "P":
            return min(strikes, key=lambda k: abs(k - spot))
        close_at = ctx.guard.close_at(ctx.now.astimezone(ET).date())
        years = max((close_at - ctx.now).total_seconds(), 60) / SECONDS_PER_YEAR
        by_strike = {k: sym for sym, (r, k) in self._options.items() if r == "C"}
        best = None
        for k in strikes:
            q = ctx.quote(by_strike[k]) if k in by_strike else None
            if k < spot or not self._quoted(q):
                continue
            vol = implied_vol(q.mid, spot, k, years, "C")
            if vol is None:
                continue
            gap = abs(greeks(spot, k, years, vol, "C").delta - self.CALL_DELTA)
            if best is None or gap < best[0]:
                best = (gap, k)
        return best[1] if best else None


# --- 4 and 5. The owner's signal, sold ---


class SignalSpread(CreditSpread):
    """The owner's entry (ema_vwap_rsi.py: the 9 EMA crossing the 21 on 1-minute candles,
    SPY on VWAP's side and RSI on 50's agreeing, and its news rule), selling the credit spread
    nearest the money the way it points, $1 wide: out at `dollars` gained or lost, or held to
    the close if None."""

    def __init__(self, news: dict[str, list[str]] | None = None, dollars: float | None = 10.0,
                 name: str = "signal-spread-10") -> None:  # fmt: skip
        held = dollars is None
        settings = SpreadSettings(
            candle_minutes=1, ema_fast=9, ema_slow=21, rsi_period=14, atr_period=14,
            first_entry=time(9, 45), last_entry=time(15, 0), width=1.0, at_the_money=True,
            min_credit_share=0.0, take_profit=1.0, stop_loss=NEVER, stop_at_short_strike=False,
            max_hold=timedelta(hours=7), max_trades_per_day=1 if held else 6,
            cooldown_candles=2,
        )  # fmt: skip
        super().__init__(settings, name)
        self.news = news or {}
        self.dollars = None if held else dollars / 100
        self._gate: NewsGate | None = None
        self._gate_day = None
        self._gap = self._gap_now = None

    def observe(self, candle: Bar, snap: Snapshot) -> None:
        if self._gate_day != self._day:
            self._gate_day = self._day
            self._gate = NewsGate(
                [time.fromisoformat(t) for t in self.news.get(str(self._day), [])]
            )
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
        return Setup(BULLISH if direction > 0 else BEARISH, candle.close, candle.close)

    def _check_exit(self, ctx) -> None:
        pos = self._pos
        if self.dollars is None or pos is None or getattr(pos, "exit_id", 1) is not None:
            return super()._check_exit(ctx)
        cost = self._cost_to_close(pos, ctx)
        if cost is None:
            return None
        if pos.credit - cost >= self.dollars - 1e-9:
            reason = f"gained ${(pos.credit - cost) * 100:.0f}"
        elif cost - pos.credit >= self.dollars - 1e-9:
            reason = f"lost ${(cost - pos.credit) * 100:.0f}"
        else:
            return None
        pos.exit_reason = reason
        order = closing_order(pos.legs, ctx)
        if isinstance(order, SpreadOrder):
            pos.exit_id = ctx.submit_spread(order)
        elif order is not None:
            pos.exit_id = ctx.submit(order)
        return None


# --- the ideas ---

JUDGED = ("orb-credit-spread", "orb-5-options-cafe", "iron-fly-145", "signal-spread-10",
          "signal-spread-close")  # fmt: skip
LATE = ("orb-credit-spread", "iron-fly-145", "signal-spread-close")  # also described at 3:59


def make(name: str, news: dict, fed: frozenset[str], vix: dict[str, float] | None = None):
    if name == "orb-credit-spread":
        return OrbCreditSpread(fed)
    if name == "orb-5-options-cafe":
        return OrbFive()
    if name == "iron-fly-145":
        return IronFly145(vix)
    if name == "signal-spread-10":
        return SignalSpread(news, 10.0, name)
    if name == "signal-spread-close":
        return SignalSpread(news, None, name)
    raise ValueError(name)


def tried() -> int:
    """The One's ideas written down, EMA-VWAP-RSI's, and these."""
    from spy0dte import the_one

    return the_one.TRIED + 1 + len(JUDGED)


def fed_days() -> frozenset[str]:
    from spy0dte.trend_why import EVENTS

    return frozenset(str(d) for d in EVENTS["fed"])


def vix_opens(data_dir: Path) -> dict[str, float]:
    """Each day's VIX at the open, from Cboe's daily file (swing.VIX_FILE)."""
    import csv

    from spy0dte.swing import VIX_FILE

    out = {}
    try:
        with open(data_dir / VIX_FILE, newline="") as f:
            for row in csv.DictReader(f):
                m, d, y = row["DATE"].split("/")
                out[f"{y}-{m}-{d}"] = float(row["OPEN"])
    except (OSError, KeyError, ValueError):
        return out
    return out


def sold_legs(symbol: str) -> int:
    """Options sold to open in a trade: half a spread's legs, none for a single option."""
    legs = symbol.split("/")
    return len(legs) // 2 if len(legs) > 1 else 0


def _minute(ts) -> int:
    local = ts.astimezone(ET)
    return local.hour * 60 + local.minute - (9 * 60 + 30)


def _trades(result) -> list[tuple]:
    return [(_minute(t.opened), _minute(t.closed),
             round(t.pnl - SOLD_TO_OPEN * sold_legs(t.symbol), 2))
            for t in sorted(result.trades, key=lambda t: t.opened)]  # fmt: skip


def record_day(data_dir: Path, day: date, news: dict, paused: list, fed: frozenset[str],
               names: list[str], vix: dict[str, float] | None = None) -> dict | None:  # fmt: skip
    """Each idea of `names`'s trades on `day`, and the late ones' at 3:59 ("NAME, to 3:59")."""
    from spy0dte.backtest import FreshEachDay, run_many
    from spy0dte.real_prices import _context, day_events
    from spy0dte.risk import RiskLimits

    built = day_events(data_dir, day)
    if built is None:
        return None
    events, _have_vix, source = built
    context = _context(data_dir, day) | {"news": paused}
    found = {}
    makers = {n: partial(make, n, news, fed, vix) for n in names}
    ran = run_many(events, [FreshEachDay(makers[n]) for n in names], **context)
    for n, r in zip(names, ran, strict=True):
        found[n] = _trades(r)
    late = [n for n in names if n in LATE]
    if late:
        limits = replace(RiskLimits(), flatten_before_close=AT_3_59)
        ran = run_many(events, [FreshEachDay(makers[n]) for n in late],
                       limits=limits, **context)  # fmt: skip
        for n, r in zip(late, ran, strict=True):
            found[f"{n}, to 3:59"] = _trades(r)
    return {"day": str(day), "source": source, "names": names, "trades": found}


# --- every day, kept ---


def version() -> str:
    from spy0dte.scoreboard import code_version

    return f"{code_version()}-w{METHOD}"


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


def _run(data_dir, day, news, paused, fed, names, vix):
    try:
        return day, record_day(data_dir, day, news, paused, fed, names, vix)
    except Exception as e:  # one bad day mustn't stop the rest
        return day, {"error": f"{type(e).__name__}: {e}"}


def record(data_dir: Path, days: list[date], names: list[str], log=print,
           processes: int = 6) -> list[dict]:  # fmt: skip
    """`names` on every day of `days`, replayed once for this code and kept; what's kept."""
    current = version()
    todo = [d for d in days if _load(_path(data_dir, d), current, names) is None]
    if todo:
        log(f"Replaying {len(names)} ideas on {len(todo)} days...")
        news = news_days(data_dir, min(todo), max(todo))
        paused = pauses(data_dir, min(todo), max(todo))
        fed, vix = fed_days(), vix_opens(data_dir)
        (data_dir / DAYS).mkdir(parents=True, exist_ok=True)
        n = len(todo)
        with ProcessPoolExecutor(processes, mp_context=get_context("spawn")) as pool:
            done = pool.map(_run, [data_dir] * n, todo, [news] * n, [paused] * n, [fed] * n,
                            [names] * n, [vix] * n)  # fmt: skip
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
    out = []
    for d in days:
        trades = d["trades"].get(name, [])
        row = {"day": d["day"], "pnl": round(sum(t[2] for t in trades), 2), "trades": len(trades)}
        if not trades:
            row["skipped"] = "no signal"
        out.append(row)
    return out


def describe(days: list[dict], name: str) -> dict:
    trades = [t for d in days for t in d["trades"].get(name, [])]
    if not trades:
        return {"trades": 0}
    pnls = [t[2] for t in trades]
    years: dict[str, float] = {}
    for d in days:
        years[d["day"][:4]] = years.get(d["day"][:4], 0.0) + sum(
            t[2] for t in d["trades"].get(name, [])
        )
    return {
        "trades": len(trades),
        "a_trade": round(statistics.fmean(pnls), 2),
        "won": round(sum(p > 0 for p in pnls) / len(pnls), 3),
        "average_win": round(statistics.fmean([p for p in pnls if p > 0] or [0.0]), 2),
        "average_loss": round(statistics.fmean([p for p in pnls if p <= 0] or [0.0]), 2),
        "worst_trade": min(pnls),
        "best_trade": max(pnls),
        "held_minutes": round(statistics.median(t[1] - t[0] for t in trades), 1),
        "years": {y: round(v, 2) for y, v in sorted(years.items())},
    }


def judge(days: list[dict], names: list[str], bar: int) -> dict:
    from spy0dte import the_one

    return {
        n: the_one.judged(results_of(days, n), bar) | {"described": describe(days, n)}
        for n in names
    }


def explore(data_dir: Path, log=print, processes: int = 6) -> dict:
    """Every idea on the exploring years, once. The ones that pass there go to the check."""
    from spy0dte import the_one

    days = record(data_dir, the_one.days_in(data_dir, the_one.EXPLORE), list(JUDGED), log,
                  processes)  # fmt: skip
    bar = tried()
    names = list(JUDGED) + [f"{n}, to 3:59" for n in LATE]
    found = {"tried": bar, "days": len(days), "ideas": judge(days, names, bar), "method": METHOD}
    found["to_check"] = [n for n in JUDGED if found["ideas"][n].get("passed")]
    (data_dir / EXPLORE_FILE).parent.mkdir(parents=True, exist_ok=True)
    (data_dir / EXPLORE_FILE).write_text(json.dumps(found, indent=1))
    return found


def check(data_dir: Path, log=print, processes: int = 6) -> dict:
    """The ideas that passed the exploring years, once, on the checking years. Refused once run."""
    from spy0dte import the_one

    path = data_dir / CHECK_FILE
    if path.exists():
        raise SystemExit(f"The check has run ({path}); it's never run again.")
    if not (data_dir / EXPLORE_FILE).exists():
        raise SystemExit("Nothing has been explored yet: --explore first.")
    chosen = json.loads((data_dir / EXPLORE_FILE).read_text())["to_check"]
    found: dict = {"checked": chosen, "method": METHOD}
    if chosen:
        days = record(data_dir, the_one.days_in(data_dir, the_one.CHECK), chosen, log, processes)
        found["ideas"] = judge(days, chosen, tried())
        found["passed"] = [n for n in chosen if found["ideas"][n].get("passed")]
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
        print(f"checked: {found['checked']}, passed: {found.get('passed')}")


if __name__ == "__main__":
    main()
