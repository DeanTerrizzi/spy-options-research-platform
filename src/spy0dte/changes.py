"""What changed, and when: the code behind each day's results, and each change in words.

Results before and after a change to how the bot trades aren't one run: adding them up, or
reading a turn in the equity curve, without knowing the code changed in between is how a
lucky edit gets mistaken for an edge. So:

- `commits` is the project's history (from git), newest first: when, what, and why, in the
  commit's own plain English, and whether it touched the code that decides trades (the files
  in the scoreboard's fingerprint) or only analysis and the app.
- `marks` are the trading days that ran different trading code from the trading day before:
  by the fingerprint each morning's start is stamped with (`picker.save_trading`) where both
  days have one, else by whether such a commit was made between the two opens. The
  Performance page's equity curve is marked there.

A freeze makes that a rule for a while: `freeze.json` at the top of the project names the
trading code's fingerprint and the day until which it must stay that (`freeze`). While it's
on, a change to trading code fails the tests, here and on GitHub, and the app's checklist
says so. Ending a freeze early, or extending it, is a deliberate edit of that file.

It only reads: the history, the freeze, and the stamps in `data/logs/`.

    uv run spy0dte-changes            # the latest changes
    uv run spy0dte-changes --trading  # only those that changed how it trades
"""

from __future__ import annotations

import argparse
import json
import subprocess
from datetime import date, datetime, time
from pathlib import Path

from spy0dte.models import ET

OPEN = time(9, 30)
FREEZE_FILE = "freeze.json"
SKIPPED = ("Co-Authored-By:", "Co-authored-by:", "Signed-off-by:", "🤖")  # not part of the why
_history: dict[str, tuple[str, list[dict]]] = {}  # per project: (HEAD, its commits)


def _git(project: Path, *args: str) -> str | None:
    try:
        done = subprocess.run(["git", "-C", str(project), *args], capture_output=True, text=True,
                              timeout=30)  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def is_trading(files: list[str]) -> bool:
    """Whether a change touched the code that decides trades: a file the scoreboard's
    fingerprint covers (`src/spy0dte/*.py`, but not the analysis and service modules)."""
    from spy0dte.scoreboard import NOT_TRADING

    for name in files:
        parts = Path(name).parts
        ours = len(parts) == 3 and parts[:2] == ("src", "spy0dte") and name.endswith(".py")
        if ours and parts[2] not in NOT_TRADING:
            return True
    return False


def parse(log: str) -> list[dict]:
    """The commits in git's output (as `commits` asks for it), newest first."""
    found = []
    for record in log.split("\x1e")[1:]:
        short, when, title, rest = record.split("\x1f", 3)
        body, _, names = rest.partition("\x1f")
        lines = [line for line in body.strip().splitlines() if not line.startswith(SKIPPED)]
        files = [f for f in names.strip().splitlines() if f]
        found.append(
            {
                "hash": short,
                "at": when,
                "title": title.strip(),
                "body": "\n".join(lines).strip(),
                "files": len(files),
                "trading": is_trading(files),
            }
        )
    return found


def commits(project: Path) -> list[dict]:
    """Every change to the project, newest first: {"hash", "at", "title", "body", "files",
    "trading"}. Read from git once per state of the history; [] where there's none."""
    head = _git(project, "rev-parse", "HEAD")
    if not head:
        return []
    kept = _history.get(str(project))
    if kept is None or kept[0] != head:
        log = _git(project, "log", "--name-only", "--pretty=format:%x1e%h%x1f%cI%x1f%s%x1f%b%x1f")
        _history[str(project)] = (head, parse(log or ""))
    return _history[str(project)][1]


def stamps(data_dir: Path) -> dict[date, str]:
    """The trading code's fingerprint each day's paper trader started with, where noted."""
    found = {}
    for path in (data_dir / "logs").glob(".trading-*.json"):
        try:
            code = json.loads(path.read_text()).get("code")
            if code:
                found[date.fromisoformat(path.stem.removeprefix(".trading-"))] = code
        except (OSError, ValueError):
            continue
    return found


def marks(days: list[date], stamped: dict[date, str], history: list[dict]) -> list[dict]:
    """The trading days that ran different trading code from the trading day before them:
    {"day", "titles"}, the titles being the changes made between the two opens."""
    out = []
    days = sorted(days)
    for before, day in zip(days, days[1:], strict=False):
        since = datetime.combine(before, OPEN, tzinfo=ET)
        until = datetime.combine(day, OPEN, tzinfo=ET)
        between = [
            c for c in history if c["trading"] and since < datetime.fromisoformat(c["at"]) <= until
        ]
        if before in stamped and day in stamped:
            changed = stamped[before] != stamped[day]
        else:
            changed = bool(between)
        if changed:
            out.append({"day": str(day), "titles": [c["title"] for c in reversed(between)]})
    return out


def freeze(project: Path, today: date | None = None) -> dict | None:
    """The freeze on the trading code, if one is on: {"since", "until", "code", "why",
    "now" (the fingerprint as the code stands), "held" (whether that's still the frozen
    one)}. None when there's no freeze, or it's over."""
    from spy0dte.scoreboard import code_version

    try:
        found = json.loads((project / FREEZE_FILE).read_text())
        until = date.fromisoformat(found["until"])
        frozen = str(found["code"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if (today or datetime.now(ET).date()) > until:
        return None
    now = code_version()
    return {"since": found.get("since"), "until": str(until), "code": frozen,
            "why": found.get("why", ""), "now": now, "held": now == frozen}  # fmt: skip


def code_check(data_dir: Path, project: Path, today: date | None = None) -> dict | None:
    """For the morning checklist: is the trading code the bot will start with the same as
    the last session's? {"level", "detail"}; None before any session was stamped."""
    from spy0dte.scoreboard import code_version

    stamped = stamps(data_dir)
    if not stamped:
        return None
    last = max(stamped)
    same = stamped[last] == code_version()
    on = freeze(project, today)
    frozen = f"; frozen until {date.fromisoformat(on['until']):%b %-d}" if on else ""
    if same and (on is None or on["held"]):
        return {"level": "ok", "detail": f"The same as {last:%A}'s session{frozen}"}
    if on is not None:  # a freeze is on, and the code isn't what was frozen (or what last ran)
        return {
            "level": "warn",
            "detail": f"Changed, though it's frozen until {date.fromisoformat(on['until']):%b %-d}"
            ": the days from now on won't be comparable with those before. What's new lists "
            "what changed.",
        }
    return {
        "level": "ok",
        "detail": f"New since {last:%A}'s session (What's new lists what changed): results "
        "from the next session start a new run",
    }


def summary(data_dir: Path, project: Path) -> dict:
    """For the app: the changes, and the code now against the code that last traded."""
    from spy0dte.scoreboard import code_version

    history = commits(project)
    stamped = stamps(data_dir)
    last = max(stamped, default=None)
    trading = [c for c in history if c["trading"]]
    return {
        "commits": history,
        "code": code_version(),
        "last_traded": {"day": str(last), "code": stamped[last]} if last else None,
        "last_trading_change": trading[0]["at"] if trading else None,
        "since_trading_change": history.index(trading[0]) if trading else len(history),
        "freeze": freeze(project),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="What changed in the bot, newest first.")
    parser.add_argument("--project", type=Path, default=Path("."))
    parser.add_argument("--trading", action="store_true", help="only changes to how it trades")
    parser.add_argument("--last", type=int, default=15, help="how many to list")
    args = parser.parse_args()
    found = [c for c in commits(args.project) if c["trading"] or not args.trading]
    if not found:
        print("No change history here (it's read from git).")
    for c in found[: args.last]:
        when = datetime.fromisoformat(c["at"]).astimezone(ET)
        kind = "  [changes how it trades]" if c["trading"] else ""
        print(f"{when:%a %b %-d, %-I:%M %p}  {c['title']}{kind}")


if __name__ == "__main__":
    main()
