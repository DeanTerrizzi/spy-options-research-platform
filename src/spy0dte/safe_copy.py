"""A safe copy of the data that can't be recorded again, kept off this Mac's disk: in a folder
(a USB stick, an external drive, a cloud drive's folder) or straight in a cloud drive
through rclone (rclone.org: free, works where the cloud's own app doesn't, as Google Drive's
no longer runs on macOS 12).

Each night, after the scoring, every recorded day becomes one zip file there (a day's
quotes compress about 5 to 1), made again when the day's files change (the backup recorder
can fill it later, headlines keep coming in the evening), plus one zip of the settings.

Copied: everything with a day in its name except what the nightly run rebuilds from it
(`NOT_COPIED`): the recordings, headlines, briefings, big moves, the paper trades and their
plans, the model's live opinions, and the day's trading info and warnings. The settings
zip holds the files at the top of `data/` (calendar, hours, picks), the daily history, your
own strategies, and the model's mode. Logs, scores, research, re-tests, and models aren't
copied.

    uv run spy0dte-safe-copy --to "/Volumes/MY USB"  # choose a folder, and copy now
    uv run spy0dte-safe-copy --to gdrive:            # or an rclone remote ("rclone config")
    uv run spy0dte-safe-copy                         # where it goes, and the last copy
    uv run spy0dte-safe-copy restore                 # bring back the files missing here
    uv run spy0dte-safe-copy verify                  # fetch a copy back and check it, now

The destination is saved in `data/safe-copy.json`. When it can't be reached (the USB stick
is out, no internet), the copy waits for the next night; after `STALE_DAYS` days without
one, the night's run sends a notification. A restore never overwrites a file.

A copy nobody has tried to bring back isn't known to work. So every `VERIFY_EVERY` the
nightly run fetches two of the day zips back from the destination (the newest, and an
older one that changes each week) and sets them against the files they were made from
(`verify`): each must open, every file in it must be intact, and each must be the same,
byte for byte, as the one on this disk. The result is kept for the app.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path

from spy0dte.models import ET

STATE_FILE = "safe-copy.json"
FOLDER = "SPY bot data"  # made inside the chosen destination
SETTINGS = "settings"  # the settings zip's name
ABOUT_FILE = "About these files.txt"
# Rebuilt by the nightly run from what is copied (or not needed): never copied.
NOT_COPIED = ("backup", "cost-ideas", "costs", "databento", "dte", "history/alpaca", "history/edge",
              "morning",
              "history/news", "history/news-megacaps", "history/news-stocks", "history/sources",
              "history/fresh", "history/learn",
              "history/reward-risk", "history/signals", "history/time-of-day",
              "ml/records", "ml/walkforward", "models",
              "nightly", "quality",
              "real-prices", "reconcile",
              "research", "scoreboard", "synthetic", "thetadata", "weekly")  # fmt: skip
SETTINGS_FOLDERS = ("custom", "daily")
SETTINGS_FILES = ("ml/mode.json",)
STALE_DAYS = 3
VERIFY_EVERY = timedelta(days=7)  # how often copies are fetched back and checked
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
REMOTE = re.compile(r"[\w-]+:")  # an rclone remote, e.g. "gdrive:" or "gdrive:Backups"
# Where rclone may be when the service's PATH is short.
RCLONE_PATHS = (Path.home() / ".local" / "bin" / "rclone", Path("/opt/homebrew/bin/rclone"),
                Path("/usr/local/bin/rclone"))  # fmt: skip
CLOUDS = {"drive": "Google Drive", "dropbox": "Dropbox", "onedrive": "OneDrive",
          "b2": "Backblaze B2", "s3": "S3", "box": "Box", "pcloud": "pCloud"}  # fmt: skip
ABOUT = """\
A safe copy of the SPY bot's data: what can't be recorded again.

Each YYYY-MM-DD.zip holds one day's files, and settings.zip the settings, laid out as in
the project's data folder. The bot updates them each night.

To bring them back (a new Mac, a lost day), from the project folder:

    uv run spy0dte-safe-copy restore --from "<this folder, or the rclone remote>"

It copies only the files missing from data/, never overwriting one. You can also open a
zip and copy its files into data/ by hand.
"""


def _copied(relative: str) -> bool:
    """Whether a file (its path inside data/) belongs in the day zips."""
    if any(relative == f or relative.startswith(f + "/") for f in NOT_COPIED):
        return False
    return not (relative.startswith("logs/") and relative.endswith(".log"))  # markers only


def day_files(data_dir: Path) -> dict[str, list[Path]]:
    """Each day's files to copy, by day."""
    days: dict[str, list[Path]] = {}
    for path in sorted(data_dir.rglob("*")):
        relative = path.relative_to(data_dir).as_posix()
        if (found := DAY.search(path.name)) and path.is_file() and _copied(relative):
            days.setdefault(found.group(), []).append(path)
    return days


def settings_files(data_dir: Path) -> list[Path]:
    files = [p for p in data_dir.iterdir()
             if p.is_file() and not p.name.startswith(".") and p.name != STATE_FILE]  # fmt: skip
    for folder in SETTINGS_FOLDERS:
        if (data_dir / folder).is_dir():
            files += [p for p in (data_dir / folder).rglob("*") if p.is_file()]
    files += [data_dir / f for f in SETTINGS_FILES if (data_dir / f).is_file()]
    return sorted(files)


def _signature(data_dir: Path, files: list[Path]) -> str:
    """Changes when any of the files does: their names, sizes, and times."""
    digest = hashlib.sha256()
    for path in files:
        info = path.stat()
        digest.update(f"{path.relative_to(data_dir)}|{info.st_size}|{info.st_mtime_ns}\n".encode())
    return digest.hexdigest()[:16]


def _zip(data_dir: Path, files: list[Path], target: Path) -> int:
    """Write the files into a zip. Returns its size."""
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for path in files:
            z.write(path, path.relative_to(data_dir).as_posix())
    return target.stat().st_size


# --- where the copies go ---


class Unreachable(Exception):
    """The destination can't be reached tonight; the message says why."""


class DoesntRestore(Exception):
    """A copy fetched back isn't what was copied; the message says what differs."""


def is_remote(to: str) -> bool:
    return bool(REMOTE.match(to)) and not to.startswith("/")


def rclone() -> str | None:
    """The rclone program, if installed."""
    found = shutil.which("rclone")
    return found or next((str(p) for p in RCLONE_PATHS if p.exists()), None)


def _rclone(*args: str, timeout: float = 120) -> subprocess.CompletedProcess:
    program = rclone()
    if program is None:
        raise Unreachable("rclone isn't installed")
    try:
        return subprocess.run([program, *args], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise Unreachable(
            f"rclone took over {timeout / 60:.0f} minutes (a slow connection?)"
        ) from None


def _why(result: subprocess.CompletedProcess) -> str:
    """rclone's last error line, without its timestamp."""
    lines = [line for line in result.stderr.splitlines() if line.strip()]
    last = lines[-1] if lines else f"exit code {result.returncode}"
    return re.sub(r"^\d{4}/\d\d/\d\d \d\d:\d\d:\d\d \w+\s*:\s*", "", last)[:200]


def remotes() -> dict[str, str]:
    """rclone's remotes, by name ("gdrive:"), with their kind ("drive")."""
    result = _rclone("listremotes", "--long")
    if result.returncode:
        raise Unreachable(f"rclone couldn't list its remotes: {_why(result)}")
    return dict(line.split()[:2] for line in result.stdout.splitlines() if len(line.split()) > 1)


class _Folder:
    def __init__(self, to: str):
        self.root = Path(to)
        self.where = self.root / FOLDER

    def open(self) -> set[str]:
        """Get ready to copy; the names already there."""
        if not self.root.is_dir():
            raise Unreachable(f"{self.root} isn't connected")
        try:
            self.where.mkdir(exist_ok=True)
            return {p.name for p in self.where.iterdir()}
        except OSError as e:
            raise Unreachable(_problem(e, self.where)) from None

    def put(self, local: Path, name: str) -> None:
        """Copy a file in, whole or not at all."""
        part = self.where / f".{name}.part"
        try:
            shutil.copyfile(local, part)
            os.replace(part, self.where / name)
        except OSError as e:
            with contextlib.suppress(OSError):
                part.unlink()
            raise Unreachable(_problem(e, self.where)) from None

    def get(self, name: str, target: Path) -> None:
        """Bring a file back, to `target`."""
        try:
            shutil.copyfile(self.where / name, target)
        except OSError as e:
            raise Unreachable(f"couldn't read {name} in {self.where}: {e.strerror or e}") from None


class _Remote:
    def __init__(self, to: str):
        self.where = f"{to}{FOLDER}" if to.endswith(":") else f"{to.rstrip('/')}/{FOLDER}"

    def open(self) -> set[str]:
        result = _rclone("lsf", "--files-only", self.where)
        if result.returncode == 3:  # no folder yet
            return set()
        if result.returncode:
            raise Unreachable(f"couldn't reach {self.where}: {_why(result)}")
        return set(result.stdout.splitlines())

    def put(self, local: Path, name: str) -> None:
        result = _rclone("copyto", str(local), f"{self.where}/{name}", timeout=900)
        if result.returncode:
            raise Unreachable(f"couldn't upload {name}: {_why(result)}")

    def get(self, name: str, target: Path) -> None:
        result = _rclone("copyto", f"{self.where}/{name}", str(target), timeout=900)
        if result.returncode or not target.exists():
            raise Unreachable(f"couldn't download {name}: {_why(result)}")


def _destination(to: str) -> _Folder | _Remote:
    return _Remote(to) if is_remote(to) else _Folder(to)


def _problem(error: OSError, target: Path) -> str:
    if isinstance(error, PermissionError):
        return (
            f"macOS didn't allow writing to {target}: allow it in System Preferences > "
            "Security & Privacy > Privacy > Files and Folders (or Full Disk Access)"
        )
    return f"couldn't write to {target}: {error.strerror or error}"


def load_state(data_dir: Path) -> dict:
    path = data_dir / STATE_FILE
    try:
        return json.loads(path.read_text()) if path.exists() else {}
    except ValueError:
        return {}


def _save_state(data_dir: Path, state: dict) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / STATE_FILE).write_text(json.dumps(state, indent=1))


def set_destination(data_dir: Path, to: str | Path | None) -> None:
    """Choose where the copies go (None: stop copying): a folder that exists, or an rclone
    remote that's set up."""
    state = load_state(data_dir)
    to = None if to is None else str(to)
    if to is None:
        state.pop("to", None)
        _save_state(data_dir, state)
        return
    if is_remote(to):
        name = to.split(":")[0] + ":"
        try:
            kinds = remotes()
        except Unreachable as e:
            raise ValueError(str(e)) from None
        if name not in kinds:
            raise ValueError(f"rclone has no remote {name} (set one up with: rclone config)")
        place = CLOUDS.get(kinds[name], f"{name} (rclone)")
    else:
        path = Path(to).expanduser().resolve()
        if not path.is_dir():
            raise ValueError(f"{path} isn't a folder (or isn't connected)")
        to, place = str(path), folder_place(str(path))
    if state.get("to") != to:
        state = {"to": to, "place": place, "since": datetime.now(ET).isoformat()}
    _save_state(data_dir, state)


def folder_place(to: str) -> str:
    """A folder's everyday name: "Google Drive", "the drive MY USB", or the folder."""
    if "/CloudStorage/GoogleDrive" in to:
        return "Google Drive"
    if "/CloudStorage/Dropbox" in to or "/Dropbox" in to:
        return "Dropbox"
    if "com~apple~CloudDocs" in to:
        return "iCloud Drive"
    parts = Path(to).parts
    if len(parts) > 2 and parts[1] == "Volumes":
        return f"the drive {parts[2]}"
    return to


# --- each night ---


def update(data_dir: Path, now: datetime | None = None, log=print, notify=False) -> int:
    """Copy each finished day that's new or changed, and the settings, to the chosen
    destination. Returns the zips copied. Never raises for an unreachable destination: it
    notes the problem, and warns (once a day) when copies have stopped for days."""
    from spy0dte.scoreboard import finished

    now = now or datetime.now(ET)
    state = load_state(data_dir)
    if not state.get("to"):
        return 0
    destination = _destination(state["to"])
    written = 0
    try:
        there = destination.open()
        copied, sizes = state.setdefault("copied", {}), state.setdefault("sizes", {})
        jobs = [(d, files) for d, files in day_files(data_dir).items()
                if finished(date.fromisoformat(d), now)]  # fmt: skip
        jobs.append((SETTINGS, settings_files(data_dir)))
        with tempfile.TemporaryDirectory(prefix="spy0dte-copy-") as scratch:
            if ABOUT_FILE not in there:
                (Path(scratch) / ABOUT_FILE).write_text(ABOUT)
                destination.put(Path(scratch) / ABOUT_FILE, ABOUT_FILE)
            for name, files in jobs:
                signature = _signature(data_dir, files)
                if copied.get(name) == signature and f"{name}.zip" in there:
                    continue
                zipped = Path(scratch) / f"{name}.zip"
                size = _zip(data_dir, files, zipped)
                destination.put(zipped, zipped.name)
                zipped.unlink()
                copied[name], sizes[name] = signature, size
                written += 1
                _save_state(data_dir, state)  # each zip counts, even if a later one fails
                if name != SETTINGS:
                    log(f"Safe copy: {name} ({len(files)} files, {size / 1e6:.1f} MB)")
        state["last"] = now.isoformat()
        state.pop("error", None)
    except Unreachable as e:
        state["error"] = str(e)
    if state.get("error"):
        log(f"Safe copy skipped: {state['error']}")
        since = datetime.fromisoformat(state.get("last") or state.get("since") or now.isoformat())
        if notify and now - since > timedelta(days=STALE_DAYS) and \
                state.get("warned") != str(now.date()):  # fmt: skip
            from spy0dte.notify import notify as send

            days = (now - since).days
            send("SPY bot: no safe copy", f"None for {days} days: {state['error']}.")
            state["warned"] = str(now.date())
    _save_state(data_dir, state)
    return written


# --- does a copy come back? ---


def compare(data_dir: Path, zipped: Path, files: list[Path]) -> list[str]:
    """What's wrong with a day's zip, fetched back, set against the files it was made from.
    Nothing, if it opens, every file in it is intact, and each is the same, byte for byte,
    as the one here."""
    expected = {p.relative_to(data_dir).as_posix(): p for p in files}
    problems = []
    try:
        with zipfile.ZipFile(zipped) as z:
            damaged = z.testzip()
            if damaged:
                return [f"{damaged} is damaged in the copy"]
            inside = {m.filename for m in z.infolist() if not m.is_dir()}
            missing = sorted(set(expected) - inside)
            if missing:
                more = f" and {len(missing) - 1} more" if len(missing) > 1 else ""
                problems.append(f"{missing[0]}{more} missing from the copy")
            for name in sorted(inside & set(expected)):
                here = hashlib.sha256(expected[name].read_bytes()).digest()
                if hashlib.sha256(z.read(name)).digest() != here:
                    problems.append(f"{name} in the copy differs from the one here")
    except (zipfile.BadZipFile, OSError, EOFError) as e:
        return [f"the copy can't be opened ({e})"]
    return problems


def verify(
    data_dir: Path, now: datetime | None = None, log=print, force: bool = False
) -> dict | None:
    """Fetch two day zips back from the destination and set them against the files they
    were made from: the newest, and an older one that changes each week. Only days whose
    copy is of the files as they are now are tried (a day changed since is copied again
    first). Returns {"at", "days", "files", "problems", "ok"}, kept for the app; None if
    it isn't due (`VERIFY_EVERY`, unless `force`), no place is chosen, or no copy is
    current; {"skipped": why} if the destination can't be reached (tried again next time)."""
    now = now or datetime.now(ET)
    state = load_state(data_dir)
    if not state.get("to"):
        return None
    last = state.get("verified", {}).get("at")
    if not force and last and now - datetime.fromisoformat(last) < VERIFY_EVERY:
        return None
    days = day_files(data_dir)
    copied = state.get("copied", {})
    current = [d for d in sorted(days) if copied.get(d) == _signature(data_dir, days[d])]
    if not current:
        return None
    older = current[:-1]
    chosen = ([older[now.isocalendar().week % len(older)]] if older else []) + [current[-1]]
    result = {"at": now.isoformat(), "days": chosen, "files": 0, "problems": []}
    try:
        destination = _destination(state["to"])
        with tempfile.TemporaryDirectory(prefix="spy0dte-verify-") as scratch:
            for name in chosen:
                fetched = Path(scratch) / f"{name}.zip"
                destination.get(fetched.name, fetched)
                result["problems"] += [
                    f"{name}: {p}" for p in compare(data_dir, fetched, days[name])
                ]
                result["files"] += len(days[name])
                fetched.unlink()
    except Unreachable as e:
        log(f"Restore test skipped: {e}")
        return {"skipped": str(e)}
    result["ok"] = not result["problems"]
    state = load_state(data_dir)
    state["verified"] = result
    _save_state(data_dir, state)
    if result["ok"]:
        log(f"Restore test: {' and '.join(chosen)} fetched back and matched "
            f"({result['files']} files).")  # fmt: skip
    else:
        log(f"Restore test FAILED: {'; '.join(result['problems'])}")
    return result


def status(data_dir: Path) -> dict:
    """For the app (without reaching the destination): where the copies go, the last one,
    any problem, and how much has been copied."""
    state = load_state(data_dir)
    to = state.get("to")
    days = {k: v for k, v in state.get("sizes", {}).items() if k != SETTINGS}
    if not to:
        connected = False
    elif is_remote(to):
        connected = not state.get("error")
    else:
        connected = Path(to).is_dir()
    return {
        "to": to,
        "place": state.get("place") or (folder_place(to) if to else None),
        "connected": connected,
        "last": state.get("last"),
        "error": state.get("error"),
        "days": len(days),
        "size": sum(days.values()),
        "verified": state.get("verified"),  # the last restore test (verify)
    }


# --- bringing it back ---


def _safe_member(name: str) -> bool:
    path = Path(name)
    return not path.is_absolute() and ".." not in path.parts and bool(path.parts)


def restore(data_dir: Path, source: Path, log=print) -> int:
    """Copy every file in a local safe copy that's missing from data/. Returns how many."""
    folder = source / FOLDER if (source / FOLDER).is_dir() else source
    restored = 0
    for zipped in sorted(folder.glob("*.zip")):
        with zipfile.ZipFile(zipped) as z:
            for member in z.infolist():
                target = data_dir / member.filename
                if member.is_dir() or not _safe_member(member.filename) or target.exists():
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                part = target.with_name(f".{target.name}.part")
                part.write_bytes(z.read(member))
                os.replace(part, target)
                restored += 1
        log(f"{zipped.name}: checked")
    return restored


def restore_from(data_dir: Path, source: str, log=print) -> int:
    """Restore from a folder or an rclone remote (downloaded first)."""
    if not is_remote(source):
        return restore(data_dir, Path(source).expanduser(), log)
    where = _Remote(source).where
    with tempfile.TemporaryDirectory(prefix="spy0dte-restore-") as scratch:
        log(f"Downloading {where}...")
        result = _rclone("copy", where, scratch, timeout=3 * 3600)
        if result.returncode:
            raise Unreachable(f"couldn't download {where}: {_why(result)}")
        return restore(data_dir, Path(scratch), log)


def main() -> None:
    parser = argparse.ArgumentParser(description="A safe copy of the data, off this disk.")
    parser.add_argument("command", nargs="?", default="status",
                        choices=["status", "update", "restore", "verify", "stop"])  # fmt: skip
    parser.add_argument("--to", help="a folder, or an rclone remote like gdrive: (copies now)")
    parser.add_argument("--from", dest="source", help="restore: the folder or rclone remote")
    parser.add_argument("--data", type=Path, default=Path("data"))
    args = parser.parse_args()
    if args.to is not None:
        try:
            set_destination(args.data, args.to)
        except ValueError as e:
            raise SystemExit(f"Can't copy there: {e}.") from None
        args.command = "update"
    if args.command == "stop":
        set_destination(args.data, None)
        print("Safe copies stopped. The copies already made are kept.")
        return
    if args.command == "update":
        if not load_state(args.data).get("to"):
            raise SystemExit('Choose where first: uv run spy0dte-safe-copy --to "<folder>"')
        written = update(args.data)
        print(f"Done: {written} zip{'s' if written != 1 else ''} copied.")
        return
    if args.command == "verify":
        found = verify(args.data, force=True)
        if found is None:
            print("Nothing to test yet: no day's copy is of the files as they are now.")
        return
    if args.command == "restore":
        source = args.source or load_state(args.data).get("to")
        if not source:
            raise SystemExit(
                'Say where the copy is: uv run spy0dte-safe-copy restore --from "<folder>"'
            )
        try:
            count = restore_from(args.data, source)
        except Unreachable as e:
            raise SystemExit(f"Can't restore: {e}.") from None
        print(f"Restored {count} files missing from {args.data}/.")
        return
    s = status(args.data)
    if not s["to"]:
        print('No safe copy yet. Choose where: uv run spy0dte-safe-copy --to "<folder>"')
        return
    where = _destination(s["to"]).where
    print(f"Copying to: {s['place']} ({where}){'' if s['connected'] else ' (not reachable)'}")
    print(f"Last copy: {s['last'] or 'none yet'}")
    print(f"Copied: {s['days']} days, {s['size'] / 1e6:.0f} MB")
    if s["error"]:
        print(f"Problem: {s['error']}")
    tested = s["verified"]
    if tested:
        how = "matched" if tested["ok"] else f"FAILED: {'; '.join(tested['problems'])}"
        print(f"Last restore test: {tested['at'][:10]}, {' and '.join(tested['days'])} {how}")
    else:
        print("Last restore test: none yet (weekly; or now: uv run spy0dte-safe-copy verify)")


if __name__ == "__main__":
    main()
