from datetime import date, timedelta

from conftest import TRADING_DAY, at

from spy0dte.daily import after_exit, in_session, retry_delay
from spy0dte.recorder import EXIT_MARKET_CLOSED, EXIT_STOPPED

SATURDAY = date(2026, 10, 3)


def test_in_session_only_on_weekdays_from_9_20_to_4():
    assert not in_session(at(9, 19))
    assert in_session(at(9, 20))
    assert in_session(at(15, 59, 59))
    assert not in_session(at(16, 0))
    assert not in_session(at(12, 0, day=SATURDAY))


def test_retry_delay_backs_off_to_five_minutes():
    assert [retry_delay(n) for n in (1, 2, 3, 4, 5, 6)] == [30, 60, 120, 240, 300, 300]


TUESDAY = date(2026, 9, 29)


def test_after_exit():
    assert after_exit(0, at(10, 0), at(16, 0, 1)) == "done"  # normal end of day
    assert after_exit(0, at(10, 0), at(13, 0, 1)) == "done"  # a 1 PM early close
    assert after_exit(EXIT_STOPPED, at(10, 0), at(11, 0)) == "stopped"  # stopped on purpose
    assert after_exit(0, at(15, 0), at(10, 0, day=TUESDAY)) == "restart"  # slept overnight
    assert after_exit(0, at(15, 0), at(8, 0, day=TUESDAY)) == "done"  # woke before 9:20
    assert after_exit(EXIT_MARKET_CLOSED, at(9, 20), at(9, 21)) == "closed"
    assert after_exit(-9, at(10, 0), at(10, 5)) == "crashed"


def test_picking_is_due_after_a_recorded_trading_day(tmp_path):
    from spy0dte.daily import picking_due

    quotes = tmp_path / "quotes"
    quotes.mkdir()
    assert not picking_due(tmp_path, at(16, 30))  # nothing recorded: a holiday
    (quotes / f"{TRADING_DAY}.csv").write_text("ts,symbol,bid,ask\n")
    assert picking_due(tmp_path, at(16, 30)) and picking_due(tmp_path, at(23, 0))
    assert not picking_due(tmp_path, at(15, 59))  # not over yet


def test_the_service_picks_when_it_wakes_after_the_close(tmp_path, monkeypatch):
    from spy0dte import daily

    (tmp_path / "data" / "quotes").mkdir(parents=True)
    (tmp_path / "data" / "quotes" / f"{TRADING_DAY}.csv").write_text("ts,symbol,bid,ask\n")
    monkeypatch.setattr(
        daily, "datetime", type("D", (), {"now": staticmethod(lambda tz=None: at(17, 18))})
    )
    supervisor = daily.Supervisor(tmp_path)
    picked = []
    monkeypatch.setattr(supervisor, "collect_headlines", lambda: None)
    monkeypatch.setattr(supervisor, "_pick_strategies", lambda: picked.append(True))
    assert supervisor.run() == 0
    assert picked == [True]


def test_an_evening_run_past_its_limit_is_stopped_and_said(tmp_path, monkeypatch):
    import subprocess

    from spy0dte import daily

    supervisor = daily.Supervisor(tmp_path)
    supervisor.logs.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(daily, "until_final", lambda now: 0)
    limits, told = [], []

    def too_long(command, timeout, **kwargs):
        limits.append(timeout)
        raise subprocess.TimeoutExpired(command, timeout)

    monkeypatch.setattr(daily.subprocess, "run", too_long)
    monkeypatch.setattr(daily, "notify", lambda title, message: told.append((title, message)))
    supervisor._pick_strategies()
    assert limits == [3 * 3600]
    [(title, message)] = told
    assert title == "SPY bot: the evening run"
    assert message.startswith("It was stopped after 3 hours, part-way through.")
    supervisor._pick_strategies()  # once a day: the marker's there
    assert len(told) == 1


def test_premarket_snapshots_every_15_minutes_from_7_to_9_10():
    from spy0dte.daily import snapshot_due

    assert not snapshot_due(None, at(6, 59))
    assert snapshot_due(None, at(7, 0))
    assert not snapshot_due(at(7, 0), at(7, 14))
    assert snapshot_due(at(7, 0), at(7, 15))
    assert not snapshot_due(None, at(9, 10))  # the paper trader's own briefing comes next
    assert not snapshot_due(None, at(8, 0, day=SATURDAY))


def test_a_mac_awake_from_7_stays_awake_until_the_bot_starts():
    """On battery a Mac left alone sleeps again within a minute or two. One that its own
    schedule wakes at 8:00 has to be held awake from then, or it's asleep again by 9:20."""
    from datetime import date

    from spy0dte.daily import awake_until_start

    assert awake_until_start(at(6, 59)) == 0
    assert awake_until_start(at(7, 0)) == 140 * 60 + 300  # to 9:20, plus 5 minutes
    assert awake_until_start(at(8, 0)) == 80 * 60 + 300  # woken by its schedule
    assert awake_until_start(at(9, 19)) == 60 + 300
    assert awake_until_start(at(9, 20)) == 0  # the trader keeps it awake from here
    assert awake_until_start(at(8, 45, day=SATURDAY)) == 0
    assert awake_until_start(at(8, 0, day=date(2026, 11, 26))) == 0  # Thanksgiving: no session


def test_health_alerts_while_trading():
    from datetime import timedelta

    from spy0dte.daily import health_alerts

    plugged = {"plugged_in": True, "battery": 80}
    assert health_alerts(plugged, timedelta(seconds=20), at(10, 0)) == []

    def kinds(power, age=None, now=None):
        return [k for k, _ in health_alerts(power, age, now or at(10, 0))]

    assert kinds({"plugged_in": False, "battery": 60}) == ["battery"]
    assert kinds({"plugged_in": False, "battery": 20}) == ["battery", "battery-low"]
    assert kinds(plugged, timedelta(minutes=4)) == ["prices"]
    assert kinds(plugged, timedelta(minutes=4), at(9, 33)) == []  # still starting up
    assert kinds({}) == []  # couldn't tell (not a laptop, or pmset failed)
    # Unplugged after the close (the evening run going), the day's trading is done
    assert kinds({"plugged_in": False, "battery": 100}, now=at(16, 16)) == []
    assert kinds({"plugged_in": False, "battery": 100}, now=at(8, 30)) == ["battery"]


def test_the_backup_recorder_says_when_the_mac_isnt_running():
    from datetime import timedelta

    from spy0dte.daily import mac_alert

    yesterday = at(15, 55) - timedelta(days=3)  # (Friday's close, on a Monday)
    assert mac_alert(None, at(9, 30)) is None  # the Mac never said it would: nothing expected
    woke = at(8, 1)  # up at its alarm, and it said so: the bot has until 9:25
    assert mac_alert(woke, at(9, 24)) is None
    kind, message = mac_alert(woke, at(9, 25))
    assert kind == "mac-late" and message.startswith("No word from your Mac this morning")
    assert mac_alert(yesterday, at(9, 25))[0] == "mac-late"
    assert "Open the laptop, plug it in" in message and "is recording the market" in message
    assert mac_alert(at(9, 24, 40), at(9, 25)) is None  # it's running
    assert mac_alert(at(11, 2), at(11, 7)) is None  # a few missed minutes aren't silence
    kind, message = mac_alert(at(11, 2), at(11, 9))
    assert kind == "mac-quiet" and message.startswith("Your Mac went quiet at 11:02 AM")
    # The lid closed a few minutes before the close, as most days: the bot's day was done
    assert mac_alert(at(15, 54), at(15, 59, 30)) is None
    assert mac_alert(at(15, 30), at(15, 50)) is None  # (positions are closed by 3:45)
    assert mac_alert(at(15, 30), at(15, 40))[0] == "mac-quiet"  # ...but not before then


def test_the_backup_recorder_says_at_8_15_when_the_mac_hasnt_woken():
    """2026-10-12: the Mac's 8:00 alarm left it half awake, and the first word of that came
    at 9:25, after the bot was due. Told at 8:15, its owner has an hour to open it."""
    from spy0dte.daily import mac_alert

    friday = at(15, 55) - timedelta(days=3)
    assert mac_alert(friday, at(8, 14)) is None  # a quarter of an hour's grace
    kind, message = mac_alert(friday, at(8, 15))
    assert kind == "mac-asleep" and message.startswith("Your Mac doesn't seem to have woken")
    assert "due at 8:00 AM" in message and "can't start at 9:20" in message
    assert mac_alert(friday, at(9, 24))[0] == "mac-asleep"  # (told once a day: alert_once)
    assert mac_alert(at(8, 0, 30), at(8, 15)) is None  # it's up, and said so
    assert mac_alert(None, at(8, 30)) is None  # no Mac has ever said so: nothing expected
    # Not on a day without a session: the Mac is left to sleep
    assert mac_alert(friday, at(8, 30, day=SATURDAY)) is None
    wednesday = at(15, 55, day=date(2026, 11, 25))
    assert mac_alert(wednesday, at(8, 30, day=date(2026, 11, 26))) is None  # Thanksgiving


def test_a_mac_thats_up_before_the_session_says_so_but_not_one_half_awake(monkeypatch):
    from types import SimpleNamespace

    from spy0dte import daily

    state = ["Current System Capabilities are: CPU Graphics Audio Network \n"]

    def run(command, **how):
        return SimpleNamespace(stdout=state[0])

    def broken(command, **how):
        raise OSError("no pmset")

    monkeypatch.setattr(daily, "MAC", True)
    assert daily.up_for_the_day(at(8, 0), run) and daily.up_for_the_day(at(9, 19), run)
    assert not daily.up_for_the_day(at(7, 59), run)  # before the hour it's meant to be up
    assert not daily.up_for_the_day(at(9, 20), run)  # the session: the bot says so from here
    assert not daily.up_for_the_day(at(8, 30, day=SATURDAY), run)
    assert not daily.up_for_the_day(at(8, 30, day=date(2026, 11, 26)), run)  # Thanksgiving
    # Awake for a moment isn't up: a notification lights a sleeping Mac's screen for seconds
    assert not daily.up_for_the_day(at(8, 30), run, timedelta(seconds=60))
    assert daily.up_for_the_day(at(8, 30), run, timedelta(minutes=3))
    state[0] = "Current System Capabilities are: CPU Network \n"
    assert not daily.up_for_the_day(at(8, 30), run)  # a dark wake: asleep again in a minute
    assert daily.up_for_the_day(at(8, 30), broken)  # it can't tell, but it is running
    monkeypatch.setattr(daily, "MAC", False)
    assert daily.up_for_the_day(at(8, 30), broken)  # (another machine has no dark wake)


def test_before_the_session_the_mac_says_its_up_and_the_recorder_looks(tmp_path, monkeypatch):
    import os
    from datetime import datetime

    from spy0dte import backup, daily

    now = [at(8, 20)]

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now[0]

    told, said, up = [], [], [True]
    monkeypatch.setattr(daily, "datetime", Clock)
    monkeypatch.setattr(daily, "notify", lambda title, message: told.append((title, message)))
    monkeypatch.setattr(daily, "up_for_the_day", lambda now, awake=None: up[0])
    monkeypatch.setattr(backup, "say_alive", lambda data: said.append(now[0]) or True)

    def service(record_only=False):
        supervisor = daily.Supervisor(tmp_path, record_only=record_only)
        for rest in ("collect_headlines", "_wake_fully", "_refresh_calendar"):
            monkeypatch.setattr(supervisor, rest, lambda: None)
        for rest in ("_snapshot_if_due", "_stay_awake_until_start"):
            monkeypatch.setattr(supervisor, rest, lambda: None)
        return supervisor

    # The Mac, up at 8:20, tells the recorder so; one that's only half awake doesn't
    from spy0dte.app import plan

    monkeypatch.setattr(plan, "power", lambda: {"plugged_in": False, "battery": 64})
    (tmp_path / "data").mkdir()
    backup.remember(tmp_path / "data", host="pi@spybot-pi.local")
    assert service().run() == 0 and said == [at(8, 20)]
    # ...and tells its owner, once a morning, in the battery warning's words when that's so
    assert service().run() == 0 and len(told) == 1 and len(said) == 2
    assert told[0][0] == "SPY bot: your Mac is up"
    assert told[0][1].startswith("The Mac is on battery (64%): it's awake at 8:20 AM, but plug")
    told.clear()
    said.clear()
    said.append(at(8, 20))
    up[0] = False
    assert service().run() == 0 and len(said) == 1 and told == []
    # The recorder, a morning the Mac last spoke on Friday: its owner is told, once
    alive = tmp_path / backup.ALIVE_FILE
    alive.touch()
    friday = (at(15, 55) - timedelta(days=3)).timestamp()
    os.utime(alive, (friday, friday))
    pi = service(record_only=True)
    assert pi.run() == 0 and pi.run() == 0
    assert [title for title, _ in told] == ["Your Mac needs attention"]
    assert told[0][1].startswith("Your Mac doesn't seem to have woken up this morning")
    assert "doesn't seem to have woken" in (pi.logs / f"{TRADING_DAY}.log").read_text()
    # It looks only before the session. After a 1 PM close the Mac may sleep: that's no silence
    now[0] = at(14, 0)
    pi.marker("closed").touch()
    os.utime(alive, (at(13, 5).timestamp(), at(13, 5).timestamp()))
    assert pi.run() == 0 and len(told) == 1
    # ...and with word from the Mac since 8:00, nothing is said
    now[0] = at(8, 20, day=TUESDAY)
    os.utime(alive, (at(8, 19, day=TUESDAY).timestamp(),) * 2)
    assert pi.run() == 0 and len(told) == 1
    os.utime(alive, (at(7, 55, day=TUESDAY).timestamp(),) * 2)
    assert pi.run() == 0 and len(told) == 2


def test_the_recorder_watches_the_mac_and_the_mac_says_its_running(tmp_path, monkeypatch):
    import os

    from spy0dte import backup, daily

    told = []
    monkeypatch.setattr(daily, "notify", lambda title, message: told.append((title, message)))
    (tmp_path / "data" / "logs").mkdir(parents=True)
    # On the recorder: no file from the Mac yet, so nothing is expected of it
    pi = daily.Supervisor(tmp_path, record_only=True)
    pi._watch_mac(at(9, 30))
    assert told == []
    # The Mac last said so on Friday afternoon: on Monday at 9:30 its owner is told, once
    alive = tmp_path / backup.ALIVE_FILE
    alive.touch()
    friday = (at(15, 55) - timedelta(days=3)).timestamp()
    os.utime(alive, (friday, friday))
    pi._watch_mac(at(9, 30))
    pi._watch_mac(at(9, 31))
    assert len(told) == 1 and told[0][0] == "Your Mac needs attention"
    assert told[0][1].startswith("No word from your Mac this morning")
    assert "spy0dte-daily status" not in told[0][1]  # (that's for the recorder's own troubles)
    # It starts, then goes quiet at 11:02: told again, as a different thing
    os.utime(alive, (at(11, 2).timestamp(), at(11, 2).timestamp()))
    pi._watch_mac(at(11, 5))
    assert len(told) == 1
    pi._watch_mac(at(11, 10))
    assert len(told) == 2 and "went quiet at 11:02 AM" in told[1][1]
    # On the Mac: it says it's running only if a recorder's address is kept
    said = []
    monkeypatch.setattr(backup, "say_alive", lambda data: said.append(data) or True)
    mac = daily.Supervisor(tmp_path)
    mac._say_alive()
    assert said == []
    backup.remember(tmp_path / "data", host="pi@spybot-pi.local")
    mac._say_alive()
    assert said == [tmp_path / "data"]


def test_the_evening_run_waits_until_the_days_results_are_final():
    """Run on the stroke of the close, the scoring left the day out: it counts a day as
    finished a few minutes later."""
    from spy0dte.daily import until_final
    from spy0dte.scoreboard import finished

    assert until_final(at(16, 0)) == 300  # the close: five minutes to go
    assert finished(at(16, 0).date(), at(16, 0) + timedelta(seconds=until_final(at(16, 0))))
    assert until_final(at(16, 3, 50)) == 75  # (counted in quarter minutes)
    assert until_final(at(16, 5)) == 0 and until_final(at(18, 30)) == 0  # final already
    assert until_final(at(13, 0)) is None  # an early close: hours off, not a wait
    assert until_final(at(15, 55)) == 600 and until_final(at(15, 54)) is None


def test_after_an_early_close_the_evening_run_is_left_for_after_four(tmp_path, monkeypatch):
    """The market closes at 1 PM a few days a year. The day's results aren't final until
    4:05, so the run isn't made then (and isn't marked as made): the service, started again
    every minute, makes it once the day is over."""
    from spy0dte import daily

    now = [at(13, 0, 30)]
    monkeypatch.setattr(
        daily, "datetime", type("D", (), {"now": staticmethod(lambda tz=None: now[0])})
    )
    ran, slept = [], []
    monkeypatch.setattr(daily.subprocess, "run", lambda *a, **k: ran.append(a[0]))
    monkeypatch.setattr(daily.clock, "sleep", slept.append)
    supervisor = daily.Supervisor(tmp_path)
    supervisor.logs.mkdir(parents=True, exist_ok=True)

    supervisor._pick_strategies()  # the trader finished at 1 PM
    assert ran == [] and slept == [] and not supervisor.marker("picked").exists()
    assert "waits until then" in (supervisor.logs / f"{TRADING_DAY}.log").read_text()

    now[0] = at(16, 2)  # a later start, just after the usual close: a short wait, then the run
    supervisor._pick_strategies()
    assert slept == [180] and len(ran) == 1 and "spy0dte.picker" in ran[0]
    assert supervisor.marker("picked").exists()

    now[0] = at(17, 0)  # and only once a day
    supervisor._pick_strategies()
    assert len(ran) == 1


def test_a_mac_thats_only_half_awake_in_the_trading_day_is_woken_fully(monkeypatch):
    """A sleeping Mac comes up for under a minute at a time without its screen (a dark wake),
    and its 8:00 alarm can leave it at that. The bot then runs only in those minutes."""
    from datetime import date
    from types import SimpleNamespace

    from spy0dte import daily

    awake = "Current System Capabilities are: CPU Graphics Audio Network \nCurrent Power State: 4\n"
    dark = "Current System Capabilities are: CPU Network \nCurrent Power State: 1\n"
    assert daily.half_awake(dark) and not daily.half_awake(awake) and not daily.half_awake("")

    monkeypatch.setattr(daily, "MAC", True)
    state, started = [dark], []

    def run(command, **how):
        return SimpleNamespace(stdout=state[0])

    def start(command, **how):
        started.append(command)

    assert daily.wake_fully(at(8, 0), run, start) and daily.wake_fully(at(10, 42), run, start)
    assert started[0][:2] == ["/usr/bin/caffeinate", "-u"]  # as a key press would
    assert not daily.wake_fully(at(7, 59), run, start)  # before the hour it's meant to be up
    assert not daily.wake_fully(at(16, 0), run, start)  # the session's over
    assert not daily.wake_fully(at(10, 0, day=SATURDAY), run, start)
    assert not daily.wake_fully(at(10, 0, day=date(2026, 11, 26)), run, start)  # Thanksgiving
    assert daily.wake_fully(at(8, 0), run, start) == "half awake"
    state[0] = awake
    assert not daily.wake_fully(at(10, 0), run, start) and len(started) == 3  # nothing to do
    # One that has only just woken is woken the same, however awake it looks: lit by a
    # notification, a sleeping Mac looks it for 14 seconds
    assert daily.wake_fully(at(10, 0), run, start, just_woke=True) == "just woken"
    assert len(started) == 4 and started[-1][:2] == ["/usr/bin/caffeinate", "-u"]
    assert not daily.wake_fully(at(7, 59), run, start, just_woke=True)  # (not before 8:00)

    def broken(command, **how):
        raise OSError("no pmset")

    assert not daily.wake_fully(at(10, 0), broken, start)  # never raises
    assert daily.wake_fully(at(10, 0), broken, start, just_woke=True) == "just woken"
    monkeypatch.setattr(daily, "MAC", False)
    assert not daily.wake_fully(at(10, 0), lambda *a, **k: SimpleNamespace(stdout=dark), start)


def test_what_the_owner_is_told_when_the_mac_is_up():
    from spy0dte.daily import up_message

    assert up_message({"plugged_in": True, "battery": 100}, at(8, 3)) == (
        "Awake and on the charger at 8:03 AM. The bot starts at 9:20."
    )
    on_battery = up_message({"plugged_in": False, "battery": 64}, at(8, 3))
    assert on_battery.startswith("The Mac is on battery (64%): it's awake at 8:03 AM, but plug in")
    assert on_battery.endswith("The bot starts at 9:20.")
    assert up_message({}, at(8, 3)) == "Awake at 8:03 AM. The bot starts at 9:20."  # can't tell


def test_the_service_knows_how_long_the_mac_has_been_awake(tmp_path):
    """It starts every minute while the Mac is awake, so a gap between two starts is a sleep."""
    from spy0dte.daily import beat

    path = tmp_path / ".beat"
    assert beat(path, at(8, 0)) == timedelta(0)  # the first start: it has just woken
    assert beat(path, at(8, 1)) == timedelta(minutes=1)
    assert beat(path, at(8, 2, 20)) == timedelta(minutes=2, seconds=20)  # (a start a little late)
    assert beat(path, at(8, 20)) == timedelta(0)  # 18 minutes without one: it slept meanwhile
    assert beat(path, at(8, 21)) == timedelta(minutes=1)
    path.write_text("not what it wrote\n")
    assert beat(path, at(8, 22)) == timedelta(0)  # can't read it: begin again
    assert beat(path, at(8, 21)) == timedelta(0)  # the clock was set back: begin again
    assert beat(tmp_path / "none" / ".beat", at(8, 0)) is None  # nowhere to keep it: can't tell


def test_a_mac_that_has_only_just_woken_is_woken_fully_and_isnt_called_up_yet(
    tmp_path, monkeypatch
):
    """The evening of 2026-10-12: asleep, the Mac lit its screen for 14 seconds three times in
    half an hour (Siri thought it was spoken to) and looked fully awake each time. In such a
    moment the service did nothing, and would have told the backup recorder the Mac was up,
    so its owner wouldn't have heard at 8:15 that it wasn't."""
    from datetime import datetime
    from types import SimpleNamespace

    from spy0dte import backup, daily

    now = [at(8, 0)]

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now[0]

    looks_awake = SimpleNamespace(stdout="Current System Capabilities are: CPU Graphics Audio \n")
    woken, said, told = [], [], []
    from spy0dte.app import plan

    monkeypatch.setattr(plan, "power", lambda: {"plugged_in": True, "battery": 100})
    monkeypatch.setattr(daily, "notify", lambda title, message: told.append((title, message)))

    def wake_fully(when, always=False, just_woke=False, **how):
        woken.append(just_woke)
        return "just woken" if just_woke else ""

    really_up = daily.up_for_the_day
    monkeypatch.setattr(daily, "MAC", True)
    monkeypatch.setattr(daily, "datetime", Clock)
    monkeypatch.setattr(daily, "wake_fully", wake_fully)
    monkeypatch.setattr(
        daily,
        "up_for_the_day",
        lambda when, awake=None: really_up(when, lambda *a, **how: looks_awake, awake),
    )
    monkeypatch.setattr(backup, "say_alive", lambda data: said.append(now[0]) or True)
    (tmp_path / "data").mkdir()
    backup.remember(tmp_path / "data", host="pi@spybot-pi.local")

    def start():
        supervisor = daily.Supervisor(tmp_path)
        for rest in ("collect_headlines", "_snapshot_if_due", "_stay_awake_until_start"):
            monkeypatch.setattr(supervisor, rest, lambda: None)
        assert supervisor.run() == 0
        return supervisor

    # Woken at 8:00: the first start wakes it the whole way, whatever it looks like...
    log = start().logs / f"{TRADING_DAY}.log"
    assert woken == [True] and "had only just woken" in log.read_text()
    assert said == []  # ...and doesn't call it up yet
    for minute in (1, 2):
        now[0] = at(8, minute)
        start()
    assert woken == [True, False, False] and said == [] and told == []
    now[0] = at(8, 3)  # still here three minutes on: it's up, and the recorder hears so
    start()
    assert said == [at(8, 3)]
    # ...and so does its owner, who isn't always beside it: once
    up = ("SPY bot: your Mac is up", "Awake and on the charger at 8:03 AM. The bot starts at 9:20.")
    assert told == [up]
    now[0] = at(8, 4)
    start()
    assert said == [at(8, 3), at(8, 4)] and told == [up]
    # Asleep again, then up for a moment at 8:40: woken, and not called up
    now[0] = at(8, 40)
    start()
    assert woken[-1] is True and len(said) == 2


def test_in_the_session_the_running_service_looks_for_a_half_awake_mac(tmp_path, monkeypatch):
    """While the bot runs nothing starts the service again, so its own watch is what finds a
    Mac that slept and only half woke: as soon as it wakes, not when its minute is up."""
    from types import SimpleNamespace

    from spy0dte import daily
    from spy0dte.app import plan

    t = {"mono": 0.0, "wall": 1000.0}

    def sleep(seconds):
        t["mono"] += seconds
        t["wall"] += seconds + (900 if t["mono"] == 3 else 0)  # asleep a quarter of an hour

    stand_in = SimpleNamespace(monotonic=lambda: t["mono"], time=lambda: t["wall"], sleep=sleep)
    monkeypatch.setattr(daily, "clock", stand_in)
    (tmp_path / "data" / "logs").mkdir(parents=True)
    supervisor = daily.Supervisor(tmp_path)
    supervisor._nap(60)
    assert t["mono"] == 3  # back at once: the clock on the wall leapt
    supervisor._nap(5)
    assert t["mono"] == 8  # otherwise it waits its time out

    looks = []
    monkeypatch.setattr(daily, "wake_fully", lambda now, **how: looks.append(now) or "half awake")
    monkeypatch.setattr(daily, "notify", lambda title, message: None)
    monkeypatch.setattr(plan, "power", lambda: {})
    monkeypatch.setattr(supervisor, "_say_alive", lambda: None)
    monkeypatch.setattr(supervisor, "_nap", lambda seconds: setattr(supervisor, "stopping", True))
    supervisor._watch_health()
    assert len(looks) == 1
    logged = "".join(p.read_text() for p in supervisor.logs.glob("*.log"))
    assert "only half awake (a dark wake): waking it fully" in logged
    # A backup recorder isn't a laptop: it doesn't look
    pi = daily.Supervisor(tmp_path, record_only=True)
    monkeypatch.setattr(pi, "_watch_mac", lambda now: None)
    monkeypatch.setattr(pi, "_nap", lambda seconds: setattr(pi, "stopping", True))
    pi._watch_health()
    assert len(looks) == 1


def test_a_trial_of_the_waking_can_be_asked_for_at_any_hour(tmp_path, monkeypatch, capsys):
    """`spy0dte-daily wake-test` arms one trial: the next start of the service that finds the
    Mac half awake wakes it fully, even outside trading hours, and the trial is over."""
    import os

    from spy0dte import daily

    woke = []

    def wake_fully(now, always=False, **how):
        woke.append(always)
        return "half awake" if half[0] else ""

    monkeypatch.setattr(daily, "wake_fully", wake_fully)
    monkeypatch.setattr(
        daily, "datetime", type("D", (), {"now": staticmethod(lambda tz=None: at(21, 30))})
    )
    daily.wake_test(tmp_path)
    assert "put the Mac to sleep" in capsys.readouterr().out
    supervisor = daily.Supervisor(tmp_path)
    trial = supervisor.logs / daily.WAKE_TRIAL
    assert trial.exists()

    half = [False]  # started while the Mac is properly awake: the trial waits
    os.utime(trial, (at(21, 0).timestamp(),) * 2)
    supervisor._wake_fully()
    assert woke == [True] and trial.exists()
    half[0] = True  # ...and in a dark wake it's woken, at 9:30 at night, and said
    supervisor._wake_fully()
    assert woke == [True, True] and not trial.exists()
    assert "for the trial" in (supervisor.logs / f"{TRADING_DAY}.log").read_text()
    supervisor._wake_fully()  # after that it's the trading day's rule again
    assert woke[-1] is False
    # A trial never met is forgotten, not left to fire days later
    trial.touch()
    os.utime(trial, (at(8, 0).timestamp(),) * 2)  # armed 13 and a half hours ago
    supervisor._wake_fully()
    assert not trial.exists() and len(woke) == 3


def test_the_stock_scanner_runs_beside_the_bot_and_comes_back_if_it_stops(tmp_path, monkeypatch):
    from datetime import datetime

    from spy0dte import daily

    now = [at(9, 10)]

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now[0]

    started = []

    class Process:
        def __init__(self, command, **kwargs):
            started.append(command)
            self.running = True

        def poll(self):
            return None if self.running else 0

    monkeypatch.setattr(daily, "datetime", Clock)
    monkeypatch.setattr(daily.subprocess, "Popen", Process)
    (tmp_path / "data" / "logs").mkdir(parents=True)
    supervisor = daily.Supervisor(tmp_path)
    supervisor.child = object()  # the bot is running
    supervisor._scanner_if_due()
    assert started == []  # before 9:20
    now[0] = at(9, 31)
    supervisor._scanner_if_due()
    supervisor._scanner_if_due()
    assert len(started) == 1 and started[0][1:] == ["-m", "spy0dte.scanner", "--run"]
    supervisor.scanner.running = False  # it stopped
    now[0] = at(9, 33)
    supervisor._scanner_if_due()
    assert len(started) == 1  # not again within 5 minutes
    now[0] = at(9, 37)
    supervisor._scanner_if_due()
    assert len(started) == 2
    supervisor.scanner.running = False
    now[0] = at(16, 0)
    supervisor._scanner_if_due()
    assert len(started) == 2  # not after the close
    supervisor.child, now[0] = None, at(10, 0)
    supervisor._scanner_if_due()
    assert len(started) == 2  # nor while the bot isn't running
    pi = daily.Supervisor(tmp_path, record_only=True)
    pi.child = object()
    pi._scanner_if_due()
    assert len(started) == 2  # nor on the backup recorder


def test_the_swing_desks_options_are_priced_once_a_day_just_before_3_55(tmp_path, monkeypatch):
    from datetime import datetime

    from spy0dte import daily

    now = [at(15, 40)]

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now[0]

    started = []
    monkeypatch.setattr(daily, "datetime", Clock)
    monkeypatch.setattr(daily.subprocess, "Popen", lambda command, **kw: started.append(command))
    (tmp_path / "data" / "logs").mkdir(parents=True)
    supervisor = daily.Supervisor(tmp_path)
    supervisor.child = object()  # the bot is running
    supervisor._swing_held_if_due()
    assert started == []  # too early
    now[0] = at(15, 50)
    supervisor._swing_held_if_due()
    supervisor._swing_held_if_due()
    assert started == [[daily.sys.executable, "-m", "spy0dte.swing", "--held"]]  # once
    now[0] = at(15, 56)
    supervisor._swing_held_if_due()
    pi = daily.Supervisor(tmp_path, record_only=True)
    pi.child, now[0] = object(), at(15, 51, day=TRADING_DAY + timedelta(days=1))
    pi._swing_held_if_due()
    assert len(started) == 1  # not after the minute, nor on the backup recorder
