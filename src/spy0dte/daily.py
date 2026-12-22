"""Run the paper trader automatically on weekdays during market hours, and restart it if it
crashes.

    uv run spy0dte-daily install     # set it up once; it then runs whenever the Mac is on
    uv run spy0dte-daily status      # is it running? shows the end of today's log
    uv run spy0dte-daily stop        # stop for the rest of today
    uv run spy0dte-daily uninstall   # remove it

macOS (launchd) starts `spy0dte-daily run` at login, every minute, and on waking from
sleep. It exits at once if a copy is already running, so at most one runs. Inside 9:20
AM-4:00 PM ET on weekdays it runs the paper trader, keeps the Mac awake, and restarts the
trader after a crash. Output goes to `data/logs/YYYY-MM-DD.log`.

It also collects news headlines (headlines.py) whenever it runs: every 5 minutes from 4 AM
on weekdays, so the pre-market news is in before the open, and every 30 minutes otherwise.
From 7:00 to 9:10 AM on weekdays it takes a pre-market snapshot every 15 minutes (futures,
SPY pre-market, VIX: overnight.py), for the app's game plan, and from 7:00 AM on a trading
day it keeps the Mac from idle-sleeping, so a Mac that's awake then (left on, opened, or
woken by its own schedule) is still awake to start the bot at 9:20.

The paper trader runs the strategies `spy0dte-pick` chose (or chosen in the app), with
machine learning in shadow mode (ml.py) unless it's been turned on in the app. After each
day's close, the service backtests every strategy on the day (the scoreboard), picks the
next day's, and updates the exit lab and machine learning; if the Mac slept through the
close, it does that when it wakes up.

A backup recorder (a Raspberry Pi, say; backup.py) runs it with `--record-only`: in market
hours it records instead of paper trading (and makes the morning briefing), outside them it
collects headlines, pre-market snapshots, and the week's calendar, and it never scores or
picks. On Linux, `install` sets it up as a systemd user service checked every minute:

    uv run spy0dte-daily install --record-only
"""

from __future__ import annotations

import argparse
import fcntl
import os
import plistlib
import signal
import subprocess
import sys
import threading
import time as clock
from datetime import datetime, time, timedelta
from pathlib import Path

from spy0dte import headlines
from spy0dte.models import ET
from spy0dte.notify import notify
from spy0dte.recorder import (
    EXIT_ALREADY_RUNNING,
    EXIT_CONFIG_ERROR,
    EXIT_MARKET_CLOSED,
    EXIT_STOPPED,
)

LABEL = "com.spy0dte.daily"
PLIST = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
SYSTEMD = Path.home() / ".config" / "systemd" / "user"  # Linux (a backup recorder)
UNIT = "spy0dte-daily"
MAC = sys.platform == "darwin"
SESSION_START = time(9, 20)  # a few minutes early, so it's connected before the open
SESSION_END = time(16, 0)
# Pre-market snapshots for the app, until shortly before the paper trader's own briefing
SNAPSHOT_FROM, SNAPSHOT_UNTIL = time(7, 0), time(9, 10)
SNAPSHOT_EVERY = timedelta(minutes=15)
# From when a Mac that's awake is kept awake, until the paper trader starts and keeps it so
# itself. As early as the pre-market work: on battery a Mac left alone sleeps again within a
# minute or two, so one woken at 8:00 by its schedule was asleep again long before 9:20.
STAY_AWAKE_FROM = time(7, 0)
# The backup recorder's wake-up call: the Mac says it's running every minute of the session,
# and before it from the hour it's meant to be awake (WAKE_FULLY_FROM)
MAC_UP_BY = time(8, 15)  # no word from it since that hour, and its owner is told
MAC_BY = time(9, 25)  # no word from the bot by now, and its owner is told
MAC_UNTIL = time(15, 45)  # ...but not once the bot has closed its positions for the day
MAC_QUIET = timedelta(minutes=6)  # this long without a word, and it has gone quiet


def in_session(now: datetime) -> bool:
    local = now.astimezone(ET)
    return local.weekday() < 5 and SESSION_START <= local.time() < SESSION_END


# The longest the evening run may take. After a change to the trading code it scores every
# recorded day again (about 45 minutes on 2026-10-28); on 2026-10-29, slowed by other work on
# the Mac, it ran past the hour it had then and was stopped part-way, without a word.
EVENING_LIMIT = timedelta(hours=3)


def picking_due(data_dir: Path, now: datetime) -> bool:
    """Whether today was a trading day the bot recorded, and it's over: time to score it
    and pick tomorrow's strategies (once; see Supervisor._pick_strategies)."""
    local = now.astimezone(ET)
    day = f"{local.date()}.csv"
    recorded = (data_dir / "quotes" / day).exists()
    # The backup recorder's day counts too: the Mac may have slept through it (backup.py).
    backed_up = (data_dir / "backup" / "pi" / "quotes" / day).exists()
    return local.weekday() < 5 and local.time() >= SESSION_END and (recorded or backed_up)


def until_final(now: datetime, patience: timedelta = timedelta(minutes=10)) -> float | None:
    """Seconds the evening run should wait so the day counts as finished when it scores it
    (`scoreboard.finished`: a few minutes after 4 PM); 0 when it does already. Run on the
    stroke of the close, it left the day out without a word. None when that's further off
    than `patience` (after a 1 PM early close): too long to wait in place, so the run is left
    to a later start of the service, which comes every minute."""
    from spy0dte.scoreboard import finished

    local = now.astimezone(ET)
    for seconds in range(0, int(patience.total_seconds()) + 1, 15):
        if finished(local.date(), local + timedelta(seconds=seconds)):
            return float(seconds)
    return None


FORECAST_FROM = time(9, 12)  # the morning's day-type forecast (day_types.py), for the app
NIGHT_FROM = time(9, 0)  # the night so far (overnight_session.morning), for the app


def night_due(now: datetime) -> bool:
    """Whether it's the time for the morning's look at SPY's night: a trading day, from 9:00 until
    the bot starts (Alpaca's free minutes come 15 minutes late, so the night to 4 AM and the
    pre-market to about 8:45 are in by then)."""
    from spy0dte.holidays import is_trading_day

    local = now.astimezone(ET)
    return is_trading_day(local.date()) and NIGHT_FROM <= local.time() < SESSION_START


def forecast_due(now: datetime) -> bool:
    """Whether it's the time for the morning's day-type forecast: a trading day, from 9:12 until
    the bot starts (its pre-market and overnight facts stop at 8:55, which Alpaca's free minutes,
    15 minutes late, have by then)."""
    from spy0dte.holidays import is_trading_day

    local = now.astimezone(ET)
    return is_trading_day(local.date()) and FORECAST_FROM <= local.time() < SESSION_START


def snapshot_due(last_try: datetime | None, now: datetime) -> bool:
    """Whether to take a pre-market snapshot: on weekdays from 7:00 to 9:10 AM, 15 minutes
    after the last try (`last_try`: None if none today)."""
    local = now.astimezone(ET)
    if local.weekday() >= 5 or not SNAPSHOT_FROM <= local.time() < SNAPSHOT_UNTIL:
        return False
    return last_try is None or now - last_try >= SNAPSHOT_EVERY


def awake_until_start(now: datetime) -> int:
    """Seconds to keep the Mac awake for, so it's awake when the bot starts: from 7:00 AM on
    trading days until a few minutes after 9:20. 0 outside that."""
    from spy0dte.holidays import is_trading_day

    local = now.astimezone(ET)
    early = not STAY_AWAKE_FROM <= local.time() < SESSION_START
    if early or not is_trading_day(local.date()):
        return 0
    start = datetime.combine(local.date(), SESSION_START, tzinfo=ET)
    return int((start - local).total_seconds()) + 300


WAKE_FULLY_FROM = time(8, 0)  # (the hour the owner's Mac is set to wake itself)
WAKE_TRIAL = ".wake-trial"  # in the logs: a trial of the waking, asked for (wake-test)
TRIAL_KEPT = timedelta(hours=12)  # a trial never met is forgotten after this long
BEAT = ".beat"  # in the logs: since when the service has started every minute, and the last
BEAT_GAP = timedelta(seconds=100)  # a longer gap between two starts, and the Mac slept (or was off)
UP_FOR = timedelta(seconds=150)  # awake this long without a break (three starts) before it's "up"


def beat(path: Path, now: datetime) -> timedelta | None:
    """Note this start of the service, and say how long it has been starting every minute
    without a break: zero when the start before is longer ago than that, so the Mac has just
    woken (or been switched on). A sleeping Mac comes up for seconds at a time, and in some
    of those it looks fully awake: on the evening of 2026-10-12 Siri thought it was spoken to
    three times in half an hour, each lighting the screen for 14 seconds before the Mac
    slept again. What tells those from being up is that they don't last. None if it can't
    tell; never raises."""
    try:
        try:
            since, last = (float(x) for x in path.read_text().split())
        except (OSError, ValueError):
            since = last = 0.0
        stamp = now.timestamp()
        if not 0 <= stamp - last <= BEAT_GAP.total_seconds():
            since = stamp
        path.write_text(f"{since} {stamp}\n")
    except OSError:
        return None
    return timedelta(seconds=stamp - since)


def half_awake(systemstate: str) -> bool:
    """Whether the Mac is in a "dark wake", by what `pmset -g systemstate` prints: awake
    enough to run this for a minute, without its screen, and about to sleep again. A Mac
    left asleep comes up like that every quarter of an hour, and its own morning alarm can
    leave it there: on 2026-10-12 the 8:00 wake did, the bot started in such a minute at
    9:26, and ran only in those minutes until the owner opened the Mac at 10:53."""
    line = next((x for x in systemstate.splitlines() if "Capabilities" in x), "")
    return bool(line) and "Graphics" not in line


def up_for_the_day(now: datetime, run=subprocess.run, awake: timedelta | None = None) -> bool:
    """Whether this machine is up on a trading morning, between the hour it's meant to be
    awake and the bot's start: then it says so to the backup recorder, which tells the owner
    at 8:15 if it hasn't (`mac_alert`). A dark wake doesn't count: the service runs in those
    minutes too, and the Mac sleeps again after them. Nor does a wake that hasn't lasted
    (`awake`, from `beat`: under `UP_FOR`), or a moment's waking would pass for a morning's
    and the owner wouldn't be told. Never raises; if it can't tell, it's up (this is running,
    after all)."""
    from spy0dte.holidays import is_trading_day

    local = now.astimezone(ET)
    if not WAKE_FULLY_FROM <= local.time() < SESSION_START or not is_trading_day(local.date()):
        return False
    if not MAC:
        return True
    if awake is not None and awake < UP_FOR:
        return False
    try:
        state = run(["/usr/bin/pmset", "-g", "systemstate"], capture_output=True, text=True,
                    timeout=10).stdout  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return True
    return not half_awake(state or "")


def wake_fully(
    now: datetime,
    run=subprocess.run,
    start=subprocess.Popen,
    always: bool = False,
    just_woke: bool = False,
) -> str:
    """On a trading day from 8:00 to the close (or `always`, for a trial), if the Mac is
    only half awake, wake it the whole way, as a key press would (`caffeinate -u`): nothing
    else holds a dark wake open. The same for one that has `just_woke`, however awake it
    looks: a notification lights the screen for seconds and the Mac sleeps again, and a Mac
    that's really up loses nothing by it. Returns what it found ("half awake" or "just
    woken"), "" if it left the Mac be. Never raises."""
    from spy0dte.holidays import is_trading_day

    local = now.astimezone(ET)
    due = always or (WAKE_FULLY_FROM <= local.time() < SESSION_END and is_trading_day(local.date()))
    if not MAC or not due:
        return ""
    try:
        state = run(["/usr/bin/pmset", "-g", "systemstate"], capture_output=True, text=True,
                    timeout=10).stdout  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        state = ""
    half = half_awake(state or "")
    if not half and not just_woke:
        return ""
    try:
        start(["/usr/bin/caffeinate", "-u", "-t", "30"], start_new_session=True,
              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return ""
    return "half awake" if half else "just woken"


def up_message(power: dict, now: datetime) -> str:
    """What the owner is told once a trading morning, when the Mac has stayed up: that it's
    awake, and whether it's on the charger (on battery it wouldn't last the day; said in the
    battery warning's own words, so the Messages page leads to that advice)."""
    when = f"{now.astimezone(ET):%-I:%M %p}"
    start = f"The bot starts at {SESSION_START:%-I:%M}."
    if power and not power.get("plugged_in", True):
        level = power.get("battery")
        shown = f" ({level}%)" if level is not None else ""
        return (
            f"The Mac is on battery{shown}: it's awake at {when}, but plug in the charger so "
            f"the bot runs until 4 PM. {start}"
        )
    where = " and on the charger" if power.get("plugged_in") else ""
    return f"Awake{where} at {when}. {start}"


WOKEN = {  # what wake_fully found, as the day's log says it
    "half awake": "the Mac was only half awake (a dark wake)",
    "just woken": "the Mac had only just woken (for a moment, perhaps)",
}
WOKE_AFTER = 30  # seconds the wall clock leaps between two looks a second apart: the Mac slept


def after_exit(code: int, started: datetime, now: datetime) -> str:
    """What to do after the paper trader exits with `code`."""
    if code == 0:  # its trading day ended
        new_day = started.astimezone(ET).date() != now.astimezone(ET).date()
        # If the Mac slept past the end of that day into a new session, start again.
        return "restart" if new_day and in_session(now) else "done"
    if code == EXIT_STOPPED:
        return "stopped" if in_session(now) else "done"
    return {
        EXIT_MARKET_CLOSED: "closed",
        EXIT_CONFIG_ERROR: "setup",
        EXIT_ALREADY_RUNNING: "busy",
    }.get(code, "crashed")


LOW_BATTERY = 25  # percent
STALE_PRICES = timedelta(minutes=3)


def health_alerts(
    power: dict, prices_age: timedelta | None, now: datetime
) -> list[tuple[str, str]]:
    """What to warn about while the bot trades, as (kind, message): running on battery (the
    Mac sleeps when it runs out, or when the lid closes), a low battery, and no live prices
    for a while (the Wi-Fi, usually). `prices_age`: how long since prices were last saved.
    The battery only until the close: unplugged after it, the day's trading is done."""
    alerts = []
    local = now.astimezone(ET)
    if power and not power.get("plugged_in", True) and local.time() < SESSION_END:
        level = power.get("battery")
        shown = f" ({level}%)" if level is not None else ""
        alerts.append(("battery", f"The Mac is on battery{shown}. Plug in the charger so the "
                       "bot runs until 4 PM, and keep the lid open."))  # fmt: skip
        if level is not None and level <= LOW_BATTERY:
            alerts.append(("battery-low", f"The battery is at {level}%: the bot stops when the "
                           "Mac goes to sleep. Plug in the charger now."))  # fmt: skip
    if prices_age is not None and prices_age > STALE_PRICES and local.time() >= time(9, 35):
        minutes = int(prices_age.total_seconds() // 60)
        alerts.append(("prices", f"No live prices for {minutes} minutes. Check the Wi-Fi; the bot "
                       "keeps trying to reconnect."))  # fmt: skip
    return alerts


def mac_alert(heard: datetime | None, now: datetime) -> tuple[str, str] | None:
    """On a backup recorder: what to tell the owner about the Mac, as (kind, message). The
    Mac's service says it's running every minute of the session (`backup.say_alive`);
    `heard` is the last time, None if it never has (then nothing is expected of it). A Mac
    that's asleep, off or offline can't say so itself, so the recorder does: from 9:25 if
    there's been no word today, and later if it goes quiet, until the bot's day is done.

    And an hour before that, from 8:15 on a trading day: the Mac also says so each minute
    it's up that morning (`up_for_the_day`, from the 8:00 it's set to wake itself), so no
    word since 8:00 means it didn't wake, while its owner can still open it before the bot
    is due. (2026-10-12: its alarm left it half awake, and the first word came at 9:25.)"""
    local = now.astimezone(ET)
    if heard is None:
        return None
    if MAC_UP_BY <= local.time() < MAC_BY:
        from spy0dte.holidays import is_trading_day

        due = datetime.combine(local.date(), WAKE_FULLY_FROM, tzinfo=ET)
        if heard >= due or not is_trading_day(local.date()):
            return None
        message = (
            f"Your Mac doesn't seem to have woken up this morning (it was due at "
            f"{due:%-I:%M %p}). The bot can't start at {SESSION_START:%-I:%M} while it's asleep: "
            "open the laptop or press a key, and check the charger and the Wi-Fi."
        )
        return "mac-asleep", message
    if not MAC_BY <= local.time() < MAC_UNTIL:
        return None
    meanwhile = "The backup recorder is recording the market meanwhile."
    started = local.replace(
        hour=SESSION_START.hour, minute=SESSION_START.minute, second=0, microsecond=0
    )
    if heard < started:
        message = (
            "No word from your Mac this morning, so the bot probably isn't running. Open the "
            f"laptop, plug it in, and check the Wi-Fi. {meanwhile}"
        )
        return "mac-late", message
    if now - heard > MAC_QUIET:
        since = heard.astimezone(ET).strftime("%I:%M %p").lstrip("0")
        message = (
            f"Your Mac went quiet at {since}: asleep, off or offline, so the bot has probably "
            f"stopped. Open it and plug it in. {meanwhile}"
        )
        return "mac-quiet", message
    return None


def retry_delay(failures: int) -> int:
    """Seconds to wait before restarting after the given number of crashes in a row."""
    return min(30 * 2 ** (failures - 1), 300)


SCANNER_FROM = time(9, 20)  # the stock scanner runs from here to the close, while the bot does


class Supervisor:
    def __init__(self, project: Path, record_only: bool = False) -> None:
        self.project = project
        self.record_only = record_only  # a backup recorder: record, never trade or score
        self.logs = project / "data" / "logs"
        self.child: subprocess.Popen | None = None
        self.scanner: subprocess.Popen | None = None  # the stock scanner (scanner.py)
        self._scanner_started: datetime | None = None
        self.stopping = False
        self._recorder_answers: bool | None = None  # (the backup recorder, to this Mac)
        self._awake_for: timedelta | None = None  # this Mac, without a break (beat)

    def marker(self, kind: str) -> Path:
        return self.logs / f".{kind}-{datetime.now(ET):%Y-%m-%d}"

    def log(self, message: str) -> None:
        with open(self.logs / f"{datetime.now(ET):%Y-%m-%d}.log", "a") as f:
            f.write(f"{datetime.now(ET):%H:%M:%S}  [service] {message}\n")

    def alert_once(
        self, kind: str, message: str, status_hint: bool = True, about: str | None = None
    ) -> None:
        """A notification, at most once a day per kind, so a stuck bot doesn't spam you."""
        marker = self.marker(f"alerted-{kind}")
        if not marker.exists():
            marker.touch()
            hint = " Run: uv run spy0dte-daily status" if status_hint else ""
            who = about or ("SPY bot backup recorder" if self.record_only else "SPY bot")
            notify(f"{who} needs attention", f"{message}{hint}")

    def _wake_fully(self) -> None:
        """Before anything else, each time the service is started: a Mac that's only half
        awake in the trading day, or has only just woken, is woken the whole way (not a
        backup recorder, and not on a day that's over or stopped)."""
        now = datetime.now(ET)
        if MAC and not self.record_only:
            self._awake_for = beat(self.logs / BEAT, now)
        just_woke = self._awake_for == timedelta(0)
        trial = self.logs / WAKE_TRIAL
        if trial.exists():  # asked for with `spy0dte-daily wake-test`: at whatever hour
            if now.timestamp() - trial.stat().st_mtime > TRIAL_KEPT.total_seconds():
                trial.unlink(missing_ok=True)
            elif found := wake_fully(now, always=True, just_woke=just_woke):
                trial.unlink(missing_ok=True)
                self.log(f"{WOKEN[found]}: woke it fully, for the trial")
            return
        if self.record_only or self.marker("closed").exists() or self.marker("stopped").exists():
            return
        if found := wake_fully(now, just_woke=just_woke):
            self.log(f"{WOKEN[found]}: waking it fully")

    def run(self) -> int:
        self.logs.mkdir(parents=True, exist_ok=True)
        self._wake_fully()  # (before the lock: a start beside the running bot does it too)
        lock = open(self.logs / "daily.lock", "a+")  # noqa: SIM115 - held while running
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0  # already running
        lock.seek(0)
        lock.truncate()
        lock.write(str(os.getpid()))
        lock.flush()
        _load_env(self.project)  # e.g. NTFY_TOPIC, for notifications to a phone

        if (
            not in_session(datetime.now(ET))
            or self.marker("closed").exists()
            or self.marker("stopped").exists()
        ):
            self.collect_headlines()  # e.g. the pre-market news, before the open
            now = datetime.now(ET)
            ready = not self.record_only and up_for_the_day(now, awake=self._awake_for)
            if not self.record_only and (ready or in_session(now)):
                # awake: up before the session, or stopped on purpose in it. No wake-up call
                self._say_alive(log=False)
            if ready:
                self._say_up(now)  # ...and its owner hears so too, once a morning
            if self.record_only:
                if now.time() < SESSION_START:  # has the Mac woken for the day? (from 8:15)
                    try:
                        self._watch_mac(now)
                    except Exception as e:  # noqa: BLE001
                        self.log(f"couldn't check on the other recorder: {e!r}")
                self._refresh_calendar()
            elif picking_due(self.project / "data", datetime.now(ET)):
                self._pick_strategies()  # e.g. the Mac slept through the close
            self._snapshot_if_due()
            if not self.record_only:
                self._forecast_if_due()
                self._night_if_due()
            self._stay_awake_until_start()
            if self.record_only:
                self._night_watch_if_due()  # last: it can take a minute
            return 0

        signal.signal(signal.SIGTERM, self._on_stop)
        signal.signal(signal.SIGINT, self._on_stop)
        threading.Thread(target=self._keep_collecting_headlines, daemon=True).start()
        threading.Thread(target=self._watch_health, daemon=True).start()
        # Keep the Mac from idle-sleeping for as long as this process runs.
        awake = (
            subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())]) if MAC else None
        )
        what = "the recorder" if self.record_only else "the paper trader"
        if self.record_only:
            self._refresh_calendar()
            self._make_briefing()
        failures = 0
        try:
            while not self.stopping and in_session(datetime.now(ET)):
                if self.marker("closed").exists() or self.marker("stopped").exists():
                    break
                self.log(f"starting {what}")
                started = datetime.now(ET)
                code = self._run_trader()
                if self.stopping:
                    break
                action = after_exit(code, started, datetime.now(ET))
                if action == "restart":
                    self.log("a new trading day started (the Mac probably slept overnight)")
                    failures = 0
                    continue
                if action == "done":
                    self.log(f"{what} finished for the day")
                    self.marker("closed").touch()  # e.g. after a 1 PM early close
                    if not self.record_only:
                        self._pick_strategies()
                elif action == "stopped":
                    self.log(f"{what} was stopped; not restarting today")
                    self.marker("stopped").touch()
                elif action == "closed":
                    self.log("the market is closed today; not trying again until tomorrow")
                    self.marker("closed").touch()
                elif action == "setup":
                    self.log("setup problem (see the message above); will try again shortly")
                    self.alert_once("setup", "The bot can't start: check the log for why.")
                elif action == "busy":
                    self.log("another copy is already running; will check again shortly")
                if action != "crashed":
                    break
                if datetime.now(ET) - started > timedelta(minutes=10):
                    failures = 0  # it ran fine for a while; this is a fresh problem
                failures += 1
                delay = retry_delay(failures)
                self.log(f"{what} crashed (exit code {code}); restarting in {delay}s")
                if failures == 3:
                    self.alert_once("crashes", "The bot keeps crashing; it will keep retrying.")
                self._sleep(delay)
        finally:
            if awake is not None:
                awake.terminate()
            if self.scanner is not None and self.scanner.poll() is None:
                self.scanner.terminate()  # it stops at 4:01 PM by itself, otherwise
            if self.stopping:
                self.log("stopped")
        return 0

    def collect_headlines(self) -> None:
        """Collect news headlines if it's time. Problems are logged, never raised: headlines
        must not stop the trading."""
        try:
            headlines.collect_if_due(self.project / "data")
        except Exception as e:  # noqa: BLE001
            self.log(f"couldn't collect headlines: {e!r}")

    def _say_alive(self, log: bool = True) -> None:
        """On the Mac: tell the backup recorder, if there is one, that the service is running
        (it tells the owner when that stops: mac_alert). Never raises; with `log`, the day's
        log notes when the recorder stops answering, and when it answers again."""
        try:
            from spy0dte import backup

            data = self.project / "data"
            if not backup.recorder(data).get("host"):
                return
            answers = backup.say_alive(data)
            if log and answers != self._recorder_answers:
                if not answers:
                    self.log("the backup recorder isn't answering (is the Pi on?)")
                elif self._recorder_answers is False:
                    self.log("the backup recorder answers again")
                self._recorder_answers = answers
        except Exception as e:  # noqa: BLE001
            self.log(f"couldn't tell the backup recorder this Mac is running: {e!r}")

    def _say_up(self, now: datetime) -> None:
        """Once a trading morning, when this Mac has stayed up after 8:00: tell its owner,
        who isn't always beside it, and whether it's on the charger. Silence was the only
        sign that it was ready. Never raises."""
        marker = self.marker("said-up")
        if marker.exists():
            return
        try:
            marker.touch()
            from spy0dte.app.plan import power

            message = up_message(power(), now)
            notify("SPY bot: your Mac is up", message)
            self.log(f"told you the Mac is up: {message}")
        except Exception as e:  # noqa: BLE001
            self.log(f"couldn't say the Mac is up: {e!r}")

    def _watch_mac(self, now: datetime) -> None:
        """On a backup recorder: tell the owner (once a day each) if the Mac hasn't woken,
        hasn't started the bot, or has gone quiet (mac_alert). The Mac touches a file here
        while it's up."""
        from spy0dte.backup import ALIVE_FILE

        try:
            heard = datetime.fromtimestamp((self.project / ALIVE_FILE).stat().st_mtime, ET)
        except OSError:
            heard = None  # the Mac never said it's running: nothing is expected of it
        alert = mac_alert(heard, now)
        if alert and not self.marker(f"alerted-{alert[0]}").exists():
            self.log(alert[1])
            self.alert_once(*alert, status_hint=False, about="Your Mac")

    def _watch_health(self) -> None:
        """Every minute while trading: warn (once a day each) about power and live prices.
        The Mac also tells the backup recorder it's running, and the recorder warns if the
        Mac isn't. Never raises: a warning must not stop the trading."""
        while not self.stopping:
            # While this runs, launchd starts no other, so the look for a half-awake Mac
            # (a lid opened on a Mac that only half woke, say) is here for the session
            if not self.record_only and (found := wake_fully(datetime.now(ET))):
                self.log(f"{WOKEN[found]}: waking it fully")
            try:
                if self.record_only:
                    self._watch_mac(datetime.now(ET))
                else:
                    self._say_alive()
            except Exception as e:  # noqa: BLE001
                self.log(f"couldn't check on the other recorder: {e!r}")
            try:
                from spy0dte.app.plan import power

                now = datetime.now(ET)
                quotes = self.project / "data" / "quotes" / f"{now.date()}.csv"
                age = (
                    now - datetime.fromtimestamp(quotes.stat().st_mtime, ET)
                    if quotes.exists() and self.child is not None
                    else None
                )
                for kind, message in health_alerts(power(), age, now):
                    if self.marker(f"alerted-{kind}").exists():
                        continue
                    self.log(message)
                    self.alert_once(kind, message, status_hint=kind == "prices")
            except Exception as e:  # noqa: BLE001
                self.log(f"couldn't check the Mac's health: {e!r}")
            self._event_cards()
            self._level_watch()
            self._big_flag_if_due()
            self._scanner_if_due()
            self._swing_held_if_due()
            self._nap(60)

    def _event_cards(self) -> None:
        """While trading: the event odds' cards for any new release or jolt (event_odds.py,
        in its own process so nothing it does can touch the trading). Never raises."""
        now = datetime.now(ET)
        if self.record_only or self.child is None or not time(9, 32) <= now.time() <= time(16, 5):
            return
        try:
            with open(self.logs / f"{now:%Y-%m-%d}.log", "a") as out:
                subprocess.run(
                    [sys.executable, "-m", "spy0dte.event_odds", "--tick"],
                    cwd=self.project,
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    timeout=50,
                )
        except Exception as e:  # noqa: BLE001
            self.log(f"couldn't make the event cards: {e!r}")

    def _level_watch(self) -> None:
        """While trading, 9:46 to 3:31: a break of a tight cluster of the game plan's levels,
        sent with dealers short gamma (level_watch.py, in its own process so nothing it does
        can touch the trading; news only). Never raises."""
        now = datetime.now(ET)
        if self.record_only or self.child is None or not time(9, 46) <= now.time() <= time(15, 31):
            return
        try:
            with open(self.logs / f"{now:%Y-%m-%d}.log", "a") as out:
                subprocess.run(
                    [sys.executable, "-m", "spy0dte.level_watch", "--tick"],
                    cwd=self.project,
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    timeout=50,
                )
        except Exception as e:  # noqa: BLE001
            self.log(f"couldn't watch the levels: {e!r}")

    def _scanner_if_due(self) -> None:
        """While trading: the stock scanner (scanner.py), kept running in its own process so
        nothing it does can touch the trading, and started again (at most every 5 minutes) if
        it stops before the close. It watches the news and records quotes; it never trades.
        Never raises."""
        now = datetime.now(ET)
        if self.record_only or self.child is None or not SCANNER_FROM <= now.time() < time(16):
            return
        if self.scanner is not None and self.scanner.poll() is None:
            return
        if self._scanner_started and now - self._scanner_started < timedelta(minutes=5):
            return
        self._scanner_started = now
        try:
            with open(self.logs / f"{now:%Y-%m-%d}.log", "a") as out:
                self.scanner = subprocess.Popen(
                    [sys.executable, "-m", "spy0dte.scanner", "--run"],
                    cwd=self.project,
                    stdout=out,
                    stderr=subprocess.STDOUT,
                )
        except Exception as e:  # noqa: BLE001
            self.log(f"couldn't start the stock scanner: {e!r}")

    def _big_flag_if_due(self) -> None:
        """While trading, once a morning from 9:47: the 9:45 big-day flag (big_days.py, in its
        own process so nothing it does can touch the trading). It trades nothing itself: it
        writes data/forecasts/big-DAY.json. Never raises."""
        from spy0dte.big_days import FLAG_AT

        now = datetime.now(ET)
        if self.record_only or self.child is None or not FLAG_AT <= now.time() <= time(11, 0):
            return
        marker = self.marker("big-flag")
        if marker.exists():
            return
        marker.touch()  # counts as a try even if it hangs
        try:
            with open(self.logs / f"{now:%Y-%m-%d}.log", "a") as out:
                subprocess.run(
                    [sys.executable, "-m", "spy0dte.big_days", "--flag"],
                    cwd=self.project,
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    timeout=120,
                )
        except Exception as e:  # noqa: BLE001
            self.log(f"couldn't make the 9:45 big-day flag: {e!r}")

    def _swing_held_if_due(self) -> None:
        """While trading, once a day a few minutes before 3:55 PM (12:55 on a half day): the
        quotes of the options the swing desk holds at the rules' minute (swing.keep_held, in its
        own process, which waits for the minute: docs/WIDER-DESK.md). It reads quotes only.
        Never raises."""
        try:
            from spy0dte import swing

            now = datetime.now(ET)
            at = swing.decide_at(now.date())
            if self.record_only or self.child is None or not at - swing.HELD_START <= now < at:
                return
            marker = self.marker("swing-held")
            if marker.exists():
                return
            marker.touch()  # counts as a try even if it fails
            with open(self.logs / f"{now:%Y-%m-%d}.log", "a") as out:
                subprocess.Popen(
                    [sys.executable, "-m", "spy0dte.swing", "--held"],
                    cwd=self.project,
                    stdout=out,
                    stderr=subprocess.STDOUT,
                )
        except Exception as e:  # noqa: BLE001
            self.log(f"couldn't price the swing desk's options: {e!r}")

    def _night_watch_if_due(self) -> None:
        """On a backup recorder, through the night (4:05 PM to 9:10 AM while futures trade):
        the futures watch (night_watch.py, in its own process, at most every 5 minutes), which
        tells the owner's phone when S&P or Nasdaq futures move sharply. Never raises."""
        try:
            from spy0dte import night_watch

            now = datetime.now(ET)
            if not night_watch.due(self.project / "data", now):
                return
            with open(self.logs / f"{now:%Y-%m-%d}.log", "a") as out:
                subprocess.run(
                    [sys.executable, "-m", "spy0dte.night_watch", "--tick"],
                    cwd=self.project,
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    timeout=150,
                )
        except Exception as e:  # noqa: BLE001
            self.log(f"couldn't watch the futures: {e!r}")

    def _keep_collecting_headlines(self) -> None:
        while not self.stopping:
            self.collect_headlines()
            self._sleep(30)

    def _stay_awake_until_start(self) -> None:
        """Keep the Mac from idle-sleeping until the bot starts (once a morning). A closed
        lid still puts it to sleep."""
        seconds = awake_until_start(datetime.now(ET))
        marker = self.marker("awake")
        if not MAC or not seconds or marker.exists():
            return
        marker.touch()
        subprocess.Popen(
            ["/usr/bin/caffeinate", "-i", "-t", str(seconds)],
            start_new_session=True,  # outlives this run, which exits at once
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.log(f"keeping the Mac awake until the bot starts ({seconds // 60} minutes)")

    def _snapshot_if_due(self) -> None:
        """Take a pre-market snapshot for the app if it's time. Never raises."""
        marker = self.marker("snapshot")
        last = datetime.fromtimestamp(marker.stat().st_mtime, ET) if marker.exists() else None
        if not snapshot_due(last, datetime.now(ET)):
            return
        marker.touch()  # counts as a try even if it hangs, so a stuck one isn't rerun at once
        try:
            with open(self.logs / f"{datetime.now(ET):%Y-%m-%d}.log", "a") as out:
                out.write(f"{datetime.now(ET):%H:%M:%S}  [service] ")
                out.flush()
                subprocess.run(
                    [sys.executable, "-m", "spy0dte.overnight", "--early"],
                    cwd=self.project,
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    timeout=120,
                )
        except Exception as e:  # noqa: BLE001
            self.log(f"couldn't take the pre-market snapshot: {e!r}")

    def _forecast_if_due(self) -> None:
        """The morning's day-type forecast for the app, once a day. Never raises, and trades
        nothing: it only writes data/forecasts/DAY.json."""
        if not forecast_due(datetime.now(ET)):
            return
        marker = self.marker("forecast")
        if marker.exists():
            return
        marker.touch()  # counts as a try even if it hangs
        self.log("making the morning's day-type forecast")
        try:
            with open(self.logs / f"{datetime.now(ET):%Y-%m-%d}.log", "a") as out:
                subprocess.run(
                    [sys.executable, "-m", "spy0dte.day_types", "--morning"],
                    cwd=self.project,
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    timeout=300,
                )
        except Exception as e:  # noqa: BLE001
            self.log(f"couldn't make the morning's day-type forecast: {e!r}")

    def _night_if_due(self) -> None:
        """The morning's look at SPY's night for the app, once a day. Never raises, and trades
        nothing: it only writes data/overnight/morning/DAY.csv."""
        if not night_due(datetime.now(ET)):
            return
        marker = self.marker("night")
        if marker.exists():
            return
        marker.touch()  # counts as a try even if it hangs
        self.log("fetching SPY's night for the app")
        try:
            with open(self.logs / f"{datetime.now(ET):%Y-%m-%d}.log", "a") as out:
                subprocess.run(
                    [sys.executable, "-m", "spy0dte.overnight_session", "--morning"],
                    cwd=self.project,
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    timeout=180,
                )
        except Exception as e:  # noqa: BLE001
            self.log(f"couldn't fetch SPY's night: {e!r}")

    def _refresh_calendar(self) -> None:
        """A backup recorder's copy of the week's economic calendar, once a day (the paper
        trader refreshes it at its start). Never raises."""
        marker = self.marker("calendar")
        if marker.exists():
            return
        marker.touch()
        try:
            from spy0dte.news import refresh_events

            if error := refresh_events(self.project / "data"):
                self.log(f"couldn't refresh the economic calendar: {error}")
        except Exception as e:  # noqa: BLE001
            self.log(f"couldn't refresh the economic calendar: {e!r}")

    def _make_briefing(self) -> None:
        """A backup recorder's morning briefing, once a day at its start (the paper trader
        makes its own). Never raises."""
        marker = self.marker("briefing")
        if marker.exists():
            return
        marker.touch()
        self.log("making the morning briefing")
        try:
            with open(self.logs / f"{datetime.now(ET):%Y-%m-%d}.log", "a") as out:
                subprocess.run(
                    [sys.executable, "-m", "spy0dte.overnight", "--data", "data"],
                    cwd=self.project,
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    timeout=180,
                )
        except Exception as e:  # noqa: BLE001
            self.log(f"couldn't make the morning briefing: {e!r}")

    def _pick_strategies(self) -> None:
        """Score the day's strategies and pick tomorrow's, once a day. Never raises."""
        marker = self.marker("picked")
        if marker.exists():
            return
        wait = until_final(datetime.now(ET))
        if wait is None:  # an early close: hours until the day counts as over, so not yet
            self.log("the day's results are final at 4:05 PM: the evening run waits until then")
            return
        marker.touch()
        if wait:
            self.log(f"waiting {wait / 60:.0f} minutes for the day's results to be final")
            clock.sleep(wait)
        self.log("scoring today's strategies and picking tomorrow's")
        try:
            with open(self.logs / f"{datetime.now(ET):%Y-%m-%d}.log", "a") as out:
                subprocess.run(
                    [sys.executable, "-m", "spy0dte.picker", "--notify"],
                    cwd=self.project,
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    timeout=EVENING_LIMIT.total_seconds(),
                )
        except subprocess.TimeoutExpired:
            hours = EVENING_LIMIT.total_seconds() / 3600
            self.log(f"the evening run took over {hours:.0f} hours: stopped part-way")
            notify(
                "SPY bot: the evening run",
                f"It was stopped after {hours:.0f} hours, part-way through. Each step keeps "
                "what it finished, so the next evening run does the rest. The app's Data page "
                "has it.",
            )
        except Exception as e:  # noqa: BLE001
            self.log(f"couldn't pick tomorrow's strategies: {e!r}")

    def _run_trader(self) -> int:
        log_path = self.logs / f"{datetime.now(ET):%Y-%m-%d}.log"
        with open(log_path, "a") as out:
            command = (
                ["-m", "spy0dte.recorder", "--out", "data"]
                if self.record_only
                else ["-m", "spy0dte.paper", "--auto", "--ml-shadow"]
            )
            self.child = subprocess.Popen(
                [sys.executable, *command],
                cwd=self.project,
                stdout=out,
                stderr=subprocess.STDOUT,
            )
            code = self.child.wait()
        self.child = None
        return code

    def _sleep(self, seconds: int) -> None:
        end = clock.monotonic() + seconds
        while not self.stopping and clock.monotonic() < end:
            clock.sleep(1)

    def _nap(self, seconds: int) -> None:
        """As `_sleep`, but back at once when the clock on the wall has leapt: the Mac
        slept meanwhile (this clock stops then), and what it woke to is worth a look now."""
        end, wall = clock.monotonic() + seconds, clock.time()
        while not self.stopping and clock.monotonic() < end:
            clock.sleep(1)
            if clock.time() - wall > WOKE_AFTER:
                return
            wall = clock.time()

    def _on_stop(self, signum, frame) -> None:
        self.stopping = True
        if self.child and self.child.poll() is None:
            self.child.terminate()  # the trader saves its data and exits cleanly


def _load_env(project: Path) -> None:
    """The project's .env into the environment (the recorder's loader): for NTFY_TOPIC."""
    try:
        from spy0dte.recorder import load_env

        load_env(project / ".env")
    except Exception:  # noqa: BLE001, S110 - notifications just won't reach a phone
        pass


def systemd_units(project: Path, record_only: bool) -> dict[str, str]:
    """The Linux service (systemd, per user): `run` every minute, like launchd on the Mac.
    While one run is still going (market hours), systemd doesn't start another."""
    flag = " --record-only" if record_only else ""
    logs = project / "data" / "logs" / "service.log"
    return {
        f"{UNIT}.service": (
            "[Unit]\nDescription=SPY 0DTE bot service\nWants=network-online.target\n"
            "After=network-online.target\n\n[Service]\nType=simple\n"
            f"WorkingDirectory={project}\nExecStart={sys.executable} -m spy0dte.daily run{flag}\n"
            f"StandardOutput=append:{logs}\nStandardError=append:{logs}\n"
        ),
        f"{UNIT}.timer": (
            "[Unit]\nDescription=Check the SPY 0DTE bot every minute\n\n[Timer]\n"
            "OnCalendar=*-*-* *:*:00\nAccuracySec=1s\nPersistent=true\n\n"
            "[Install]\nWantedBy=timers.target\n"
        ),
    }


def _install_linux(project: Path, record_only: bool) -> None:
    SYSTEMD.mkdir(parents=True, exist_ok=True)
    for name, text in systemd_units(project, record_only).items():
        (SYSTEMD / name).write_text(text)
    subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "--user", "enable", "--now", f"{UNIT}.timer"], check=True)
    role = "records the market (a backup recorder)" if record_only else "paper trades"
    print(f"Installed. On weekdays from 9:20 AM to 4:00 PM ET it {role}, and it restarts if")
    print("anything fails. Headlines are collected from 4 AM on weekdays.")
    print("So it runs even when nobody is logged in, run this once (it asks for your password):")
    print(f"    sudo loginctl enable-linger {os.environ.get('USER', '$USER')}")
    print(f"Watch it live with:  tail -f data/logs/{datetime.now(ET):%Y-%m-%d}.log")


def install(project: Path, record_only: bool = False) -> None:
    if not (project / "pyproject.toml").exists() or not (project / ".env").exists():
        sys.exit("Run this from the project folder, after setting up .env.")
    if not MAC:
        (project / "data" / "logs").mkdir(parents=True, exist_ok=True)
        _install_linux(project, record_only)
        return
    logs = project / "data" / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    with open(PLIST, "wb") as f:
        plistlib.dump(
            {
                "Label": LABEL,
                "ProgramArguments": [sys.executable, "-m", "spy0dte.daily", "run"],
                "WorkingDirectory": str(project),
                "RunAtLoad": True,  # at login, including right after the Mac starts up
                # Every minute. Unlike a plain timer, a calendar schedule also fires as soon
                # as the Mac wakes from sleep, so it catches up right when the lid opens.
                "StartCalendarInterval": {},
                "StandardOutPath": str(logs / "service.log"),
                "StandardErrorPath": str(logs / "service.log"),
                "ProcessType": "Interactive",  # don't let macOS throttle it in the background
            },
            f,
        )
    domain = f"gui/{os.getuid()}"
    _unload(domain)
    subprocess.run(["launchctl", "bootstrap", domain, str(PLIST)], check=True)
    print("Installed. On weekdays from 9:20 AM to 4:00 PM ET, whenever this Mac is on and")
    print("you're logged in, the paper trader runs by itself and restarts if it crashes.")
    print("News headlines are collected from 4 AM on weekdays, and now and then otherwise.")
    print(f"Watch it live with:  tail -f data/logs/{datetime.now(ET):%Y-%m-%d}.log")


def _unload(domain: str) -> None:
    """Stop and unload the service if it is loaded, waiting until it is really gone."""
    subprocess.run(["launchctl", "bootout", f"{domain}/{LABEL}"], capture_output=True)
    for _ in range(30):  # the trader may take a few seconds to save its data and exit
        loaded = subprocess.run(["launchctl", "print", f"{domain}/{LABEL}"], capture_output=True)
        if loaded.returncode != 0:
            return
        clock.sleep(1)


def uninstall() -> None:
    if MAC:
        _unload(f"gui/{os.getuid()}")
        PLIST.unlink(missing_ok=True)
    else:
        subprocess.run(["systemctl", "--user", "disable", "--now", f"{UNIT}.timer"])
        subprocess.run(["systemctl", "--user", "stop", f"{UNIT}.service"])
        for name in (f"{UNIT}.service", f"{UNIT}.timer"):
            (SYSTEMD / name).unlink(missing_ok=True)
        subprocess.run(["systemctl", "--user", "daemon-reload"])
    print("Removed. It will no longer start by itself.")


def stop(project: Path) -> None:
    sup = Supervisor(project)
    sup.logs.mkdir(parents=True, exist_ok=True)
    sup.marker("stopped").touch()
    pid = _running_pid(sup.logs)
    if pid:
        os.kill(pid, signal.SIGTERM)
        print("Stopped. It will start again automatically on the next trading day.")
    else:
        print("It wasn't running. It won't start again today.")


def wake_test(project: Path) -> None:
    """Arm a trial of the service waking a half-awake Mac: the next time it's started in a
    dark wake, at whatever hour, it wakes the Mac fully and says so in the day's log."""
    logs = project / "data" / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    (logs / WAKE_TRIAL).touch()
    print("Ready. Now put the Mac to sleep: Apple menu, Sleep. Leave the lid open.")
    print("A sleeping Mac comes half awake by itself about every quarter of an hour. At the")
    print("first of those the bot's service should wake it the whole way: the screen comes")
    print("on with nobody touching it, within about 20 minutes. If it hasn't after half an")
    print("hour, it didn't work: wake the Mac yourself.")


def status(project: Path) -> None:
    logs = project / "data" / "logs"
    installed = PLIST.exists() if MAC else (SYSTEMD / f"{UNIT}.timer").exists()
    print(f"Installed:  {'yes' if installed else 'no (run: uv run spy0dte-daily install)'}")
    print(f"Running:    {'yes' if _running_pid(logs) else 'no'}")
    now = datetime.now(ET)
    print(f"Market hours now: {'yes' if in_session(now) else 'no'} ({now:%a %H:%M} ET)")
    for kind, text in (("closed", "Market closed today."), ("stopped", "Stopped for today.")):
        if (logs / f".{kind}-{now:%Y-%m-%d}").exists():
            print(text)
    from spy0dte.report import day_result, strategy_logs

    for name, fills in strategy_logs(project / "data").items():
        if fills.path(now.date()).exists():
            r = day_result(fills, now.date())
            held = "; a position is open" if r.still_open else ""
            print(f"Today ({name}): {len(r.trades)} trades, ${r.net_pnl:,.2f} after fees{held}")
    from spy0dte.news import load_events

    news = [
        e
        for e in load_events(project / "data")
        if e.day == now.date() and e.impact in ("high", "medium")
    ]
    print(f"News today: {'; '.join(e.describe() for e in news) if news else 'nothing major'}")
    from spy0dte.headlines import LiveHeadlines, briefing

    store = LiveHeadlines(project / "data", datetime.now(ET))
    print(f"Headlines:  {briefing(store, datetime.now(ET)).splitlines()[0]}")
    from spy0dte.coverage import day_coverage

    coverage = day_coverage(project / "data", now.date())
    print(f"Data today: {coverage.summary()}")
    if coverage.quotes and now.time() >= SESSION_END:
        for problem in coverage.problems():
            print(f"  missing: {problem}")
    today = logs / f"{now:%Y-%m-%d}.log"
    if today.exists():
        print(f"\nLast lines of {today.relative_to(project)}:")
        print("".join(today.read_text().splitlines(keepends=True)[-10:]), end="")


def _running_pid(logs: Path) -> int | None:
    """The supervisor's process id if it is running, from its lock file."""
    path = logs / "daily.lock"
    if not path.exists():
        return None
    with open(path) as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            text = path.read_text().strip()
            return int(text) if text.isdigit() else None
        fcntl.flock(f, fcntl.LOCK_UN)
        return None


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the paper trader automatically.")
    parser.add_argument(
        "command", choices=["install", "uninstall", "status", "stop", "run", "wake-test"]
    )
    parser.add_argument(
        "--record-only",
        action="store_true",
        help="a backup recorder: record in market hours instead of paper trading, never score",
    )
    args = parser.parse_args()
    project = Path.cwd()
    if args.command == "run":
        sys.exit(Supervisor(project, args.record_only).run())
    {
        "install": lambda: install(project, args.record_only),
        "uninstall": uninstall,
        "status": lambda: status(project),
        "stop": lambda: stop(project),
        "wake-test": lambda: wake_test(project),
    }[args.command]()


if __name__ == "__main__":
    main()
