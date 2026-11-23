# Event odds: what SPY did after past events like this one

The owner (2026-11-09): "when it's an economic day or breaking news hits, I also want statistics
on how the price will move based on that economic data or news and we can try to profit depending
on the history and price action of a similar past." Then: "build it all."

This plan was written on 2026-11-09, before any event's aftermath was measured, and is kept as
written; results are added below it with their date. `event_odds.py` does it. It informs and
records; nothing trades on a card unless the owner decides so on the days to come.

## The events (2020-01 to 2026-11-06, then every new day)

- **Releases:** every economic release in the headlines (event_study.moments: the releases out at
  one minute, their family and signed surprise), and the Fed's decisions and minutes.
  - **Before the open** (8:30 and the like): the card is made at 9:32, from the surprise and the
    gap (SPY's open against the close before).
  - **In the session** (9:45, 10:00, 10:30, the Fed at 2:00): the card is made 5 minutes after,
    from the surprise and SPY's first 5 minutes.
- **Breaking news:** every sharp move outside a release's first 10 minutes. The rule is the live
  bot's own (moves.MoveWatcher: 0.25% within 5 minutes, one per 15 minutes), on SPY's minutes from
  9:35 to 3:30.
  - Its topic comes from the headlines published from 15 minutes before it to its end (the trend
    study's subjects: the Fed, inflation, jobs, tariffs, geopolitics, the largest companies,
    earnings, oil, banks, yields), or "no headline".
  - The card is made at the move's end.

## What came after (each event's outcomes)

From the minute after its card, in the day's usual range and in percent, signed the event's way
(plus: kept going), over the next 30 and 60 minutes and to the close. Also the furthest it went
each way within the hour, and the same-day option at the money bought the event's way at the ask
and sold at the bid 30 and 60 minutes later and at 3:55, with tastytrade's fees, where ThetaData has
the quotes.

## The analogs

A card's past matches are the earlier events most like it:
- **A release:** the same family, nearest in surprise and first move (each in its own spread),
  15 of them.
- **Breaking news:** the same topic group, nearest in size, time of day and the VIX, 25 of them.

The card shows how many matched, the share that kept going over 30 and 60 minutes and to the close,
the typical move and its spread, and the option's typical result.

## How honest the cards are

Walk-forward on 2021-2026: each event's matches only from events before it. How often a card's
lean (a majority of its matches kept going, or turned) came true, against the plain rate of its
kind, and by the lean's strength. And what following the lean with the option would have made.
All these days are seen, so this describes how the cards would have done; the live record from
2026-11-09 on is the test.

## Live

During the session, the service runs `event_odds --tick` each minute:
- it reads the day's new release headlines (Alpaca's news, with the owner's keys) and the bot's
  saved sharp moves;
- it makes each card from the history table and keeps it in data/event-cards/DAY.json;
- it tells the owner ("SPY bot: event odds").

The app's game plan shows the day's cards. After the close, the evening run scores each card
against what came and adds the day's events to the history.

## What the past says (2026-11-09)

`research/event-odds.json`: 2,313 releases and 4,588 breaking-news jolts, 2020-01 to 2026-11-06.

**The cards, walk-forward (2021 on, each from the events before it only):**

| | Cards | Kept going the next hour | The matches' lean came true | When it leaned 65/35 or more | The plain rate of its kind | The option bought on a "keeps going" lean |
|---|---|---|---|---|---|---|
| Releases | 2,113 | 52% | 51% | 53% (741 cards) | 52% | -$2.90 a trade, 44% won (386) |
| News jolts | 3,189 | 51% | 50.5% | 49% (263) | 51% | -$10.80 a trade, 31% won (117) |

**By kind** (the next hour kept the event's way; in brackets, 2020-05/2023 and 2023-06/2026):
- Releases: minor ones in the session 53% (54%, 53%); the big ones before the open 49% (47%,
  50%); the others before the open 53%; **the important ones in the session 56% (60%, 54%)**; the
  Fed 49%.
- Jolts: no headline 50% (50%, 52%); other news 50%; the Fed 53% (55%, 50%); geopolitics 51%; oil
  44% (44%, 42%; 121 jolts); tariffs 49%; inflation 49%; yields 51%; banks 53%; jobs 54%; the
  largest companies 59% (54 jolts); earnings 50%.
- A typical hour after: 0.2% to 0.4% either way; after a jolt about 0.3%.

**What it says:** after a release or a jolt, the next hour keeps its way about half the time, and
the closest past matches don't tell which half: their lean came true 50-51% of the time, no better
than the plain rate of its kind, and the option following them lost. No "moves with news continue,
moves without reverse" either (50% and 50%). The cards are kept and shown for what they do tell:
how far moves like it have run, and how widely. The live record from 2026-11-09 is the test.

## Built (2026-11-09)

- `event_odds.py`: the table (`build`, `--build`), the matches (`matches`, `card`), the live minute
  (`tick`, `--tick`): today's release headlines from Alpaca's news with the owner's keys, the
  live recorder's 5-second bars as minutes; a card for each due event in data/event-cards/DAY.json
  and a notification ("SPY bot: event odds") for every release and every jolt with a named topic
  (the rest are only kept, so a busy day doesn't bury the phone).
- The service runs it each minute while the bot trades (`daily._event_cards`, its own process with
  a 50-second limit: it can't touch the trading).
- The evening run's "score the event cards and add the day's events" step scores each card against
  what came (`score_day`, the record in data/event-cards/record.json) and adds the day to the table.
- The game plan's Event odds card: today's scheduled releases with their family's past hours, the
  day's cards and what came, and how far to trust them.
