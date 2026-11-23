"""The freeze on the trading code, kept by a test: while `freeze.json` says the code that
decides trades is frozen, changing it fails here (and on GitHub at the next push)."""

from pathlib import Path

from spy0dte import changes

PROJECT = Path(__file__).resolve().parents[1]


def test_the_trading_code_is_as_frozen():
    on = changes.freeze(PROJECT)
    if on is None:
        return  # no freeze, or it's over: nothing to hold
    assert on["held"], (
        f"The trading code is frozen until {on['until']} ({on['why']}) and this change "
        f"touches it: its fingerprint is now {on['now']}, not {on['code']}. Undo the change "
        "to the trading code, or, if the owner has agreed to end the freeze, say so by "
        "editing freeze.json."
    )
