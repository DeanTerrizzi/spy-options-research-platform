import json
from datetime import date
from pathlib import Path

import pytest

from spy0dte import databento_book as dbb


class _Metadata:
    def __init__(self, costs: dict, end: str):
        self.costs, self.end, self.asked = costs, end, []

    def get_dataset_range(self, dataset):
        return {"start": "2018-05-01", "end": self.end, "schema": {"mbp-10": {"end": self.end}}}

    def get_cost(self, dataset, start, end, symbols, schema):
        self.asked.append(start[:10])
        return self.costs.get(start[:10], 0.0)

    def get_billable_size(self, dataset, start, end, symbols, schema):
        return 1000 if self.costs.get(start[:10]) else 0


class _Timeseries:
    def __init__(self, fail_on: str | None = None):
        self.fail_on, self.got = fail_on, []

    def get_range(self, dataset, start, end, symbols, schema, path):
        if start[:10] == self.fail_on:
            raise ConnectionError("dropped")
        self.got.append(start[:10])
        Path(path).write_bytes(b"dbn")


class _Client:
    def __init__(self, costs, end="2026-11-24T00:00:00Z", fail_on=None):
        self.metadata, self.timeseries = _Metadata(costs, end), _Timeseries(fail_on)


COSTS = {"2026-11-23": 40.0, "2026-11-20": 40.0, "2026-11-19": 30.0, "2026-11-18": 30.0}


def test_days_are_bought_back_from_the_latest_and_never_past_the_budget(tmp_path):
    client = _Client(COSTS)
    done = dbb.buy(tmp_path, client, budget=120, log=lambda s: None)
    assert [b["day"] for b in done["bought"]] == ["2026-11-23", "2026-11-20", "2026-11-19"]
    assert done["spent"] == 110.0 and "2026-11-18 would cost $30.00" in done["stopped"]
    assert client.timeseries.got == ["2026-11-23", "2026-11-20", "2026-11-19"]  # 11/18 unbought
    assert dbb.day_file(tmp_path, dbb.DATASET, date(2026, 11, 20)).read_bytes() == b"dbn"
    again = _Client(COSTS)
    more = dbb.buy(tmp_path, again, budget=120, log=lambda s: None)
    assert more["bought"] == [] and again.timeseries.got == []  # what's bought isn't bought again


def test_a_cut_off_download_counts_in_full_and_is_tried_once_more(tmp_path):
    class Flaky(_Timeseries):
        def __init__(self, fails: int):
            super().__init__()
            self.fails = fails

        def get_range(self, dataset, start, end, symbols, schema, path):
            if start[:10] == "2026-11-20" and self.fails:
                self.fails -= 1
                Path(path).write_bytes(b"part")
                raise ConnectionError("Response ended prematurely")
            super().get_range(dataset, start, end, symbols, schema, path)

    client = _Client(COSTS)
    client.timeseries = Flaky(fails=1)
    done = dbb.buy(tmp_path, client, budget=120, log=lambda s: None)
    # 11/20 failed once (counted, $40) and was bought again ($40): 11/19 no longer fits
    assert [b["day"] for b in done["bought"]] == ["2026-11-23", "2026-11-20"]
    ledger = json.loads((tmp_path / dbb.LEDGER).read_text())
    assert [b["status"] for b in ledger["bought"]] == ["done", "failed", "done"]
    assert done["spent"] == 120.0 and "2026-11-19 would cost" in done["stopped"]
    assert not list((tmp_path / "databento").rglob("*.part"))

    again = tmp_path / "again"
    client = _Client(COSTS)
    client.timeseries = Flaky(fails=5)  # 11/20 can't be had: set aside after two tries
    done = dbb.buy(again, client, budget=200, log=lambda s: None)
    assert [b["day"] for b in done["bought"]] == ["2026-11-23", "2026-11-19", "2026-11-18"]
    assert "2026-11-17" in done["stopped"] or "history" in done["stopped"]
    third = _Client(COSTS)
    third.timeseries = Flaky(fails=5)
    dbb.buy(again, third, budget=400, log=lambda s: None)
    # a third try in all, then never again
    ledger = json.loads((again / dbb.LEDGER).read_text())
    assert sum(b["day"] == "2026-11-20" and b["status"] == "failed" for b in ledger["bought"]) == 3


def test_several_days_failing_stop_the_buying(tmp_path):
    class Down(_Timeseries):
        def get_range(self, dataset, start, end, symbols, schema, path):
            raise ConnectionError("Response ended prematurely")

    client = _Client(COSTS)
    client.timeseries = Down()
    done = dbb.buy(tmp_path, client, budget=1000, log=lambda s: None)
    assert done["bought"] == [] and "3 days in a row" in done["stopped"]


def test_a_day_left_pending_by_a_stop_needs_the_owners_retry(tmp_path):
    ledger = {"bought": [{"day": "2026-11-20", "dataset": dbb.DATASET, "cost": 40.0,
                          "status": "pending"}]}  # fmt: skip
    (tmp_path / dbb.LEDGER).parent.mkdir(parents=True)
    (tmp_path / dbb.LEDGER).write_text(json.dumps(ledger))
    with pytest.raises(dbb.Stopped, match="cut off"):
        dbb.buy(tmp_path, _Client(COSTS), budget=120, log=lambda s: None)
    done = dbb.buy(tmp_path, _Client(COSTS), budget=120, log=lambda s: None, retry=True)
    assert [b["day"] for b in done["bought"]] == ["2026-11-23", "2026-11-20"]  # within $120
    assert done["spent"] == 120.0


def test_the_start_of_the_history_ends_the_buying(tmp_path):
    done = dbb.buy(tmp_path, _Client({"2026-11-23": 1.0}), budget=120, log=lambda s: None)
    assert [b["day"] for b in done["bought"]] == ["2026-11-23"]
    assert "nothing for 2026-11-20" in done["stopped"]


def test_the_latest_day_is_one_whose_whole_session_is_there():
    assert dbb.latest_day(_Client({}, end="2026-11-24T00:00:00Z"), "X") == date(2026, 11, 23)
    assert dbb.latest_day(_Client({}, end="2026-11-23T18:00:00Z"), "X") == date(2026, 11, 20)
    assert dbb.session(date(2026, 11, 23)) == ("2026-11-23T14:30:00+00:00",
                                               "2026-11-23T21:00:00+00:00")  # fmt: skip


def test_the_key_is_saved_only_when_it_works(tmp_path):
    env = tmp_path / ".env"
    said = []

    class Bad:
        class metadata:  # noqa: N801
            @staticmethod
            def list_datasets():
                raise PermissionError("no")

    assert not dbb.setup_key(env, ask_hidden=lambda _: "db-x", make=lambda k: Bad, log=said.append)
    assert not env.exists() and "db-x" not in " ".join(said)

    class Good:
        class metadata:  # noqa: N801
            @staticmethod
            def list_datasets():
                return ["XNAS.ITCH"]

    assert dbb.setup_key(env, ask_hidden=lambda _: "db-y", make=lambda k: Good, log=said.append)
    assert env.read_text() == f"{dbb.KEY_NAME}=db-y\n" and "db-y" not in " ".join(said)


def _records(rows):
    """MBP-10-shaped records: (ts_recv ns, action, side, size, best bid, best bid size)."""
    import numpy as np

    names = [
        f"{s}_{w}_{k:02d}" for k in range(10) for s in ("bid", "ask") for w in ("px", "sz", "ct")
    ]
    dtype = [("ts_recv", "u8"), ("action", "S1"), ("side", "S1"), ("size", "u4")] + [
        (n, "i8") for n in names]  # fmt: skip
    out = np.zeros(len(rows), dtype=dtype)
    for i, (ts, action, side, size, bid, bid_sz) in enumerate(rows):
        out[i]["ts_recv"], out[i]["action"], out[i]["side"], out[i]["size"] = ts, action, side, size
        out[i]["bid_px_00"], out[i]["bid_sz_00"] = int(bid * 1e9), bid_sz
    return out


def test_a_day_is_summed_up_to_one_row_a_second_across_chunks():
    s = 1_000_000_000
    first = _records([(10 * s + 1, b"A", b"B", 100, 600.00, 100),
                      (10 * s + 9, b"T", b"A", 30, 600.00, 70)])  # fmt: skip
    second = _records([(10 * s + 99, b"C", b"B", 20, 600.01, 50),  # still second 10
                       (11 * s, b"T", b"B", 5, 600.01, 45)])  # fmt: skip
    out = dbb.condense_chunks([first, second])
    assert out.index.tolist() == [10, 11]
    row = out.loc[10]
    assert row["bid_px_00"] == 600.01 and row["bid_sz_00"] == 50  # the second's last book
    assert (row["added_bid"], row["traded_ask"], row["cancelled_bid"], row["changes"]) == (
        100,
        30,
        20,
        3,
    )
    assert out.loc[11, "traded_bid"] == 5 and out.loc[11, "changes"] == 1


def test_a_day_leaves_this_mac_only_once_the_drive_has_it_checked(tmp_path, monkeypatch):
    import subprocess

    from spy0dte import safe_copy

    monkeypatch.setattr(safe_copy, "rclone", lambda: "rclone")
    raw = dbb.day_file(tmp_path, dbb.DATASET, date(2026, 11, 20))
    raw.parent.mkdir(parents=True)
    raw.write_bytes(b"the day")
    entry = {"day": "2026-11-20", "dataset": dbb.DATASET}
    made = lambda raw, out: out.parent.mkdir(parents=True, exist_ok=True) or {"seconds": 1}  # noqa: E731

    def drive(md5):
        def run(args, **kw):
            out = f"{md5}  2026-11-20.dbn.zst\n" if args[1] == "md5sum" else ""
            return subprocess.CompletedProcess(args, 0, stdout=out, stderr="")

        return run

    with pytest.raises(dbb.Stopped, match="kept at"):
        dbb.settle(tmp_path, entry, run=drive("0" * 32), condense_day=made)
    assert raw.exists() and "archived" not in entry  # a mismatch: the raw file stays
    dbb.settle(tmp_path, entry, run=drive(dbb._md5(raw)), condense_day=made)
    assert not raw.exists() and entry["archived"].endswith("/mbp-10/2026-11-20.dbn.zst")


def test_no_new_day_is_begun_after_the_morning_cutoff(tmp_path):
    from datetime import datetime

    from spy0dte.models import ET

    cut = datetime(2026, 11, 24, 8, 30, tzinfo=ET)
    done = dbb.buy(tmp_path, _Client(COSTS), budget=120, log=lambda s: None, stop_at=cut,
                   now=lambda: datetime(2026, 11, 24, 8, 31, tzinfo=ET))  # fmt: skip
    assert done["bought"] == [] and "8:30 AM" in done["stopped"]


def test_a_passing_server_error_on_a_free_question_is_asked_again():
    class BentoServerError(Exception):
        pass

    calls, waits = [], []

    def ask():
        calls.append(1)
        if len(calls) < 3:
            raise BentoServerError("502")
        return 1.25

    assert dbb._asked(ask, wait=waits.append) == 1.25 and waits == [30, 60]

    def refused():
        raise PermissionError("no")

    with pytest.raises(PermissionError):  # anything else isn't asked again
        dbb._asked(refused, wait=waits.append)
