# SPY's night: what it tells about the day

Asked on 2026-12-22 by the owner ("do 6"), after 23-hour trading began on 2026-12-06
(docs/EXTENDED-HOURS.md). This plan was written and committed before any night was set against
any day's outcome. Code: `src/spy0dte/night_study.py`, data from `overnight_session.py`.

## The question

Since Sunday 2026-12-06, SPY trades through the night (8 PM to 4 AM ET) on Nasdaq and NYSE Arca.
Before that, the night's news showed up only in the futures and at the open. Now SPY's own price
moves overnight, in the open, with its own volume.

**Does SPY's night tell how big the day will be, beyond what the 9:45 big-day flag already says?**
The flag forecasts whether the rest of the day is big, from facts known by 9:45 (docs/BIG-DAYS.md).
It's right about 7 times in 10 on unseen days. The night is new information, and it's all known by
9:30.

Only days to come can answer it: no year of history has a night session to test on.

## The facts (known by 9:30)

From each trading day's file in data/overnight/ (SPY's 1-minute candles from the last session's
close to 9:30, Alpaca's feed of every exchange's trades):
- **the night's range:** the high minus the low from 8 PM to 4 AM, over the last close;
- **the night's volume:** the shares traded from 8 PM to 4 AM;
- **the night's size:** how far SPY went from the last close to its last price before 4 AM;
- **the whole span's range:** the last close to 9:30, after hours and before the open included;
- **the volume before the open:** 4:00 to 9:30.

Each is set against its mean over the 20 nights before (at least 15), so a fact reads 1.0 on a
usual night. The first nights (12/7 on) are only the baseline: the first day with facts comes once
15 nights are behind it, about 12/29.

## How it's judged: once, at 60 days

The test is the futures study's (docs/FUTURES-MORNING.md), the same machinery:
- **The model, fixed now:** the flag's own chance together with the night's range and the night's
  volume. A small ridge logistic regression, standardized, fitted on the days before each day only,
  from the 30th day with facts.
- **The judgment:** the model's AUC against the flag's own on whether the day was big (the flag's
  forward record). A paired bootstrap of days (5,000 rounds) gives the gain's cautious end (5th
  percentile). The night adds to the flag only if that cautious end is above zero.
- **When:** once, on the evening the 60th day with facts and the flag's record is in (about late
  March 2027). It's refused after that, and its result is kept and never redone.
- **Days counted:** only trading days from 2026-12-23, the first after this plan.
- **The owner is told** ("SPY bot: SPY's night and the big-day flag"). It's news only: nothing
  trades on it.

**Described with the judgment, never judged:**
- each fact's own AUC on the big days;
- the opening strategies (gap-and-go, gap-fill, the opening-range strategies), per trade before and
  after 12/7, since prices found overnight may change what the gap at 9:30 means;
- the volume before the open (4:00 to 9:30) against before 12/7: the day-type forecast's pre-market
  facts were trained on years without a night session.

## Shown meanwhile

The Today page shows the night as information: its move, range, high and low with their times,
and minutes traded, against the usual once 15 nights are behind it. It's made from a morning fetch
before the bot starts and kept whole in the evening. It's a description; the judgment above is what
says whether it tells anything.

It only measures.
