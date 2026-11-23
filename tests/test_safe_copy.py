import zipfile
from datetime import timedelta

from conftest import TRADING_DAY, at

from spy0dte import safe_copy

DAY = str(TRADING_DAY)


def _data(tmp_path):
    data = tmp_path / "data"
    for name in [f"quotes/{DAY}.csv", f"paper/orb/{DAY}.csv", f"paper/orb/plans-{DAY}.jsonl",
                 f"briefings/early/{DAY}.json", f"logs/.trading-{DAY}.json", f"logs/{DAY}.log",
                 f"scoreboard/{DAY}.json", f"ml/records/{DAY}.json",
                 f"history/time-of-day/{DAY}.npz", f"thetadata/minutes/{DAY}.npz",
                 f"real-prices/{DAY}.json",
                 "quotes/2026-09-29.csv",
                 "events.csv", "daily/SPY.csv", "custom/strategies.json", "ml/mode.json",
                 "ml/status.json"]:  # fmt: skip
        (data / name).parent.mkdir(parents=True, exist_ok=True)
        (data / name).write_text(f"{name}\n")
    return data


def test_each_finished_day_is_copied_once_and_again_when_it_changes(tmp_path):
    data, usb = _data(tmp_path), tmp_path / "usb"
    usb.mkdir()
    safe_copy.set_destination(data, usb)
    log = []
    assert safe_copy.update(data, at(12, 0), log.append) == 1  # the settings; the day isn't over
    assert safe_copy.update(data, at(17, 0), log.append) == 1 and DAY in log[-1]
    folder = usb / safe_copy.FOLDER
    with zipfile.ZipFile(folder / f"{DAY}.zip") as z:
        assert sorted(z.namelist()) == [
            f"briefings/early/{DAY}.json",
            f"logs/.trading-{DAY}.json",
            f"paper/orb/{DAY}.csv",
            f"paper/orb/plans-{DAY}.jsonl",
            f"quotes/{DAY}.csv",
        ]  # not its log, scores, machine-learning records, times of day (rebuilt), or
        # ThetaData's minutes (one zip a day since 2020: copied as one archive instead),
        # or the real-price replays (rebuilt)
    with zipfile.ZipFile(folder / "settings.zip") as z:
        names = z.namelist()
        assert sorted(names) == [
            "custom/strategies.json",
            "daily/SPY.csv",
            "events.csv",
            "ml/mode.json",
        ]
    assert safe_copy.update(data, at(17, 0), log.append) == 0  # nothing new
    (data / "quotes" / f"{DAY}.csv").write_text("filled from the backup recorder\n")
    assert safe_copy.update(data, at(18, 0), log.append) == 1
    (folder / f"{DAY}.zip").unlink()  # removed there by hand: made again
    assert safe_copy.update(data, at(18, 0), log.append) == 1
    s = safe_copy.status(data)
    assert s["connected"] and s["days"] == 1 and s["error"] is None and s["last"]


def test_a_missing_destination_waits_and_then_warns_once_a_day(tmp_path, monkeypatch):
    import spy0dte.notify as notify

    sent = []
    monkeypatch.setattr(notify, "notify", lambda title, message: sent.append(message))
    data, usb = _data(tmp_path), tmp_path / "usb"
    usb.mkdir()
    safe_copy.set_destination(data, usb)
    safe_copy.update(data, at(17, 0), lambda m: None)
    usb.rename(tmp_path / "unplugged")
    log = []
    assert (
        safe_copy.update(
            data, at(17, 0, day=TRADING_DAY + timedelta(days=1)), log.append, notify=True
        )
        == 0
    )
    assert "isn't connected" in log[-1] and sent == []  # just one day: no warning yet
    later = at(17, 0, day=TRADING_DAY + timedelta(days=4))
    safe_copy.update(data, later, log.append, notify=True)
    safe_copy.update(data, later, log.append, notify=True)
    assert len(sent) == 1 and "isn't connected" in sent[0]
    assert not safe_copy.status(data)["connected"]


def test_a_restore_brings_back_only_whats_missing(tmp_path):
    data, usb = _data(tmp_path), tmp_path / "usb"
    usb.mkdir()
    safe_copy.set_destination(data, usb)
    safe_copy.update(data, at(17, 0), lambda m: None)
    fresh = tmp_path / "fresh"
    (fresh / "quotes").mkdir(parents=True)
    (fresh / "quotes" / f"{DAY}.csv").write_text("newer\n")
    assert safe_copy.restore(fresh, usb, lambda m: None) == 8
    assert (fresh / "quotes" / f"{DAY}.csv").read_text() == "newer\n"  # never overwritten
    assert (fresh / "paper" / "orb" / f"plans-{DAY}.jsonl").exists()
    assert not (fresh / "scoreboard").exists()  # rebuilt by the nightly run instead


def test_the_destination_must_be_a_folder(tmp_path):
    import pytest

    with pytest.raises(ValueError):
        safe_copy.set_destination(tmp_path, tmp_path / "nowhere")
    assert safe_copy.status(tmp_path)["to"] is None


def _cloud(monkeypatch, tmp_path):
    """A stand-in cloud drive: an rclone remote that's a local folder."""
    import pytest

    if safe_copy.rclone() is None:
        pytest.skip("rclone isn't installed")
    monkeypatch.setenv("RCLONE_CONFIG", str(tmp_path / "rclone.conf"))
    monkeypatch.setenv("RCLONE_CONFIG_TESTDRIVE_TYPE", "local")
    (tmp_path / "cloud").mkdir()
    return f"testdrive:{tmp_path / 'cloud'}"


def test_a_cloud_drive_through_rclone(tmp_path, monkeypatch):
    import pytest

    data, cloud = _data(tmp_path), _cloud(monkeypatch, tmp_path)
    with pytest.raises(ValueError, match="no remote"):
        safe_copy.set_destination(data, "elsewhere:")
    safe_copy.set_destination(data, cloud)
    log = []
    assert safe_copy.update(data, at(17, 0), log.append) == 2
    uploaded = tmp_path / "cloud" / safe_copy.FOLDER
    assert sorted(p.name for p in uploaded.iterdir()) == [
        f"{DAY}.zip",
        safe_copy.ABOUT_FILE,
        "settings.zip",
    ]
    assert safe_copy.update(data, at(17, 0), log.append) == 0  # nothing new
    s = safe_copy.status(data)
    assert s["connected"] and s["days"] == 1 and s["place"] == "testdrive: (rclone)"
    fresh = tmp_path / "fresh"
    assert safe_copy.restore_from(fresh, cloud, lambda m: None) == 9
    assert (fresh / "paper" / "orb" / f"{DAY}.csv").read_text() == f"paper/orb/{DAY}.csv\n"


def test_an_unreachable_cloud_drive_waits(tmp_path, monkeypatch):
    data, cloud = _data(tmp_path), _cloud(monkeypatch, tmp_path)
    safe_copy.set_destination(data, cloud)
    monkeypatch.setenv("RCLONE_CONFIG_TESTDRIVE_TYPE", "nosuchkind")  # it fails to connect
    log = []
    assert safe_copy.update(data, at(17, 0), log.append) == 0
    assert "Safe copy skipped" in log[-1] and not safe_copy.status(data)["connected"]


def test_a_copy_is_fetched_back_and_set_against_the_files_here(tmp_path):
    data, usb = _data(tmp_path), tmp_path / "usb"
    usb.mkdir()
    safe_copy.set_destination(data, usb)
    said = []
    assert safe_copy.verify(data, at(17, 0), said.append) is None  # nothing copied yet
    safe_copy.update(data, at(17, 0), said.append)
    found = safe_copy.verify(data, at(17, 5), said.append)
    assert found == {"at": at(17, 5).isoformat(), "days": [DAY], "files": 5, "problems": [],
                     "ok": True}  # fmt: skip
    assert said[-1] == f"Restore test: {DAY} fetched back and matched (5 files)."
    assert safe_copy.status(data)["verified"] == found
    # Weekly: not again the next night; again after a week, or when asked
    assert safe_copy.verify(data, at(17, 0) + timedelta(days=1), said.append) is None
    assert safe_copy.verify(data, at(17, 0) + timedelta(days=8), said.append)["ok"]
    assert safe_copy.verify(data, at(17, 30), said.append, force=True)["ok"]
    # With more days copied: the newest, and an older one
    later = at(17, 0) + timedelta(days=2)
    safe_copy.update(data, later, said.append)
    both = safe_copy.verify(data, later, said.append, force=True)
    assert both["days"] == [DAY, "2026-09-29"] and both["files"] == 6 and both["ok"]
    # A file changed here since its copy: that day waits for tonight's copy
    (data / "quotes" / f"{DAY}.csv").write_text("filled from the backup recorder\n")
    assert safe_copy.verify(data, later, said.append, force=True)["days"] == ["2026-09-29"]
    safe_copy.update(data, later, said.append)
    assert safe_copy.verify(data, later, said.append, force=True)["days"] == [DAY, "2026-09-29"]
    # The drive unplugged: skipped, and what was last found stands
    kept = safe_copy.status(data)["verified"]
    (usb / safe_copy.FOLDER).rename(tmp_path / "unplugged")
    skipped = safe_copy.verify(data, later, said.append, force=True)
    assert "couldn't read" in skipped["skipped"] and said[-1].startswith("Restore test skipped")
    assert safe_copy.status(data)["verified"] == kept


def test_a_copy_that_doesnt_come_back_as_it_went_is_caught(tmp_path):
    data, usb = _data(tmp_path), tmp_path / "usb"
    usb.mkdir()
    safe_copy.set_destination(data, usb)
    safe_copy.update(data, at(17, 0), lambda m: None)
    there = usb / safe_copy.FOLDER / f"{DAY}.zip"
    good = there.read_bytes()

    def problems():
        said = []
        found = safe_copy.verify(data, at(18, 0), said.append, force=True)
        assert not found["ok"] and said[-1].startswith("Restore test FAILED: ")
        return found["problems"]

    # One file in it isn't what's here
    with zipfile.ZipFile(there, "w") as z:
        for path in safe_copy.day_files(data)[DAY]:
            name = path.relative_to(data).as_posix()
            z.writestr(name, "not the quotes\n" if name.startswith("quotes/") else path.read_text())
    assert problems() == [f"{DAY}: quotes/{DAY}.csv in the copy differs from the one here"]
    # A file never made it in
    with zipfile.ZipFile(there, "w") as z:
        z.writestr(f"quotes/{DAY}.csv", (data / "quotes" / f"{DAY}.csv").read_text())
    (missing,) = problems()
    assert missing == f"{DAY}: briefings/early/{DAY}.json and 3 more missing from the copy"
    # The file there is cut short, or isn't a zip at all
    there.write_bytes(good[: len(good) // 2])
    assert "the copy can't be opened" in problems()[0]
    there.write_text("not a zip")
    assert "the copy can't be opened" in problems()[0]
    # ...and with the good copy back, it passes again
    there.write_bytes(good)
    assert safe_copy.verify(data, at(18, 0), lambda m: None, force=True)["ok"]


def test_a_copy_in_a_cloud_drive_is_fetched_back_too(tmp_path, monkeypatch):
    data, cloud = _data(tmp_path), _cloud(monkeypatch, tmp_path)
    safe_copy.set_destination(data, cloud)
    safe_copy.update(data, at(17, 0), lambda m: None)
    found = safe_copy.verify(data, at(17, 5), lambda m: None)
    assert found["ok"] and found["days"] == [DAY] and found["files"] == 5
    (tmp_path / "cloud" / safe_copy.FOLDER / f"{DAY}.zip").write_text("not a zip")
    assert not safe_copy.verify(data, at(17, 5), lambda m: None, force=True)["ok"]
