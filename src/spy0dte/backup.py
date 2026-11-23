"""The backup recorder: a second machine (a Raspberry Pi) records the same market data, so a
day the Mac missed, in part or whole, is still complete.

The Pi runs `spy0dte-daily run --record-only` (daily.py) and syncs its data folder, one way,
into the Mac's `data/backup/pi/` (Syncthing). The Mac's own recording always comes first:
each night, before the scoring, `update` compares each finished day's two recordings and
fills only what the Mac is missing:

- a whole day the Mac didn't record: the Pi's day is copied in;
- minutes of the session with no SPY quote on the Mac (asleep, offline): the Pi's quotes,
  5-second bars, option snapshots, and order flow from those minutes are inserted where they
  belong, the Mac's own rows staying in the order it recorded them (a quote the Mac saw late
  still counts from when it saw it, as the loaders require);
- related-markets and pre-market candles, headlines, the briefing, and the day's hours that
  the Mac lacks.

Every fill is logged in `data/backup/state.json` with the minutes it covered, the Mac's
original file is kept gzipped in `data/backup/originals/`, and the day's saved scores,
machine-learning records, exit-lab results, and live-vs-backtest check are cleared so the
nightly run redoes them on the fuller data. A day filled after live trading (the Mac was
asleep) will show backtest trades the live bot couldn't make.

The evening run also looks after the recorder itself:

- After the Mac slept through the close, the rest of the Pi's day arrives a minute or two
  after it wakes: `evening` waits for that (`wait_for`, once a day), so the night's scoring
  uses the filled day. A day is whole when each of its files was written up to the close
  (`short`), which either recorder noted that morning (`closes`).
- If the Pi's day is still missing or cut short when the run ends, the owner is told once
  (`tell_if_missed`): a Pi without power can't say so itself. `health` says how it's doing
  for the app's morning checklist, from its last sign of life (it collects headlines every
  few minutes, day and night).
- The code the recorder runs is sent to it when it differs (`sync_code`: rsync over SSH with
  the Mac's key, to the host kept in `data/backup/recorder.json`), so the two recorders
  stay the same program. New code waits beside the old and is put in place only once it
  starts there, and never while the recorder is recording (`place_script`): a change that
  can't run on the Pi, or half arrived, never stops the backup. `.env` is never sent: copy
  it by hand when it changes.

- The evening run also asks the recorder how the machine itself is (`check_health`: one
  SSH call): how hot it is, whether its power has dipped or it has slowed itself down (the
  Pi's firmware keeps count), the room on its card, its free memory, and its clock against
  this Mac's. A weak power supply or a clock adrift spoils a recording quietly, days before
  anything stops. Each reading is kept (`data/backup/health.json`), `device` gives the
  latest to the app, and the owner is told once when a new trouble appears.

And the recorder looks after the Mac: while the Mac's service runs in the session it says so
to the recorder every minute (`say_alive`), and when that stops, the recorder tells the
owner's phone (`daily.mac_alert`). A Mac that's asleep can't say so itself.

    uv run spy0dte-backup            # each day's comparison and fills
    uv run spy0dte-backup update     # compare and fill new days now (the nightly run does)
    uv run spy0dte-backup sync --host pi@spybot-pi.local   # where the recorder is; send its code
    uv run spy0dte-backup health     # ask the recorder how the machine itself is, now
"""

from __future__ import annotations

import argparse
import csv
import fcntl
import gzip
import json
import shlex
import shutil
import subprocess
import sys
import time as clock
from collections.abc import Iterable
from datetime import date, datetime, time, timedelta
from pathlib import Path

from spy0dte.models import ET

BACKUP_DIR = Path("backup") / "pi"
STATE_FILE = Path("backup") / "state.json"
ORIGINALS_DIR = Path("backup") / "originals"
RECORDER_FILE = Path("backup") / "recorder.json"  # where the recorder is reached; what's been said
PATIENCE = 300  # seconds the evening run waits (once a day) for the recorder's day to arrive
WHOLE_WITHIN = timedelta(minutes=2)  # of the close: a file last written this late holds the day
ARRIVING = timedelta(minutes=10)  # in the session, the newest of its day's files is this fresh
QUIET_BUSY, QUIET_IDLE = timedelta(minutes=20), timedelta(minutes=90)  # between signs of life
IN_TOUCH = timedelta(minutes=40)  # after the close: a sign of life this fresh, and it's on
CATCHING_UP = timedelta(minutes=5)  # after this Mac wakes, the recorder's news is on its way
SSH = ("ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10")
SENT = ("pyproject.toml", "uv.lock", ".python-version", "README.md")  # with src/: what it runs
INSTALLS = {"pyproject.toml", "uv.lock", ".python-version"}  # a change here: install again
STAGED = ".next"  # on the recorder: where new code waits until it's known to start there
ALIVE_FILE = ".mac-alive"  # in the recorder's project folder: touched while the Mac's bot runs
HEALTH_FILE = Path("backup") / "health.json"  # the machine's own readings, the latest last
HEALTH_KEPT = 90  # readings (an evening each: about four months)
HEALTH_FRESH = timedelta(days=4)  # a reading older than this says nothing about now
HOT = 80.0  # degrees C: about where a Pi starts slowing itself down
LOW_DISK, LOW_MEMORY = 2.0, 100  # GB left on its card; MB of memory it could still use
CLOCK_OFF = 2.0  # seconds between its clock and this Mac's before its timestamps are doubted
# What the recorder is asked, one answer a line. `vcgencmd` is the Pi's own firmware tool;
# on another kind of machine those two lines come back empty and are left out.
HEALTH_SCRIPT = """\
echo "throttled=$(vcgencmd get_throttled 2>/dev/null | cut -d= -f2)"
echo "temp=$(vcgencmd measure_temp 2>/dev/null | tr -dc '0-9.')"
df -Pk "$HOME" | awk 'NR==2 {print "disk_free_kb=" $4; print "disk_total_kb=" $2}'
awk '/^MemTotal/ {print "mem_total_kb=" $2} /^MemAvailable/ {print "mem_free_kb=" $2}' /proc/meminfo
echo "booted=$(awk '/^btime/ {print $2}' /proc/stat)"
echo "synced=$(timedatectl show -p NTPSynchronized --value 2>/dev/null)"
echo "now=$(date +%s.%N)"
"""
# The firmware's count (get_throttled), as bits: what's so now, and what has been at any
# time since the Pi was started.
POWER_LOW_NOW, POWER_DIPPED = 1 << 0, 1 << 16
SLOWED_NOW = (1 << 1) | (1 << 2) | (1 << 3)  # capped, throttled, or at its soft heat limit
SLOWED_SINCE = (1 << 17) | (1 << 18) | (1 << 19)
BUSY, STOPS, LACKS = 75, 70, 71  # the recorder's answers when new code isn't put in place
SESSION_FROM, SESSION_UNTIL = time(9, 20), time(16, 0)
# Files filled by time: their time column. Rows inside the Mac's gaps come from the Pi.
TIMED = {"quotes": "ts", "bars": "start", "options": "ts", "flow": "start"}
# Of those, the ones whose rows are named by what they describe, not by when they arrived:
# a candle by its start, a snapshot by its minute and option. The Mac can hold such a row
# for a minute it had no quote in (the feed sends the candles it missed when it reconnects),
# so the Pi's copy of one the Mac has is left out. Quotes are stamped as they arrive.
NAMED = {"bars": ("start",), "options": ("ts", "symbol"), "flow": ("start",)}
# Files filled by key: rows (by these columns) the Mac doesn't have.
KEYED = {"context": ("symbol", "start"), "premarket": ("start",), "headlines": ("source", "title")}
# A day's saved results, redone after its data changes.
DERIVED = ("scoreboard/{d}.json", "ml/records/{d}.json", "ml/walkforward/{d}.json",
           "research/{d}.npz", "reconcile/{d}.json", "cost-ideas/{d}.json")  # fmt: skip


def _read(path: Path) -> tuple[list[str], list[list[str]]]:
    """A CSV's header and rows, minus a cut-off last line."""
    if not path.exists():
        return [], []
    text = path.read_text()
    lines = text[: text.rfind("\n") + 1].splitlines()
    if not lines:
        return [], []
    rows = list(csv.reader(lines))
    return rows[0], rows[1:]


def _write(path: Path, header: list[str], rows: list[list[str]]) -> None:
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)
    tmp.replace(path)


def _minute(ts: str) -> datetime:
    return datetime.fromisoformat(ts).astimezone(ET).replace(second=0, microsecond=0)


def spy_minutes(path: Path) -> dict[datetime, float]:
    """The session's minutes with an SPY quote, and SPY's last midpoint in each."""
    minutes: dict[datetime, float] = {}
    header, rows = _read(path)
    if not header:
        return minutes
    for ts, symbol, bid, ask in rows:
        if symbol != "SPY":
            continue
        try:
            m = _minute(ts)
            if SESSION_FROM <= m.time() < SESSION_UNTIL:
                minutes[m] = (float(bid) + float(ask)) / 2
        except ValueError:
            continue
    return minutes


def gaps(mac: set[datetime], pi: set[datetime]) -> list[tuple[datetime, datetime]]:
    """Runs of minutes the Pi has and the Mac doesn't, as [start, end) windows."""
    windows: list[tuple[datetime, datetime]] = []
    for m in sorted(pi - mac):
        if windows and windows[-1][1] == m:
            windows[-1] = (windows[-1][0], m + timedelta(minutes=1))
        else:
            windows.append((m, m + timedelta(minutes=1)))
    return windows


def compare(data_dir: Path, day: date) -> dict:
    """How the Mac's and the Pi's recordings of `day` compare, minute by minute."""
    mac = spy_minutes(data_dir / "quotes" / f"{day}.csv")
    pi = spy_minutes(data_dir / BACKUP_DIR / "quotes" / f"{day}.csv")
    both = sorted(set(mac) & set(pi))
    diffs = sorted(abs(mac[m] - pi[m]) for m in both)
    return {
        "mac_minutes": len(mac),
        "pi_minutes": len(pi),
        "both": len(both),
        "mac_only": len(set(mac) - set(pi)),
        "pi_only": [(a.isoformat(), b.isoformat()) for a, b in gaps(set(mac), set(pi))],
        "median_diff": round(diffs[len(diffs) // 2], 4) if diffs else None,
        "max_diff": round(diffs[-1], 4) if diffs else None,
    }


# --- filling ---


def _keep_original(data_dir: Path, kind: str, path: Path) -> None:
    target = data_dir / ORIGINALS_DIR / kind / f"{path.name}.gz"
    if path.exists() and not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "rb") as src, gzip.open(target, "wb") as dst:
            shutil.copyfileobj(src, dst)


def fill_timed(data_dir: Path, kind: str, day: date, windows: list) -> int:
    """Insert the Pi's rows from `windows` into the Mac's file for `day`, each where its time
    falls, leaving the Mac's rows in their recorded order. A row the Mac already has (`NAMED`)
    isn't added again: on 2026-10-12 the Mac, half asleep, had no quotes for 81 minutes but
    was sent every candle of them later, and adding the Pi's too left the file with 878
    candles twice and out of order, which the scoring refuses. Returns rows added."""
    mac_path = data_dir / kind / f"{day}.csv"
    header, pi_rows = _read(data_dir / BACKUP_DIR / kind / f"{day}.csv")
    if not header or not windows:
        return 0
    column = header.index(TIMED[kind])
    blocks: list[list[list[str]]] = [[] for _ in windows]
    for row in pi_rows:
        try:
            ts = datetime.fromisoformat(row[column])
        except (ValueError, IndexError):
            continue
        for i, (start, end) in enumerate(windows):
            if start <= ts < end:
                blocks[i].append(row)
                break
    added = sum(len(b) for b in blocks)
    if not added:
        return 0
    mac_header, mac_rows = _read(mac_path)
    if mac_header and mac_header != header:
        return 0  # a different layout (e.g. an older recorder): leave it alone

    def when(row: list[str]) -> datetime | None:
        try:
            return datetime.fromisoformat(row[column])
        except (ValueError, IndexError):
            return None

    if kind in NAMED:  # only what the Mac lacks, each row put where its own time falls
        named = [header.index(c) for c in NAMED[kind]]
        have = {tuple(row[c] for c in named) for row in mac_rows if len(row) > max(named)}
        new = [row for b in blocks for row in b if tuple(row[c] for c in named) not in have]
        if not new:
            return 0
        _keep_original(data_dir, kind, mac_path)
        out, i = [], 0
        for row in mac_rows:
            ts = when(row)
            while i < len(new) and ts is not None and when(new[i]) < ts:
                out.append(new[i])
                i += 1
            out.append(row)
        out += new[i:]
        mac_path.parent.mkdir(parents=True, exist_ok=True)
        _write(mac_path, header, out)
        return len(new)

    _keep_original(data_dir, kind, mac_path)
    out, i, latest = [], 0, None
    for row in mac_rows:
        ts = when(row)
        if ts is not None:
            latest = ts if latest is None or ts > latest else latest
        while i < len(windows) and latest is not None and latest >= windows[i][0]:
            out += blocks[i]
            i += 1
        out.append(row)
    for block in blocks[i:]:
        out += block
    mac_path.parent.mkdir(parents=True, exist_ok=True)
    _write(mac_path, header, out)
    return added


def fill_keyed(data_dir: Path, kind: str, name: str) -> int:
    """Add the Pi's rows (by key) the Mac's file lacks, sorted by the key. Returns rows added."""
    mac_path = data_dir / kind / name
    header, pi_rows = _read(data_dir / BACKUP_DIR / kind / name)
    if not header:
        return 0
    mac_header, mac_rows = _read(mac_path)
    if mac_header and mac_header != header:
        return 0
    idx = [header.index(k) for k in KEYED[kind]]
    have = {tuple(r[i] for i in idx) for r in mac_rows}
    new = [r for r in pi_rows if tuple(r[i] for i in idx) not in have]
    if not new:
        return 0
    _keep_original(data_dir, kind, mac_path)
    first = header.index("seen") if kind == "headlines" else idx[-1]
    rows = sorted(mac_rows + new, key=lambda r: (r[first], *(r[i] for i in idx)))
    mac_path.parent.mkdir(parents=True, exist_ok=True)
    _write(mac_path, header, rows)
    return len(new)


def _copy_missing(data_dir: Path, relative: str) -> bool:
    source, target = data_dir / BACKUP_DIR / relative, data_dir / relative
    if source.exists() and not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        return True
    return False


def _sessions(data_dir: Path, day: date) -> bool:
    """The day's open and close from the Pi, if the Mac didn't note them."""
    header, rows = _read(data_dir / "sessions.csv")
    if any(r and r[0] == str(day) for r in rows):
        return False
    pi_header, pi_rows = _read(data_dir / BACKUP_DIR / "sessions.csv")
    found = [r for r in pi_rows if r and r[0] == str(day)]
    if not found:
        return False
    _write(data_dir / "sessions.csv", header or pi_header, sorted(rows + found))
    return True


def fill_day(data_dir: Path, day: date) -> dict:
    """Fill the Mac's `day` from the Pi's; returns what was filled."""
    whole = not (data_dir / "quotes" / f"{day}.csv").exists()
    report = compare(data_dir, day)
    windows = [(datetime.fromisoformat(a), datetime.fromisoformat(b)) for a, b in report["pi_only"]]
    added: dict[str, int] = {}
    for kind in TIMED:
        if whole:
            if _copy_missing(data_dir, f"{kind}/{day}.csv"):
                added[kind] = -1  # the whole file
        elif n := fill_timed(data_dir, kind, day, windows):
            added[kind] = n
    for kind in ("context", "premarket", "headlines"):
        if n := fill_keyed(data_dir, kind, f"{day}.csv"):
            added[kind] = n
    for relative in (f"briefings/{day}.json", f"briefings/early/{day}.json"):
        if _copy_missing(data_dir, relative):
            added[relative.split("/")[0]] = 1
    if _sessions(data_dir, day):
        added["sessions"] = 1
    market = {k for k in added if k in TIMED or k in ("context", "premarket")}
    if market or "briefings" in added or "headlines" in added:
        for pattern in DERIVED:  # redone by the nightly run on the fuller data
            (data_dir / pattern.format(d=day)).unlink(missing_ok=True)
        cache = data_dir / "weekly" / "coverage.json"
        if cache.exists():
            known = json.loads(cache.read_text())
            known.pop(str(day), None)
            cache.write_text(json.dumps(known))
    gap_minutes = sum(int((b - a).total_seconds() // 60) for a, b in windows)
    return {
        "whole_day": whole and "quotes" in added,
        "windows": [] if whole else report["pi_only"],
        "minutes": report["pi_minutes"] if whole else gap_minutes,
        "rows": added,
    }


# --- the nightly step ---


def _pi_stamp(data_dir: Path, day: date) -> float:
    """When the Pi's files for `day` last changed (0 if it has none)."""
    folder = data_dir / BACKUP_DIR
    return max((p.stat().st_mtime for p in folder.glob(f"*/{day}.*") if p.is_file()), default=0.0)


def _mac_recording(data_dir: Path) -> bool:
    """Whether the Mac's live recorder is running (its files are still being written)."""
    lock = data_dir / "logs" / "live.lock"
    if not lock.exists():
        return False
    with open(lock) as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(f, fcntl.LOCK_UN)
        return False


def load_state(data_dir: Path) -> dict:
    path = data_dir / STATE_FILE
    return json.loads(path.read_text()) if path.exists() else {}


def update(data_dir: Path, now: datetime | None = None, log=print) -> list[date]:
    """Compare and fill each finished day the Pi has recorded that's new, or changed since
    (Syncthing may bring it later). Returns the days filled."""
    from spy0dte.scoreboard import finished

    folder = data_dir / BACKUP_DIR / "quotes"
    if not folder.exists() or _mac_recording(data_dir):
        return []
    now = now or datetime.now(ET)
    state = load_state(data_dir)
    filled = []
    for path in sorted(folder.glob("*.csv")):
        day = date.fromisoformat(path.stem)
        stamp = _pi_stamp(data_dir, day)
        if not finished(day, now) or state.get(str(day), {}).get("pi_stamp") == stamp:
            continue
        before = compare(data_dir, day)
        result = fill_day(data_dir, day)
        # What the Mac itself missed, kept across later looks (once filled, its file has it)
        was = state.get(str(day), {})
        missed_here = sorted({tuple(w) for w in [*was.get("mac_gaps", []), *before["pi_only"]]})
        state[str(day)] = {
            "pi_stamp": stamp,
            "checked": now.isoformat(),
            "compared": before,
            "filled": result,
            "mac_gaps": [list(w) for w in missed_here],
        }
        if was.get("copied") or was.get("filled", {}).get("whole_day") or result["whole_day"]:
            state[str(day)]["copied"] = True  # the Mac's day is the recorder's own (kept too)
        if result["rows"]:
            filled.append(day)
            what = "the whole day" if result["whole_day"] else f"{result['minutes']} minutes"
            log(f"{day}: filled {what} from the backup recorder ({', '.join(result['rows'])})")
        else:
            log(f"{day}: the backup recorder agrees; nothing to fill")
    (data_dir / STATE_FILE).parent.mkdir(parents=True, exist_ok=True)
    (data_dir / STATE_FILE).write_text(json.dumps(state, indent=1))
    return filled


def heard(data_dir: Path) -> datetime | None:
    """When the recorder last wrote something that has arrived here (Syncthing keeps its
    files' own times): its latest sign of life."""
    newest = 0.0
    for path in (data_dir / BACKUP_DIR).rglob("*"):
        try:
            if path.is_file():
                newest = max(newest, path.stat().st_mtime)
        except OSError:  # (Syncthing moved it into place as we looked)
            continue
    return datetime.fromtimestamp(newest, ET) if newest else None


def status(data_dir: Path) -> dict:
    """For the app: when the Pi's data last arrived, and each day's comparison and fills."""
    last = heard(data_dir)
    state = load_state(data_dir)
    return {
        "set_up": (data_dir / BACKUP_DIR).exists(),
        "last_sync": last.isoformat() if last else None,
        "days": [{"day": d, **v} for d, v in sorted(state.items(), reverse=True)],
    }


# --- looking after the recorder itself ---


def recorder(data_dir: Path) -> dict:
    """What's kept about the recorder: where it's reached ("host", "folder"), and the days
    the evening run last waited for it ("waited") and told the owner its day was short
    ("alerted"). Empty if nothing is."""
    try:
        return json.loads((data_dir / RECORDER_FILE).read_text())
    except (OSError, ValueError):
        return {}


def remember(data_dir: Path, **changes) -> dict:
    kept = recorder(data_dir) | changes
    path = data_dir / RECORDER_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_suffix(".tmp")
    scratch.write_text(json.dumps(kept, indent=1))
    scratch.replace(path)
    return kept


def _written(path: Path) -> datetime | None:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime, ET)
    except OSError:
        return None


def closes(data_dir: Path, day: date) -> datetime:
    """When `day`'s session ends, as either recorder noted it that morning (`sessions.csv`
    knows a half day); 4 PM if neither did."""
    for folder in (data_dir, data_dir / BACKUP_DIR):
        for row in _read(folder / "sessions.csv")[1]:
            if len(row) >= 3 and row[0] == str(day):
                try:
                    return datetime.combine(day, time.fromisoformat(row[2]), tzinfo=ET)
                except ValueError:
                    break
    return datetime.combine(day, SESSION_UNTIL, tzinfo=ET)


def fed_neither(data_dir: Path, day: date) -> list[str]:
    """The kinds of `day` that neither machine has, though this Mac recorded the day itself:
    what the feed sent to nobody. On 2026-10-12 no order flow reached either machine, and
    the recorder was blamed for it. That's the day's lack (`quality.py` says so of the
    Mac's day), not the recorder's, so once its day has had time to arrive it isn't asked
    for them (`short`'s `spare`). A day copied whole from the recorder says nothing of its
    own, so nothing is spared then."""
    if not (data_dir / "quotes" / f"{day}.csv").exists():
        return []
    known = load_state(data_dir).get(str(day), {})
    if known.get("copied") or known.get("filled", {}).get("whole_day"):
        return []
    folders = (data_dir, data_dir / BACKUP_DIR)
    return [k for k in TIMED if not any((f / k / f"{day}.csv").exists() for f in folders)]


def short(data_dir: Path, day: date, spare: Iterable[str] = ()) -> str | None:
    """How the recorder's `day` falls short of the session, of what has arrived, in a few
    words; None if it's whole. The recorder closes its quotes, bars, options and order flow
    at the close, so a file last written within minutes of it holds the session; a copy
    that arrived while the day was still being recorded ends earlier (Syncthing keeps a
    file's own time). `spare`: kinds not to ask of it (`fed_neither`)."""
    kinds = [kind for kind in TIMED if kind not in spare]
    ends = {kind: _written(data_dir / BACKUP_DIR / kind / f"{day}.csv") for kind in kinds}
    lacking = [kind for kind, end in ends.items() if end is None]
    if len(lacking) == len(ends):
        return "is missing"
    if lacking:
        return f"lacks its {' and '.join(lacking)}"
    earliest = min(ends.values())
    if earliest >= closes(data_dir, day) - WHOLE_WITHIN:
        return None
    return f"stops at {earliest:%-I:%M %p}"


def wait_for(
    data_dir: Path, day: date, patience: int = PATIENCE, sleep=clock.sleep, log=print
) -> bool:
    """Give the recorder's `day` time to arrive. After the Mac slept through the close,
    Syncthing brings the rest of it a minute or two after the Mac wakes; filled before the
    scoring, the night's results are of the whole day. Returns whether it's here. It doesn't
    wait for a day neither machine recorded (headlines alone, as on a weekend, aren't one)."""
    folder = data_dir / BACKUP_DIR
    recorded = [data_dir / "quotes", *(folder / kind for kind in TIMED)]
    if not folder.exists() or not any((f / f"{day}.csv").exists() for f in recorded):
        return False
    waited = 0
    while short(data_dir, day):
        if waited >= patience:
            return False
        if not waited:
            log(f"Waiting up to {patience} seconds for the backup recorder's {day} to arrive...")
        sleep(10)
        waited += 10
    if waited:
        log(f"The backup recorder's {day} arrived after {waited} seconds.")
    return True


def missed(data_dir: Path, day: date, now: datetime) -> str | None:
    """What the recorder didn't send of `day`, a day the Mac recorded: a sentence or two for
    an alert. None if its day is whole, or there's no recorder, or the Mac has no recording
    to say it was a trading day. What the feed sent neither machine isn't its to send."""
    if not (data_dir / BACKUP_DIR).exists() or not (data_dir / "quotes" / f"{day}.csv").exists():
        return None
    falls = short(data_dir, day, fed_neither(data_dir, day))
    if falls is None:
        return None
    last = heard(data_dir)
    if last is not None and now - last <= IN_TOUCH:  # still sending, so it's on
        return (
            f"The backup recorder is on, but its recording of {day:%A} {falls}: the recorder "
            "on it needs a look."
        )
    since = f", and nothing has come from it since {last:%A at %-I:%M %p}" if last else ""
    return (
        f"The backup recorder's recording of {day:%A} {falls}{since}. Check that the Pi has "
        "power and its lights are on, and that Syncthing is running on this Mac."
    )


def health(data_dir: Path, now: datetime, woke: datetime | None = None) -> dict | None:
    """For the app's checklist: {"level": "ok" / "warn" / "wait", "detail", "heard"}; None if
    there's no recorder. It collects headlines every five minutes on a weekday from 4 AM to
    the close and every half hour otherwise, so a silence of several of those means it's off
    or out of touch. `woke`: when this Mac last woke, if it can say: for a few minutes after,
    the recorder's news is still on its way, and nothing is called late."""
    if not (data_dir / BACKUP_DIR).exists():
        return None
    last = heard(data_dir)
    if last is None:
        return {"level": "wait", "detail": "Set up; nothing has arrived from it yet", "heard": None}
    out = {"heard": last.isoformat()}

    def late(detail: str) -> dict:
        if woke is not None and timedelta(0) <= now - woke < CATCHING_UP:
            return out | {"level": "wait", "detail": "This Mac just woke: its news is on the way"}
        return out | {"level": "warn", "detail": detail}

    local = now.astimezone(ET)
    today, weekday = local.date(), local.weekday() < 5
    busy = weekday and time(4, 0) <= local.time() < SESSION_UNTIL
    if now - last > (QUIET_BUSY if busy else QUIET_IDLE):
        return late(
            f"Nothing from it since {last:%a %-I:%M %p}: check that the Pi has power, and "
            "that Syncthing is running on this Mac"
        )
    # In the session, with the Mac recording: is the Pi's recording of today arriving too?
    recording = datetime.combine(today, time(9, 35), tzinfo=ET) <= local < closes(data_dir, today)
    if weekday and recording and (data_dir / "quotes" / f"{today}.csv").exists():
        theirs = [_written(data_dir / BACKUP_DIR / kind / f"{today}.csv") for kind in TIMED]
        newest = max((t for t in theirs if t is not None), default=None)
        if newest is None or now - newest > ARRIVING:
            return late("It's on, but its recording of today isn't arriving")
        return out | {"level": "ok", "detail": "Recording alongside this Mac"}
    return out | {"level": "ok", "detail": "On and in touch"}


def evening(
    data_dir: Path,
    now: datetime | None = None,
    log=print,
    patience: int = PATIENCE,
    sleep=clock.sleep,
) -> list[date]:
    """The evening run's first step: if today is over, give the recorder's day time to
    arrive (once a day: a run repeated that evening doesn't wait again), then fill the Mac's
    gaps from it (`update`). Returns the days filled."""
    from spy0dte.scoreboard import finished

    now = now or datetime.now(ET)
    today = now.astimezone(ET).date()
    if finished(today, now) and not _mac_recording(data_dir):
        given = recorder(data_dir).get("waited") == str(today)
        here = wait_for(data_dir, today, 0 if given else patience, sleep, log)
        if not here and not given and (data_dir / BACKUP_DIR).exists():
            remember(data_dir, waited=str(today))
    return update(data_dir, now, log)


def tell_if_missed(data_dir: Path, now: datetime | None = None, tell=None, log=print) -> str | None:
    """The evening run's last look, when the recorder has had the whole run to catch up:
    if today's recording from it is missing or cut short, say so, and tell the owner once a
    day through `tell(title, message)`. Returns what was said."""
    from spy0dte.scoreboard import finished

    now = now or datetime.now(ET)
    today = now.astimezone(ET).date()
    if not finished(today, now) or _mac_recording(data_dir):
        return None
    problem = missed(data_dir, today, now)
    if problem:
        log(problem)
        if tell is not None and recorder(data_dir).get("alerted") != str(today):
            tell("SPY bot backup recorder", problem)
            remember(data_dir, alerted=str(today))
    return problem


def read_health(answer: str, asked: datetime, took: float = 0.0) -> dict:
    """The recorder's answer to `HEALTH_SCRIPT` as a reading: {"at", "temp_c", "throttled",
    "disk_free_gb", "disk_total_gb", "mem_free_mb", "mem_total_mb", "booted", "synced",
    "clock_off"}, each None where the machine didn't say. `asked`: when this Mac asked;
    `took`: how long the answer took. Its clock is read last, so nearly all of that wait
    came before the reading: the two clocks are compared as of the answer's arrival."""
    said = dict(line.split("=", 1) for line in answer.splitlines() if "=" in line)

    def number(key: str, scale: float = 1.0) -> float | None:
        try:
            return float(said[key]) / scale
        except (KeyError, ValueError):
            return None

    try:
        throttled = int(said.get("throttled", ""), 16)
    except ValueError:
        throttled = None
    booted, theirs = number("booted"), number("now")
    ours = asked.timestamp() + took
    gb, mb = 1024 * 1024, 1024
    return {
        "at": asked.astimezone(ET).isoformat(),
        "temp_c": number("temp"),
        "throttled": throttled,
        "disk_free_gb": _rounded(number("disk_free_kb", gb), 1),
        "disk_total_gb": _rounded(number("disk_total_kb", gb), 1),
        "mem_free_mb": _rounded(number("mem_free_kb", mb), 0),
        "mem_total_mb": _rounded(number("mem_total_kb", mb), 0),
        "booted": datetime.fromtimestamp(booted, ET).isoformat() if booted else None,
        "synced": {"yes": True, "no": False}.get(said.get("synced", "").strip()),
        "clock_off": _rounded(theirs - ours, 1) if theirs else None,
    }


def _rounded(value: float | None, places: int) -> float | None:
    return None if value is None else round(value, places)


def troubles(reading: dict) -> list[str]:
    """What's wrong with the recorder's machine by a reading, each in a sentence; [] if
    nothing is. The firmware's "since it started" marks stay until the Pi is restarted."""
    if reading.get("error"):
        return []  # it couldn't be asked: that's the checklist's "Backup recorder" line
    found = []
    flags = reading.get("throttled") or 0
    try:
        since = f" since it was started on {datetime.fromisoformat(reading['booted']):%a %b %-d}"
    except (KeyError, TypeError, ValueError):
        since = " since it was started"
    supply = "its power supply or cable is too weak (a Pi 3 needs 5V at 2.5A)"
    if flags & POWER_LOW_NOW:
        found.append(f"Its power is too low right now: {supply}")
    elif flags & POWER_DIPPED:
        found.append(f"Its power has dipped{since}: {supply}")
    temp = reading.get("temp_c")
    hot = f" ({temp:.0f}°C)" if temp is not None else ""
    if flags & SLOWED_NOW:
        found.append(f"It has slowed itself down{hot}: too hot, or short of power. Give it air")
    elif flags & SLOWED_SINCE:
        found.append(f"It has slowed itself down at some point{since}: too hot, or short of power")
    elif temp is not None and temp >= HOT:
        found.append(f"It's at {temp:.0f}°C, about where it starts slowing down: give it air")
    free = reading.get("disk_free_gb")
    if free is not None and free < LOW_DISK:
        found.append(f"Its card is nearly full: {free:.1f} GB left")
    memory = reading.get("mem_free_mb")
    if memory is not None and memory < LOW_MEMORY:
        found.append(f"It's short of memory: {memory:.0f} MB left")
    off = reading.get("clock_off")
    if off is not None and abs(off) > CLOCK_OFF:
        way = "ahead of" if off > 0 else "behind"
        found.append(f"Its clock is {abs(off):.0f} seconds {way} this Mac's: so are its timestamps")
    elif reading.get("synced") is False:
        found.append("Its clock isn't being kept in step: it has reached no time server")
    return found


def well(reading: dict) -> str:
    """A reading with nothing wrong, in a line: "50°C, power steady, 25 GB free, clock in
    step"."""
    parts = []
    if reading.get("temp_c") is not None:
        parts.append(f"{reading['temp_c']:.0f}°C")
    if reading.get("throttled") is not None:
        parts.append("power steady")
    if reading.get("disk_free_gb") is not None:
        parts.append(f"{reading['disk_free_gb']:.0f} GB free")
    if reading.get("clock_off") is not None or reading.get("synced"):
        parts.append("clock in step")
    return ", ".join(parts) or "it answered"


def readings(data_dir: Path) -> list[dict]:
    """The readings kept, the oldest first."""
    try:
        found = json.loads((data_dir / HEALTH_FILE).read_text())
    except (OSError, ValueError):
        return []
    return found if isinstance(found, list) else []


def check_health(
    data_dir: Path, run=subprocess.run, now: datetime | None = None, timer=clock.monotonic
) -> dict | None:
    """Ask the recorder how its machine is, keep the reading, and return it with its
    "troubles". None without a recorder's address; {"at", "error"} if it couldn't be asked
    (kept too: a string of those is a finding). Never raises."""
    kept = recorder(data_dir)
    if not kept.get("host"):
        return None
    asked, began = now or datetime.now(ET), timer()
    try:
        said = run([*SSH, kept["host"], HEALTH_SCRIPT], capture_output=True, text=True, timeout=45)
        problem = None if said.returncode == 0 else (said.stderr or "").strip().splitlines()[-1:]
        problem = None if problem is None else (problem[0] if problem else "it refused")
    except (OSError, subprocess.SubprocessError) as e:
        problem = type(e).__name__
    if problem is None:
        reading = read_health(said.stdout or "", asked, timer() - began)
    else:
        reading = {"at": asked.astimezone(ET).isoformat(), "error": f"couldn't ask it ({problem})"}
    path = data_dir / HEALTH_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_suffix(".tmp")
    scratch.write_text(json.dumps([*readings(data_dir), reading][-HEALTH_KEPT:], indent=1))
    scratch.replace(path)
    return reading | {"troubles": troubles(reading)}


def device(data_dir: Path, now: datetime | None = None) -> dict | None:
    """For the app: the latest reading of the recorder's machine, with its "troubles", a
    "summary" line, and whether it's still "fresh" enough to speak for now. None before the
    first reading."""
    kept = readings(data_dir)
    if not kept:
        return None
    latest = kept[-1]
    wrong = troubles(latest)
    try:
        age = (now or datetime.now(ET)) - datetime.fromisoformat(latest["at"])
    except (KeyError, ValueError):
        age = HEALTH_FRESH
    return latest | {
        "troubles": wrong,
        "summary": latest.get("error") or ("; ".join(wrong) if wrong else well(latest)),
        "fresh": age < HEALTH_FRESH,
        "readings": len(kept),
    }


def tell_of_health(data_dir: Path, reading: dict | None, tell=None) -> None:
    """Tell the owner of the machine's troubles through `tell(title, message)`, once: again
    only when they change. (A mark the firmware keeps stays until the Pi is restarted, and
    one message about it is enough.)"""
    wrong = (reading or {}).get("troubles") or []
    told = recorder(data_dir).get("health_told", [])
    if wrong != told:
        remember(data_dir, health_told=wrong)
        if wrong and tell is not None:
            tell("SPY bot backup recorder", ". ".join(wrong) + ". The app's Data page has it.")


def say_alive(data_dir: Path, run=subprocess.run) -> bool:
    """Tell the recorder this Mac's service is running, as it does every minute of the
    session: it touches a file there (over SSH, with this Mac's key), and when that stops
    the recorder tells the owner (`daily.mac_alert`), since a Mac that's asleep, off or
    offline can't. Returns whether it got through (False without a recorder's address);
    never raises."""
    kept = recorder(data_dir)
    if not kept.get("host"):
        return False
    folder = shlex.quote(kept.get("folder", "spy-0dte-bot"))
    try:
        said = run([*SSH, kept["host"], f"touch {folder}/{ALIVE_FILE}"],
                   capture_output=True, timeout=30)  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return False
    return said.returncode == 0


def place_script(folder: str, files: list[str], install: bool) -> str:
    """What the recorder runs (a shell script, in its project `folder`) to put staged code in
    place: nothing while it's recording (the running recorder would load a mix of old and
    new); what the new code needs installed first, if that changed; then the new code is
    tried, and swapped in only if it starts. Its exit says what stopped it."""
    copy = f"cmp -s {STAGED}/$f $f || cp -p {STAGED}/$f $f || exit 1"
    steps = [
        f"cd {shlex.quote(folder)} || exit 1",
        f"[ ! -e data/logs/live.lock ] || flock -n data/logs/live.lock true || exit {BUSY}",
        f"put() {{ for f in {' '.join(files)}; do {copy}; done; }}",
        f"put && $HOME/.local/bin/uv sync -q || exit {LACKS}" if install else "",
        f"PYTHONPATH={STAGED}/src .venv/bin/python -c 'import spy0dte.daily, spy0dte.recorder'"
        f" || exit {STOPS}",
        "put && rm -rf .prev && mv src .prev || exit 1",
        f"mv {STAGED}/src src || {{ mv .prev src; exit 1; }}",
        f"rm -rf .prev {STAGED}",
    ]
    return "\n".join(step for step in steps if step)


def _line(text: str, last: bool = False) -> str:
    lines = text.strip().splitlines() or ["no reason given"]
    return lines[-1 if last else 0].strip()


def sync_code(
    data_dir: Path, project: Path | None = None, run=subprocess.run, now: datetime | None = None
) -> str | None:
    """Send the recorder the code it runs, where it differs from this Mac's (rsync over SSH,
    with this Mac's key): `src/`, and the files that say what to install. Never `.env`.
    The new code is staged beside the old and put in place by `place_script`. Returns what
    happened in a few words (kept, with when, for the app), or None if no recorder's address
    is kept. A result starting "not updated" means new code was sent and can't run there: it
    keeps running the old."""
    kept = recorder(data_dir)
    if not kept.get("host"):
        return None
    project = project or Path(__file__).resolve().parents[2]
    result = _send_code(kept["host"], kept.get("folder", "spy-0dte-bot"), project, run)
    remember(data_dir, code={"at": (now or datetime.now(ET)).isoformat(), "result": result})
    return result


def _send_code(host: str, folder: str, project: Path, run) -> str:
    built = run([sys.executable, "-m", "compileall", "-q", str(project / "src")],
                capture_output=True, text=True, timeout=300)  # fmt: skip
    if built.returncode:
        return "not sent: the code on this Mac doesn't compile"
    files = [name for name in SENT if (project / name).exists()]
    # (-W, whole files: sent as its differences, a changed file fails the Pi's check when
    # this Mac's old rsync stages it beside the code it replaces)
    rsync = ["rsync", "-a", "-i", "-W", "-e", " ".join(SSH), "--delete", "--exclude", "__pycache__"]
    steps = (
        [*rsync, "-n", "src", *files, f"{host}:{folder}/"],  # what differs from what it runs
        [*rsync, "--link-dest=..", "src", *files, f"{host}:{folder}/{STAGED}/"],  # staged
    )
    changed: list[str] = []
    for step in steps:
        try:
            sent = run(step, cwd=project, capture_output=True, text=True, timeout=600)
        except subprocess.TimeoutExpired:
            return "couldn't send it (no answer from the recorder)"
        if sent.returncode:
            return f"couldn't send it ({_line(sent.stderr)})"
        if step is steps[0]:
            # (rsync lists a file it would send as "<f...", and one to go as "*deleting")
            changed = [line.split(maxsplit=1)[1] for line in sent.stdout.splitlines()
                       if line[:2] in ("<f", ">f") or line.startswith("*deleting")]  # fmt: skip
            if not changed:
                return "up to date"
    script = place_script(folder, files, bool(INSTALLS & set(changed)))
    try:
        placed = run([*SSH, host, script], capture_output=True, text=True, timeout=1800)
    except subprocess.TimeoutExpired:
        return "not updated: it was still installing what the new code needs after half an hour"
    why = _line(placed.stderr, last=True)  # (a Python error's last line names it)
    if placed.returncode == BUSY:
        return "held back until it's done recording"
    if placed.returncode == STOPS:
        return f"not updated: the new code doesn't start there, so it keeps running the old ({why})"
    if placed.returncode == LACKS:
        return f"not updated: it couldn't install what the new code needs ({why})"
    if placed.returncode:
        return f"not updated: the new code couldn't be put in place ({why})"
    return f"sent {len(changed)} changed file{'' if len(changed) == 1 else 's'}"


def main() -> None:
    parser = argparse.ArgumentParser(description="The backup recorder: compare and fill.")
    parser.add_argument("command", nargs="?", choices=["status", "update", "sync", "health"],
                        default="status")  # fmt: skip
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--host", help="where the recorder is reached, e.g. pi@spybot-pi.local "
                        "(kept, so the evening run can send it the code)")  # fmt: skip
    args = parser.parse_args()
    if args.host:
        remember(args.data, host=args.host)
    if args.command == "update":
        update(args.data)
        return
    if args.command == "health":
        reading = check_health(args.data)
        if reading is None:
            print("No address kept for the recorder: add --host pi@spybot-pi.local")
        elif reading.get("error"):
            print(f"The backup recorder's machine: {reading['error']}.")
        else:
            wrong = reading["troubles"]
            print(f"The backup recorder's machine: {'; '.join(wrong) if wrong else well(reading)}.")
        return
    if args.command == "sync":
        result = sync_code(args.data)
        print(f"The backup recorder's code: {result}." if result else
              "No address kept for the recorder: add --host pi@spybot-pi.local")  # fmt: skip
        if say_alive(args.data):  # from now on it expects to hear from this Mac in the session
            print("It will tell your phone if this Mac's bot isn't running in market hours.")
        return
    s = status(args.data)
    if not s["set_up"]:
        print(f"No backup recorder yet: its data syncs into {args.data / BACKUP_DIR}/.")
        return
    print(f"Last data from the backup recorder: {s['last_sync'] or 'none'}")
    for d in s["days"]:
        c, f = d["compared"], d["filled"]
        agree = f"prices within ${c['max_diff']:.2f}" if c["max_diff"] is not None else ""
        fills = (
            ("the whole day" if f["whole_day"] else f"{f['minutes']} minutes")
            if f["rows"]
            else "nothing"
        )
        mac, pi = c["mac_minutes"], c["pi_minutes"]
        print(f"{d['day']}  Mac {mac} minutes, Pi {pi}; {agree}; filled {fills}")


if __name__ == "__main__":
    main()
