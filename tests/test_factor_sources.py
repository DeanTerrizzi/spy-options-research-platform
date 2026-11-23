"""The new sources' facts (factor_sources.py): each used only from when it was public. No network,
nothing from data/."""

import io
import json
import zipfile
from datetime import date

from spy0dte import factor_sources as fs


def _sources(tmp_path) -> fs.Sources:
    return fs.Sources(tmp_path)


def test_money_and_eps_text_are_read():
    assert fs._money("$1,234,567") == 1234567
    assert fs._money("($0.25)") == -0.25
    assert fs._money("N/A") is None and fs._money("") is None


def test_a_workbook_is_read_without_a_library():
    sheet = ('<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             '<sheetData><row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1"><v>1.5</v></c></row>'
             '</sheetData></worksheet>')  # fmt: skip
    strings = ('<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
               "<si><t>05-Nov-2026</t></si></sst>")  # fmt: skip
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/worksheets/sheet1.xml", sheet)
        z.writestr("xl/sharedStrings.xml", strings)
    assert fs.xlsx_rows(buf.getvalue()) == [["05-Nov-2026", "1.5"]]


def test_futures_positions_count_only_from_the_monday_after_their_friday(tmp_path):
    path = tmp_path / fs.COT
    path.parent.mkdir(parents=True)
    head = "day," + ",".join(fs.COT_FIELDS) + "\n"
    rows = [f"2024-0{m}-{d},1000,100,200,600,100,50,250\n" for m, d in
            ((2, "06"), (2, "13"), (2, "20"), (2, "27"), (3, "05"))]  # fmt: skip
    path.write_text(head + "".join(rows))
    s = _sources(tmp_path)
    assert "futures_asset_net" not in s.facts(date(2024, 3, 8), date(2024, 3, 7))  # its Friday
    got = s.facts(date(2024, 3, 11), date(2024, 3, 8))  # the Monday after: known
    assert abs(got["futures_asset_net"] - 0.5) < 1e-9


def test_earnings_known_by_the_open_are_last_evenings_and_this_mornings(tmp_path):
    folder = tmp_path / fs.EARNINGS
    folder.mkdir(parents=True)

    def r(time, eps, cap=1e12):
        return {"time": time, "symbol": "X", "cap": cap, "eps": eps, "forecast": 1.0}

    days = [{"day": "2024-04-24", "rows": [r("time-after-hours", 2.0)] * 2
             + [r("time-not-supplied", 2.0)]},  # untimed: known by the next open either way
            {"day": "2024-04-25", "rows": [r("time-pre-market", 2.0)] * 2
             + [r("time-after-hours", 0.0)] * 9}]  # fmt: skip
    (folder / "2024.jsonl").write_text("".join(json.dumps(d) + "\n" for d in days))
    got = _sources(tmp_path).facts(date(2024, 4, 25), date(2024, 4, 24))
    assert got["earnings_reports"] == 5  # tonight's nine aren't known at the open
    assert got["earnings_beat_share"] == 1.0 and got["earnings_scheduled_today"] == 11


def test_bitcoins_overnight_move_uses_only_hours_ended_by_nine(tmp_path):
    path = tmp_path / fs.CRYPTO
    path.parent.mkdir(parents=True)
    # New York is UTC-4 in June: 4:00 PM is 20:00 UTC, 9:00 AM is 13:00 UTC
    hours = {"2024-06-10T19:00:00Z": 100.0, "2024-06-11T12:00:00Z": 110.0,
             "2024-06-11T13:00:00Z": 999.0}  # fmt: skip
    path.write_text("hour,close\n" + "".join(f"{h},{c}\n" for h, c in hours.items()))
    got = fs.Sources(tmp_path).facts(date(2024, 6, 11), date(2024, 6, 10))
    assert abs(got["btc_overnight"] - 0.10) < 1e-9  # the 13:00 hour ends at 14:00: not yet known
