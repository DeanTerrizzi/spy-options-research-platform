"""Strategies built in the app, without code: "enter when these indicators all agree",
with filters and exits chosen from the same settings every strategy shares.

Each is a spec saved in `data/custom/strategies.json` and becomes a confluence strategy
(confluence.py) named "my-...": it enters the moment all its chosen indicators start
agreeing, puts its stop past the latest swing, and exits at a reward : risk target, a
time limit, or a trailing stop. They run like the built-in strategies: in the scoreboard,
the exit lab, the picker, and paper trading.

The specs are part of the code fingerprint (scoreboard.code_version), so changing one
rescores the recorded days.
"""

from __future__ import annotations

import dataclasses
import json
import os
import re
from dataclasses import dataclass, field
from datetime import time, timedelta
from pathlib import Path

from spy0dte.confluence import INDICATORS, Confluence, ConfluenceSettings

CUSTOM_FILE = Path("custom") / "strategies.json"
PREFIX = "my-"
DAY_TRADE_LAST_ENTRY = time(15, 0)  # held for hours: may still enter after 2 PM


def data_dir() -> Path:
    """Where the saved specs live: the project's data folder, or SPY0DTE_DATA (the tests
    point it elsewhere)."""
    return Path(os.environ.get("SPY0DTE_DATA", "data"))


# What each indicator's vote means, for the builder.
VOTES = {
    "vwap": ("VWAP side", "Price above VWAP is up, below is down"),
    "ema": ("EMA trend", "The 9 EMA clearly above the 21 EMA is up, below is down"),
    "rsi": ("RSI momentum", "RSI 50-70 is up, 30-50 is down (beyond those it's stretched)"),
    "macd": ("MACD", "MACD above its signal line is up, below is down"),
    "bollinger": ("Bollinger middle", "Price above the 20-candle average is up, below is down"),
    "volume": ("Heavy volume", "A heavy-volume candle votes its own direction"),
    "pattern": (
        "Confirmation candle",
        "An engulfing, hammer or shooting star, or a close past the last candle",
    ),
    "stoch": ("Stochastic", "%K above %D (not overbought) is up, below (not oversold) is down"),
    "cci": ("CCI", "CCI above +50 is up, below -50 is down"),
    "supertrend": ("Supertrend", "The Supertrend's direction"),
    "psar": ("Parabolic SAR", "The SAR under price is up, over it is down"),
    "adx": ("ADX trend strength", "A strong trend (ADX 20+) in the direction of the stronger DI"),
    "obv": ("On-balance volume", "OBV above its 20-candle average is up, below is down"),
    "ichimoku": ("Ichimoku cloud", "Price above the cloud is up, below it is down"),
    "heikin": ("Heikin-Ashi", "A green Heikin-Ashi candle is up, red is down"),
    "cmf": ("Chaikin money flow", "Money flow above +0.05 is up, below -0.05 is down"),
    "htf": ("30-minute trend", "The 30-minute candles' 9 EMA above the 21 (price above it) is up"),
    "structure": ("Market structure", "Higher highs and higher lows are up, lower ones down"),
    "fisher": ("Fisher Transform", "Rising is up, falling is down (not already stretched)"),
    "chop": ("Trending market", "The EMAs' direction, only when the market is trending"),
    "flow": ("Order flow", "Over 55% of the last 5 minutes' volume at the ask is up"),
    "breadth": ("The average stock", "RSP (every S&P stock weighted equally) up on the day"),
    "vix": ("VIX falling", "VIX down over 15 minutes is up for SPY, rising is down"),
}
assert set(VOTES) == set(INDICATORS)


@dataclass(frozen=True)
class Spec:
    name: str  # "my-..."
    indicators: list[str]  # all must agree to enter (1 to 5 of INDICATORS)
    description: str = ""
    candle_minutes: int = 1  # 1, 3, or 5
    direction: int = 0  # 0 both, 1 calls only, -1 puts only
    hours: str | None = None  # a name from strategies.HOURS; None: all day
    regime: str | None = None  # a name from strategies.REGIMES; None: any day
    target_r: float = 2.0  # reward : risk; 100 for no target
    stop_scale: float = 1.0  # times the swing stop's distance
    max_hold_minutes: float = 10.0
    trail_r: float = 0.0  # trailing stop in risks behind the best price; 0: off
    max_trades_per_day: int = 6
    strike_offset: int = 0  # strikes in the money (negative: out of the money)
    extra: dict = field(default_factory=dict)  # room for later settings

    @property
    def style(self) -> str:
        return "day" if self.max_hold_minutes > 60 else "scalp"


def check(spec: Spec, taken: set[str] = frozenset()) -> list[str]:
    """What's wrong with `spec`, if anything, in plain words."""
    from spy0dte.strategies import HOURS, REGIMES

    problems = []
    if not re.fullmatch(rf"{PREFIX}[a-z0-9]+(-[a-z0-9]+)*", spec.name) or len(spec.name) > 40:
        problems.append(
            f'The name must start with "{PREFIX}" and use only lowercase letters, digits, '
            "and dashes (40 characters at most)."
        )
    if spec.name in taken:
        problems.append(f"There's already a strategy called {spec.name}.")
    if not 1 <= len(spec.indicators) <= 5 or len(set(spec.indicators)) != len(spec.indicators):
        problems.append("Choose 1 to 5 different indicators.")
    if unknown := set(spec.indicators) - set(INDICATORS):
        problems.append(f"Unknown indicators: {', '.join(sorted(unknown))}.")
    if spec.candle_minutes not in (1, 3, 5):
        problems.append("Candles must be 1, 3, or 5 minutes.")
    if spec.direction not in (-1, 0, 1):
        problems.append("Direction must be calls, puts, or both.")
    if spec.hours is not None and spec.hours not in HOURS:
        problems.append(f"Hours must be one of {', '.join(HOURS)}.")
    if spec.regime is not None and spec.regime not in REGIMES:
        problems.append(f"The VIX regime must be one of {', '.join(REGIMES)}.")
    if not 0.25 <= spec.target_r <= 100 or not 0.25 <= spec.stop_scale <= 4:
        problems.append("The target must be 0.25 : 1 or more, and the stop 0.25x to 4x.")
    if not 1 <= spec.max_hold_minutes <= 390:
        problems.append("The longest hold must be 1 minute to 390 (all day).")
    if not 0 <= spec.trail_r <= 5 or not 1 <= spec.max_trades_per_day <= 20:
        problems.append("The trailing stop must be 0-5 risks and trades a day 1-20.")
    if not -3 <= spec.strike_offset <= 3:
        problems.append("The strike must be within 3 of the nearest.")
    return problems


def build(spec: Spec) -> Confluence:
    """The strategy a spec describes."""
    from spy0dte.strategies import HOURS, REGIMES

    settings = dataclasses.replace(
        ConfluenceSettings(indicators=tuple(spec.indicators)),
        style=spec.style,
        candle_minutes=spec.candle_minutes,
        direction_only=spec.direction,
        entry_windows=HOURS[spec.hours] if spec.hours else (),
        vix_term_range=REGIMES[spec.regime] if spec.regime else None,
        fixed_target_r=spec.target_r,
        stop_scale=spec.stop_scale,
        max_hold=timedelta(minutes=spec.max_hold_minutes),
        trail_r=spec.trail_r,
        max_trades_per_day=spec.max_trades_per_day,
        strike_offset=spec.strike_offset,
    )
    if spec.style == "day":
        settings = dataclasses.replace(settings, last_entry=DAY_TRADE_LAST_ENTRY)
    return Confluence(settings, spec.name)


def load(data_dir: Path) -> list[Spec]:
    path = data_dir / CUSTOM_FILE
    if not path.exists():
        return []
    specs = []
    for raw in json.loads(path.read_text()).get("strategies", []):
        known = {f.name for f in dataclasses.fields(Spec)}
        specs.append(Spec(**{k: v for k, v in raw.items() if k in known}))
    return specs


def save(data_dir: Path, specs: list[Spec]) -> None:
    path = data_dir / CUSTOM_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"strategies": [dataclasses.asdict(s) for s in specs]}, indent=2))


def fingerprint(data_dir: Path) -> bytes:
    """The saved specs, for the code fingerprint (none saved and an empty file are alike)."""
    specs = [dataclasses.asdict(s) for s in load(data_dir)]
    return json.dumps(specs, sort_keys=True).encode() if specs else b""


def factories(data_dir: Path) -> dict:
    """name -> a function making each saved custom strategy, for strategies.STRATEGIES."""
    return {s.name: (lambda s=s: build(s)) for s in load(data_dir)}
