"""Swing trades, held for days: do the well-known rules for them have an edge on SPY's own
moves? Asked of the minute history (Alpaca's SPY candles since 2023, history.py) before
anything is built to trade them.

The bot buys same-day options, where a fixed cost of about $2.24 a trade eats most of the
moves. A trade held for days pays the same costs out of bigger moves, but pays time decay
overnight instead. So first the plain question: do these rules call SPY's direction over
days better than chance? Seven published rules, each fixed before looking (the first four on
2026-10-22, the last three on 2026-10-25; every one added raises the bar for all):

- rsi2-dip (Connors & Alvarez, 2008, "Short Term Trading Strategies That Work"): with SPY
  above its 200-day average and its 2-day RSI under 10, buy; out once SPY closes above its
  5-day average, or after 10 days.
- breakout-20 (Donchian; the Turtles' first system): a close above the highest close of
  the 20 days before, buy; out on a close under the lowest of the 10 days before. The
  mirror image is a short.
- turn-of-month (McConnell & Xu, 2008, "Equity Returns at the Turn of the Month"): buy on
  the second-to-last trading day of a month; out on the third trading day of the next.
- fear-spike (Connors' VIX stretch, in the same book): VIX closed at least 15% over its
  10-day average, and SPY is under its 5-day average: buy; out once SPY closes above its
  5-day average, or after 10 days.
- double-7s (Connors & Alvarez, the same book): with SPY above its 200-day average, a close
  at its lowest of the last 7 days, buy; out at a close at its highest of the last 7. No
  stop and no time limit, as published.
- pre-holiday (Ariel, 1990, "High Stock Returns before Holidays", Journal of Finance): buy
  the day before the last trading day ahead of a market holiday; out the next day, so the
  trade holds that last day. A later study (Ko & Yang, 2024) found it had faded for large
  companies: tested as published all the same.
- opex-week (Stivers & Sun, 2013, "Returns and option activity over the option-expiration
  week for S&P 100 stocks", Journal of Banking & Finance): buy on the last trading day
  before the week of the monthly options expiration; out on the expiration day.

Before the minute history (from 2016 to 2022) the same two prices come from Alpaca's
five-minute candles (`fetch_older`, with the owner's keys: free), checked against the
minute history on days both have, and kept apart in data/history/swing-days.csv, so the
nightly candle test doesn't grow by seven years.

Every decision is made at 3:55 PM from what was known then (SPY's 3:55 price stands for
the day's close; VIX's close is the day before's, since VIX closes at 4:15) and traded at
that price. Each trade's move, the trade's way, is set against the average of every hold
of the same length the same way (`chance`): SPY rose most of these years, so a rule that
only buys looks good just by holding. The cautious end of the difference allows for every
judgment made (`JUDGED`, Bonferroni: each rule tried, judged two ways, on SPY's move and as an
option), and each year's average is shown beside it.

And as options, an estimate (`as_option`): the at-the-money option about a month out,
priced by Black and Scholes at VIX's level when bought and when sold (SPY's own implied
volatility runs close to it), less the round trip's costs: the spread as measured on the
recorded month-out options (data/swing/, from 2026-10-19), and the fees. Those recordings
calibrate it (`calibration`): each recorded day, the month-out options' own implied
volatility near the money against VIX's close the day before. Once `MIN_CALIBRATION` days
stand behind that ratio, the estimate prices at VIX times it instead of VIX itself.

And a forward record of every rule, the swing desk (`desk`, nightly): rsi2-dip's from
2026-10-23, the rest from 2026-10-26, the first session after the desk took them on, so no
record starts on days already seen. Each trade a rule makes is booked at the real recorded
prices of the month-out option nearest the money (a call to buy, a put to sell short), at
the ask when bought and the bid when sold (3:55 PM snapshots in data/swing/), less fees.
One still held a week before it expires is sold then (`SELL_BY`), as an options trader
would, even if its rule hasn't let go; an open one is valued at the latest bid. Together
they trade a few times a month, so the record builds slowly; it's the one test no backtest
can flatter. It only measures: nothing here trades.

From 2026-12-23 (docs/WIDER-DESK.md) the service also keeps, at the rules' minute, the bid and
ask of every option the desk holds (`keep_held`, data/swing/held/, from tastytrade, read only):
the recorder keeps only the strikes near SPY each day, so an option left far behind by a big
move went unrecorded the day it was sold (three trades, sold 11/20, 11/23 and 12/21). The
desk sells by them only where the recorder kept no quote (`snapshot`'s `held`), never buys
from them, and sets them against the recorder's where both kept one (`held_check`).

    uv run python -m spy0dte.swing
"""

from __future__ import annotations

import argparse
import bisect
import csv
import json
import os
import statistics
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from spy0dte import history, holidays
from spy0dte.models import ET

VIX_URL = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"
VIX_FILE = Path(history.HISTORY_DIR) / "cboe" / "VIX.csv"
SWING_FILE = Path(history.HISTORY_DIR) / "swing.json"
OLDER_FILE = Path(history.HISTORY_DIR) / "swing-days.csv"  # 2016 to the minute history's start
OLDER_FROM = date(2016, 1, 4)  # as far back as Alpaca's free history goes
OLDER_MINUTES = 5  # its candles' length: the two prices wanted, a fifth of the download
LINED_UP = 0.011  # dollars: on days both have, the two sources' prices this close
HEADER = "DATE,OPEN,HIGH,LOW,CLOSE"
DECIDE_BEFORE = timedelta(minutes=5)  # decisions at 3:55 PM (12:55 on a half day)
MAX_HOLD = 10  # trading days, where a rule says so
MONTH_OUT = 30  # calendar days to expiry of the option bought
FEES = 1.24  # dollars a round trip a contract (as the bot's own: costs.py)
SPREAD_IF_UNMEASURED = 0.05  # dollars a share, before the recordings say
MIN_TRADES = 20  # a rule judged on fewer says nothing
FORWARD_SINCE = date(2026, 10, 23)  # from when the recorder keeps the same contracts each day
FORWARD_FILE = Path(history.HISTORY_DIR) / "swing-forward.json"
QUOTE_BY = timedelta(hours=15, minutes=55, seconds=59)  # the snapshot a trade is priced at
HELD_FOLDER = Path("swing") / "held"  # the 3:55 PM quotes of the options the desk holds
HELD_FROM = date(2026, 12, 23)  # the first day they're kept
HELD_START = timedelta(minutes=8)  # the service starts the snapshot this long before the minute
MONTH_AT_LEAST = 21  # days to expiry of the month-out option bought (nearest MONTH_OUT)
SELL_BY = 7  # days to expiry: an option still held then is sold, whatever its rule says
MIN_CALIBRATION = 20  # recorded days before the estimate prices at real volatility, not VIX
RULES = {
    "rsi2-dip": "Connors & Alvarez (2008): a 2-day RSI under 10 above the 200-day average",
    "breakout-20": "Donchian, the Turtles: a close beyond the last 20 days' closes",
    "turn-of-month": "McConnell & Xu (2008): the last two and first three trading days",
    "fear-spike": "Connors: VIX 15% over its 10-day average, SPY under its 5-day average",
    "double-7s": "Connors & Alvarez (2008): a 7-day low above the 200-day average",
    "pre-holiday": "Ariel (1990): the last trading day before a market holiday",
    "opex-week": "Stivers & Sun (2013): the week of the monthly options expiration",
}
TRIED = len(RULES)
JUDGED = 2 * TRIED  # each rule judged two ways: on SPY's move, and as an option
# The desk took on every rule but its first on 2026-10-25: their records begin the next session
ADDED = dict.fromkeys((r for r in RULES if r != "rsi2-dip"), date(2026, 10, 26))


@dataclass(frozen=True, slots=True)
class Day:
    day: date
    decide: float  # SPY at 3:55 PM (12:55 on a half day): where decisions are made
    close: float  # SPY at the close


@dataclass(frozen=True, slots=True)
class Trade:
    rule: str
    way: int  # +1 bought, -1 sold short
    entered: date
    left: date
    held: int  # trading days
    entry: float
    exit: float

    @property
    def move(self) -> float:
        """SPY's move the trade's way, as a share of its price."""
        return self.way * (self.exit / self.entry - 1)


# --- the days ---


def day_of(day: date, bars: list, minutes: int = 1) -> Day | None:
    """A day's 3:55 PM price and close from its regular-hours candles (each `minutes` long),
    or None unless nearly every one is there."""
    half = history.early_close(day)
    bars = sorted(history.session(bars), key=lambda b: b.start)
    if half:
        bars = [b for b in bars if b.start.astimezone(ET).time() < history.EARLY_CLOSE]
    wanted = (history.HALF_DAY if half else history.FULL_DAY) // minutes
    if len(bars) < wanted:
        return None
    closes_at = datetime.combine(day, history.EARLY_CLOSE if half else history.CLOSE, ET)
    before = [b for b in bars if b.end <= closes_at - DECIDE_BEFORE]
    return Day(day, before[-1].close, bars[-1].close) if before else None


def minute_days(data_dir: Path) -> list[Day]:
    """Every whole day of SPY's minute history."""
    found = []
    for day in history.history_days(data_dir):
        if (d := day_of(day, history.spy_minutes(data_dir, day)[1])) is not None:
            found.append(d)
    return found


def load_older(data_dir: Path) -> list[Day]:
    path = data_dir / OLDER_FILE
    if not path.exists():
        return []
    with open(path, newline="") as f:
        return [Day(date.fromisoformat(r["day"]), float(r["decide"]), float(r["close"]))
                for r in csv.DictReader(f)]  # fmt: skip


def days(data_dir: Path) -> list[Day]:
    """Every whole day there is: the older years' (`load_older`), then the minute history's."""
    recent = minute_days(data_dir)
    first = recent[0].day if recent else date.max
    return [d for d in load_older(data_dir) if d.day < first] + recent


def fetch_older(data_dir: Path, keys=None, get=None, log=print) -> int:
    """Save SPY's 3:55 PM price and close for each whole day from 2016 to the minute
    history's first day, from Alpaca's five-minute candles. Refused, and nothing saved,
    unless they match the minute history's own on the first days both have."""
    keys = keys or history.alpaca_keys()
    if keys is None:
        raise ValueError("No Alpaca keys in .env (uv run spy0dte-history --alpaca-keys)")
    recent = {d.day: d for d in minute_days(data_dir)}
    if not recent:
        raise ValueError("No minute history to check Alpaca's older candles against")
    overlap_until = sorted(recent)[min(9, len(recent) - 1)]  # ten days both should have
    start = datetime.combine(OLDER_FROM, history.OPEN, ET)
    end = datetime.combine(overlap_until, history.CLOSE, ET)
    by_day: dict[date, list] = {}
    extra = {} if get is None else {"get": get}
    for page in history.alpaca_pages("SPY", start, end, keys, minutes=OLDER_MINUTES, **extra):
        for b in page:
            by_day.setdefault(b.start.astimezone(ET).date(), []).append(b)
    found = {day: d for day, bars in by_day.items() if (d := day_of(day, bars, OLDER_MINUTES))}
    both = [day for day in found if day in recent]
    off = [day for day in both
           if abs(found[day].decide - recent[day].decide) > LINED_UP
           or abs(found[day].close - recent[day].close) > LINED_UP]  # fmt: skip
    if not both or off:
        raise ValueError(f"Alpaca's older candles don't line up with the minute history "
                         f"({len(off)} of {len(both)} days differ)")  # fmt: skip
    keep = [found[day] for day in sorted(found) if day < min(recent)]
    path = data_dir / OLDER_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_suffix(".tmp")
    with open(scratch, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["day", "decide", "close"])
        for d in keep:
            writer.writerow([d.day.isoformat(), d.decide, d.close])
    os.replace(scratch, path)
    log(f"SPY from Alpaca: {len(keep):,} older days, {keep[0].day} to {keep[-1].day}, lined up "
        f"with the minute history on {len(both)} days.")  # fmt: skip
    return len(keep)


class Levels(dict):
    """An index's closes by day, with the days in order for quick lookups (`_vix_before`)."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.days = sorted(self)


def _parse_vix(text: str) -> Levels:
    found = {}
    for row in csv.DictReader(text.splitlines()):
        try:
            found[datetime.strptime(row["DATE"], "%m/%d/%Y").date()] = float(row["CLOSE"])
        except (KeyError, TypeError, ValueError):
            continue
    return Levels(found)


def load_vix(data_dir: Path) -> Levels:
    path = data_dir / VIX_FILE
    return _parse_vix(path.read_text()) if path.exists() else Levels()


def fetch_vix(data_dir: Path, get=None, log=print) -> int:
    """Save Cboe's daily history of VIX (free, whole each time). A file that isn't what's
    expected, or holds fewer days than the saved one, is refused: the saved one stays."""
    if get is None:
        from spy0dte.premium import _download as get
    text = get(VIX_URL)
    lines = text.strip().splitlines()
    found = _parse_vix(text)
    if not lines or lines[0].strip().upper() != HEADER or not found:
        raise ValueError("Cboe's file isn't the VIX history expected")
    if len(found) < len(load_vix(data_dir)):
        raise ValueError("Cboe's file has fewer days than the saved one")
    path = data_dir / VIX_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_suffix(".tmp")
    scratch.write_text(text)
    os.replace(scratch, path)
    log(f"VIX from Cboe: {len(found):,} days, {min(found)} to {max(found)}.")
    return len(found)


# --- what was known at 3:55 PM ---


def known(series: list[Day], i: int) -> list[float]:
    """The closes before day `i`, and its 3:55 PM price standing for its own close."""
    return [d.close for d in series[:i]] + [series[i].decide]


def average(prices: list[float], n: int) -> float | None:
    return sum(prices[-n:]) / n if len(prices) >= n else None


def rsi(prices: list[float], n: int = 2) -> float | None:
    """Wilder's RSI over `prices` (the last one today's): 0 to 100."""
    if len(prices) < n + 1:
        return None
    changes = [b - a for a, b in zip(prices, prices[1:], strict=False)]
    gain = sum(max(c, 0) for c in changes[:n]) / n
    loss = sum(max(-c, 0) for c in changes[:n]) / n
    for c in changes[n:]:
        gain = (gain * (n - 1) + max(c, 0)) / n
        loss = (loss * (n - 1) + max(-c, 0)) / n
    if loss == 0:
        return 100.0
    return 100 - 100 / (1 + gain / loss)


def _month_days(series: list[Day]) -> dict[date, tuple[int, int]]:
    """Each day's place in its month: (how many trading days in before it, how many after)."""
    by_month: dict[tuple[int, int], list[date]] = {}
    for d in series:
        by_month.setdefault((d.day.year, d.day.month), []).append(d.day)
    places = {}
    for listed in by_month.values():
        for k, day in enumerate(listed):
            places[day] = (k, len(listed) - 1 - k)
    return places


def _vix_before(vix: dict[date, float], day: date, n: int) -> list[float]:
    """VIX's last `n` closes before `day` (none of the day itself: it closes at 4:15)."""
    listed = vix.days if isinstance(vix, Levels) else sorted(vix)
    i = bisect.bisect_left(listed, day)
    return [vix[v] for v in listed[max(0, i - n) : i]]


def pre_holiday(day: date) -> bool:
    """Whether `day` is the last trading day before a market holiday: one on the exchange's
    standing calendar (holidays.py), so known long before."""
    after, d = holidays.next_trading_day(day), day + timedelta(days=1)
    while d < after:
        if holidays.holiday(d):
            return True
        d += timedelta(days=1)
    return False


def expiration(year: int, month: int) -> date:
    """A month's standard options expiration: its third Friday, or the trading day before it
    when that's a holiday (Good Friday, some years)."""
    first = date(year, month, 1)
    day = first + timedelta(days=(4 - first.weekday()) % 7 + 14)
    while not holidays.is_trading_day(day):
        day -= timedelta(days=1)
    return day


def opex_week(day: date) -> date | None:
    """The expiration day, if `day` falls in the week (Monday to Friday) of its month's."""
    ends = expiration(day.year, day.month)
    monday = ends - timedelta(days=ends.weekday())
    return ends if monday <= day <= monday + timedelta(days=4) else None


# --- the rules ---


def trades(
    series: list[Day],
    rule: str,
    vix: dict[date, float] | None = None,
    still_open: list | None = None,
) -> list[Trade]:
    """Every trade `rule` would have made, one at a time, decided and traded at 3:55 PM. A
    trade not yet over is left out, unless `still_open` is given: then it's put there, as of
    the last day."""
    places = _month_days(series) if rule == "turn-of-month" else {}
    found: list[Trade] = []
    holding = None  # (way, entered at index)
    for i in range(len(series)):
        prices = known(series, i)
        here = series[i]
        if holding is not None:
            way, start = holding
            held = i - start
            if _leave(rule, way, prices, here, held, places, series[start].day):
                found.append(Trade(rule, way, series[start].day, here.day, held,
                                   series[start].decide, here.decide))  # fmt: skip
                holding = None
            continue
        way = _enter(rule, prices, here, places, vix)
        if way:
            holding = (way, i)
    if holding is not None and still_open is not None and series:
        way, start = holding
        last = series[-1]
        still_open.append(Trade(rule, way, series[start].day, last.day, len(series) - 1 - start,
                                series[start].decide, last.decide))  # fmt: skip
    return found


def _enter(rule, prices, here, places, vix) -> int:
    if rule == "rsi2-dip":
        long_avg, level = average(prices, 200), rsi(prices, 2)
        if long_avg is not None and level is not None and prices[-1] > long_avg and level < 10:
            return 1
    elif rule == "breakout-20":
        if len(prices) > 20:
            before = prices[-21:-1]
            if prices[-1] > max(before):
                return 1
            if prices[-1] < min(before):
                return -1
    elif rule == "turn-of-month":
        if places.get(here.day, (0, 9))[1] == 1:  # the second-to-last trading day
            return 1
    elif rule == "fear-spike" and vix:
        closes = _vix_before(vix, here.day, 10)
        short_avg = average(prices, 5)
        if len(closes) == 10 and short_avg is not None:
            stretched = closes[-1] >= 1.15 * (sum(closes) / 10)
            if stretched and prices[-1] < short_avg:
                return 1
    elif rule == "double-7s":
        long_avg = average(prices, 200)
        if long_avg is not None and prices[-1] > long_avg and prices[-1] <= min(prices[-7:]):
            return 1
    elif rule == "pre-holiday":
        if pre_holiday(holidays.next_trading_day(here.day)):
            return 1
    elif rule == "opex-week":
        if opex_week(holidays.next_trading_day(here.day)) and not opex_week(here.day):
            return 1
    return 0


def _leave(rule, way, prices, here, held, places, entered: date) -> bool:
    if rule in ("rsi2-dip", "fear-spike"):
        short_avg = average(prices, 5)
        return held >= MAX_HOLD or (short_avg is not None and prices[-1] > short_avg)
    if rule == "breakout-20":
        before = prices[-11:-1]
        return prices[-1] < min(before) if way > 0 else prices[-1] > max(before)
    if rule == "turn-of-month":
        return places.get(here.day, (9, 9))[0] == 2  # the third trading day of the next
    if rule == "double-7s":
        return prices[-1] >= max(prices[-7:])
    if rule == "pre-holiday":
        return held >= 1  # the last trading day before the holiday, held to its 3:55 PM
    if rule == "opex-week":
        ends = opex_week(holidays.next_trading_day(entered))
        return ends is None or here.day >= ends
    return True


# --- against chance ---


def chance(series: list[Day], held: int, way: int) -> float | None:
    """The average move, `way`'s way, of every hold of `held` days in the series, from one
    3:55 PM to another: what holding that long would have made without any rule."""
    moves = [series[j + held].decide / series[j].decide - 1 for j in range(len(series) - held)]
    return way * statistics.fmean(moves) if moves else None


def as_option(t: Trade, vix: dict[date, float], spread: float, scale: float = 1.0) -> float | None:
    """The trade made with the at-the-money option about a month out, dollars a contract,
    after costs: priced at VIX's close the day before buying and the day before selling,
    times `scale` (what `calibration` finds month-out options really priced at, once it's
    measured long enough; until then 1)."""
    from spy0dte.options import black_scholes

    vol_in = _vix_before(vix, t.entered, 1)
    vol_out = _vix_before(vix, t.left, 1)
    if not vol_in or not vol_out:
        return None
    right = "C" if t.way > 0 else "P"
    strike = round(t.entry)
    days_held = (t.left - t.entered).days
    bought = black_scholes(t.entry, strike, MONTH_OUT / 365, scale * vol_in[0] / 100, right)
    left = max(MONTH_OUT - days_held, 0) / 365
    sold = black_scholes(t.exit, strike, left, scale * vol_out[0] / 100, right)
    return 100 * (sold - bought) - 100 * spread - FEES


def measured_spread(data_dir: Path) -> float | None:
    """The middle bid-ask spread, dollars a share, of the recorded options 20 to 40 days
    out within $2 of SPY, from the latest few days of data/swing/ (None before any)."""
    from spy0dte.models import parse_option_symbol

    spreads = []
    folder = data_dir / "swing"
    for path in sorted(folder.glob("*.csv"))[-5:] if folder.exists() else []:
        day = date.fromisoformat(path.stem)
        with path.open() as f:
            rows = list(csv.DictReader(f))
        for r in rows:
            parsed = parse_option_symbol(r["symbol"])
            if not parsed or not r.get("bid") or not r.get("ask") or not r.get("delta"):
                continue
            expiry, _, _ = parsed
            near_money = abs(abs(float(r["delta"])) - 0.5) < 0.1
            if 20 <= (expiry - day).days <= 40 and near_money:
                spreads.append(float(r["ask"]) - float(r["bid"]))
    return statistics.median(spreads) if spreads else None


def calibration(data_dir: Path, vix: dict | None = None) -> dict:
    """What the estimate's VIX stands for, measured: on each recorded day, the month-out
    options' own implied volatility near the money (the median of those 20 to 40 days out
    with a delta within 0.1 of a half, at 3:55 PM) against VIX's close the day before. The
    middle ratio becomes the estimate's `scale` only once `MIN_CALIBRATION` days stand
    behind it; before, it's shown and the estimate prices at VIX itself."""
    from spy0dte.models import parse_option_symbol

    vix = load_vix(data_dir) if vix is None else vix
    by_day: dict[str, float] = {}
    folder = data_dir / "swing"
    for path in sorted(folder.glob("*.csv")) if folder.exists() else []:
        try:
            day = date.fromisoformat(path.stem)
        except ValueError:
            continue
        before = _vix_before(vix, day, 1)
        if not before:
            continue
        vols = []
        for symbol, row in snapshot(data_dir, day).items():
            parsed = parse_option_symbol(symbol)
            try:
                vol, delta = float(row["iv"]), abs(float(row["delta"]))
            except (KeyError, TypeError, ValueError):
                continue
            if parsed and 20 <= (parsed[0] - day).days <= 40 and abs(delta - 0.5) < 0.1 and vol > 0:
                vols.append(vol)
        if vols:
            by_day[str(day)] = round(statistics.median(vols) / (before[0] / 100), 4)
    ratios = list(by_day.values())
    ratio = round(statistics.median(ratios), 4) if ratios else None
    used = ratio is not None and len(ratios) >= MIN_CALIBRATION
    return {
        "days": len(ratios),
        "needed": MIN_CALIBRATION,
        "ratio": ratio,  # month-out implied volatility near the money, against VIX
        "used": used,
        "scale": ratio if used else 1.0,
        "by_day": by_day,
    }


# --- the swing desk: every rule's forward record, at real option prices ---


def _latest(path: Path, by: datetime) -> dict[str, dict]:
    """A file's quotes as they stood at `by` (each symbol's latest row then)."""
    latest: dict[str, tuple[datetime, dict]] = {}
    if not path.exists():
        return {}
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            try:
                ts = datetime.fromisoformat(row["ts"])
            except (KeyError, ValueError):
                continue
            if ts <= by and (row["symbol"] not in latest or ts >= latest[row["symbol"]][0]):
                latest[row["symbol"]] = (ts, row)
    return {symbol: row for symbol, (_, row) in latest.items()}


def snapshot(data_dir: Path, day: date, held: bool = False) -> dict[str, dict]:
    """The recorded longer-dated options of `day` as they stood at 3:55 PM (the latest
    snapshot then): symbol to its row. With `held`, the quotes the desk kept of the options
    it holds (`keep_held`) are added for those the recorder no longer kept, only to sell
    by: never to buy from, nor in the calibration."""
    by = datetime.combine(day, datetime.min.time(), ET) + QUOTE_BY
    found = _latest(data_dir / "swing" / f"{day}.csv", by)
    if held:
        kept = _latest(data_dir / HELD_FOLDER / f"{day}.csv", by)
        found |= {symbol: row for symbol, row in kept.items() if symbol not in found}
    return found


def held_check(data_dir: Path, day: date) -> str:
    """The desk's own 3:55 PM quotes set against the recorder's, on the options both kept
    that day, in a sentence ("" when none were)."""
    by = datetime.combine(day, datetime.min.time(), ET) + QUOTE_BY
    kept = _latest(data_dir / HELD_FOLDER / f"{day}.csv", by)
    recorded = _latest(data_dir / "swing" / f"{day}.csv", by)
    gaps = []
    for symbol in kept.keys() & recorded.keys():
        for side in ("bid", "ask"):
            a, b = _price(kept[symbol], side), _price(recorded[symbol], side)
            if a and b:
                gaps.append(abs(a - b))
    if not gaps:
        return ""
    n = len(gaps) // 2
    return (f"Its own 3:55 PM quotes against the recorder's: {n} option{'' if n == 1 else 's'} "
            f"in both, at most ${max(gaps):.2f} apart.")  # fmt: skip


# --- the options the desk holds, priced at 3:55 PM whether the recorder keeps them or not ---


def decide_at(day: date) -> datetime:
    """When the rules decide on `day`: 3:55 PM, or 12:55 on a half day."""
    closes = history.EARLY_CLOSE if history.early_close(day) else history.CLOSE
    return datetime.combine(day, closes, ET) - DECIDE_BEFORE


def held_symbols(data_dir: Path) -> list[str]:
    """The options the swing desk holds, as last kept."""
    found = load_forward(data_dir) or {}
    return sorted({s for b in found.get("open", []) if (s := b.get("bought", {}).get("symbol"))})


def _tastytrade(symbol: str) -> str:
    """SPY261218C00740000 as tastytrade names it, "SPY   261218C00740000"."""
    root = symbol[: len(symbol) - 15]
    return f"{root:<6}{symbol[-15:]}"


async def _quotes(symbols: list[str]) -> dict[str, tuple[float | None, float | None]]:
    """Each option's bid and ask from tastytrade's quotes (read only: it never sends an
    order)."""
    from tastytrade import Session
    from tastytrade.market_data import get_market_data_by_type

    if not (os.environ.get("TT_SECRET") and os.environ.get("TT_REFRESH")):
        from spy0dte.recorder import load_env

        load_env(Path(".env"))

    def number(value) -> float | None:
        try:
            found = float(value)
        except (TypeError, ValueError):
            return None
        return found if found == found else None

    found = {}
    async with Session() as session:
        data = await get_market_data_by_type(session, options=[_tastytrade(s) for s in symbols])
        for m in data:
            found[m.symbol.replace(" ", "")] = (number(m.bid), number(m.ask))
    return found


def keep_held(
    data_dir: Path, now: datetime | None = None, quotes=None, log=print, clock=None
) -> int:
    """At the rules' minute (`decide_at`), the bid and ask of every option the swing desk
    holds, added to data/swing/held/DAY.csv, stamped when they came (`clock`, or `now`) and
    not kept if that's after the 3:55 PM prices (`QUOTE_BY`). `quotes(symbols)` gives
    {symbol: (bid, ask)}. Returns how many were kept."""
    import asyncio

    if clock is None:
        clock = (lambda: now) if now is not None else (lambda: datetime.now(ET))
    symbols = held_symbols(data_dir)
    if not symbols:
        return 0
    found = asyncio.run(_quotes(symbols)) if quotes is None else quotes(symbols)
    at = clock()  # stamped once the quotes are in: never earlier than they could have been
    day = at.astimezone(ET).date()
    if at > datetime.combine(day, datetime.min.time(), ET) + QUOTE_BY:
        log(f"Swing desk: the held options' quotes came at {at.astimezone(ET):%H:%M:%S}, too "
            "late for the 3:55 PM prices: not kept.")  # fmt: skip
        return 0
    rows = [[at.astimezone(UTC).isoformat(), s, *found[s]] for s in symbols if s in found]
    if not rows:
        log(f"Swing desk: no quotes for the {len(symbols)} options it holds.")
        return 0
    path = data_dir / HELD_FOLDER / f"{day}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = not path.exists()
    with open(path, "a", newline="") as f:
        writer = csv.writer(f)
        if fresh:
            writer.writerow(["ts", "symbol", "bid", "ask"])
        writer.writerows(["" if v is None else v for v in row] for row in rows)
    log(f"Swing desk: {len(rows)} of {len(symbols)} held options priced at "
        f"{at.astimezone(ET):%H:%M:%S}.")  # fmt: skip
    return len(rows)


def held_when_due(data_dir: Path, now=None, sleep=None, quotes=None, log=print) -> int:
    """The service's call, a few minutes before the rules' minute: wait for it, then keep the
    held options' quotes. Too late (past the minute the desk prices at) keeps nothing."""
    import time as clock

    now = now or (lambda: datetime.now(ET))
    sleep = sleep or clock.sleep
    at = decide_at(now().date()) + timedelta(seconds=2)
    if now().date() < HELD_FROM or now() > at + timedelta(seconds=50):
        return 0
    if now() < at:
        sleep((at - now()).total_seconds())
    return keep_held(data_dir, quotes=quotes, log=log, clock=now)


def _price(row: dict | None, side: str) -> float | None:
    try:
        value = float(row[side]) if row else None
    except (KeyError, TypeError, ValueError):
        return None
    return value if value and value > 0 else None


def month_out(book: dict[str, dict], day: date, spot: float, right: str = "C") -> str | None:
    """The option to buy, a call (or a put, to sell SPY short): of the expiries recorded at
    least `MONTH_AT_LEAST` days out, the one nearest `MONTH_OUT`; its strike nearest SPY,
    with a bid and an ask."""
    from spy0dte.models import parse_option_symbol

    found = {}
    for symbol, row in book.items():
        parsed = parse_option_symbol(symbol)
        if parsed and parsed[1] == right and _price(row, "bid") and _price(row, "ask"):
            found[symbol] = parsed
    expiries = {e for e, _, _ in found.values() if (e - day).days >= MONTH_AT_LEAST}
    if not expiries:
        return None
    expiry = min(expiries, key=lambda e: (abs((e - day).days - MONTH_OUT), e))
    near = [(abs(k - spot), s) for s, (e, _, k) in found.items() if e == expiry]
    return min(near)[1]


def since(rule: str) -> date:
    """When `rule`'s forward record begins: the desk's first day, or, for a rule added later,
    the first session after it was fixed."""
    return max(FORWARD_SINCE, ADDED.get(rule, FORWARD_SINCE))


def _booked(data_dir: Path, t: Trade, done: bool, series: list[Day], index: dict) -> dict:
    """One of a rule's trades at the recorded prices: its month-out option bought at the ask
    at 3:55 PM the day the rule bought, and sold at the bid the day it let go, or a week
    before the option expires (`SELL_BY`) if that comes first. One not yet sold is valued at
    the latest day's bid."""
    from spy0dte.models import parse_option_symbol

    bought_at = snapshot(data_dir, t.entered)
    symbol = month_out(bought_at, t.entered, t.entry, "C" if t.way > 0 else "P")
    ask = _price(bought_at.get(symbol), "ask") if symbol else None
    start, out = index[t.entered], index[t.left]
    early = False
    if symbol:
        expiry = parse_option_symbol(symbol)[0]
        for k in range(start + 1, out + 1):
            if (expiry - series[k].day).days <= SELL_BY:
                early, out = k < out or not done, k
                break
    left = series[out]
    bid = _price(snapshot(data_dir, left.day, held=True).get(symbol), "bid") if symbol else None
    return {
        "rule": t.rule,
        "open": not (done or early),
        "held": out - start,  # trading days
        "bought": {"day": str(t.entered), "spy": round(t.entry, 2), "symbol": symbol, "ask": ask},
        "sold": {"day": str(left.day), "spy": round(left.decide, 2), "bid": bid, "early": early},
        "spy_move": round(100 * t.way * (left.decide / t.entry - 1), 3),  # percent, its way
        "pnl": None if ask is None or bid is None else round(100 * (bid - ask) - FEES, 2),
    }


def forward(
    data_dir: Path, rule: str, series: list[Day] | None = None, vix: dict | None = None
) -> dict:
    """`rule`'s forward record: its trades since `since`, each booked at real option prices."""
    series = days(data_dir) if series is None else series
    vix = load_vix(data_dir) if vix is None else vix
    still: list[Trade] = []
    found = trades(series, rule, vix, still_open=still)
    index = {d.day: i for i, d in enumerate(series)}
    begins = since(rule)
    booked = [_booked(data_dir, t, done, series, index)
              for t, done in [*((t, True) for t in found), *((t, False) for t in still)]
              if t.entered >= begins]  # fmt: skip
    closed = [b for b in booked if not b["open"] and b["pnl"] is not None]
    return {
        "rule": rule,
        "source": RULES[rule],
        "since": str(begins),
        "through": str(series[-1].day) if series else None,
        "trades": booked,
        "closed": len(closed),
        "unpriced": sum(1 for b in booked if not b["open"] and b["pnl"] is None),
        "pnl": round(sum(b["pnl"] for b in closed), 2),
        "open": next((b for b in booked if b["open"]), None),
    }


def desk(data_dir: Path) -> dict:
    """Every rule's forward record together: the swing desk."""
    series = days(data_dir)
    vix = load_vix(data_dir)
    records = [forward(data_dir, rule, series, vix) for rule in RULES]
    closed = [b for r in records for b in r["trades"] if not b["open"] and b["pnl"] is not None]
    return {
        "made": datetime.now(ET).isoformat(),
        "since": str(FORWARD_SINCE),
        "through": str(series[-1].day) if series else None,
        "rules": records,
        "closed": len(closed),
        "won": sum(b["pnl"] > 0 for b in closed),
        "pnl": round(sum(b["pnl"] for b in closed), 2),
        "open": [b for r in records for b in r["trades"] if b["open"]],
        "unpriced": sum(r["unpriced"] for r in records),
    }


def forward_line(record: dict) -> str:
    """A rule's forward record in a sentence."""
    n, open_ = record["closed"], record["open"]
    held = ""
    if open_:
        worth = "" if open_["pnl"] is None else f", {_signed(open_['pnl'])} so far"
        held = f" One is open: bought {open_['bought']['day']}{worth}."
    if not n:
        return (
            f"{record['rule']}'s forward record since {record['since']}: no trade closed yet.{held}"
        )
    return (f"{record['rule']}'s forward record since {record['since']}: {n} trade"
            f"{'' if n == 1 else 's'} closed, {_signed(record['pnl'])} at real option prices "
            f"after costs.{held}")  # fmt: skip


def desk_line(found: dict) -> str:
    """The swing desk in a sentence."""
    n, opened = found["closed"], found["open"]
    held = ""
    if opened:
        held = f" {len(opened)} open ({', '.join(sorted({b['rule'] for b in opened}))})."
    if not n:
        return f"The swing desk since {found['since']}: no trade closed yet.{held}"
    return (f"The swing desk since {found['since']}: {n} trade{'' if n == 1 else 's'} closed, "
            f"{_signed(found['pnl'])} at real option prices after costs.{held}")  # fmt: skip


def _signed(x: float) -> str:
    return f"{'−' if x < 0 else '+'}${abs(x):,.2f}"


def update_forward(data_dir: Path, log=print) -> dict:
    found = desk(data_dir)
    path = data_dir / FORWARD_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(found, indent=1))
    log(desk_line(found))
    return found


def load_forward(data_dir: Path) -> dict | None:
    """The swing desk as last kept (None before it, or for the one-rule file of before)."""
    path = data_dir / FORWARD_FILE
    try:
        found = json.loads(path.read_text()) if path.exists() else None
    except ValueError:
        return None
    return found if isinstance(found, dict) and "rules" in found else None


# --- judged ---


def judged(
    rule: str, found: list[Trade], series: list[Day], vix: dict, spread: float, scale: float = 1.0
) -> dict:
    from spy0dte.report_card import CONFIDENCE, low_end

    moves = [t.move for t in found]
    edges = [t.move - chance(series, t.held, t.way) for t in found]
    low = low_end(edges, 1 - (1 - CONFIDENCE) / JUDGED)
    years: dict[str, list[float]] = {}
    for t, e in zip(found, edges, strict=True):
        years.setdefault(str(t.entered.year), []).append(e)
    options = [o for t in found if (o := as_option(t, vix, spread, scale)) is not None]
    by_chance = []
    for t in found:  # the same option trade, on every hold of the same length the same way
        j_moves = []
        for j in range(0, len(series) - t.held, 5):  # every fifth start: plenty, and quick
            fake = Trade(rule, t.way, series[j].day, series[j + t.held].day, t.held,
                         series[j].decide, series[j + t.held].decide)  # fmt: skip
            if (o := as_option(fake, vix, spread, scale)) is not None:
                j_moves.append(o)
        if j_moves and (mine := as_option(t, vix, spread, scale)) is not None:
            by_chance.append(mine - statistics.fmean(j_moves))
    option_low = low_end(by_chance, 1 - (1 - CONFIDENCE) / JUDGED)
    span = (series[-1].day - series[0].day).days / 365.25 if series else 0
    return {
        "rule": rule,
        "source": RULES[rule],
        "trades": len(found),
        "per_year": round(len(found) / span, 1) if span else None,
        "bought": round(sum(t.way > 0 for t in found) / len(found), 2) if found else None,
        "held": round(statistics.fmean(t.held for t in found), 1) if found else None,
        "won": round(sum(m > 0 for m in moves) / len(moves), 2) if moves else None,
        "move": round(100 * statistics.fmean(moves), 3) if moves else None,  # percent
        "edge": round(100 * statistics.fmean(edges), 3) if edges else None,  # percent, vs chance
        "edge_low": None if low is None else round(100 * low, 3),
        "years": {y: round(100 * statistics.fmean(v), 3) for y, v in sorted(years.items())},
        "informed": len(found) >= MIN_TRADES and low is not None and low > 0,
        "option": {
            "trades": len(options),
            "per_trade": round(statistics.fmean(options), 2) if options else None,
            "edge": round(statistics.fmean(by_chance), 2) if by_chance else None,
            "edge_low": None if option_low is None else round(option_low, 2),
            # beyond chance by more than luck, as an option, on enough trades: an estimate's
            "informed": len(by_chance) >= MIN_TRADES and option_low is not None and option_low > 0,
        },
    }


def summary(data_dir: Path) -> dict:
    """Every rule judged over the minute history, for the report and the app."""
    series = days(data_dir)
    vix = load_vix(data_dir)
    spread = measured_spread(data_dir)
    used = spread if spread is not None else SPREAD_IF_UNMEASURED
    checked = calibration(data_dir, vix)
    rules = [judged(r, trades(series, r, vix), series, vix, used, checked["scale"]) for r in RULES]
    held_all = series[-1].decide / series[0].decide - 1 if len(series) > 1 else None
    return {
        "made": datetime.now(ET).isoformat(),
        "days": len(series),
        "first": str(series[0].day) if series else None,
        "last": str(series[-1].day) if series else None,
        "vix_days": len(vix),
        "spread": None if spread is None else round(spread, 3),
        "spread_used": used,
        "fees": FEES,
        "tried": TRIED,
        "judged": JUDGED,
        "held_all": None if held_all is None else round(100 * held_all, 1),  # SPY, percent
        "calibration": checked,
        "rules": rules,
    }


def update(data_dir: Path, log=print) -> dict:
    found = summary(data_dir)
    path = data_dir / SWING_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(found, indent=1))
    log(headline(found))
    return found


def load(data_dir: Path) -> dict | None:
    path = data_dir / SWING_FILE
    try:
        return json.loads(path.read_text()) if path.exists() else None
    except ValueError:
        return None


def headline(found: dict) -> str:
    informed = [r["rule"] for r in found["rules"] if r["informed"]]
    if not found["days"]:
        return "Swing rules: no minute history yet."
    if informed:
        said = (f"Swing rules over {found['days']} days: {', '.join(informed)} called SPY's "
                "direction better than chance, by more than luck explains.")  # fmt: skip
    else:
        said = (f"Swing rules over {found['days']} days: none called SPY's direction better "
                "than chance by more than luck explains.")  # fmt: skip
    as_options = [r["rule"] for r in found["rules"] if r["option"].get("informed")]
    if as_options:
        priced = "real volatility" if found.get("calibration", {}).get("used") else "VIX"
        said += (f" As month-out options (an estimate, priced at {priced}), "
                 f"{', '.join(as_options)} came out ahead of chance by more than "
                 "luck.")  # fmt: skip
    return said


def main() -> None:
    parser = argparse.ArgumentParser(description="Do swing rules have an edge on SPY's moves?")
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--fetch", action="store_true", help="first save Cboe's VIX history")
    older = "first save SPY's days from 2016 from Alpaca (with your keys)"
    parser.add_argument("--fetch-older", action="store_true", help=older)
    parser.add_argument("--held", action="store_true", help="the service's 3:55 PM quotes of "
                        "the options the desk holds")  # fmt: skip
    args = parser.parse_args()
    if args.held:
        held_when_due(args.data, log=lambda m: print(m, flush=True))
        return
    if args.fetch:
        fetch_vix(args.data)
    if args.fetch_older:
        fetch_older(args.data)
    found = update(args.data, log=lambda _: None)
    span = f"{found['days']} days, {found['first']} to {found['last']}"
    print(f"SPY's minute history: {span} (SPY {found['held_all']:+.1f}% over them); VIX for "
          f"{found['vix_days']:,} days.")  # fmt: skip
    measured = (
        "measured on the recorded month-out options" if found["spread"] is not None else "assumed"
    )
    print(f"Option costs: a ${found['spread_used']:.2f} spread a share ({measured}), plus "
          f"${found['fees']:.2f} fees a round trip.")  # fmt: skip
    c = found["calibration"]
    if c["ratio"] is None:
        print("Option prices: not yet measured against the recorded month-out options.\n")
    else:
        how = "used" if c["used"] else f"used once {c['needed']} days stand behind it"
        print(f"Option prices: month-out options near the money were priced at {c['ratio']:.2f}x "
              f"VIX's volatility over {c['days']} recorded day{'' if c['days'] == 1 else 's'} "
              f"({how}).\n")  # fmt: skip
    for r in found["rules"]:
        print(f"{r['rule']}: {r['source']}")
        if not r["trades"]:
            print("   no trades\n")
            continue
        o = r["option"]
        print(f"   {r['trades']} trades ({r['per_year']} a year, {r['bought']:.0%} bought), held "
              f"{r['held']} days, {r['won']:.0%} went the trade's way")  # fmt: skip
        print(f"   SPY's move the trade's way: {r['move']:+.3f}% a trade; against holding as long "
              f"at random: {r['edge']:+.3f}% (cautious end {r['edge_low']:+.3f}%)")  # fmt: skip
        print(
            "   by year (against chance):",
            ", ".join(f"{y} {v:+.2f}%" for y, v in r["years"].items()),
        )
        if o["per_trade"] is not None:
            print(f"   as a month-out option: ${o['per_trade']:+,.2f} a contract after costs; "
                  f"against the same at random: ${o['edge']:+,.2f} (cautious end "
                  f"${o['edge_low']:+,.2f})")  # fmt: skip
        print(f"   {'MORE than luck explains' if r['informed'] else 'within luck'}\n")
    print(headline(found))
    print(desk_line(update_forward(args.data, log=lambda _: None)))
    print("It only measures; no trade changes.")


if __name__ == "__main__":
    main()
