"""Before the open: how the market spent the night, and what it seems to feel this morning.

The paper trader builds a briefing as it starts (about 9:20 AM), and `uv run
spy0dte-briefing` builds one any time. It reads:

- SPY after hours (4-8 PM yesterday) and pre-market (from 4 AM), against yesterday's close
- S&P 500 futures (/ES, the front month), which trade nearly around the clock: their move
  since yesterday's 4 PM close is the market's overnight verdict
- VIX and VIX1D now against yesterday's close: fear rising or falling
- the news: the headlines' mood since the close, and today's economic calendar

and combines them into an overnight sentiment score from -1 (bearish) to +1 (bullish). The
briefing is saved in `data/briefings/YYYY-MM-DD.json` with the time it was made, so
backtests and machine learning use it only from that moment, as the live bot did. Building
it also refreshes the daily and 30-minute history files (market.py).

Before that, from 7 AM, the service takes the same reading every 15 minutes (`--early`)
into `data/briefings/early/`, so the app can show the pre-market picture. Those snapshots
are for people only: trading and backtests use the briefing the paper trader makes.

    uv run spy0dte-briefing
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

from spy0dte.headlines import HeadlineStore, LiveHeadlines
from spy0dte.holidays import last_close
from spy0dte.models import ET, Bar
from spy0dte.news import load_events

log = logging.getLogger("spy0dte.overnight")

BRIEFINGS_DIR = "briefings"
EARLY_DIR = "early"  # inside BRIEFINGS_DIR: the pre-market snapshots, for the app
FUTURES_PRODUCT = "ES"
AFTER_HOURS_END = time(20, 0)
MARKET_OPEN = time(9, 30)


@dataclass(slots=True)
class Briefing:
    made_at: datetime
    prev_close: float | None = None  # SPY's close yesterday (or on the last trading day)
    after_hours: float | None = None  # SPY's % change from that close to 8 PM
    premarket: float | None = None  # SPY's % change from that close to its latest price
    spy_last: float | None = None
    futures: float | None = None  # /ES % change since the 4 PM close
    vix: float | None = None
    vix_change: float | None = None  # % vs its previous close
    vix1d: float | None = None
    vix1d_change: float | None = None
    vix9d: float | None = None
    headline_mood: float | None = None
    headline_count: int = 0
    events: list[str] = field(default_factory=list)
    top_headlines: list[str] = field(default_factory=list)
    score: float | None = None  # -1 bearish to +1 bullish

    @property
    def term(self) -> float | None:
        """VIX1D / VIX9D: above ~1.1 the market expects a stressed day, below ~0.85 a calm one."""
        return self.vix1d / self.vix9d if self.vix1d and self.vix9d else None

    @property
    def label(self) -> str:
        if self.score is None:
            return "unknown"
        if self.score >= 0.25:
            return "bullish"
        if self.score <= -0.25:
            return "bearish"
        return "mixed"

    def describe(self) -> str:
        def pct(x: float | None) -> str:
            return f"{x:+.2f}%" if x is not None else "n/a"

        score = f"{self.score:+.2f}" if self.score is not None else "n/a"
        lines = [
            f"Overnight sentiment: {self.label.upper()} ({score})",
            f"  SPY: {pct(self.after_hours)} after hours, {pct(self.premarket)} since "
            f"yesterday's close" + (f" (now {self.spy_last:.2f})" if self.spy_last else ""),
            f"  S&P 500 futures overnight: {pct(self.futures)}",
            f"  VIX {self.vix or 0:.2f} ({pct(self.vix_change)}), "
            f"VIX1D {self.vix1d or 0:.2f} ({pct(self.vix1d_change)}), VIX9D {self.vix9d or 0:.2f}"
            + (f": today {self.term:.2f}x the next nine days" if self.term else ""),
        ]
        mood = f"{self.headline_mood:+.2f}" if self.headline_mood is not None else "n/a"
        lines.append(f"  Headlines since the close: mood {mood} from {self.headline_count}")
        lines += [f"    - {h}" for h in self.top_headlines]
        lines.append(f"  Economic news today: {'; '.join(self.events) or 'nothing major'}")
        return "\n".join(lines)


def _clamp(x: float) -> float:
    return max(-1.0, min(1.0, x))


def sentiment(
    futures: float | None,
    premarket: float | None,
    vix_change: float | None,
    headline_mood: float | None,
) -> float | None:
    """-1 to +1 from what's known: futures (or SPY pre-market, if futures are missing) up
    0.5% counts fully bullish, VIX up 5% fully bearish, and the headlines' mood as is."""
    parts = []
    move = futures if futures is not None else premarket
    if move is not None:
        parts.append(_clamp(move / 0.5))
    if vix_change is not None:
        parts.append(_clamp(-vix_change / 5))
    if headline_mood is not None:
        parts.append(headline_mood)
    return sum(parts) / len(parts) if parts else None


def _change(now: float | None, then: float | None) -> float | None:
    return (now / then - 1) * 100 if now and then else None


def _last_close(bars: list[Bar], before: datetime) -> float | None:
    earlier = [b for b in bars if b.end <= before]
    return max(earlier, key=lambda b: b.start).close if earlier else None


def build(
    now: datetime,
    prev_closes: dict[str, float],
    spy_minutes: list[Bar],
    futures_bars: list[Bar],
    levels: dict[str, float],
    headlines: HeadlineStore,
    events: list[str],
) -> Briefing:
    """Put the pieces together (pure, so it can be tested without a connection)."""
    day = now.astimezone(ET).date()
    close_at = last_close(day)  # 1 PM after a half day: the futures stop at 1:15
    prev_close = prev_closes.get("SPY")
    after_hours_end = datetime.combine(close_at.date(), AFTER_HOURS_END, tzinfo=ET)
    open_at = datetime.combine(day, MARKET_OPEN, tzinfo=ET)
    spy_last = _last_close(spy_minutes, min(now, open_at))
    futures_then = _last_close(futures_bars, close_at + timedelta(minutes=1))
    futures_now = _last_close(futures_bars, now)
    mood = headlines.mood(now, close_at, now + timedelta(seconds=1))
    scored = [h for h in headlines.known(now) if h.published >= close_at and h.score != 0]
    top = sorted(scored, key=lambda h: h.published, reverse=True)[:5]
    b = Briefing(
        made_at=now,
        prev_close=prev_close,
        after_hours=_change(_last_close(spy_minutes, after_hours_end), prev_close),
        premarket=_change(spy_last, prev_close),
        spy_last=spy_last,
        futures=_change(futures_now, futures_then),
        vix=levels.get("VIX"),
        vix_change=_change(levels.get("VIX"), prev_closes.get("VIX")),
        vix1d=levels.get("VIX1D"),
        vix1d_change=_change(levels.get("VIX1D"), prev_closes.get("VIX1D")),
        vix9d=levels.get("VIX9D"),
        headline_mood=mood.score if mood else None,
        headline_count=mood.count if mood else 0,
        events=events,
        top_headlines=[f"{h.score:+.2f}  {h.title}" for h in top],
    )
    b.score = sentiment(b.futures, b.premarket, b.vix_change, b.headline_mood)
    return b


# --- saving ---


def _to_json(b: Briefing) -> dict:
    return asdict(b) | {"made_at": b.made_at.astimezone(UTC).isoformat()}


def _from_json(data: dict) -> Briefing:
    return Briefing(**(data | {"made_at": datetime.fromisoformat(data["made_at"])}))


def save(data_dir: Path, b: Briefing) -> None:
    path = data_dir / BRIEFINGS_DIR / f"{b.made_at.astimezone(ET).date()}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_to_json(b), indent=2))


def load_briefings(data_dir: Path) -> dict[date, Briefing]:
    result = {}
    for path in sorted((data_dir / BRIEFINGS_DIR).glob("*.json")):
        result[date.fromisoformat(path.stem)] = _from_json(json.loads(path.read_text()))
    return result


@dataclass(slots=True)
class EarlySnapshot:
    """The latest pre-market snapshot of a day, and how the latest try went."""

    tried_at: datetime
    briefing: Briefing | None  # the latest that worked
    error: str | None  # why the latest try failed, if it did


def _early_path(data_dir: Path, day: date) -> Path:
    return data_dir / BRIEFINGS_DIR / EARLY_DIR / f"{day}.json"


def save_early(data_dir: Path, now: datetime, b: Briefing | None, error: str | None) -> None:
    """Record a pre-market snapshot try; a failed one keeps the last one that worked."""
    path = _early_path(data_dir, now.astimezone(ET).date())
    kept = json.loads(path.read_text()).get("briefing") if path.exists() else None
    data = {
        "tried_at": now.astimezone(UTC).isoformat(),
        "error": error,
        "briefing": _to_json(b) if b else kept,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2))


def load_early(data_dir: Path, day: date) -> EarlySnapshot | None:
    path = _early_path(data_dir, day)
    if not path.exists():
        return None
    data = json.loads(path.read_text())
    return EarlySnapshot(
        datetime.fromisoformat(data["tried_at"]),
        _from_json(data["briefing"]) if data.get("briefing") else None,
        data.get("error"),
    )


# --- fetching ---


async def _fetch(data_dir: Path, now: datetime) -> tuple[dict, list[Bar], list[Bar], dict]:
    """Yesterday's closes, SPY's minute candles since yesterday's close, the futures'
    30-minute candles, and the indexes' latest levels. Also refreshes the history files."""
    from tastytrade import DXLinkStreamer, Session
    from tastytrade.dxfeed import Candle, Summary, Trade
    from tastytrade.instruments import Future

    from spy0dte.recorder import (
        DAILY_INDEXES,
        UNDERLYING,
        HistoryCollector,
        candle_symbol,
        load_env,
    )

    load_env()
    day = now.astimezone(ET).date()
    since = last_close(day) - timedelta(hours=1)
    history = HistoryCollector(data_dir, day)
    prev_closes: dict[str, float] = {}
    levels: dict[str, float] = {}
    spy_minutes: dict[datetime, Bar] = {}
    futures_bars: dict[datetime, Bar] = {}
    async with Session() as session, DXLinkStreamer(session) as streamer:
        futures = await Future.get(session, product_codes=[FUTURES_PRODUCT])
        futures = futures if isinstance(futures, list) else [futures]
        front = next((f for f in futures if getattr(f, "active_month", False)), None) or min(
            futures, key=lambda f: f.expiration_date
        )
        futures_symbol = front.streamer_symbol
        indexes = ["VIX", "VIX1D", "VIX9D"]
        await streamer.subscribe(Summary, [UNDERLYING, *indexes])
        await streamer.subscribe(Trade, indexes)
        await streamer.subscribe_candle(
            [UNDERLYING], "1m", start_time=since, extended_trading_hours=True
        )
        await streamer.subscribe_candle(
            [futures_symbol], "30m", start_time=since, extended_trading_hours=True
        )
        start = datetime.now(UTC) - timedelta(days=400)
        await streamer.subscribe_candle(list(DAILY_INDEXES), "1d", start_time=start)
        await streamer.subscribe_candle([UNDERLYING], "30m", start_time=start)

        async def summaries() -> None:
            async for m in streamer.listen(Summary):
                if m.prev_day_close_price:
                    prev_closes[m.event_symbol] = float(m.prev_day_close_price)

        async def trades() -> None:
            async for t in streamer.listen(Trade):
                if t.price:
                    levels[t.event_symbol] = float(t.price)

        async def candles() -> None:
            async for c in streamer.listen(Candle):
                if not c.open:
                    continue
                symbol, interval = candle_symbol(c.event_symbol)
                start_at = datetime.fromtimestamp(c.time / 1000, UTC)
                size = {"m": timedelta(minutes=1), "30m": timedelta(minutes=30)}.get(
                    interval, timedelta(0)
                )
                bar = Bar(
                    symbol, start_at, start_at + size, float(c.open), float(c.high),
                    float(c.low), float(c.close), float(c.volume or 0),
                )  # fmt: skip
                if c.event_symbol.startswith(futures_symbol.split(":")[0]):
                    futures_bars[start_at] = bar
                elif symbol == UNDERLYING and interval == "m":
                    spy_minutes[start_at] = bar
                    history.add(symbol, interval, bar)  # pre-market minutes
                else:
                    history.add(symbol, interval, bar)

        tasks = [asyncio.create_task(f()) for f in (summaries, trades, candles)]
        await asyncio.sleep(15)  # history arrives in bursts; this is plenty
        for task in tasks:
            task.cancel()
    history.flush()
    return prev_closes, list(spy_minutes.values()), list(futures_bars.values()), levels


async def _briefing(data_dir: Path) -> Briefing:
    now = datetime.now(UTC)
    prev_closes, spy_minutes, futures_bars, levels = await _fetch(data_dir, now)
    day = now.astimezone(ET).date()
    events = [e.describe() for e in load_events(data_dir) if e.day == day and e.impact != "low"]
    return build(
        datetime.now(UTC), prev_closes, spy_minutes, futures_bars, levels,
        LiveHeadlines(data_dir, now), events,
    )  # fmt: skip


async def morning_briefing(data_dir: Path) -> Briefing | None:
    """Build and save today's briefing. Returns None (and logs why) if it can't: a briefing
    must never stop the trading."""
    try:
        b = await _briefing(data_dir)
    except Exception as e:  # noqa: BLE001
        log.warning("Couldn't build the morning briefing (%s: %s).", type(e).__name__, e)
        return None
    save(data_dir, b)
    return b


async def early_snapshot(data_dir: Path) -> Briefing | None:
    """Take and save a pre-market snapshot for the app, recording why if it can't."""
    now = datetime.now(UTC)
    try:
        b = await _briefing(data_dir)
    except Exception as e:  # noqa: BLE001
        save_early(data_dir, now, None, f"{type(e).__name__}: {e}")
        raise
    save_early(data_dir, now, b, None)
    return b


def _early_main(data_dir: Path) -> None:
    """The service's pre-market snapshot: one line for its log, whatever happens."""
    from spy0dte.recorder import load_env

    load_env()
    import tastytrade  # noqa: F401 - it sets its own log level on import; override it after

    logging.getLogger("tastytrade").setLevel(logging.WARNING)
    try:
        b = asyncio.run(early_snapshot(data_dir))
    except Exception as e:  # noqa: BLE001 - saved for the app too
        print(f"Couldn't take the pre-market snapshot ({type(e).__name__}: {e}).")
        raise SystemExit(1) from None
    print(f"Pre-market snapshot: {b.describe().splitlines()[0].lower()}")


def main() -> None:
    parser = argparse.ArgumentParser(description="How the market spent the night.")
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument(
        "--early", action="store_true", help="a pre-market snapshot for the app (the service's)"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    from spy0dte.recorder import run_async

    result: list[Briefing | None] = []

    async def go() -> None:
        result.append(await morning_briefing(args.data))

    if args.early:
        _early_main(args.data)
        return
    run_async(go())
    if result and result[0]:
        print(result[0].describe())
        print(f"\nSaved to {args.data / BRIEFINGS_DIR}/ (history files refreshed too).")
    else:
        print("Couldn't build a briefing; see the message above.")


if __name__ == "__main__":
    main()
