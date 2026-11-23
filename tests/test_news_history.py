"""News over the years (news_history.py): each day's stories kept a page at a time, and known
only from a while after they were published. Nothing here reaches Alpaca."""

from datetime import UTC, date, datetime

from spy0dte import history, news_history


def test_each_day_is_kept_a_page_at_a_time_and_known_only_after_a_delay(tmp_path):
    asked = []

    def get(url, keys):
        asked.append(url)
        if "page_token" not in url:
            if len(asked) == 1:
                raise history.AlpacaError(429, "slow down")
            return {
                "news": [
                    {
                        "id": 1,
                        "created_at": "2024-06-12T13:58:00Z",
                        "headline": "CPI",
                        "symbols": ["SPY"],
                        "content": "long",
                    }
                ],
                "next_page_token": "x",
            }
        return {
            "news": [
                {
                    "id": 2,
                    "created_at": "2024-06-12T18:00:00Z",
                    "headline": "Fed",
                    "symbols": ["SPY", "QQQ"],
                }
            ],
            "next_page_token": None,
        }

    def only_the_12th(url, keys):
        return get(url, keys) if "start=2024-06-12" in url else {"news": []}

    kept = news_history.fetch(tmp_path, date(2024, 6, 11), date(2024, 6, 12), keys=("k", "s"),
                              get=only_the_12th, log=print, wait=lambda s: None)  # fmt: skip
    assert kept == 2
    stories = news_history.load(tmp_path, date(2024, 6, 12))
    assert [s["headline"] for s in stories] == ["CPI", "Fed"]
    assert "content" not in stories[0]  # the headline and summary only
    assert news_history.usable_from(stories[0]) == datetime(2024, 6, 12, 14, 3, tzinfo=UTC)
    assert news_history.load(tmp_path, date(2024, 6, 11)) == []  # kept empty, not asked again
    assert news_history.fetch(tmp_path, date(2024, 6, 11), date(2024, 6, 12), keys=("k", "s"),
                              get=get, log=lambda s: None, wait=lambda s: None) == 0  # fmt: skip
