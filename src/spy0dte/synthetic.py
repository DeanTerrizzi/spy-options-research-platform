"""Generate fake but realistic-looking trading days, to exercise the system end to end.

The files match what the recorder writes, so the backtest reads them the same way. The
prices are random: profits or losses on this data say nothing about a strategy. Use it to
check that everything runs, never to judge whether a strategy works.

    uv run spy0dte-synth --days 5
"""

from __future__ import annotations

import argparse
import math
import random
from datetime import date, datetime, time, timedelta
from pathlib import Path

from spy0dte.models import ET, Bar, Quote
from spy0dte.options import black_scholes
from spy0dte.recorder import BarWriter, QuoteWriter, occ_symbol

SECONDS_PER_DAY = 6 * 3600 + 1800  # 9:30 to 16:00
TRADING_SECONDS_PER_YEAR = 252 * SECONDS_PER_DAY


def option_quote(theo: float) -> tuple[float, float]:
    """A bid and ask around a theoretical price, with spreads like SPY 0DTE options."""
    spread = 0.01 if theo < 1.0 else 0.02 if theo < 3.0 else 0.03
    bid = max(round(theo - spread / 2, 2), 0.0)
    return bid, round(max(bid, 0.0) + spread, 2)


def generate_day(
    day: date, out: Path, spot: float, strikes_each_side: int = 8, seed: int | None = None
) -> float:
    """Write one day of quotes and 5-second SPY bars. Returns the closing SPY price."""
    rng = random.Random(seed)
    vol = rng.uniform(0.12, 0.22)  # this day's implied volatility, annualized
    per_second_sd = vol / math.sqrt(TRADING_SECONDS_PER_YEAR)
    open_at = datetime.combine(day, time(9, 30), tzinfo=ET)
    center = round(spot)
    strikes = [center + k for k in range(-strikes_each_side, strikes_each_side + 1)]
    quotes, bars = QuoteWriter(out / "quotes"), BarWriter(out / "bars")

    drift = 0.0
    bar_prices: list[float] = []
    for second in range(SECONDS_PER_DAY):
        if second % 1200 == 0:
            # Every 20 minutes the market picks a new mood: trending up, down, or choppy.
            drift = rng.choice([-1, 0, 0, 1]) * rng.uniform(0.02, 0.08) * per_second_sd
        spot *= math.exp(drift + per_second_sd * rng.gauss(0, 1))
        now = open_at + timedelta(seconds=second)
        bar_prices.append(spot)

        half = 0.005 if rng.random() < 0.8 else 0.015
        quotes.write_quote(Quote("SPY", now, round(spot - half, 2), round(spot + half, 2)))
        years = (SECONDS_PER_DAY - second) / TRADING_SECONDS_PER_YEAR
        for i, strike in enumerate(strikes):
            for right in ("C", "P"):
                bid, ask = option_quote(black_scholes(spot, strike, years, vol, right))
                ts = now + timedelta(milliseconds=10 + i)
                quotes.write_quote(Quote(occ_symbol(day, right, strike), ts, bid, ask))

        if len(bar_prices) == 5:
            start = now - timedelta(seconds=4)
            volume = float(round(rng.lognormvariate(math.log(15000), 0.6)))
            bars.write_bar(
                Bar(
                    "SPY",
                    start,
                    start + timedelta(seconds=5),
                    round(bar_prices[0], 2),
                    round(max(bar_prices), 2),
                    round(min(bar_prices), 2),
                    round(bar_prices[-1], 2),
                    volume,
                )
            )
            bar_prices = []
    quotes.close()
    bars.close()
    return spot


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate fake trading days for testing.")
    parser.add_argument("--days", type=int, default=5)
    parser.add_argument("--start", type=date.fromisoformat, default=date(2026, 9, 21))
    parser.add_argument("--out", type=Path, default=Path("data/synthetic"))
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    spot, day, made = 650.0, args.start, 0
    while made < args.days:
        if day.weekday() < 5:
            spot = generate_day(day, args.out, spot, seed=args.seed + made)
            print(f"{day}: SPY closed at {spot:.2f}")
            made += 1
        day += timedelta(days=1)


if __name__ == "__main__":
    main()
