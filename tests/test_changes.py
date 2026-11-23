import json
import subprocess
from datetime import timedelta

from conftest import TRADING_DAY, at

from spy0dte import changes

LOG = (
    "\x1eabc1234\x1f2026-09-29T14:05:00-04:00\x1fUse VIX during the day\x1f"
    "A filter, a strategy and a vote.\n\nIt reads the VIX the bot records.\n\n"
    "Co-Authored-By: Someone <x@example.com>\n\x1f\n"
    "src/spy0dte/strategy.py\nsrc/spy0dte/app/server.py\nREADME.md\n\n"
    "\x1edef5678\x1f2026-09-29T08:00:00-04:00\x1fA card on the Data page\x1f\x1f\n"
    "src/spy0dte/app/static/app.js\nsrc/spy0dte/quality.py\ntests/test_app.py\n"
)


def test_the_history_in_its_own_words_and_whether_trading_changed():
    newest, older = changes.parse(LOG)
    assert newest == {
        "hash": "abc1234",
        "at": "2026-09-29T14:05:00-04:00",
        "title": "Use VIX during the day",
        "body": "A filter, a strategy and a vote.\n\nIt reads the VIX the bot records.",
        "files": 3,
        "trading": True,
    }
    assert (older["title"], older["body"], older["files"], older["trading"]) == (
        "A card on the Data page", "", 3, False,
    )  # fmt: skip
    assert changes.parse("") == []
    # Trading code is what the scoreboard's fingerprint covers: not the app, analysis or tests
    assert changes.is_trading(["src/spy0dte/risk.py"])
    assert not changes.is_trading(["src/spy0dte/app/plan.py", "src/spy0dte/nightly.py"])
    assert not changes.is_trading(["tests/test_risk.py", "docs/risk.py", "README.md"])


def test_the_days_that_began_with_changed_trading_code():
    monday, tuesday = TRADING_DAY, TRADING_DAY + timedelta(days=1)
    wednesday, thursday = tuesday + timedelta(days=1), tuesday + timedelta(days=2)
    days = [thursday, monday, wednesday, tuesday]

    def change(when, title, trading=True):
        return {"at": when.isoformat(), "title": title, "trading": trading}

    history = [
        change(at(20, 0, day=wednesday), "the app's colors", False),
        change(at(15, 0, day=monday), "a new stop"),
        change(at(11, 0, day=monday), "a new filter"),
        change(at(8, 0, day=monday), "before Monday's open"),
    ]
    # With no stamps, a day is marked when trading code changed between the two opens
    assert changes.marks(days, {}, history) == [
        {"day": str(tuesday), "titles": ["a new filter", "a new stop"]}
    ]
    # Each morning's stamp says for certain: the same code is no mark, whatever was committed
    stamped = {monday: "aaa", tuesday: "aaa", wednesday: "bbb"}
    assert changes.marks(days, stamped, history) == [{"day": str(wednesday), "titles": []}]
    assert changes.marks([monday], {}, history) == [] and changes.marks([], {}, []) == []


def test_each_mornings_stamp_and_a_folder_without_history(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / f".trading-{TRADING_DAY}.json").write_text(
        json.dumps({"code": "abc", "strategies": []})
    )
    (logs / ".trading-2026-09-29.json").write_text(json.dumps({"strategies": []}))  # not noted
    (logs / ".trading-2026-09-30.json").write_text("not json")
    assert changes.stamps(tmp_path) == {TRADING_DAY: "abc"}
    assert changes.commits(tmp_path) == []  # no git history there
    s = changes.summary(tmp_path, tmp_path)
    assert s["commits"] == [] and s["last_trading_change"] is None
    assert s["last_traded"] == {"day": str(TRADING_DAY), "code": "abc"}


def test_a_real_history_is_read_from_git(tmp_path):
    import shutil

    import pytest

    if shutil.which("git") is None:
        pytest.skip("git isn't installed")
    who = {"NAME": "t", "EMAIL": "t@example.com"}
    env = {f"GIT_{role}_{k}": v for role in ("AUTHOR", "COMMITTER") for k, v in who.items()}
    env |= {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin:/usr/local/bin"}

    def git(*args):
        subprocess.run(
            ["git", "-C", str(tmp_path), *args], check=True, capture_output=True, env=env
        )

    git("init", "-q")
    (tmp_path / "src" / "spy0dte").mkdir(parents=True)
    (tmp_path / "src" / "spy0dte" / "risk.py").write_text("LIMIT = 1\n")
    git("add", ".")
    git("commit", "-q", "-m", "A daily loss limit", "-m", "Stops for the day at $200 down.")
    (tmp_path / "README.md").write_text("notes\n")
    git("add", ".")
    git("commit", "-q", "-m", "Notes")
    found = changes.commits(tmp_path)
    assert [(c["title"], c["trading"], c["body"]) for c in found] == [
        ("Notes", False, ""),
        ("A daily loss limit", True, "Stops for the day at $200 down."),
    ]
    assert changes.commits(tmp_path) is found  # read once while the history stays the same
    s = changes.summary(tmp_path, tmp_path)
    assert s["since_trading_change"] == 1 and s["last_trading_change"] == found[1]["at"]


def test_a_freeze_on_the_trading_code(tmp_path, monkeypatch):
    from datetime import date

    from spy0dte import scoreboard

    assert changes.freeze(tmp_path) is None  # none declared
    monkeypatch.setattr(scoreboard, "code_version", lambda: "aaa111")
    (tmp_path / "freeze.json").write_text(
        json.dumps({"since": "2026-10-01", "until": "2026-10-14", "code": "aaa111", "why": "x"})
    )
    on = changes.freeze(tmp_path, date(2026, 10, 5))
    assert on["held"] and (on["until"], on["code"], on["now"]) == ("2026-10-14", "aaa111", "aaa111")
    assert changes.freeze(tmp_path, date(2026, 10, 14))["held"]  # its last day
    assert changes.freeze(tmp_path, date(2026, 10, 15)) is None  # over: nothing to hold
    # The trading code changes while it's on
    monkeypatch.setattr(scoreboard, "code_version", lambda: "bbb222")
    broken = changes.freeze(tmp_path, date(2026, 10, 5))
    assert not broken["held"] and broken["now"] == "bbb222"
    (tmp_path / "freeze.json").write_text("not json")
    assert changes.freeze(tmp_path, date(2026, 10, 5)) is None  # unreadable: no freeze


def test_the_checklists_line_on_the_trading_code(tmp_path, monkeypatch):
    from datetime import date

    from spy0dte import scoreboard

    data, monday = tmp_path / "data", date(2026, 10, 5)
    (data / "logs").mkdir(parents=True)
    assert changes.code_check(data, tmp_path, monday) is None  # no session stamped yet
    (data / "logs" / ".trading-2026-10-02.json").write_text(json.dumps({"code": "aaa111"}))
    monkeypatch.setattr(scoreboard, "code_version", lambda: "aaa111")
    same = changes.code_check(data, tmp_path, monday)
    assert same == {"level": "ok", "detail": "The same as Friday's session"}
    freeze = {"until": "2026-10-14", "code": "aaa111"}
    (tmp_path / "freeze.json").write_text(json.dumps(freeze))
    frozen = changes.code_check(data, tmp_path, monday)
    assert frozen == {"level": "ok", "detail": "The same as Friday's session; frozen until Oct 14"}
    # It changes during the freeze: a warning
    monkeypatch.setattr(scoreboard, "code_version", lambda: "bbb222")
    changed = changes.code_check(data, tmp_path, monday)
    assert changed["level"] == "warn" and "though it's frozen until Oct 14" in changed["detail"]
    # ...after it, a change is just news
    after = changes.code_check(data, tmp_path, date(2026, 10, 19))
    assert after["level"] == "ok" and after["detail"].startswith("New since Friday's session")
