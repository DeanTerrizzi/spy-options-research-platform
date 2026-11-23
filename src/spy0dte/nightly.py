"""The evening run's own record: what each step did, how long it took, what went wrong.

After the close the bot scores the day, picks tomorrow's strategies, and then works through
a dozen analyses and housekeeping jobs (picker.main). Each is fenced off so that one failing
never stops the rest, which also meant a failure was one line in a log nobody reads: a step
could fail every night for a week unnoticed. So the run keeps a record of itself:

- `Run.step` wraps each step: it times it and catches what it raises, except in a step that
  `must` succeed for the rest to make sense, whose error goes on up once it's noted.
- A step can `note` what it did in a few words, or report a `problem` it dealt with itself
  (tonight's safe copy couldn't reach the drive, say): shown, but no alarm.
- The record is saved after every step (`data/nightly/DAY.json`), so a run that's cut off
  shows where it stopped.
- When it finishes, the owner is told if any step failed.

    uv run spy0dte-nightly        # the last runs, step by step
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import time as clock
from datetime import date, datetime, timedelta
from pathlib import Path

from spy0dte.models import ET

NIGHTLY_DIR = "nightly"
STUCK = timedelta(minutes=45)  # an unfinished run not heard from for this long has stopped
KEPT = 10  # runs listed


class Step:
    """What a step can say about itself while it runs."""

    def __init__(self) -> None:
        self.said: str | None = None
        self.trouble: str | None = None

    def note(self, text: str) -> None:
        """What it did, in a few words."""
        self.said = str(text)

    def problem(self, text: str) -> None:
        """Something it couldn't do and dealt with itself: shown, without raising an alarm."""
        self.trouble = str(text)


class Run:
    """One evening run, recording itself as it goes."""

    def __init__(self, data_dir: Path, now: datetime | None = None, timer=clock.monotonic,
                 wall=None, log=print) -> None:  # fmt: skip
        self.data_dir = data_dir
        self._wall = wall or (lambda: datetime.now(ET))
        self.started = now or self._wall()
        self.day = self.started.astimezone(ET).date()
        self.steps: list[dict] = []
        self.finished: datetime | None = None
        self._timer, self._log, self._began = timer, log, timer()

    @contextlib.contextmanager
    def step(self, doing: str, must: bool = False):
        """Run a step, named by what it does ("grade the strategies"). What it raises is
        noted and goes no further, unless it `must` succeed for the rest to make sense."""
        entry = {"doing": doing, "status": "running", "seconds": None, "detail": None}
        self.steps.append(entry)
        self._save()
        began, said = self._timer(), Step()
        try:
            yield said
        except Exception as e:  # noqa: BLE001 - one step must never stop the others
            entry.update(status="failed", detail=f"{type(e).__name__}: {e}"[:300])
            self._log(f"Couldn't {doing}: {e!r}")
            if must:
                raise
        else:
            entry.update(status="problem" if said.trouble else "ok",
                         detail=said.trouble or said.said)  # fmt: skip
        finally:
            if entry["status"] == "running":  # interrupted: not an error of its own
                entry["status"] = "stopped"
            entry["seconds"] = round(self._timer() - began, 1)
            self._save()

    def record(self) -> dict:
        return {
            "day": str(self.day),
            "started": self.started.isoformat(),
            "updated": self._wall().isoformat(),
            "finished": self.finished.isoformat() if self.finished else None,
            "seconds": round(self._timer() - self._began, 1),
            "steps": self.steps,
        }

    def _save(self) -> None:
        with contextlib.suppress(OSError):  # the record must never stop the run
            path = self.data_dir / NIGHTLY_DIR / f"{self.day}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            scratch = path.with_suffix(".tmp")
            scratch.write_text(json.dumps(self.record(), indent=1))
            os.replace(scratch, path)

    def finish(self, tell=None) -> dict:
        """Close the record and, through `tell(title, message)`, tell the owner if a step
        failed. Returns the record as the app reads it."""
        self.finished = self._wall()
        self._save()
        seen = described(self.record(), self.finished)
        if tell is not None and seen["failed"]:
            tell("SPY bot: the evening run", f"{seen['headline']} The app's Data page has it.")
        return seen


# --- read back, for the app ---


def _minutes(seconds: float) -> str:
    if seconds < 90:
        return f"{seconds:.0f} seconds"
    return f"{seconds / 60:.0f} minutes"


def described(r: dict, now: datetime) -> dict:
    """A saved run with what the app shows of it: its `state` ("done", "running", or
    "stopped" when it never finished and hasn't moved for a while), the counts, and a
    sentence."""
    steps = r["steps"]
    failed = [s for s in steps if s["status"] == "failed"]
    problems = [s for s in steps if s["status"] == "problem"]
    if r["finished"]:
        state = "done"
    elif now - datetime.fromisoformat(r["updated"]) < STUCK:
        state = "running"
    else:
        state = "stopped"
    last = steps[-1]["doing"] if steps else "starting"
    if state == "running":
        headline = f"Running: step {len(steps)}, {last}."
    elif state == "stopped":
        at = datetime.fromisoformat(r["updated"]).astimezone(ET).strftime("%I:%M %p").lstrip("0")
        headline = (
            f"It stopped at {at} without finishing, at step {len(steps)} ({last}): the Mac "
            "slept or it was interrupted."
        )
    elif failed:
        names = ", ".join(s["doing"] for s in failed)
        headline = (
            f"{len(failed)} of {len(steps)} steps failed ({names}); the rest ran, in "
            f"{_minutes(r['seconds'])}."
        )
    else:
        n = len(steps)
        every = f"All {n} steps" if n > 1 else "Its one step"
        headline = f"{every} done in {_minutes(r['seconds'])}."
        if problems:
            couldnt = ", ".join(s["doing"] for s in problems)
            whose = "its" if len(problems) == 1 else "their"
            headline += f" {len(problems)} couldn't do {whose} job tonight: {couldnt}."
    return r | {
        "state": state,
        "ok": sum(1 for s in steps if s["status"] == "ok"),
        "failed": len(failed),
        "problems": len(problems),
        "headline": headline,
    }


def load(data_dir: Path, day: date) -> dict | None:
    try:
        return json.loads((data_dir / NIGHTLY_DIR / f"{day}.json").read_text())
    except (OSError, ValueError):
        return None


def runs(data_dir: Path, now: datetime | None = None, limit: int = KEPT) -> list[dict]:
    """The latest runs, newest first, each as `described`."""
    now = now or datetime.now(ET)
    folder = data_dir / NIGHTLY_DIR
    found = []
    for path in sorted(folder.glob("*.json"), reverse=True)[:limit] if folder.exists() else []:
        try:
            found.append(described(json.loads(path.read_text()), now))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return found


def check(data_dir: Path, now: datetime) -> dict | None:
    """The latest run for the morning checklist: {"level", "detail"}; None before the
    first recorded run."""
    latest = runs(data_dir, now, 1)
    if not latest:
        return None
    r = latest[0]
    day = date.fromisoformat(r["day"])
    when = f"{day:%A}'s run"
    if r["state"] == "running":
        return {"level": "wait", "detail": f"{when}: {r['headline']}"}
    if r["state"] == "stopped" or r["failed"]:
        return {"level": "warn", "detail": f"{when}: {r['headline']} See the Data page."}
    return {"level": "ok", "detail": f"{when}: {r['headline']}"}


def format_runs(found: list[dict]) -> str:
    if not found:
        return "No evening run has been recorded yet: the next one after the close will be."
    marks = {
        "ok": " ok ",
        "failed": "FAIL",
        "problem": "note",
        "running": " .. ",
        "stopped": "stop",
    }
    out = []
    for r in found:
        out.append(f"{r['day']}  {r['headline']}")
        for s in r["steps"]:
            took = f"{s['seconds']:>7.1f}s" if s["seconds"] is not None else " " * 8
            detail = f"  ({s['detail']})" if s["detail"] else ""
            out.append(f"    [{marks[s['status']]}] {took}  {s['doing']}{detail}")
        out.append("")
    return "\n".join(out).rstrip()


def main() -> None:
    parser = argparse.ArgumentParser(description="The evening run's record, step by step.")
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--runs", type=int, default=3, help="how many of the latest to show")
    args = parser.parse_args()
    print(format_runs(runs(args.data, limit=args.runs)))


if __name__ == "__main__":
    main()
