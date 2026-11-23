"""The weekly review: the week in one place, and a notification after Friday's close.

- Data: the weekdays recorded, and anything missing from them.
- The live paper trading: the week's result, day by day, and its best and worst strategies.
- One account (portfolio.py): what a single account skipping the report card's losers made.
- The report card: grades that changed since the week began.
- Conditions: findings new since the week began.
- Live against the backtest (reconcile.py): the week's compared days, and any drifting.
- Warnings the service sent (battery, live prices, crashes), and machine learning's progress.

It's built each night after the scoring (the app shows the week so far) and announced after
Friday's.

    uv run spy0dte-weekly [--week YYYY-MM-DD]
"""

from __future__ import annotations

import argparse
import json
from datetime import date, datetime, timedelta
from pathlib import Path

from spy0dte.models import ET

WEEKLY_DIR = "weekly"
ALERT_NAMES = {
    "battery": "on battery", "battery-low": "low battery", "prices": "no live prices",
    "crashes": "the bot kept crashing", "setup": "the bot couldn't start",
}  # fmt: skip


def monday_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _coverage(data_dir: Path, day: date) -> list[str]:
    """What was missing from a finished day's recording (read once, then remembered)."""
    from spy0dte.coverage import day_coverage

    cache = data_dir / WEEKLY_DIR / "coverage.json"
    known = json.loads(cache.read_text()) if cache.exists() else {}
    if str(day) not in known:
        known[str(day)] = day_coverage(data_dir, day).problems()
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(known))
    return known[str(day)]


def review(data_dir: Path, week: date, now: datetime | None = None) -> dict:
    """The review of the week starting Monday `week`, as of `now`."""
    from spy0dte import portfolio, reconcile
    from spy0dte import report_card as rc
    from spy0dte.backtest import recorded_days
    from spy0dte.conditions import analyze, load_all
    from spy0dte.report import day_result, strategy_logs
    from spy0dte.scoreboard import finished, load_saved
    from spy0dte.strategies import STRATEGIES

    now = now or datetime.now(ET)
    names = list(STRATEGIES)
    days = [week + timedelta(days=i) for i in range(5)]
    passed = [d for d in days if finished(d, now)]
    recorded = set(recorded_days(data_dir))

    data = {
        "weekdays": len(passed),
        "recorded": [str(d) for d in passed if d in recorded],
        "missing": [str(d) for d in passed if d not in recorded],
        "problems": {str(d): p for d in passed if d in recorded and (p := _coverage(data_dir, d))},
    }

    live_days, by_strategy = [], {}
    for name, log in strategy_logs(data_dir).items():
        for d in passed:
            if log.path(d).exists():
                r = day_result(log, d)
                by_strategy[name] = by_strategy.get(name, 0.0) + r.net_pnl
    for d in passed:
        total = sum(day_result(log, d).net_pnl for log in strategy_logs(data_dir).values()
                    if log.path(d).exists())  # fmt: skip
        live_days.append({"day": str(d), "pnl": round(total, 2)})
    ranked = sorted(by_strategy.items(), key=lambda kv: kv[1])
    live = {
        "pnl": round(sum(by_strategy.values()), 2),
        "days": live_days,
        "strategies": len(by_strategy),
        "best": [{"name": n, "pnl": round(p, 2)} for n, p in ranked[::-1][:3] if p > 0],
        "worst": [{"name": n, "pnl": round(p, 2)} for n, p in ranked[:3] if p < 0],
    }

    table = load_saved(data_dir)
    before = {d: s for d, s in table.items() if d < week}
    so_far = {d: s for d, s in table.items() if d <= max(passed, default=week)}
    was, now_grades = rc.grades(before, names), rc.grades(so_far, names)
    changed = [
        {"name": n, "from": was[n].verdict if n in was else "not scored", "to": g.verdict}
        for n, g in now_grades.items()
        if (was[n].verdict if n in was else "not scored") != g.verdict and g.verdict != "too early"
    ]

    records = load_all(data_dir)
    findings_now = analyze([r for r in records if r.day <= max(passed, default=week)])["findings"]
    findings_before = analyze([r for r in records if r.day < week])["findings"] if records else []
    old = {(f["condition"], f["group"], f["verdict"]) for f in findings_before}
    new_findings = [
        f for f in findings_now if (f["condition"], f["group"], f["verdict"]) not in old
    ]

    week_records = [r for r in records if week <= r.day <= max(passed, default=week)]
    account = (
        portfolio.simulate(table, week_records, names, "skip-losers") if week_records else None
    )

    checks = [c for c in reconcile.load_all(data_dir) if week <= c.day <= week + timedelta(days=4)]
    compared = reconcile.summary(checks) if checks else None

    alerts: dict[str, int] = {}
    for marker in (data_dir / "logs").glob(".alerted-*"):
        rest = marker.name.removeprefix(".alerted-")  # e.g. "battery-low-2026-09-30"
        kind, stamp = rest[:-11], rest[-10:]
        try:
            day = date.fromisoformat(stamp)
        except ValueError:
            continue
        if week <= day <= week + timedelta(days=4):
            alerts[kind] = alerts.get(kind, 0) + 1

    ml_status = data_dir / "ml" / "status.json"
    ml = json.loads(ml_status.read_text()) if ml_status.exists() else None
    if ml and isinstance(ml.get("days"), list):
        ml["days"] = len(ml["days"])  # the status lists them

    def pick(d: dict | None, keys: tuple[str, ...]) -> dict | None:
        return {k: d.get(k) for k in keys} if d else None

    counts = {v: sum(g.verdict == v for g in now_grades.values()) for v in rc.ORDER}
    return {
        "week": str(week),
        "made_at": now.isoformat(),
        "data": data,
        "live": live,
        "account": (
            pick(account, ("pnl", "per_day", "green_days", "taken", "max_drawdown"))
            | {"days": len(account["days"])}
            if account
            else None
        ),
        "grades": {"changed": changed, "counts": counts},
        "findings": {"new": new_findings, "total": len(findings_now)},
        "reconcile": pick(compared, ("compared_days", "live", "backtest", "diff", "drifting")),
        "alerts": [
            {"kind": k, "name": ALERT_NAMES.get(k, k), "days": n} for k, n in sorted(alerts.items())
        ],
        "ml": pick(ml, ("days", "trades", "trained", "mode")),
    }


def headline(r: dict) -> str:
    """The review in a sentence or two, for the notification."""
    week = date.fromisoformat(r["week"])
    parts = [f"Week of {week:%b} {week.day}: paper {_money(r['live']['pnl'])} over "
             f"{r['live']['strategies']} strategies"]  # fmt: skip
    if r["account"]:
        parts.append(f"one account {_money(r['account']['pnl'])}")
    d = r["data"]
    parts.append(f"{len(d['recorded'])} of {d['weekdays']} days recorded")
    if r["grades"]["changed"]:
        parts.append(f"{len(r['grades']['changed'])} grades changed")
    if r["findings"]["new"]:
        parts.append(f"{len(r['findings']['new'])} new findings")
    if r["reconcile"] and r["reconcile"]["drifting"]:
        parts.append(f"{len(r['reconcile']['drifting'])} drifting from their backtests")
    if r["alerts"]:
        parts.append("warnings: " + ", ".join(a["name"] for a in r["alerts"]))
    return "; ".join(parts) + "."


def _money(x: float) -> str:
    return f"{'−' if x < 0 else '+'}${abs(x):,.2f}"


def save(data_dir: Path, r: dict) -> None:
    path = data_dir / WEEKLY_DIR / f"{r['week']}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(r))


def update(data_dir: Path, now: datetime | None = None, notify_friday: bool = False) -> dict:
    """Build and save this week's review (nightly); after Friday's close, announce it."""
    now = now or datetime.now(ET)
    r = review(data_dir, monday_of(now.date()), now)
    save(data_dir, r)
    if notify_friday and now.weekday() == 4:
        from spy0dte.notify import notify

        notify("SPY bot: the week in review", headline(r))
    return r


def main() -> None:
    parser = argparse.ArgumentParser(description="The week in review.")
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument(
        "--week", type=date.fromisoformat, help="any day of the week (default: this one)"
    )
    args = parser.parse_args()
    day = args.week or datetime.now(ET).date()
    r = review(args.data, monday_of(day))
    print(headline(r))
    print(json.dumps({k: v for k, v in r.items() if k not in ("made_at",)}, indent=1, default=str))


if __name__ == "__main__":
    main()
