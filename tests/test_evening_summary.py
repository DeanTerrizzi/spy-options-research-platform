import json
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

from conftest import CALL, TRADING_DAY, at

from spy0dte import evening_summary as es
from spy0dte.models import Fill, Side
from spy0dte.paper import FillLog


def _data(tmp_path):
    """A trading day with one paper trade (+$38.80 after fees) and two minutes of SPY."""
    fills = FillLog(tmp_path / "paper" / "deans-strategy")
    fills.save(Fill("sim-1", CALL, Side.BUY, 1, 1.00, 1.1, at(10, 0, 30)))
    fills.save(Fill("sim-2", CALL, Side.SELL, 1, 1.40, 0.1, at(10, 12)))
    bars = tmp_path / "bars" / f"{TRADING_DAY}.csv"
    bars.parent.mkdir()
    rows, t = ["start,end,open,high,low,close,volume"], at(9, 30)
    for i in range(24):
        end = t + timedelta(seconds=5)
        rows.append(f"{t.isoformat()},{end.isoformat()},650,{650.2 + i / 100},649.9,650.1,100")
        t = end
    bars.write_text("\n".join(rows) + "\n")
    return tmp_path


class FakeClient:
    """Answers as Claude's API would, and keeps what it was asked."""

    def __init__(self, text="The day: +$39 from one call (owners-strategy).", stop="end_turn"):
        self.asked, self._text, self._stop = [], text, stop
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **request):
        self.asked.append(request)
        content = [SimpleNamespace(type="text", text=self._text)] if self._text else []
        used = SimpleNamespace(input_tokens=3000, output_tokens=500)
        return SimpleNamespace(stop_reason=self._stop, content=content, model=request["model"],
                               usage=used)  # fmt: skip


class Said:
    def __init__(self):
        self.said = self.trouble = None

    def note(self, text):
        self.said = text

    def problem(self, text):
        self.trouble = text


def test_the_facts_are_the_days_as_the_app_reads_it(tmp_path):
    found = es.facts(_data(tmp_path), TRADING_DAY)
    assert found["day"] == "Monday, September 28, 2026"
    spy = found["spy"]
    assert spy["open"] == 650 and spy["high"] == 650.43 and spy["low_at"] == "9:30 AM"
    assert spy["price_at"] == {"10:00 AM": 650.1}  # the half hour 9:30-9:59 ends at 10:00
    paper = found["paper_trading"]
    assert paper["result_after_fees"] == "+$39" and paper["trades"] == 1
    assert paper["by_kind"] == {"calls": {"trades": 1, "result": "+$39"}}
    assert list(paper["by_half_hour_opened"]) == ["10:00 AM to 10:29 AM"]
    assert paper["trades_held_to_the_close"] == 0 and paper["worst"] == []
    assert found["tomorrow"]["day"] == "Tuesday, September 29"
    record = {"steps": [{"doing": "make the safe copy", "status": "problem", "detail": "no drive"},
                        {"doing": "grade", "status": "failed", "detail": "KeyError: x"},
                        {"doing": "write the evening summary", "status": "running",
                         "detail": None}]}  # fmt: skip
    run = es.facts(tmp_path, TRADING_DAY, record)["evening_run"]
    assert run["steps"] == 2 and run["failed"] == [{"step": "grade", "error": "KeyError: x"}]
    assert run["problems"] == [{"step": "make the safe copy", "said": "no drive"}]


def test_a_part_that_cant_be_read_doesnt_cost_the_rest(tmp_path, monkeypatch):
    def broken(data_dir, day):
        raise ValueError("bad file")

    monkeypatch.setattr(es, "_spy", broken)
    found = es.facts(_data(tmp_path), TRADING_DAY)
    assert found["spy"] == {"unavailable": "ValueError"} and found["paper_trading"]["trades"] == 1


def test_the_owners_name_and_home_folder_are_never_sent(tmp_path):
    sent = es.scrub(f"deans-strategy and Dean's Strategy at {Path.home()}/x")
    assert sent == "owners-strategy and the owner's strategy at ~/x"
    assert es.unscrub("owners-strategy made +$5") == "deans-strategy made +$5"
    client = FakeClient()
    written = es.write(es.facts(_data(tmp_path), TRADING_DAY), client)
    [request] = client.asked
    assert "deans" not in json.dumps(request).lower() and str(Path.home()) not in str(request)
    assert written["text"] == "The day: +$39 from one call (deans-strategy)."


def test_the_request_and_what_its_cost(tmp_path):
    client = FakeClient()
    written = es.write({"day": "x", "result": "+$39"}, client)
    [request] = client.asked
    assert request["model"] == es.MODEL == "claude-opus-5-5"
    assert request["output_config"] == {"effort": "medium"} and request["fallbacks"] == "default"
    assert request["betas"] == es.BETAS and "only from the facts" in request["system"]
    assert written["usage"] == {"input": 3000, "output": 500} and written["unmatched"] == []
    assert written["cost"] == round((3000 * 4 + 500 * 20) / 1e6, 4)


def test_a_figure_not_in_the_facts_is_noted():
    facts = json.dumps({"result": "+$4,762", "spy": 716.33, "best": "+$1,186"})
    assert es.unmatched("Up +$4,762, best +$1,186, SPY at $716.33, about $4.8k", facts) == []
    assert es.unmatched("Up $5,000 and $4.1k", facts) == ["$5,000", "$4.1k"]
    note = es.message({"text": "Up $5,000.", "unmatched": ["$5,000"]})
    assert note.startswith("Up $5,000.") and "Not in the day's records: $5,000" in note


def test_a_refusal_or_no_words_is_no_summary():
    import pytest

    with pytest.raises(RuntimeError, match="declined"):
        es.write({}, FakeClient(stop="refusal"))
    with pytest.raises(RuntimeError, match="no words"):
        es.write({}, FakeClient(text=""))


def test_the_evening_step_writes_each_day_once(tmp_path):
    data, said, sent = _data(tmp_path), Said(), []
    evening = at(18, 0)
    es.evening(data, {"steps": []}, evening, said, lambda *m: sent.append(m), FakeClient())
    [(title, words)] = sent
    assert title == es.TITLE and words.startswith("The day: +$39")
    kept = json.loads(es.path_of(data, TRADING_DAY).read_text())
    assert kept["facts"]["paper_trading"]["trades"] == 1 and kept["model"] == es.MODEL
    assert said.trouble is None and said.said.endswith("about $0.02")
    again = Said()  # the run is safe to run twice: nothing is written or sent again
    es.evening(data, {"steps": []}, evening, again, lambda *m: sent.append(m), FakeClient())
    assert len(sent) == 1 and again.said == "Monday's was written already"


def test_without_a_key_it_says_so_and_sends_nothing(tmp_path, monkeypatch):
    def no_key():
        raise es.NoKey("no Anthropic key yet: run  uv run spy0dte-summary --key")

    monkeypatch.setattr(es, "make_client", no_key)
    said, sent = Said(), []
    es.evening(_data(tmp_path), None, at(18, 0), said, lambda *m: sent.append(m))
    assert sent == [] and "spy0dte-summary --key" in said.trouble


def test_the_day_summed_up_is_the_latest_that_closed():
    assert es.day_of(at(16, 5)) == TRADING_DAY
    assert es.day_of(at(7, 0)) == date(2026, 9, 25)  # Monday morning: Friday's
    assert es.day_of(at(18, 0, day=date(2026, 9, 26))) == date(2026, 9, 25)  # a Saturday


def test_the_key_is_saved_only_if_it_works_and_never_shown(tmp_path):
    env, said = tmp_path / ".env", []
    env.write_text("OTHER=1\n")
    good = SimpleNamespace(models=SimpleNamespace(retrieve=lambda model: {"id": model}))
    assert es.setup_key(env, ask_hidden=lambda prompt: "sk-test-123", make=lambda key: good,
                        log=said.append)  # fmt: skip
    assert env.read_text() == "OTHER=1\nANTHROPIC_API_KEY=sk-test-123\n"

    def refused(key):
        raise PermissionError("no")

    assert not es.setup_key(env, ask_hidden=lambda prompt: "sk-bad", make=refused,
                            log=said.append)  # fmt: skip
    assert "sk-bad" not in env.read_text() and not any("sk-" in line for line in said)


def test_its_title_is_the_one_sent():
    source = Path(es.__file__).read_text()
    assert source.count(f'"{es.TITLE}", message(written)') == 2  # the Help page reads it there
