"""The Machine learning page: how far along the model is, what its walk-forward test says,
what it learned, how its live opinions have held up (opinions.py, as the nightly run last
judged them), and its opinion on each of the day's trades next to how the trade went.
Read-only, like the rest of the app, except the on/shadow switch.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from pathlib import Path

from spy0dte.models import ET


def schedule(recorded: int, now: datetime) -> dict:
    """When each step should come, if every coming trading day is recorded: the first model
    (after the close of the MIN_DAYS-th day), the first walk-forward test (the next day),
    and a verdict worth trusting (TRUST_DAYS test days on)."""
    from spy0dte.holidays import is_trading_day, trading_days_from
    from spy0dte.ml import MIN_DAYS, TRUST_DAYS

    local = now.astimezone(ET)
    today_left = is_trading_day(local.date()) and local.time() < time(16, 5)
    upcoming = trading_days_from(
        local.date() if today_left else local.date() + timedelta(days=1), 30
    )

    def after(nth: int) -> str | None:
        """The day whose close brings the `nth` recorded day, or None if it's past."""
        return str(upcoming[nth - recorded - 1]) if nth > recorded else None

    return {
        "first_model": after(MIN_DAYS),
        "first_test": after(MIN_DAYS + 1),
        "trusted": after(MIN_DAYS + TRUST_DAYS),
    }


def shadow_review(data_dir: Path, day: date) -> dict | None:
    """The model's opinions on `day`'s live entries, each next to how its trade went, paired
    as the nightly judgement pairs them (opinions.pairs)."""
    from spy0dte.opinions import pairs
    from spy0dte.strategy import describe_option

    found, opinions = pairs(data_dir, day)
    if not opinions:
        return None
    rows = [
        {
            "time": r["time"].astimezone(ET).isoformat(),
            "strategy": r["strategy"],
            "option": " / ".join(describe_option(s) for s in r["symbol"].split("/")),
            "take": r["take"],
            "win_chance": r["win_chance"],
            "expected": r["expected"],
            "pnl": r["pnl"],
        }
        for r in found
    ]
    rows.sort(key=lambda r: r["time"], reverse=True)

    def total(chosen: list[dict]) -> dict:
        return {
            "trades": len(chosen),
            "wins": sum(r["pnl"] > 0 for r in chosen),
            "pnl": round(sum(r["pnl"] for r in chosen), 2),
        }

    return {
        "day": str(day),
        "opinions": opinions,
        "would_take": total([r for r in rows if r["take"]]),
        "would_skip": total([r for r in rows if not r["take"]]),
        "trades": rows[:80],
    }


def edge_search(data_dir: Path) -> dict | None:
    """The search for an edge over the years of candles (edge.py), as the nightly run last
    kept it: None until it has, or once its files have changed. Never worked out here."""
    from spy0dte import edge

    try:
        return edge.load(data_dir)
    except Exception:  # noqa: BLE001 - the page works without it
        return None


def live_record(data_dir: Path) -> dict | None:
    """The live opinions as the nightly run last judged them (opinions.py): never worked out
    here, as it replays every day's trades."""
    from spy0dte import opinions

    try:
        return opinions.load(data_dir)
    except Exception:  # noqa: BLE001 - the page works without it
        return None


def learning(data_dir: Path, now: datetime) -> dict:
    from spy0dte import ml
    from spy0dte.features import FEATURES

    status = ml.load_status(data_dir) or {
        "days": [], "trades": 0, "wins": 0, "strategies": 0, "features": len(FEATURES),
    }  # fmt: skip
    # The thresholds are the code's, whatever the last nightly summary was written with
    status |= {"min_trades": ml.MIN_TRADES, "min_days": ml.MIN_DAYS,
               "trust_trades": ml.TRUST_TRADES, "trust_days": ml.TRUST_DAYS}  # fmt: skip
    if "verdict" not in status.get("walk_forward", {"verdict": ""}):
        del status["walk_forward"]  # from before the test was set against chance: redone nightly
    shadow_days = sorted((data_dir / ml.SHADOW_DIR).glob("*.csv"))
    today = now.astimezone(ET).date()
    latest = date.fromisoformat(shadow_days[-1].stem) if shadow_days else None
    return {
        "status": status,
        "mode": ml.load_mode(data_dir),
        "model": (data_dir / ml.MODEL_PATH).exists(),
        "schedule": schedule(len(status["days"]), now),
        "shadow": shadow_review(data_dir, latest) if latest else None,
        "shadow_today": latest == today,
        "features": [{"name": k, "phrase": v} for k, v in FEATURES.items()],
        "edge": edge_search(data_dir),
        "live": live_record(data_dir),
    }
