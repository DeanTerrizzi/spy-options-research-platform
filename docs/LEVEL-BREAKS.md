# Level breaks with dealers short gamma

The owner, 2026-11-20: "sure do it all", to the offer after the 11/17 review: a phone alert when
SPY breaks a tight cluster of price levels while dealers are short gamma. On 11/17 at 10:31 SPY
broke the pre-market low ($735.71), S1 ($735.47) and the put wall ($735) together, dealers short
gamma (net −627 at 9:45), and fell 1.2% in 23 minutes (docs/DAY-REVIEWS.md).

This is the plan, written and committed before any day but 11/17 was looked at for it. The code is
`src/spy0dte/level_watch.py`. It's news only: nothing trades on it.

## What the years already said

The years found dealers' gamma at the open a lean, not a signal, for the days that pay
(docs/SURPRISE-DAYS.md: high gamma goes with fewer paying days, no better than luck); and
pivot-breakout, which trades a break of the pivots, lost over 2023-2026. So nobody should expect
much. The alert is there to watch for the 11/17 kind of moment, and its record says whether such
breaks run further than others.

## The rule, fixed now

- **The levels** are the game plan's, as it stood at 9:45 (`plan.past_plan`): the last trading
  day's high, low and close; the pivots P, R1, R2, S1, S2; the pre-market's high and low; the
  expected move's high and low (the 9:45 straddle around the open); and dealers' gamma flip, put
  wall and call wall at 9:45.
- **A cluster** is 3 or more of those within 0.15% of SPY's 9:45 price of each other: the levels
  in price order, each run of them from one level up to the last within 0.15% of it, taken from
  the lowest up, a level in one cluster at most.
- **A break** is a 1-minute candle ending from 9:46 to 3:30 PM that closes below a cluster's
  lowest level after the candle before closed at or above it (down), or above its highest after
  the candle before closed at or below it (up). Each cluster and way once a day.
- **Short gamma** is dealers' net gamma below 0 at 9:45.
- **The alert** ("SPY bot: level break") goes only for a break with dealers short gamma; every
  break is kept either way (`data/level-watch/DAY.json`), with the gamma, so the two can be
  compared.
- Live, the service looks once a minute while the bot trades, in its own process (like the event
  cards), from the bot's own recording: a candle counts once its minute is over and 6 seconds
  have passed (`recorder.LIVE_BAR_DELAY`).

## How it's judged, once

At the 30th break with dealers short gamma (alerted or not, live from 2026-11-23): does SPY move
further its way in the 30 minutes after the break candle's close than after the breaks with
dealers long gamma? The difference in means, in dollars of SPY, with its cautious end (one-sided
5%, bootstrap by day) above 0. And described: the 60 minutes after and to 3:45, and how often SPY
was back inside the cluster 30 minutes on. If it fails, the alert is switched off (the owner's
call); it's judged once.

## Described, before the forward record (hindsight)

The recorded days from 2026-09-28 (the first with dealers' gamma) to 2026-11-20, run through the
same rule: how many breaks, how many short gamma, and what followed. These days were read for the
case files and 11/17 suggested the rule, so they're a description, not a test.

## What the recorded days showed (2026-11-20, hindsight)

Of the 39 recorded days from 2026-09-28 to 11-19, 27 had at least one cluster break; 60 breaks in
all (`--describe`). The 30 minutes after are in SPY's dollars, the break's way:

| Dealers at 9:45 | Breaks | Days | 30 min after | 60 min after | To 3:45 | Back inside 30 min on |
|---|---|---|---|---|---|---|
| Short gamma (alerted) | 27 | 14 | +$0.54 | +$0.82 | +$0.87 | 4% |
| Long gamma | 33 | 13 | +$0.05 | −$0.17 | −$0.08 | 39% |

The lean is the way the idea expects: breaks with dealers short gamma ran on a little and rarely
came back, those with dealers long gamma went nowhere and came back two times in five. But these
are 27 breaks on days already read, 11/17 among them; and whipsaws are in it too (11/13 and 11/16:
a break one way, then the other within minutes, each about $3 to $6 the wrong way for one). About
two alerts come on a short-gamma day that has a cluster. The forward record from 2026-11-23 is
the test.

The watch keeps a break first seen more than 5 minutes after its candle (a watch started late,
after a restart) without sending it (`FRESH`).
