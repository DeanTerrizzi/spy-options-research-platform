"""Every notification the bot sends is also kept, for the app's Messages page."""

import json
from datetime import timedelta

from conftest import TRADING_DAY, at
from fastapi.testclient import TestClient

from spy0dte import notify
from spy0dte.app.server import create_app


def test_a_message_sent_is_kept_but_only_where_theres_a_data_folder(tmp_path, monkeypatch):
    shown = []
    monkeypatch.setattr(notify.subprocess, "run", lambda *a, **k: shown.append(a[0]))
    monkeypatch.delenv("NTFY_TOPIC", raising=False)

    # No data folder (a test, a stray run): nothing is made for it
    monkeypatch.setenv("SPY0DTE_DATA", str(tmp_path / "nowhere"))
    notify.notify("SPY bot: pre-market news", "Headlines are mixed.")
    assert not (tmp_path / "nowhere").exists()

    monkeypatch.setenv("SPY0DTE_DATA", str(tmp_path))
    notify.record("SPY bot needs attention", "The Mac is on battery (62%).", at(10, 5))
    notify.record("SPY bot (paper): day done", 'It said "done".\nData complete.', at(16, 0, 1))
    later = TRADING_DAY + timedelta(days=1)
    notify.record("SPY bot: tomorrow's strategies", "Next: orb", at(18, 30, day=later))
    kept = (tmp_path / "messages" / f"{TRADING_DAY}.jsonl").read_text().splitlines()
    assert json.loads(kept[0]) == {
        "at": at(10, 5).isoformat(),
        "title": "SPY bot needs attention",
        "message": "The Mac is on battery (62%).",
    }
    assert len(kept) == 2 and (tmp_path / "messages" / f"{later}.jsonl").exists()  # a file a day

    # Read back, the newest first, with the backup recorder's own (as they arrive from it)
    theirs = tmp_path / "backup" / "pi" / "messages"
    theirs.mkdir(parents=True)
    said = {"at": at(9, 25).isoformat(), "title": "Your Mac needs attention", "message": "No word"}
    (theirs / f"{TRADING_DAY}.jsonl").write_text(json.dumps(said) + "\nnot a message\n{}\n")
    found = notify.sent(tmp_path, today=later)
    assert [(m["by"], m["title"]) for m in found] == [
        ("mac", "SPY bot: tomorrow's strategies"),
        ("mac", "SPY bot (paper): day done"),
        ("mac", "SPY bot needs attention"),
        ("recorder", "Your Mac needs attention"),
    ]
    assert (
        found[1]["message"].endswith("Data complete.") and found[3]["at"] == at(9, 25).isoformat()
    )
    assert len(notify.sent(tmp_path, today=later, days=0)) == 1  # only as far back as asked
    assert notify.sent(tmp_path / "nowhere") == []

    # Sending one keeps it too, and a folder that can't be written never stops the sending
    notify.notify("SPY bot: pre-market news", "Headlines are mixed.")
    assert notify.sent(tmp_path)[0]["title"] == "SPY bot: pre-market news"
    assert shown or notify.sys.platform != "darwin"  # (shown on the screen, on a Mac)
    (tmp_path / "messages").rename(tmp_path / "messages-moved")
    (tmp_path / "messages").write_text("a file where the folder should be")
    notify.notify("SPY bot: pre-market news", "Still sent.")  # doesn't raise


def test_the_app_lists_the_messages_with_their_advice(tmp_path, monkeypatch):
    from datetime import datetime

    from spy0dte.models import ET

    client = TestClient(create_app(tmp_path))
    assert client.get("/api/messages").json() == {"messages": [], "since": None, "days": 60}
    monkeypatch.setenv("SPY0DTE_DATA", str(tmp_path))
    now = datetime.now(ET)
    for minutes, title, message in (
        (50, "SPY bot: overnight sentiment bullish", "Futures +0.3%"),
        (40, "SPY bot needs attention", "No live prices for 5 minutes. Check the Wi-Fi."),
        (30, "SPY bot (paper): day done", "127 strategies, 339 trades."),
        (20, "SPY bot: the evening run", "1 of 21 steps failed (make the safe copy)."),
        (10, "SPY bot backup recorder", "Its power has dipped since it was started."),
        (5, "Something new", "No entry answers this yet."),
    ):
        notify.record(title, message, now - timedelta(minutes=minutes))
    got = client.get("/api/messages").json()
    assert got["since"] == str((now - timedelta(minutes=50)).date())
    assert [(m["help"], m["matters"]) for m in got["messages"]] == [
        (None, False),
        ("recorder-machine", True),
        ("evening-run", True),
        ("only-news", False),
        ("no-prices", True),
        ("only-news", False),
    ]
