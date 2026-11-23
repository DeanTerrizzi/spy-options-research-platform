"""Notifications, so you hear about trades and problems without watching a terminal: on the
Mac's screen, and on your phone through ntfy (ntfy.sh, free) when `NTFY_TOPIC` is set in
.env, which is how a backup recorder without a screen (a Raspberry Pi) reaches you.

The topic is like a password: anyone who knows it can read the messages, so make it long
and random (e.g. spybot-7f3k9q2x).

A notification swiped away is gone, so each one is also kept, a line a message, in
`data/messages/YYYY-MM-DD.jsonl` (`record`), for the app's Messages page (`sent`). A backup
recorder keeps its own the same way, and they arrive with the rest of its data.
"""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

from spy0dte.models import ET

NTFY_SERVER = "https://ntfy.sh"
MESSAGES_DIR = "messages"
KEPT_DAYS = 60  # how far back the app's Messages page goes


def record(title: str, message: str, now: datetime | None = None) -> None:
    """Keep a message that was sent: its time (New York), title and text, in the day's file
    under the data folder (the project's, or SPY0DTE_DATA). Only where that folder is
    already there, so nothing is made by a test or a stray run. Never raises."""
    with contextlib.suppress(Exception):
        data_dir = Path(os.environ.get("SPY0DTE_DATA", "data"))
        if not data_dir.is_dir():
            return
        at = (now or datetime.now(ET)).astimezone(ET)
        folder = data_dir / MESSAGES_DIR
        folder.mkdir(exist_ok=True)
        line = json.dumps({"at": at.isoformat(), "title": title, "message": message})
        with open(folder / f"{at.date()}.jsonl", "a") as f:
            f.write(line + "\n")


def sent(data_dir: Path, today: date | None = None, days: int = KEPT_DAYS) -> list[dict]:
    """The messages of the last `days` days, the newest first: {"at", "title", "message",
    "by"}, `by` being "mac" (this machine) or "recorder" (the backup recorder, whose own
    arrive in data/backup/pi/). A line that can't be read is left out."""
    since = (today or datetime.now(ET).date()) - timedelta(days=days)
    places = (
        ("mac", data_dir / MESSAGES_DIR),
        ("recorder", data_dir / "backup" / "pi" / MESSAGES_DIR),
    )
    found = []
    for by, folder in places:
        for path in sorted(folder.glob("*.jsonl")) if folder.is_dir() else []:
            try:
                if date.fromisoformat(path.stem) < since:
                    continue
                lines = path.read_text().splitlines()
            except (OSError, ValueError):
                continue
            for line in lines:
                try:
                    kept = json.loads(line)
                    at = datetime.fromisoformat(kept["at"])
                    found.append({"at": at, "title": str(kept["title"]),
                                  "message": str(kept["message"]), "by": by})  # fmt: skip
                except (ValueError, KeyError, TypeError):
                    continue
    found.sort(key=lambda m: m["at"], reverse=True)
    return [m | {"at": m["at"].isoformat()} for m in found]


def notify(title: str, message: str) -> None:
    """Show a notification on this Mac, and on your phone if ntfy is set up; and keep it
    (`record`). Never raises: it's only a courtesy."""
    record(title, message)
    if sys.platform == "darwin":
        # JSON string escapes (\" \\ \n) are also valid in AppleScript strings.
        text = json.dumps(message, ensure_ascii=False)
        heading = json.dumps(title, ensure_ascii=False)
        script = f"display notification {text} with title {heading}"
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run(["osascript", "-e", script], capture_output=True, timeout=10)
    if topic := os.environ.get("NTFY_TOPIC", "").strip():
        push(topic, title, message)


def push(topic: str, title: str, message: str) -> None:
    """Send to an ntfy topic. Never raises."""
    request = urllib.request.Request(
        f"{os.environ.get('NTFY_SERVER', NTFY_SERVER)}/{topic}",
        data=message.encode(),
        headers={"Title": title.encode("ascii", "replace").decode()},  # headers are ASCII
        method="POST",
    )
    with contextlib.suppress(Exception):
        urllib.request.urlopen(request, timeout=10).close()
