from datetime import timedelta

from conftest import TRADING_DAY, at

from spy0dte import backup
from spy0dte.backup import BACKUP_DIR

DAY = str(TRADING_DAY)


def write(path, header, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join([header, *rows]) + "\n")


def quotes(minutes, price=650.0):
    rows = []
    for m in minutes:
        t = at(10, 0) + timedelta(minutes=m)
        rows.append(f"{t.isoformat()},SPY,{price},{price + 0.02}")
        rows.append(f"{(t + timedelta(seconds=20)).isoformat()},SPY260928C00650000,1.0,1.02")
    return rows


def test_a_gap_in_the_macs_day_is_filled_where_it_belongs(tmp_path):
    header = "ts,symbol,bid,ask"
    write(tmp_path / BACKUP_DIR / "quotes" / f"{DAY}.csv", header, quotes(range(10)))
    mac = quotes([0, 1, 2, 7, 8, 9])  # asleep from 10:03 to 10:07
    mac.insert(3, f"{at(9, 59, 50).isoformat()},SPY,650.0,650.02")  # arrived late: stays put
    write(tmp_path / "quotes" / f"{DAY}.csv", header, mac)
    report = backup.compare(tmp_path, TRADING_DAY)
    assert report["mac_minutes"] == 7 and report["pi_minutes"] == 10 and report["max_diff"] == 0
    assert report["pi_only"] == [(at(10, 3).isoformat(), at(10, 7).isoformat())]
    filled = backup.fill_day(tmp_path, TRADING_DAY)
    assert filled["minutes"] == 4 and filled["rows"] == {"quotes": 8} and not filled["whole_day"]
    rows = (tmp_path / "quotes" / f"{DAY}.csv").read_text().splitlines()[1:]
    assert rows[3].startswith(at(9, 59, 50).isoformat())  # the Mac's own order kept
    assert rows[7:15] == quotes(range(3, 7))  # the Pi's block, right after 10:02's rows
    assert (tmp_path / "backup" / "originals" / "quotes" / f"{DAY}.csv.gz").exists()
    assert backup.fill_day(tmp_path, TRADING_DAY)["rows"] == {}  # nothing more to fill


def test_a_whole_missed_day_and_its_extras_come_from_the_backup(tmp_path):
    write(tmp_path / BACKUP_DIR / "quotes" / f"{DAY}.csv", "ts,symbol,bid,ask", quotes(range(3)))
    write(tmp_path / BACKUP_DIR / "sessions.csv", "date,open,close", [f"{DAY},09:30,16:00"])
    briefing = tmp_path / BACKUP_DIR / "briefings" / f"{DAY}.json"
    briefing.parent.mkdir(parents=True)
    briefing.write_text("{}")
    head = "seen,published,source,title,link"
    write(tmp_path / BACKUP_DIR / "headlines" / f"{DAY}.csv", head,
          [f"{at(5, 0).isoformat()},{at(4, 0).isoformat()},cnbc,Futures rise,x",
           f"{at(6, 0).isoformat()},{at(5, 0).isoformat()},cnbc,Oil falls,y"])  # fmt: skip
    write(
        tmp_path / "headlines" / f"{DAY}.csv",
        head,
        [f"{at(6, 1).isoformat()},{at(5, 0).isoformat()},cnbc,Oil falls,y"],
    )  # the Mac saw it
    stale = tmp_path / "scoreboard" / f"{DAY}.json"
    stale.parent.mkdir()
    stale.write_text("{}")
    tried = tmp_path / "cost-ideas" / f"{DAY}.json"  # set against the scoreboard's day
    tried.parent.mkdir()
    tried.write_text("{}")
    filled = backup.fill_day(tmp_path, TRADING_DAY)
    assert filled["whole_day"] and filled["rows"]["quotes"] == -1
    assert (tmp_path / "quotes" / f"{DAY}.csv").exists()
    assert (tmp_path / "briefings" / f"{DAY}.json").exists() and filled["rows"]["sessions"] == 1
    headlines = (tmp_path / "headlines" / f"{DAY}.csv").read_text().splitlines()[1:]
    assert [h.split(",")[3] for h in headlines] == ["Futures rise", "Oil falls"]
    assert headlines[1].startswith(at(6, 1).isoformat())  # the Mac's own sighting kept
    assert not stale.exists() and not tried.exists()  # rescored on the fuller data


def test_the_nightly_step_runs_once_per_new_backup(tmp_path):
    write(tmp_path / BACKUP_DIR / "quotes" / f"{DAY}.csv", "ts,symbol,bid,ask", quotes(range(5)))
    write(tmp_path / "quotes" / f"{DAY}.csv", "ts,symbol,bid,ask", quotes(range(5)))
    evening = at(20, 0)
    logged = []
    assert backup.update(tmp_path, at(12, 0), logged.append) == []  # the day isn't over
    assert backup.update(tmp_path, evening, logged.append) == [] and "agrees" in logged[-1]
    logged.clear()
    backup.update(tmp_path, evening, logged.append)
    assert logged == []  # nothing new from the Pi
    s = backup.status(tmp_path)
    assert s["set_up"] and s["days"][0]["day"] == DAY and s["last_sync"]


def test_the_backup_recorders_service():
    from pathlib import Path

    from spy0dte import daily

    units = daily.systemd_units(Path("/home/pi/spy-0dte-bot"), record_only=True)
    service = units["spy0dte-daily.service"]
    assert "spy0dte.daily run --record-only" in service
    assert "WorkingDirectory=/home/pi/spy-0dte-bot" in service
    assert "OnCalendar=*-*-* *:*:00" in units["spy0dte-daily.timer"]
    assert "--record-only" not in daily.systemd_units(Path("/x"), False)["spy0dte-daily.service"]


def test_the_macs_evening_run_also_starts_for_a_day_only_the_backup_recorded(tmp_path):
    from spy0dte.daily import picking_due

    assert not picking_due(tmp_path, at(17, 0))
    (tmp_path / BACKUP_DIR / "quotes").mkdir(parents=True)
    (tmp_path / BACKUP_DIR / "quotes" / f"{DAY}.csv").write_text("ts,symbol,bid,ask\n")
    assert picking_due(tmp_path, at(17, 0))


# --- looking after the recorder itself ---


def touch(path, when, text="x\n"):
    """A file last written at `when`, as Syncthing keeps a file's own time."""
    import os

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    os.utime(path, (when.timestamp(), when.timestamp()))


def pi_day(tmp_path, ends, kinds=("quotes", "bars", "options", "flow")):
    for kind in kinds:
        touch(tmp_path / BACKUP_DIR / kind / f"{DAY}.csv", ends)


def test_the_recorders_day_is_whole_when_each_file_reaches_the_close(tmp_path):
    assert backup.short(tmp_path, TRADING_DAY) == "is missing"
    # The lid closed at 3:55: what had arrived of the Pi's day by then isn't the day
    pi_day(tmp_path, at(15, 54))
    assert backup.short(tmp_path, TRADING_DAY) == "stops at 3:54 PM"
    pi_day(tmp_path, at(16, 0))
    assert backup.short(tmp_path, TRADING_DAY) is None
    # One file that stopped early, or never came, and the day isn't whole
    touch(tmp_path / BACKUP_DIR / "options" / f"{DAY}.csv", at(14, 10))
    assert backup.short(tmp_path, TRADING_DAY) == "stops at 2:10 PM"
    (tmp_path / BACKUP_DIR / "options" / f"{DAY}.csv").unlink()
    (tmp_path / BACKUP_DIR / "flow" / f"{DAY}.csv").unlink()
    assert backup.short(tmp_path, TRADING_DAY) == "lacks its options and flow"
    # A half day is whole at its own close, as either recorder noted it that morning
    pi_day(tmp_path, at(13, 0))
    assert backup.short(tmp_path, TRADING_DAY) == "stops at 1:00 PM"
    write(tmp_path / BACKUP_DIR / "sessions.csv", "date,open,close", [f"{DAY},09:30,13:00"])
    assert backup.closes(tmp_path, TRADING_DAY) == at(13, 0)
    assert backup.short(tmp_path, TRADING_DAY) is None
    write(tmp_path / "sessions.csv", "date,open,close", [f"{DAY},09:30,16:00"])  # the Mac's first
    assert backup.closes(tmp_path, TRADING_DAY) == at(16, 0)
    assert backup.closes(tmp_path, TRADING_DAY + timedelta(days=1)).hour == 16  # not noted: 4 PM


def test_the_evening_run_waits_for_the_recorders_day_to_arrive(tmp_path):
    # The lid closed at 3:55: the Mac's day ends there, and so does what came of the Pi's
    touch(tmp_path / "quotes" / f"{DAY}.csv", at(15, 55))
    pi_day(tmp_path, at(15, 54))
    said, naps = [], []

    def syncing(seconds):  # Syncthing brings the rest of the Pi's day after two looks
        naps.append(seconds)
        if len(naps) == 2:
            pi_day(tmp_path, at(16, 0))

    assert backup.wait_for(tmp_path, TRADING_DAY, sleep=syncing, log=said.append)
    assert naps == [10, 10] and "Waiting up to 300 seconds" in said[0]
    assert said[1] == f"The backup recorder's {DAY} arrived after 20 seconds."
    # Already here: no waiting, and nothing to say
    assert backup.wait_for(tmp_path, TRADING_DAY, sleep=naps.append, log=said.append)
    assert len(naps) == 2 and len(said) == 2
    # One of its files still on the way: it waits, and gives up when its patience runs out
    (tmp_path / BACKUP_DIR / "flow" / f"{DAY}.csv").unlink()
    assert not backup.wait_for(
        tmp_path, TRADING_DAY, patience=30, sleep=naps.append, log=said.append
    )
    assert naps[2:] == [10, 10, 10]
    # No recorder, or a day neither machine recorded (a weekend's headlines aren't one)
    assert not backup.wait_for(tmp_path / "none", TRADING_DAY, sleep=naps.append)
    weekend = TRADING_DAY + timedelta(days=5)
    touch(tmp_path / BACKUP_DIR / "headlines" / f"{weekend}.csv", at(12, 0, day=weekend))
    assert not backup.wait_for(tmp_path, weekend, sleep=naps.append)
    assert len(naps) == 5


def test_the_evening_run_gives_the_recorder_its_time_once_a_day(tmp_path):
    header = "ts,symbol,bid,ask"
    write(tmp_path / "quotes" / f"{DAY}.csv", header, quotes(range(5)))
    write(tmp_path / BACKUP_DIR / "quotes" / f"{DAY}.csv", header, quotes(range(10)))
    naps, said = [], []
    evening = at(18, 30)
    # Its bars, options and order flow never come: it waits, then fills from what's here
    filled = backup.evening(tmp_path, evening, said.append, patience=20, sleep=naps.append)
    assert filled == [TRADING_DAY] and naps == [10, 10]
    assert "Waiting up to 20 seconds" in said[0] and "filled 5 minutes" in said[-1]
    assert backup.recorder(tmp_path)["waited"] == DAY
    # The run repeated that evening doesn't wait again
    assert backup.evening(tmp_path, evening, said.append, patience=20, sleep=naps.append) == []
    assert len(naps) == 2
    # During the day there's nothing to wait for, and nothing is filled until it's over
    other = tmp_path / "other"
    write(other / "quotes" / f"{DAY}.csv", header, quotes(range(5)))
    write(other / BACKUP_DIR / "quotes" / f"{DAY}.csv", header, quotes(range(10)))
    assert backup.evening(other, at(12, 0), said.append, sleep=naps.append) == []
    assert len(naps) == 2 and not backup.recorder(other)


def test_a_file_the_feed_sent_neither_machine_isnt_the_recorders_lack(tmp_path):
    """On 2026-10-12 no order flow reached either machine, and the evening run told the owner
    that the recorder "lacks its flow" and needs a look."""
    import json

    pi_day(tmp_path, at(16, 0), kinds=("quotes", "bars", "options"))
    assert backup.short(tmp_path, TRADING_DAY) == "lacks its flow"  # going by its files alone
    for kind in ("quotes", "bars", "options"):  # this Mac recorded the day: no flow here either
        touch(tmp_path / kind / f"{DAY}.csv", at(16, 0))
    assert backup.fed_neither(tmp_path, TRADING_DAY) == ["flow"]
    assert backup.short(tmp_path, TRADING_DAY, ["flow"]) is None
    assert backup.missed(tmp_path, TRADING_DAY, at(17, 0)) is None  # nothing to tell of
    assert backup.short(tmp_path, TRADING_DAY) == "lacks its flow"  # (the wait is for them all)
    # What the Mac has, the recorder should have too
    touch(tmp_path / "flow" / f"{DAY}.csv", at(16, 0))
    assert backup.fed_neither(tmp_path, TRADING_DAY) == []
    assert "lacks its flow" in backup.missed(tmp_path, TRADING_DAY, at(17, 0))
    # ...and a day this Mac copied whole from the recorder is no second witness
    (tmp_path / "flow" / f"{DAY}.csv").unlink()
    (tmp_path / backup.STATE_FILE).write_text(json.dumps({DAY: {"copied": True}}))
    assert backup.fed_neither(tmp_path, TRADING_DAY) == []
    assert "lacks its flow" in backup.missed(tmp_path, TRADING_DAY, at(17, 0))


def test_a_day_copied_whole_from_the_recorder_stays_known_as_one(tmp_path):
    import os

    write(tmp_path / BACKUP_DIR / "quotes" / f"{DAY}.csv", "ts,symbol,bid,ask", quotes(range(5)))
    backup.update(tmp_path, at(20, 0), lambda line: None)
    kept = backup.load_state(tmp_path)[DAY]
    assert kept["copied"] and kept["filled"]["whole_day"]
    # More of its day arrives. On this look the Mac has a file, but it isn't its own recording
    late = tmp_path / BACKUP_DIR / "bars" / f"{DAY}.csv"
    write(late, "start,open,high,low,close,volume", [f"{at(10, 0).isoformat()},1,1,1,1,1"])
    newer = (tmp_path / BACKUP_DIR / "quotes" / f"{DAY}.csv").stat().st_mtime + 10
    os.utime(late, (newer, newer))
    backup.update(tmp_path, at(21, 0), lambda line: None)
    kept = backup.load_state(tmp_path)[DAY]
    assert kept["copied"] and not kept["filled"]["whole_day"]
    assert backup.fed_neither(tmp_path, TRADING_DAY) == []
    # A day the Mac recorded itself isn't marked
    write(tmp_path / "quotes" / "2026-09-29.csv", "ts,symbol,bid,ask", quotes(range(5)))
    write(
        tmp_path / BACKUP_DIR / "quotes" / "2026-09-29.csv", "ts,symbol,bid,ask", quotes(range(5))
    )
    backup.update(tmp_path, at(21, 0, day=TRADING_DAY + timedelta(days=1)), lambda line: None)
    assert "copied" not in backup.load_state(tmp_path)["2026-09-29"]


def test_a_missing_or_short_day_from_the_recorder_is_said_once(tmp_path):
    evening = at(18, 30)
    touch(tmp_path / "quotes" / f"{DAY}.csv", at(16, 0), "ts,symbol,bid,ask\n")
    sign = tmp_path / BACKUP_DIR / "headlines" / ".last-collect"
    # The Pi lost power at 11: nothing of its day, and nothing from it since
    touch(sign, at(11, 0))
    assert backup.missed(tmp_path, TRADING_DAY, evening) == (
        "The backup recorder's recording of Monday is missing, and nothing has come from it "
        "since Monday at 11:00 AM. Check that the Pi has power and its lights are on, and "
        "that Syncthing is running on this Mac."
    )
    # It recorded until 11:02, then went quiet
    pi_day(tmp_path, at(11, 2))
    assert (
        "recording of Monday stops at 11:02 AM, and nothing has come from it since Monday at "
        "11:02 AM." in backup.missed(tmp_path, TRADING_DAY, evening)
    )
    # It's still sending its headlines, so it's on: its recorder is what stopped
    touch(sign, at(18, 5))
    assert backup.missed(tmp_path, TRADING_DAY, evening) == (
        "The backup recorder is on, but its recording of Monday stops at 11:02 AM: the "
        "recorder on it needs a look."
    )
    # The whole day: nothing to say
    pi_day(tmp_path, at(16, 0))
    assert backup.missed(tmp_path, TRADING_DAY, evening) is None
    # Without the Mac's own recording there's nothing to say it was a trading day
    assert backup.missed(tmp_path, TRADING_DAY + timedelta(days=1), evening) is None
    assert backup.missed(tmp_path / "none", TRADING_DAY, evening) is None
    # The evening run's last look tells the owner once a day
    pi_day(tmp_path, at(11, 2))
    told, said = [], []
    for _ in range(2):
        problem = backup.tell_if_missed(tmp_path, evening, lambda *a: told.append(a), said.append)
    assert told == [("SPY bot backup recorder", problem)] and said == [problem, problem]
    assert "stops at 11:02 AM" in problem and backup.recorder(tmp_path)["alerted"] == DAY
    # During the day there's nothing to tell yet
    assert backup.tell_if_missed(tmp_path, at(12, 0), lambda *a: told.append(a)) is None
    assert len(told) == 1


def test_the_recorders_health_for_the_morning_checklist(tmp_path):
    assert backup.health(tmp_path, at(8, 0)) is None  # no recorder
    (tmp_path / BACKUP_DIR).mkdir(parents=True)
    assert backup.health(tmp_path, at(8, 0))["level"] == "wait"
    sign = tmp_path / BACKUP_DIR / "headlines" / ".last-collect"
    touch(sign, at(7, 55))
    found = backup.health(tmp_path, at(8, 0))
    assert (found["level"], found["detail"]) == ("ok", "On and in touch")
    assert found["heard"] == at(7, 55).isoformat()
    # Headlines come every five minutes on a weekday morning: 40 minutes of silence is quiet
    quiet = backup.health(tmp_path, at(8, 35))
    assert quiet["level"] == "warn" and "Nothing from it since Mon 7:55 AM" in quiet["detail"]
    # ...unless this Mac only just woke: what the Pi sent while it slept is on its way
    woke = backup.health(tmp_path, at(8, 35), woke=at(8, 33))
    assert (woke["level"], woke["detail"]) == ("wait", "This Mac just woke: its news is on the way")
    assert backup.health(tmp_path, at(8, 35), woke=at(8, 20))["level"] == "warn"
    # At the weekend they come every half hour
    saturday = TRADING_DAY - timedelta(days=2)
    touch(sign, at(9, 0, day=saturday))
    assert backup.health(tmp_path, at(10, 0, day=saturday))["level"] == "ok"
    assert backup.health(tmp_path, at(11, 0, day=saturday))["level"] == "warn"
    # In the session, with the Mac recording: is the Pi's recording of today arriving too?
    touch(sign, at(10, 28))
    touch(tmp_path / "quotes" / f"{DAY}.csv", at(10, 30))
    assert "isn't arriving" in backup.health(tmp_path, at(10, 30))["detail"]
    touch(tmp_path / BACKUP_DIR / "quotes" / f"{DAY}.csv", at(10, 5))
    touch(tmp_path / BACKUP_DIR / "flow" / f"{DAY}.csv", at(10, 29))  # the newest of its files
    assert backup.health(tmp_path, at(10, 30))["detail"] == "Recording alongside this Mac"
    assert backup.health(tmp_path, at(10, 45))["level"] == "warn"  # its recording stopped
    # After a half day's close there's no recording to expect
    touch(sign, at(13, 58))
    assert backup.health(tmp_path, at(14, 0))["level"] == "warn"
    write(tmp_path / "sessions.csv", "date,open,close", [f"{DAY},09:30,13:00"])
    assert backup.health(tmp_path, at(14, 0))["detail"] == "On and in touch"


def test_the_app_shows_the_recorder(tmp_path):
    from datetime import UTC, datetime

    from fastapi.testclient import TestClient

    from spy0dte.app import plan
    from spy0dte.app.server import create_app

    client = TestClient(create_app(tmp_path))
    labels = [c["label"] for c in client.get("/api/plan").json()["checks"]]
    assert "Backup recorder" not in labels  # none set up: nothing about one
    touch(tmp_path / BACKUP_DIR / "headlines" / ".last-collect", datetime.now(UTC))
    checks = {c["label"]: c for c in client.get("/api/plan").json()["checks"]}
    assert checks["Backup recorder"]["level"] == "ok"
    assert checks["Backup recorder"]["detail"].startswith("On and in touch (heard from it")
    shown = client.get("/api/backup").json()
    assert shown["set_up"] and shown["health"]["level"] == "ok" and shown["code"] is None
    backup.remember(tmp_path, code={"at": at(18, 40).isoformat(), "result": "up to date"})
    assert client.get("/api/backup").json()["code"]["result"] == "up to date"
    # When this Mac last woke, as it reports it (0: it hasn't slept since it started)
    started = "{ sec = 1791075714, usec = 183035 } Sat Oct  3 21:01:54 2026\n"
    never = "{ sec = 0, usec = 0 } Wed Dec 31 19:00:00 1969\n"
    assert plan.woke_from(never + started) == datetime.fromtimestamp(1791075714, UTC)
    later = "{ sec = 1791100000, usec = 5 } Sun Oct  4 03:46:40 2026\n"
    assert plan.woke_from(later + started) == datetime.fromtimestamp(1791100000, UTC)
    assert plan.woke_from(never) is None and plan.woke_from("") is None


def test_the_recorders_code_is_sent_when_it_differs(tmp_path):
    from types import SimpleNamespace

    asked = []

    def runner(answers):
        answers = list(answers)

        def run(command, **how):
            asked.append(command)
            code, out, err = answers.pop(0)
            return SimpleNamespace(returncode=code, stdout=out, stderr=err)

        return run

    ok = (0, "", "")
    project = tmp_path / "project"
    for name in ("pyproject.toml", "uv.lock", "README.md"):
        write(project / name, "", [])
    assert backup.sync_code(tmp_path, project, runner([])) is None  # no address kept
    backup.remember(tmp_path, host="pi@spybot-pi.local")
    # As this Mac's rsync lists what it would do: "<f" a file to send, "cd" a new folder,
    # ".d" a folder as it is, "*deleting" a file the Mac no longer has
    differs = (
        "<f.st.... src/spy0dte/edge.py\ncd+++++++ src/spy0dte/app/\n.d..t.... src/spy0dte/\n"
        "<f+++++++ src/spy0dte/app/new.py\n*deleting   src/spy0dte/old.py\n"
    )
    answers = runner([ok, (0, differs, ""), ok, ok])
    assert backup.sync_code(tmp_path, project, answers, at(18, 40)) == "sent 3 changed files"
    assert backup.recorder(tmp_path)["code"] == {
        "at": at(18, 40).isoformat(),
        "result": "sent 3 changed files",
    }
    compiled, check, stage, place = asked
    assert compiled[1:4] == ["-m", "compileall", "-q"]
    sources = ["src", "pyproject.toml", "uv.lock", "README.md"]
    assert check[-5:] == [*sources, "pi@spybot-pi.local:spy-0dte-bot/"] and "-n" in check
    assert stage[-5:] == [*sources, "pi@spybot-pi.local:spy-0dte-bot/.next/"]
    assert "-n" not in stage and "--link-dest=.." in stage and "--delete" in stage
    assert "-W" in stage  # whole files: see sync_code
    assert "BatchMode=yes" in check[check.index("-e") + 1]
    assert place[-2] == "pi@spybot-pi.local" and "uv sync" not in place[-1]
    assert not any(".env" in part for command in asked for part in command)  # never the login
    # What's installed changed too: the recorder installs that before the new code is tried
    asked.clear()
    lock = "<f.st.... uv.lock\n"
    sent = backup.sync_code(tmp_path, project, runner([ok, (0, lock, ""), ok, ok]))
    script = asked[-1][-1]
    assert sent == "sent 1 changed file"
    assert script.index("uv sync -q || exit 71") < script.index("import spy0dte.daily")
    # Nothing differs: nothing is sent
    asked.clear()
    assert backup.sync_code(tmp_path, project, runner([ok, ok])) == "up to date"
    assert len(asked) == 2
    # It can't be reached; this Mac's code is broken
    off = (255, "", "ssh: connect to host spybot-pi.local port 22: Operation timed out\n")
    assert backup.sync_code(tmp_path, project, runner([ok, off])) == (
        "couldn't send it (ssh: connect to host spybot-pi.local port 22: Operation timed out)"
    )
    assert backup.sync_code(tmp_path, project, runner([(1, "", "SyntaxError")])) == (
        "not sent: the code on this Mac doesn't compile"
    )
    # The new code doesn't start there, or the recorder is recording: the old stays in place
    broken = (70, "", "Traceback\nModuleNotFoundError: No module named 'tastytrade'\n")
    result = backup.sync_code(tmp_path, project, runner([ok, (0, differs, ""), ok, broken]))
    assert result == (
        "not updated: the new code doesn't start there, so it keeps running the old "
        "(ModuleNotFoundError: No module named 'tastytrade')"
    )
    busy = backup.sync_code(tmp_path, project, runner([ok, (0, differs, ""), ok, (75, "", "")]))
    assert busy == "held back until it's done recording"


def test_new_code_is_put_in_place_only_if_it_starts(tmp_path):
    import subprocess

    folder = tmp_path / "spy-0dte-bot"
    for where, version in ((folder, "old"), (folder / ".next", "new")):
        write(where / "src" / "spy0dte" / "daily.py", version, [])
        write(where / "pyproject.toml", version, [])
    write(folder / "src" / "spy0dte" / "gone.py", "old", [])  # the Mac no longer has it
    # Stand-ins for the recorder's Python (it "starts" unless told not to), uv and flock
    tools = {".venv/bin/python": '[ "$PYTHONPATH" = .next/src ] && [ ! -e broken ]',
             "bin/uv": "echo installed >> installs", "bin/flock": "[ ! -e recording ]"}  # fmt: skip
    for name, does in tools.items():
        write(folder / name, "#!/bin/sh", [does])
        (folder / name).chmod(0o755)

    def run(install=False):
        script = backup.place_script(str(folder), ["pyproject.toml"], install)
        script = script.replace("$HOME/.local/bin/uv", "bin/uv")
        env = {"PATH": f"{folder / 'bin'}:/usr/bin:/bin"}
        return subprocess.run(["/bin/sh", "-c", script], env=env, capture_output=True).returncode

    def now_runs():
        return [(folder / name).read_text().strip() for name in ("src/spy0dte/daily.py",
                                                                 "pyproject.toml")]  # fmt: skip

    # The new code doesn't start there: nothing moves, and it stays staged for the next try
    (folder / "broken").touch()
    assert run() == backup.STOPS and now_runs() == ["old", "old"]
    assert (folder / ".next" / "src").exists() and not (folder / "installs").exists()
    (folder / "broken").unlink()
    # The recorder is recording: not now
    write(folder / "data" / "logs" / "live.lock", "", [])
    (folder / "recording").touch()
    assert run() == backup.BUSY and now_runs() == ["old", "old"]
    (folder / "recording").unlink()
    # It starts: what it needs is installed first, then the new code replaces the old
    assert run(install=True) == 0 and now_runs() == ["new", "new"]
    assert (folder / "installs").read_text() == "installed\n"
    assert not (folder / "src" / "spy0dte" / "gone.py").exists()
    assert not (folder / ".next").exists() and not (folder / ".prev").exists()


def test_the_mac_tells_the_recorder_its_running(tmp_path):
    import subprocess
    from types import SimpleNamespace

    asked = []

    def run(command, **how):
        asked.append(command)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    assert not backup.say_alive(tmp_path, run) and not asked  # no recorder's address kept
    backup.remember(tmp_path, host="pi@spybot-pi.local")
    assert backup.say_alive(tmp_path, run)
    assert asked[0][-2:] == ["pi@spybot-pi.local", "touch spy-0dte-bot/.mac-alive"]
    assert "BatchMode=yes" in asked[0]  # never a password prompt: it runs unattended

    def off(command, **how):
        raise subprocess.TimeoutExpired(command, 30)

    assert not backup.say_alive(tmp_path, off)  # the recorder is off: it never raises
    refused = SimpleNamespace(returncode=255, stdout="", stderr="ssh: connect ...")
    assert not backup.say_alive(tmp_path, lambda command, **how: refused)


def test_the_macs_own_gaps_are_remembered_after_they_are_filled(tmp_path):
    header = "ts,symbol,bid,ask"
    write(tmp_path / BACKUP_DIR / "quotes" / f"{DAY}.csv", header, quotes(range(10)))
    write(tmp_path / "quotes" / f"{DAY}.csv", header, quotes([0, 1, 2, 7, 8, 9]))
    backup.update(tmp_path, at(20, 0), lambda m: None)
    gap = [at(10, 3).isoformat(), at(10, 7).isoformat()]
    assert backup.load_state(tmp_path)[DAY]["mac_gaps"] == [gap]
    # More of the Pi's day arrives. The Mac's file has the filled minutes by now, so a new
    # comparison no longer shows them, but they were still this Mac's own gap (readiness.py)
    write(tmp_path / BACKUP_DIR / "quotes" / f"{DAY}.csv", header, quotes(range(11)))
    backup.update(tmp_path, at(20, 5), lambda m: None)
    late = [at(10, 10).isoformat(), at(10, 11).isoformat()]
    assert backup.load_state(tmp_path)[DAY]["mac_gaps"] == [gap, late]


def _pi_says(asked, throttled="0x0", temp="50.5", free=25_800_000, memory=733_184, ahead=0.8,
             synced="yes"):  # fmt: skip
    """What the recorder answers when asked how its machine is (backup.HEALTH_SCRIPT)."""
    booted = at(11, 53, day=TRADING_DAY - timedelta(days=1)).timestamp()
    return (
        f"throttled={throttled}\ntemp={temp}\ndisk_free_kb={free}\ndisk_total_kb=30100000\n"
        f"mem_total_kb=927744\nmem_free_kb={memory}\nbooted={booted:.0f}\nsynced={synced}\n"
        f"now={asked.timestamp() + ahead}\n"
    )


def test_the_recorders_machine_says_how_it_is():
    asked = at(18, 0)
    well = backup.read_health(_pi_says(asked), asked, took=0.6)
    assert (well["temp_c"], well["throttled"], well["synced"]) == (50.5, 0, True)
    assert (well["disk_free_gb"], well["disk_total_gb"]) == (24.6, 28.7)
    assert (well["mem_free_mb"], well["mem_total_mb"]) == (716.0, 906.0)
    assert well["clock_off"] == 0.2  # read 0.8 s ahead, 0.6 s after it was asked
    assert well["booted"].startswith("2026-09-27T11:53") and well["at"] == asked.isoformat()
    assert backup.troubles(well) == []
    assert backup.well(well) == "50°C, power steady, 25 GB free, clock in step"

    def wrong(**said):
        return backup.troubles(backup.read_health(_pi_says(asked, **said), asked, took=0.6))

    # The Pi's firmware keeps count of weak power and of slowing down: now, and since it started
    now = wrong(throttled="0x50005", temp="85.2")
    assert len(now) == 2 and now[0].startswith("Its power is too low right now")
    assert "5V at 2.5A" in now[0] and now[1].startswith("It has slowed itself down (85°C)")
    earlier = wrong(throttled="0x50000")
    assert earlier[0].startswith("Its power has dipped since it was started on Sun Sep 27")
    assert earlier[1].startswith("It has slowed itself down at some point since")
    assert wrong(temp="81.0") == ["It's at 81°C, about where it starts slowing down: give it air"]
    assert wrong(free=1_500_000) == ["Its card is nearly full: 1.4 GB left"]
    assert wrong(memory=60_000) == ["It's short of memory: 59 MB left"]
    # Its clock: what its timestamps are worth
    assert wrong(ahead=45.0) == [
        "Its clock is 44 seconds ahead of this Mac's: so are its timestamps"
    ]
    assert wrong(ahead=-9.4)[0].startswith("Its clock is 10 seconds behind this Mac's")
    assert wrong(synced="no") == [
        "Its clock isn't being kept in step: it has reached no time server"
    ]
    # A recorder that isn't a Pi has no firmware to ask: those two are left out, not guessed
    plain = backup.read_health(_pi_says(asked, throttled="", temp=""), asked, took=0.6)
    assert plain["throttled"] is None and plain["temp_c"] is None and backup.troubles(plain) == []
    assert backup.well(plain) == "25 GB free, clock in step"
    assert backup.read_health("", asked)["disk_free_gb"] is None  # it said nothing at all


def test_the_evening_run_asks_the_recorders_machine_and_keeps_what_it_says(tmp_path, monkeypatch):
    import subprocess
    from types import SimpleNamespace

    asked, calls = at(18, 0), []

    def run(command, **how):
        calls.append(command)
        return SimpleNamespace(returncode=0, stdout=_pi_says(asked), stderr="")

    ticks = iter(range(100))

    def timer():  # this Mac's stopwatch: 0.6 seconds between each look at it
        return next(ticks) * 0.6

    assert backup.check_health(tmp_path, run, asked) is None and not calls  # no address kept
    assert backup.device(tmp_path) is None
    backup.remember(tmp_path, host="pi@spybot-pi.local")
    reading = backup.check_health(tmp_path, run, asked, timer)
    assert calls[0][-2:] == ["pi@spybot-pi.local", backup.HEALTH_SCRIPT]
    assert "BatchMode=yes" in calls[0]  # never a password prompt: it runs unattended
    assert reading["troubles"] == [] and reading["temp_c"] == 50.5 and reading["clock_off"] == 0.2
    shown = backup.device(tmp_path, asked + timedelta(hours=14))  # the next morning
    assert shown["summary"] == "50°C, power steady, 25 GB free, clock in step"
    assert shown["fresh"] and shown["readings"] == 1 and shown["troubles"] == []
    assert not backup.device(tmp_path, asked + timedelta(days=5))["fresh"]  # says nothing of now

    # It can't be reached: that's kept too, and never raises
    def off(command, **how):
        raise subprocess.TimeoutExpired(command, 45)

    assert backup.check_health(tmp_path, off, asked) == {
        "at": asked.isoformat(),
        "error": "couldn't ask it (TimeoutExpired)",
        "troubles": [],
    }
    refused = SimpleNamespace(returncode=255, stdout="", stderr="ssh: connect: No route to host\n")
    said = backup.check_health(tmp_path, lambda command, **how: refused, asked)
    assert said["error"] == "couldn't ask it (ssh: connect: No route to host)"
    assert backup.device(tmp_path, asked)["summary"] == said["error"]
    assert [bool(r.get("error")) for r in backup.readings(tmp_path)] == [False, True, True]
    monkeypatch.setattr(backup, "HEALTH_KEPT", 2)  # the oldest readings make room
    backup.check_health(tmp_path, run, asked, timer)
    assert [bool(r.get("error")) for r in backup.readings(tmp_path)] == [True, False]


def test_the_owner_is_told_of_the_machines_troubles_once(tmp_path):
    told = []

    def tell(title, message):
        told.append((title, message))

    dipped = {"troubles": ["Its power has dipped since it was started on Sun Sep 27: weak supply"]}
    backup.tell_of_health(tmp_path, {"troubles": []}, tell)
    backup.tell_of_health(tmp_path, None, tell)  # no recorder: nothing to say
    assert told == []
    backup.tell_of_health(tmp_path, dipped, tell)
    backup.tell_of_health(tmp_path, dipped, tell)  # the next evening: the mark is still there
    assert len(told) == 1 and told[0][0] == "SPY bot backup recorder"
    assert told[0][1].startswith("Its power has dipped") and "Data page" in told[0][1]
    backup.tell_of_health(tmp_path, {"troubles": []}, tell)  # restarted on a better supply
    backup.tell_of_health(tmp_path, dipped, tell)  # and it happens again: said again
    assert len(told) == 2


def test_the_app_shows_the_recorders_machine(tmp_path):
    import json
    from datetime import UTC, datetime

    from fastapi.testclient import TestClient

    from spy0dte.app.server import create_app
    from spy0dte.models import ET

    client = TestClient(create_app(tmp_path))
    touch(tmp_path / BACKUP_DIR / "headlines" / ".last-collect", datetime.now(UTC))
    assert client.get("/api/backup").json()["device"] is None  # never asked yet
    now = datetime.now(ET)
    reading = backup.read_health(_pi_says(now), now, took=0.6)
    (tmp_path / backup.HEALTH_FILE).write_text(json.dumps([reading]))
    shown = client.get("/api/backup").json()["device"]
    assert shown["fresh"] and shown["troubles"] == [] and shown["temp_c"] == 50.5
    labels = [c["label"] for c in client.get("/api/plan").json()["checks"]]
    assert "Backup recorder" in labels and "Backup recorder's machine" not in labels  # all well
    # Something wrong with it: the morning checklist says so, the first trouble first
    troubled = backup.read_health(_pi_says(now, throttled="0x50000", free=900_000), now, took=0.6)
    (tmp_path / backup.HEALTH_FILE).write_text(json.dumps([reading, troubled]))
    checks = {c["label"]: c for c in client.get("/api/plan").json()["checks"]}
    line = checks["Backup recorder's machine"]
    assert line["level"] == "warn" and line["detail"].startswith("Its power has dipped")
    assert line["detail"].endswith("(and 2 more: the Data page has them)")
    assert len(client.get("/api/backup").json()["device"]["troubles"]) == 3


def test_the_track_record_is_each_day_on_four_counts(tmp_path):
    """The Data page's track record gathers what the nightly checks found, a day at a time:
    this Mac's recording, the backup recorder's, the evening run, the day's data."""
    import json
    from datetime import date

    from fastapi.testclient import TestClient

    from spy0dte import nightly
    from spy0dte.app.server import create_app, track_record

    days = [TRADING_DAY + timedelta(days=i) for i in range(4)]  # Monday to Thursday

    def checked(day, grade, gaps=(), problem=None):
        touch(tmp_path / "quotes" / f"{day}.csv", at(16, 0, day=day), "ts,symbol,bid,ask\n")
        said = {"day": str(day), "grade": grade, "spy_gaps": [list(g) for g in gaps],
                "session": ["09:30", "16:00", "15:59"],
                "problems": [{"level": "warn", "text": problem}] if problem else []}  # fmt: skip
        (tmp_path / "quality").mkdir(exist_ok=True)
        (tmp_path / "quality" / f"{day}.json").write_text(json.dumps(said))

    def their_day(day, ends):  # the backup recorder's four files, last written at `ends`
        for kind in backup.TIMED:
            touch(tmp_path / BACKUP_DIR / kind / f"{day}.csv", ends)

    def compared(mac_gaps=(), whole_day=False, pi_minutes=400):
        return {"compared": {"mac_minutes": 400, "pi_minutes": pi_minutes, "max_diff": 0.03},
                "filled": {"whole_day": whole_day, "windows": [], "minutes": 0, "rows": {}},
                "mac_gaps": [list(g) for g in mac_gaps]}  # fmt: skip

    def evening(day, fails=False):
        run = nightly.Run(tmp_path, at(16, 5, day=day), wall=lambda: at(16, 9, day=day))
        with run.step("score the day for every strategy"):
            pass
        with run.step("make the safe copy"):
            if fails:
                raise OSError("no route to the drive")
        run.finish()

    # Monday: before there was a backup recorder or a record of the evening run; gaps
    checked(days[0], "usable", [("09:53", "10:04"), ("15:58", "15:59")], "No SPY quotes at 09:53")
    # Tuesday: everything as it should be
    checked(days[1], "good")
    their_day(days[1], at(16, 0, day=days[1]))
    evening(days[1])
    # Wednesday: the Mac's file is whole only because the recorder filled it; the recorder's
    # own day stops early; a step of the evening run failed
    gap = (at(14, 9, day=days[2]).isoformat(), at(14, 14, day=days[2]).isoformat())
    checked(days[2], "good")
    their_day(days[2], at(15, 10, day=days[2]))
    evening(days[2], fails=True)
    # Thursday: the Mac recorded nothing, the recorder's day was used; hardly any data
    checked(days[3], "poor", problem="SPY quotes in only 29% of the session's minutes")
    their_day(days[3], at(16, 0, day=days[3]))
    state = {str(days[1]): compared(), str(days[2]): compared([gap]),
             str(days[3]): compared(whole_day=True)}  # fmt: skip
    (tmp_path / "backup" / "state.json").write_text(json.dumps(state))

    t = track_record(tmp_path, at(9, 0, day=date(2026, 10, 5)))
    assert [d["day"] for d in t["days"]] == [str(d) for d in days]  # the oldest first
    mon, tue, wed, thu = t["days"]
    assert mon["mac"] == {"level": "warn",
                          "detail": "Missed 9:53 AM to 10:04 AM, 3:58 PM to the close"}  # fmt: skip
    assert mon["pi"] == {"level": "none", "detail": "No backup recorder yet"}
    assert mon["evening"] == {"level": "none", "detail": "No record kept of it"}
    assert mon["data"] == {"level": "warn", "detail": "Usable: No SPY quotes at 09:53"}
    assert [tue[k]["level"] for k in ("mac", "pi", "evening", "data")] == ["ok"] * 4
    assert tue["mac"]["detail"] == "Recorded the whole session"
    assert tue["pi"]["detail"] == "Recorded the whole session; prices within $0.03 of this Mac's"
    assert (
        tue["evening"]["detail"].startswith("All 2 steps done") and tue["data"]["detail"] == "Good"
    )
    assert wed["mac"] == {"level": "warn", "detail": "Missed 2:09 PM to 2:14 PM"}  # though filled
    assert wed["pi"] == {"level": "warn", "detail": "Its recording stops at 3:10 PM"}
    assert wed["evening"]["level"] == "warn" and "make the safe copy" in wed["evening"]["detail"]
    assert thu["mac"]["level"] == "bad" and thu["mac"]["detail"].startswith("Not recorded by this")
    assert thu["pi"]["level"] == "ok" and thu["data"]["level"] == "bad"
    assert thu["data"]["detail"].startswith("Poor: SPY quotes in only 29%")
    assert thu["evening"]["level"] == "none"
    # A gap the recorder has too, with SPY prices either side of it, was the feed's: the Mac
    # recorded all there was, and the data's note no longer guesses the Mac was asleep
    (tmp_path / "quality" / f"{days[1]}.json").write_text(json.dumps({
        "day": str(days[1]), "grade": "usable", "spy_gaps": [["11:45", "11:55"]],
        "session": ["09:30", "16:00", "15:59"],
        "problems": [{"level": "warn",
                      "text": "No SPY quotes at 11:45-11:55 (the Mac asleep or offline?)"}],
    }))  # fmt: skip
    quotes = tmp_path / BACKUP_DIR / "quotes" / f"{days[1]}.csv"
    rows = [f"{at(11, m, day=days[1]).isoformat()},SPY,650.0,650.1" for m in (40, 44, 56, 59)]
    touch(quotes, at(16, 0, day=days[1]), "ts,symbol,bid,ask\n" + "\n".join(rows) + "\n")
    fed = track_record(tmp_path, at(9, 0, day=date(2026, 10, 5)))["days"][1]
    assert fed["mac"] == {
        "level": "ok",
        "detail": "Recorded the whole session; the feed sent no SPY prices 11:45 AM to 11:55 AM "
        "(the backup recorder has the same gap)",
    }
    assert fed["data"]["detail"] == "Usable: No SPY quotes at 11:45-11:55 (the feed's own gap)"
    # ...but not if the recorder had prices in those minutes: then it was this Mac
    row = f"{at(11, 50, day=days[1]).isoformat()},SPY,650.0,650.1"
    touch(quotes, at(16, 1, day=days[1]), f"ts,symbol,bid,ask\n{row}\n")  # (a newer file)
    mine = track_record(tmp_path, at(9, 0, day=date(2026, 10, 5)))["days"][1]
    assert mine["mac"] == {"level": "warn", "detail": "Missed 11:45 AM to 11:55 AM"}
    checked(days[1], "good")  # (as it was, for what follows)
    their_day(days[1], at(16, 0, day=days[1]))

    # Counted only where there's a record of it; the last day wasn't clean, so no run of them
    assert [(r["key"], r["ok"], r["of"]) for r in t["rows"]] == [
        ("mac", 1, 4), ("pi", 2, 3), ("evening", 1, 2), ("data", 2, 4),
    ]  # fmt: skip
    assert t["streak"] == 0 and t["rows"][0]["label"] == "This Mac's recording"
    # ...and Monday and Tuesday alone end on a clean day
    (tmp_path / "quality" / f"{days[2]}.json").unlink()
    (tmp_path / "quality" / f"{days[3]}.json").unlink()
    assert track_record(tmp_path)["streak"] == 1
    shown = TestClient(create_app(tmp_path)).get("/api/track").json()
    assert [d["day"] for d in shown["days"]] == [str(days[0]), str(days[1])]
    assert TestClient(create_app(tmp_path / "empty")).get("/api/track").json()["days"] == []


def test_a_candle_the_mac_already_has_isnt_filled_in_twice(tmp_path):
    """A Mac that was asleep has no quotes for those minutes, but the feed sends it the
    candles it missed once it's back. Filling the gap from the recorder must not add those
    candles again: twice over and out of order, the scoring refuses the day (2026-10-12)."""

    def candles(minutes, close=650.1):
        rows = []
        for m in minutes:
            for s in (0, 30):  # two candles a minute are enough to see the order
                t = at(10, 0) + timedelta(minutes=m, seconds=s)
                end = t + timedelta(seconds=30)
                rows.append(f"{t.isoformat()},{end.isoformat()},650,650.2,649.9,{close},100")
        return rows

    def snapshots(minutes, iv="0.2"):
        return [
            f"{(at(10, 0) + timedelta(minutes=m)).isoformat()},{symbol},{iv},0.5,0.1,-1,0.1,1.0"
            for m in minutes
            for symbol in ("SPY260928C00650000", "SPY260928P00650000")
        ]

    bars, options = (
        "start,end,open,high,low,close,volume",
        "ts,symbol,iv,delta,gamma,theta,vega,theo",
    )
    theirs = tmp_path / BACKUP_DIR
    write(theirs / "quotes" / f"{DAY}.csv", "ts,symbol,bid,ask", quotes(range(10)))
    write(theirs / "bars" / f"{DAY}.csv", bars, candles(range(10), close=650.3))
    write(theirs / "options" / f"{DAY}.csv", options, snapshots(range(10), iv="0.9"))
    # The Mac: no quotes from 10:03 to 10:07, every candle but 10:05's, a snapshot at 10:04
    write(tmp_path / "quotes" / f"{DAY}.csv", "ts,symbol,bid,ask", quotes([0, 1, 2, 7, 8, 9]))
    own = candles([0, 1, 2, 3, 4, 6, 7, 8, 9])
    write(tmp_path / "bars" / f"{DAY}.csv", bars, own)
    write(tmp_path / "options" / f"{DAY}.csv", options, snapshots([0, 1, 2, 4, 7, 8, 9]))

    filled = backup.fill_day(tmp_path, TRADING_DAY)
    assert filled["minutes"] == 4
    assert filled["rows"] == {"quotes": 8, "bars": 2, "options": 6}  # only what it lacked
    got = (tmp_path / "bars" / f"{DAY}.csv").read_text().splitlines()[1:]
    starts = [row.split(",")[0] for row in got]
    assert starts == sorted(starts) and len(set(starts)) == len(starts) == 20  # in order, once
    assert [row for row in got if row.endswith("650.3,100")] == candles([5], close=650.3)
    assert [row for row in got if row.endswith("650.1,100")] == own  # the Mac's own, untouched
    snaps = (tmp_path / "options" / f"{DAY}.csv").read_text().splitlines()[1:]
    keys = [tuple(row.split(",")[:2]) for row in snaps]
    assert len(set(keys)) == len(keys) == 20 and [k[0] for k in keys] == sorted(k[0] for k in keys)
    assert sum(",0.9," in row for row in snaps) == 6  # 10:03, 10:05, 10:06 from the recorder
    # The day as filled replays: quotes and candles come out in one order of time
    from spy0dte.backtest import load_bars_csv, load_quotes_csv

    events = sorted(
        [q.ts for q in load_quotes_csv(tmp_path / "quotes" / f"{DAY}.csv")]
        + [b.ts for b in load_bars_csv(tmp_path / "bars" / f"{DAY}.csv")]
    )
    assert len(events) == 40
    assert backup.fill_day(tmp_path, TRADING_DAY)["rows"] == {}  # and nothing more to fill
