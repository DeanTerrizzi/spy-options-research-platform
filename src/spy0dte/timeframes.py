"""SPY on every timeframe, from 1-minute candles to yearly ones: its trend, what its last bar
did, and how often the next bar went up after the same before (2026-11-23, the owner: "research
on every single time frame ... patterns that we can flag and help our strategies or information").

Information only: nothing trades on it, and a rate here is how it went before, never a forecast.
Whether any pattern tells anything is the multi-timeframe research's question, judged its way.

Each timeframe's bars, oldest first, and what each bar shows from itself and the bars before only
(`flags_of`): its trend (the close against its 20- and 50-bar averages), an inside or outside bar,
NR7 (its range the narrowest of the last 7), three or more closes in a row up or down, a close at
the highest or lowest of the last 20, and RSI(14) at 70 or over, 30 or under.

The rates (`rates`, the evening step "describe every timeframe's patterns", kept a week in
`FILE`): after each kind of bar, how often the next bar closed higher and by how much on average.
- 1 minute to 1 hour, and days: SPY's minutes since 2016 (Alpaca's), regular hours. Intraday bars
  start at 9:30 each session, and an intraday bar's next is the next one in the same session.
- Weeks, months and years: the S&P 500's daily closes since 1975 (Cboe's), a bar's open, high and
  low being those of its closes. Those are years of closes where SPY's candles are a decade.

The state at a moment (`state`, the app's "Every timeframe" card): each timeframe's last finished
bar, and where the bar still forming is against it, from the same sources plus the bot's own
recording and minutes for the days the files don't reach yet.

    uv run python -m spy0dte.timeframes            # the rates again, now
"""

from __future__ import annotations

import argparse
import json
import math
from datetime import date, datetime, time, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from spy0dte import history
from spy0dte.models import ET

FILE = Path("research") / "timeframes.json"
DAYS_FILE = Path("research") / "timeframes-days.csv"  # SPY's sessions since 2016, kept with it
REFRESH_DAYS = 7
SHORT, LONG = 20, 50  # the trend's averages, in bars
EXTREME_OF = 20  # a close at the highest (lowest) of this many bars
NARROW_OF = 7  # NR7
STREAK = 3
RSI_BARS, RSI_HIGH, RSI_LOW = 14, 70.0, 30.0
INTRADAY = {"1m": 1, "5m": 5, "15m": 15, "1h": 60}  # minutes a bar
FRAMES = {"1m": "1 min", "5m": "5 min", "15m": "15 min", "1h": "1 hour",
          "day": "Day", "week": "Week", "month": "Month", "year": "Year"}  # fmt: skip
LONG_FRAMES = ("week", "month", "year")
FLAGS = {  # what each flag says, for the card and the rates
    "inside": "Inside bar: within the bar before's high and low",
    "outside": "Outside bar: above the bar before's high and below its low",
    "nr7": "NR7: the narrowest range of the last 7 bars",
    "up_streak": f"{STREAK} or more closes in a row, each higher",
    "down_streak": f"{STREAK} or more closes in a row, each lower",
    "high_20": f"Closed at the highest close of the last {EXTREME_OF} bars",
    "low_20": f"Closed at the lowest close of the last {EXTREME_OF} bars",
    "rsi_high": f"RSI({RSI_BARS}) at {RSI_HIGH:.0f} or over",
    "rsi_low": f"RSI({RSI_BARS}) at {RSI_LOW:.0f} or under",
    "trend_up": f"Up trend: above its {SHORT}-bar average, which is above its {LONG}-bar one",
    "trend_down": f"Down trend: below its {SHORT}-bar average, which is below its {LONG}-bar one",
}
SESSION_OPEN, SESSION_CLOSE = time(9, 30), time(16, 0)


# --- what each bar shows, from itself and the bars before ---


def _sma(x: np.ndarray, n: int) -> np.ndarray:
    return pd.Series(x).rolling(n, min_periods=n).mean().to_numpy()


def rsi(close: np.ndarray, n: int = RSI_BARS) -> np.ndarray:
    """Wilder's RSI: average gains against average losses, smoothed by 1/n."""
    change = np.diff(close, prepend=np.nan)
    first = np.isnan(change)  # the first close has no change: n changes make the first value
    gain = pd.Series(np.where(first, np.nan, np.where(change > 0, change, 0.0)))
    loss = pd.Series(np.where(first, np.nan, np.where(change < 0, -change, 0.0)))
    avg_gain = gain.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    avg_loss = loss.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    with np.errstate(divide="ignore", invalid="ignore"):
        out = 100 - 100 / (1 + avg_gain / avg_loss)
    out = out.to_numpy(copy=True)
    out[np.isnan(change)] = np.nan
    return np.where((avg_loss.to_numpy() == 0) & (avg_gain.to_numpy() > 0), 100.0, out)


def streaks(close: np.ndarray) -> np.ndarray:
    """Closes in a row in one direction: +3 for three higher closes, -2 for two lower."""
    out = np.zeros(len(close), dtype=int)
    for i in range(1, len(close)):
        if close[i] > close[i - 1]:
            out[i] = out[i - 1] + 1 if out[i - 1] > 0 else 1
        elif close[i] < close[i - 1]:
            out[i] = out[i - 1] - 1 if out[i - 1] < 0 else -1
    return out


def flags_of(o: np.ndarray, h: np.ndarray, low: np.ndarray, c: np.ndarray) -> dict[str, np.ndarray]:
    """Each flag, bar by bar (False where there aren't enough bars before)."""
    prev_h = np.concatenate([[np.nan], h[:-1]])
    prev_l = np.concatenate([[np.nan], low[:-1]])
    rng = h - low
    narrowest = pd.Series(rng).rolling(NARROW_OF, min_periods=NARROW_OF).min().to_numpy()
    top = pd.Series(c).rolling(EXTREME_OF, min_periods=EXTREME_OF).max().to_numpy()
    bottom = pd.Series(c).rolling(EXTREME_OF, min_periods=EXTREME_OF).min().to_numpy()
    short, long_ = _sma(c, SHORT), _sma(c, LONG)
    r, s = rsi(c), streaks(c)
    with np.errstate(invalid="ignore"):
        return {
            "inside": (h <= prev_h) & (low >= prev_l),
            "outside": (h > prev_h) & (low < prev_l),
            "nr7": (rng <= narrowest) & (rng > 0) & ~np.isnan(narrowest),
            "up_streak": s >= STREAK,
            "down_streak": s <= -STREAK,
            "high_20": c >= top,
            "low_20": c <= bottom,
            "rsi_high": r >= RSI_HIGH,
            "rsi_low": r <= RSI_LOW,
            "trend_up": (c > short) & (short > long_),
            "trend_down": (c < short) & (short < long_),
        }


def _next_change(c: np.ndarray, group: np.ndarray | None = None) -> np.ndarray:
    """The next bar's close against this one's, in percent (nan for a group's last bar)."""
    out = np.full(len(c), np.nan)
    out[:-1] = (c[1:] / c[:-1] - 1) * 100
    if group is not None:
        out[:-1][group[1:] != group[:-1]] = np.nan
    return out


def describe(flags: dict[str, np.ndarray], change: np.ndarray) -> dict:
    """How often the next bar closed higher, and by how much, after every bar and each flag."""
    seen = ~np.isnan(change)

    def rate(mask: np.ndarray) -> dict:
        m = mask & seen
        n = int(m.sum())
        if not n:
            return {"n": 0}
        x = change[m]
        return {"n": n, "up": round(float((x > 0).mean()), 4), "avg": round(float(x.mean()), 4)}

    return {"all": rate(np.ones(len(change), dtype=bool)),
            "flags": {k: rate(v) for k, v in flags.items()}}  # fmt: skip


# --- bars ---


def _session_minutes(path: Path) -> pd.DataFrame | None:
    m = pd.read_csv(path, usecols=["start", "open", "high", "low", "close"])
    t = pd.to_datetime(m.pop("start"), utc=True).dt.tz_convert(ET)
    clock = (t.dt.hour * 60 + t.dt.minute).to_numpy()
    keep = (clock >= 570) & (clock < 960)
    if keep.sum() < 200:  # a half day has 210
        return None
    m = m[keep].reset_index(drop=True)
    m["minute"] = clock[keep] - 570
    return m


def intraday_bars(minutes: pd.DataFrame, size: int) -> pd.DataFrame:
    """One session's minutes as bars of `size` minutes from 9:30 (the last may be shorter)."""
    k = minutes["minute"] // size
    g = minutes.groupby(k, sort=True)
    out = pd.DataFrame({"open": g.open.first(), "high": g.high.max(), "low": g.low.min(),
                        "close": g.close.last()})  # fmt: skip
    out["start"] = out.index * size
    return out.reset_index(drop=True)


PERIOD_KEY = {
    "week": lambda d: tuple(d.isocalendar()[:2]),
    "month": lambda d: (d.year, d.month),
    "year": lambda d: d.year,
}


def period_bars(days: list[date], close: np.ndarray, frame: str) -> pd.DataFrame:
    """Daily closes as weekly, monthly or yearly bars (open, high and low of the closes)."""
    key = PERIOD_KEY[frame]
    df = pd.DataFrame({"key": [key(d) for d in days], "close": close, "day": days})
    g = df.groupby("key", sort=False)
    return pd.DataFrame({"open": g.close.first(), "high": g.close.max(), "low": g.close.min(),
                         "close": g.close.last(), "first": g.day.first(),
                         "last": g.day.last()}).reset_index(drop=True)  # fmt: skip


def _minute_files(data_dir: Path) -> list[Path]:
    fresh = data_dir / history.HISTORY_DIR / "fresh" / history.HISTORY_DIR / history.ALPACA / "SPY"
    recent = data_dir / history.HISTORY_DIR / history.ALPACA / "SPY"
    by_day = {p.stem: p for p in sorted(fresh.glob("*.csv"))} | {
        p.stem: p for p in sorted(recent.glob("*.csv"))
    }
    return [by_day[k] for k in sorted(by_day)]


def spx_closes(data_dir: Path) -> tuple[list[date], np.ndarray]:
    """The S&P 500's daily closes since 1975 (Cboe's file)."""
    from spy0dte.swing_ideas import _cboe

    spx = _cboe(data_dir, "SPX")
    days = sorted(spx)
    return days, np.array([spx[d][1] for d in days])


# --- the rates, kept a week ---


def rates(data_dir: Path, log=print) -> dict:
    """How the next bar went after each flag, on every timeframe, from the whole history."""
    frames: dict[str, list[pd.DataFrame]] = {k: [] for k in INTRADAY}
    sessions = []
    for path in _minute_files(data_dir):
        m = _session_minutes(path)
        if m is None:
            continue
        day = path.stem
        sessions.append({"day": day, "open": m.open.iloc[0], "high": m.high.max(),
                         "low": m.low.min(), "close": m.close.iloc[-1]})  # fmt: skip
        for key, size in INTRADAY.items():
            bars = intraday_bars(m, size)
            bars["day"] = day
            frames[key].append(bars)
    out: dict = {"made": datetime.now(ET).isoformat(timespec="seconds"), "frames": {}}
    for key in INTRADAY:
        bars = pd.concat(frames[key], ignore_index=True)
        o, h, low, c = (bars[k].to_numpy() for k in ("open", "high", "low", "close"))
        group = pd.factorize(bars["day"])[0]
        out["frames"][key] = describe(flags_of(o, h, low, c), _next_change(c, group)) | {
            "from": sessions[0]["day"],
            "to": sessions[-1]["day"],
            "source": "SPY's minutes",
        }
        log(f"  {FRAMES[key]}: {len(bars):,} bars")
    days = pd.DataFrame(sessions)
    path = data_dir / DAYS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    days.to_csv(path, index=False)
    o, h, low, c = (days[k].to_numpy() for k in ("open", "high", "low", "close"))
    out["frames"]["day"] = describe(flags_of(o, h, low, c), _next_change(c)) | {
        "from": sessions[0]["day"],
        "to": sessions[-1]["day"],
        "source": "SPY's sessions",
    }
    spx_days, spx = spx_closes(data_dir)
    for key in LONG_FRAMES:
        bars = period_bars(spx_days, spx, key)
        bars = bars.iloc[:-1]  # the last one may be unfinished
        o, h, low, c = (bars[k].to_numpy() for k in ("open", "high", "low", "close"))
        out["frames"][key] = describe(flags_of(o, h, low, c), _next_change(c)) | {
            "from": str(spx_days[0]), "to": str(bars["last"].iloc[-1]),
            "source": "the S&P 500's daily closes, in SPY's terms"}  # fmt: skip
    return out


def update(data_dir: Path, now: datetime | None = None, log=print) -> str:
    """The evening's part: the rates again when a week old (or missing)."""
    now = now or datetime.now(ET)
    path = data_dir / FILE
    if path.exists():
        made = datetime.fromisoformat(json.loads(path.read_text())["made"])
        if now - made < timedelta(days=REFRESH_DAYS):
            return f"the rates from {made:%b %-d} stand (kept a week)"
    found = rates(data_dir, log=lambda s: None)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(found))
    n = found["frames"]["1m"]["all"]["n"]
    return f"every timeframe's patterns described, {n:,} one-minute bars among them"


def load(data_dir: Path) -> dict | None:
    path = data_dir / FILE
    return json.loads(path.read_text()) if path.exists() else None


# --- the state at a moment ---


def _bars_frame(rows: list) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=["open", "high", "low", "close", "day", "start"])


def _recent_minutes(data_dir: Path, day: date, now: datetime, sessions: int) -> list:
    """(day, minutes-from-9:30, open, high, low, close) for `sessions` sessions up to `now`."""
    from spy0dte import holidays
    from spy0dte.app.server import candles_of

    days, d = [], day
    while len(days) < sessions:
        if holidays.is_trading_day(d):
            days.append(d)
        d -= timedelta(days=1)
        if (day - d).days > 40:
            break
    out = []
    for d in reversed(days):
        bars = candles_of(data_dir, d) if d == day else []
        if not bars:
            bars = history.session(history.spy_minutes(data_dir, d)[1])
        for b in bars:
            if b.start >= now:
                break
            local = b.start.astimezone(ET)
            minute = local.hour * 60 + local.minute - 570
            if 0 <= minute < 390:
                out.append((str(d), minute, b.open, b.high, b.low, b.close))
    return out


def _row(frame: str, bars: pd.DataFrame, finished: int, forming: dict | None, kept: dict | None,
         as_of: str, data_dir: Path | None = None) -> dict:  # fmt: skip
    """One timeframe's line: its last finished bar's flags, with how each went before."""
    o, h, low, c = (bars[k].to_numpy()[: finished + 1] for k in ("open", "high", "low", "close"))
    flags = {k: bool(v[-1]) for k, v in flags_of(o, h, low, c).items()}
    rate = (kept or {}).get("frames", {}).get(frame, {})
    shown = [{"flag": k, "says": FLAGS[k], **rate.get("flags", {}).get(k, {})}
             for k, on in flags.items() if on and not k.startswith("trend")]  # fmt: skip
    trend = "up" if flags["trend_up"] else "down" if flags["trend_down"] else "mixed"
    trend_rate = rate.get("flags", {}).get(f"trend_{trend}") if trend != "mixed" else None
    r = rsi(c)[-1]
    return {
        "frame": frame,
        "name": FRAMES[frame],
        "as_of": as_of,
        "close": round(float(c[-1]), 2),
        "trend": trend,
        "trend_rate": trend_rate,
        "flags": shown,
        "streak": int(streaks(c)[-1]),
        "rsi": None if math.isnan(r) else round(float(r), 1),
        "usual": rate.get("all"),
        "forming": forming,
        "rates_from": rate.get("from"),
        "rates_to": rate.get("to"),
        "source": rate.get("source"),
        "next_session": _next_session(data_dir, flags) if frame == "day" else [],
    }


def _next_session(data_dir: Path | None, flags: dict[str, bool]) -> list[dict]:
    """The day-before patterns that passed timeframe_study's check and are on now: how the
    session after such a day ran, explored and checked (docs/TIMEFRAMES.md)."""
    if data_dir is None:
        return []
    from spy0dte import timeframe_study

    path = data_dir / timeframe_study.CHECK_FILE
    if not path.exists():
        return []
    passed = [
        t for t in json.loads(path.read_text())["passed"]
        if (t["question"], t["frame"], t["target"]) == ("before", "day", "size")
    ]  # fmt: skip
    return [{"pattern": t["pattern"], "says": FLAGS[t["pattern"]],
             "way": "bigger" if t["difference"] > 0 else "smaller",
             "explored": t["explored"]["difference"], "checked": t["difference"]}
            for t in passed if flags.get(t["pattern"])]  # fmt: skip


def _forming(last_high: float, last_low: float, price: float | None) -> dict | None:
    if price is None:
        return None
    where = "above" if price > last_high else "below" if price < last_low else "inside"
    return {"price": round(float(price), 2), "where": where}


def state(data_dir: Path, day: date, now: datetime) -> dict:
    """Every timeframe's last finished bar as of `now` (the close, for a day gone by)."""
    close_at = datetime.combine(day, SESSION_CLOSE, tzinfo=ET)
    now = min(now, close_at)
    kept = load(data_dir)
    rows = []
    minutes = _recent_minutes(data_dir, day, now, sessions=12)
    live = bool(minutes) and minutes[-1][0] == str(day) and now < close_at
    price = float(minutes[-1][5]) if minutes else None
    opened = datetime.combine(day, SESSION_OPEN, tzinfo=ET)
    now_minute = (now - opened).total_seconds() / 60
    if minutes:
        m = pd.DataFrame(minutes, columns=["day", "minute", "open", "high", "low", "close"])
        for frame, size in INTRADAY.items():
            parts = []
            for d, g in m.groupby("day", sort=True):
                b = intraday_bars(g, size)
                b["day"] = d
                parts.append(b)
            bars = pd.concat(parts, ignore_index=True)
            # while the session is on, the last bar is still forming until its end has come
            ends = bars["start"].iloc[-1] + size
            forming_now = live and bars["day"].iloc[-1] == str(day) and ends > now_minute
            finished = len(bars) - 2 if forming_now else len(bars) - 1
            if finished < 0:
                continue
            end = int(bars["start"].iloc[finished]) + size
            as_of = (datetime.combine(date.fromisoformat(bars["day"].iloc[finished]), SESSION_OPEN)
                     + timedelta(minutes=min(end, 390))).strftime("%-I:%M %p")  # fmt: skip
            form = _forming(bars["high"].iloc[finished], bars["low"].iloc[finished],
                            price) if forming_now else None  # fmt: skip
            rows.append(_row(frame, bars, finished, form, kept, as_of))
    sessions = _sessions(data_dir, day, now, minutes)
    today_on = live and len(sessions) and sessions["day"].iloc[-1] == str(day)
    finished = len(sessions) - 2 if today_on else len(sessions) - 1
    if finished >= 0:
        form = (_forming(sessions["high"].iloc[finished], sessions["low"].iloc[finished], price)
                if today_on else None)  # fmt: skip
        rows.append(_row("day", sessions, finished, form, kept, sessions["day"].iloc[finished],
                         data_dir))  # fmt: skip
        days, closes = _long_closes(data_dir, sessions)
        from spy0dte import holidays

        for frame in LONG_FRAMES:
            bars = period_bars(days, closes, frame)
            key = PERIOD_KEY[frame]  # a period is over once its last session has closed
            over = not live and key(holidays.next_trading_day(days[-1])) != key(days[-1])
            finished = len(bars) - 1 if over else len(bars) - 2
            if finished < 0:
                continue
            form = None if over else _forming(
                bars["high"].iloc[finished], bars["low"].iloc[finished], price)  # fmt: skip
            rows.append(_row(frame, bars, finished, form, kept, str(bars["last"].iloc[finished])))
    return {"day": str(day), "as_of": now.isoformat(timespec="minutes"), "live": live,
            "price": None if price is None else round(price, 2), "rows": rows,
            "rates_made": (kept or {}).get("made")}  # fmt: skip


def _sessions(data_dir: Path, day: date, now: datetime, minutes: list) -> pd.DataFrame:
    """SPY's sessions to `day` (the day so far while it's on): the kept file, then the days
    after it from the best minutes there are."""
    from spy0dte import holidays

    path = data_dir / DAYS_FILE
    days = pd.read_csv(path) if path.exists() else pd.DataFrame(
        columns=["day", "open", "high", "low", "close"])  # fmt: skip
    days = days[days["day"] < str(day)]
    d = date.fromisoformat(days["day"].iloc[-1]) + timedelta(days=1) if len(days) else day
    extra = []
    while d < day:
        if holidays.is_trading_day(d):
            bars = history.session(history.spy_minutes(data_dir, d)[1])
            if bars:
                extra.append({"day": str(d), "open": bars[0].open,
                              "high": max(b.high for b in bars), "low": min(b.low for b in bars),
                              "close": bars[-1].close})  # fmt: skip
        d += timedelta(days=1)
    today = [x for x in minutes if x[0] == str(day)]
    if today:
        extra.append({"day": str(day), "open": today[0][2], "high": max(x[3] for x in today),
                      "low": min(x[4] for x in today), "close": today[-1][5]})  # fmt: skip
    if extra:
        days = pd.concat([days, pd.DataFrame(extra)], ignore_index=True)
    days = days.reset_index(drop=True)
    days[["open", "high", "low", "close"]] = days[["open", "high", "low", "close"]].astype(float)
    return days


def _long_closes(data_dir: Path, sessions: pd.DataFrame) -> tuple[list[date], np.ndarray]:
    """The S&P 500's closes in SPY's terms (at the ratio of the two on the last day both have),
    carried on by SPY's own for the days after Cboe's file."""
    spx_days, spx = spx_closes(data_dir)
    spy = {
        date.fromisoformat(d): c for d, c in zip(sessions["day"], sessions["close"], strict=True)
    }
    if not spx_days:
        days = sorted(spy)
        return days, np.array([spy[d] for d in days])
    both = [d for d in spx_days if d in spy]
    if not both:
        return spx_days, spx
    ratio = spx[spx_days.index(both[-1])] / spy[both[-1]]
    after = sorted(d for d in spy if d > spx_days[-1])
    return spx_days + after, np.concatenate([spx / ratio, [spy[d] for d in after]])


def main() -> None:
    parser = argparse.ArgumentParser(description="SPY's patterns on every timeframe.")
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    found = rates(args.data)
    path = args.data / FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(found))
    for key, f in found["frames"].items():
        a = f["all"]
        print(f"{FRAMES[key]:>7}: {a['n']:>9,} bars, next up {a['up']:.1%}, avg {a['avg']:+.3f}%")
        for flag, r in f["flags"].items():
            if r.get("n"):
                print(
                    f"         {flag:<12} {r['n']:>9,}  next up {r['up']:.1%}  avg {r['avg']:+.3f}%"
                )


if __name__ == "__main__":
    main()
