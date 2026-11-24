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


def test_a_failed_download_stops_everything_until_the_owner_says(tmp_path):
    with pytest.raises(ConnectionError):
        dbb.buy(tmp_path, _Client(COSTS, fail_on="2026-11-20"), budget=120, log=lambda s: None)
    ledger = json.loads((tmp_path / dbb.LEDGER).read_text())
    assert [b["status"] for b in ledger["bought"]] == ["done", "pending"]  # noted before it
    with pytest.raises(dbb.Stopped, match="didn't finish"):
        dbb.buy(tmp_path, _Client(COSTS), budget=120, log=lambda s: None)
    done = dbb.buy(tmp_path, _Client(COSTS), budget=120, log=lambda s: None, retry=True)
    assert [b["day"] for b in done["bought"]] == ["2026-11-20", "2026-11-19"]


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
