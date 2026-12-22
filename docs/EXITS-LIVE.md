# The chosen exits on every live day

2026-12-22, at the owner's asking: since 10/28 most strategies have traded exits chosen from their
own past (`exits.py`; from 11/9 a reward : risk target chosen by the walk, or none). Have those
choices paid off live, against each strategy's own exits?

`exits_live.py` sets the two side by side on each of the 38 recorded days from 10/28 to 12/21:

- **Chosen:** the exits in force that day, as the bot traded them (the scoreboard's backtest of
  the day).
- **Own:** the same day replayed with each strategy's own exits.

Both run today's code on the same recording, so the difference is the exits alone. Only the
strategies the bot traded that day whose chosen exit differs from their own are counted: 117 in
all, about 103 a day. It's a description of the live days, not a verdict: the exits are chosen
walk-forward from years of each strategy's past, and switching is the owner's call. It changes
no exit.

## What came

| Days | Chosen | Own | Chosen − own, a day | Range allowing for luck | Chosen better |
|---|---|---|---|---|---|
| Every live day (38) | +$178,125 (5,032 trades) | +$26,275 (8,314 trades) | +$3,996 | +$842 to +$7,150 | 17 days |
| 10/28 to 11/6 (8) | +$40,843 | +$4,323 | +$4,565 | −$2,316 to +$11,446 | 3 days |
| From 11/9, reward : risk (30) | +$137,282 | +$21,952 | +$3,844 | +$124 to +$7,565 | 14 days |
| The biggest fifth of days (8) | +$163,376 | +$34,716 | +$16,082 | +$3,534 to +$28,631 | 6 days |
| The other days (30) | +$14,749 | −$8,441 | +$773 | −$1,027 to +$2,573 | 11 days |

The range is the report card's (95%, by day). The biggest fifth are the 8 days SPY moved 2% or
more from low to high; a day's size is known only after its close, so that split is hindsight.

**The chosen exits came out well ahead: +$152,000 over 38 days.** That holds allowing for luck
over every live day, and over the days since 11/9 alone.

**They're the same bet, made bigger.** Day by day the two go together (correlation 0.90), and
the chosen exits move about 3.8 times as much as own:
- **On the 21 days own lost,** the chosen exits lost $89,235, against $33,814.
- **On the 17 days own made money,** they made $267,360, against $60,089.
- **Worst day:** −$7,828 against −$4,122. **Deepest fall from a high:** −$33,343 against −$13,621.
- **Fewer trades, fewer wins:** 5,032 trades and 26% won, against 8,314 and 39%. The chosen exits
  mostly hold to the close with no target. A trade held longer leaves fewer chances to re-enter,
  and the winners it keeps are the big days' runners.

**Away from the biggest days, it's within luck.** On the other 30 days the chosen exits were
+$773 a day ahead, but they did worse on 19 of them. The lead came from six busy days that moved
1.5% to 2% (10/30, 11/2, 11/9, 11/16, 12/17, 12/18: +$63,894 between them). On the quiet and
middling days the chosen exits lost more, up to $6,062 more in a day (11/12), as the day
reviews found.

**These were busy weeks.** Half the live days moved 1.45% or more from low to high, against 0.88%
on the days since 2023, and 21% moved 2% or more, against 7%. The years chose these exits for
exactly such days. A quieter stretch would show the other side: the chosen exits would lose more
than own, as on this stretch's quiet days.

**By strategy:** the chosen exits did better for 75 strategies, own for 30, and 12 came out the
same. The biggest gains were combo-heikin-supertrend (+$7,292), combo-cci-ema-volume (+$7,024)
and combo-stoch-vwap-ema (+$6,511). The biggest losses were vwap-trend-day (−$2,195) and prev-day-breakout (−$2,190).

## Kept

- `data/research/exits-live/DAY.json`: each day's own-exit replay, with the code version. A day
  isn't replayed twice for the same code.
- `data/research/exits-live/summary.json`: the table, by day and by strategy.

`uv run python -m spy0dte.exits_live` replays what's missing and prints the summary again.
