# Worth holding all day?

The owner, 2026-11-14, after the report card showed most strategies' profit came from a few
wild days (docs/REPORT-2023-2026.md: 31 of the 39 that made money lose without their five best
days): "maybe we should figure out a better exit strategy on the strategies that hold all day.
Try to find a way to figure out if it's not worth holding all day, VS holding all day to produce
a profit."

This is the plan, written and committed before any day was replayed. The code is
`src/spy0dte/worth_holding.py`. It only measures: no trade changes.

## What's known already

- **Holding is the runners' price.** docs/GIVEBACK.md: every rule for keeping a gain (trailing
  stops, break-even, out at 3 PM) gained on four days in five and gave it all back on the
  biggest fifth, where the trades held all day pay.
- **A day's size can be told, its direction can't.** docs/BIG-DAYS.md and docs/DAY-TYPES.md: by
  9:45 the flag is right about 7 times in 10 that the rest of the day will be big. Which way it
  goes is a coin flip.
- **Set targets and time stops didn't help either** (docs/EXIT-CHOICES.md): each one cut a loss
  on the ordinary days and lost a runner on the big ones.

So the question is whether a trade can be sold on the ordinary days and kept on the big ones,
deciding only from what's known at the time.

## The rules (15, fixed before any day was replayed)

At a set time of day, every trade still open is looked at once. It is either kept (to its own
exit as it trades now: its stop, its target, or the 3:45 PM close) or sold at that minute's bid,
less fees.

**Three times:** 11:00 AM, 12:30 PM and 2:00 PM.

**Five ways to decide:**
1. **Sell everything.** Out at that time, whatever the day. This shows what holding past it is
   worth on average.
2. **Keep it if the day is busy.** SPY's range so far (its high less its low since 9:30) is at
   least the usual range by that time: the middle value of the same range on the 20 trading
   days before. Half days are left out of those 20.
3. **Keep it if the trade is ahead.** SPY has gone at least half the trade's risk its way. The
   risk is the distance from SPY's price at entry to the trade's stop.
4. **Keep it if the day is going its way.** SPY's move from the open is the trade's way, and at
   least half of the range so far. That's a day trending in the trade's direction.
5. **Keep it if the day is busy and the trade is ahead** (2 and 3 together).

- Only trades open at that time are decided, and only once, at the first minute at or after it.
  Trades opened later aren't touched.
- Everything a rule uses is known by then: the candles up to that minute, and the 20 days before.

## The strategies and the exits

- **The strategies:** the option buyers the real-price replay can follow that trade a reward :
  risk now (giveback.py's `buyers`).
- **Each rule is set against two exits** (30 comparisons):
  - **as traded now:** each strategy's ratio in force on 2026-11-13, 2:1 for the rest;
  - **no target:** each trade held to its stop or the 3:45 PM close. Those are the trades that
    hold all day.
- **How it's priced:** as giveback.py does it. Each day is replayed once through the bot's own
  engine, fills and fees at real option prices, with no target. A recorder notes every trade
  minute by minute. Each exit and rule then follows the same trades to where it would have gone
  out, at that minute's bid less fees. A rule only ever sells sooner. The re-entries an earlier
  sale allows aren't taken by this shortcut, so a finalist must also pass the full engine.

## The days and the bar

- **Explore:** 2023 and 2024 (giveback.py's `EXPLORE`), once.
- **A finalist:** the cautious end of its average day's gain over the same exit without it is
  above zero, and both halves of the days are up. The bar allows for 128 comparisons: these 30
  and the 98 asked about exits of the same days before (giveback's 31, break-even's 43, exit
  choices' 24).
- **The full engine:** each finalist traded by the bot's engine itself (re-entries and all), on
  the same days, against the same bar.
- **The check, once:** 2025-01-01 to 2026-11-04, the full engine, only for finalists that passed
  it. Refused once run. These days are weaker evidence than a check usually is. The report card
  looked at them for every strategy (not for any of these rules), and its finding that the big
  days carry the profit is what prompted this question.
- **So the final word is forward:** a rule that passes the check is judged on days from
  2026-11-05 before anything trades it. Switching it on would be the owner's call.

## Described for each rule (not judged)

- How many trades were open at its time, and how many it sold.
- **What holding on made,** from its time to the trade's own exit: for the trades it kept and
  for those it sold, a trade on average. A rule that can tell the two apart keeps the trades
  that go on to make money and sells those that don't.
- Its gain on SPY's biggest fifth of days (by the day's high-to-low range) and on the rest.

## The exploring years, 2023-2024 (2026-11-14)

All 497 days, 100 strategies, 74,198 trades (data/research/worth-holding/explore.json). As they
are, the trades lost $109,741 as traded now and $145,191 held with no target.

**None is a finalist,** so nothing went through the full engine and the check ran with none.
2025 to 2026-11-04 stay unchecked for these rules.

A day's gain or loss against the same exit without the rule, all 100 strategies together:

| Rule | As traded now | No target | Biggest fifth of days | The rest |
|---|---|---|---|---|
| Sell everything at 11:00 | −$63 | −$37 | −$1,987 | +$454 |
| Sell everything at 12:30 | −$51 | −$20 | −$2,216 | +$533 |
| Sell everything at 2:00 | −$60 | −$43 | −$1,770 | +$391 |
| Keep if busy at 2:00 | +$16 | +$33 | −$621 | +$198 |
| Keep if ahead at 2:00 | +$8 | +$19 | −$84 | +$45 |
| Keep if going its way at 11:00 | +$10 | +$36 | −$776 | +$241 |
| Keep if going its way at 12:30 | −$111 | −$101 | −$1,439 | +$237 |
| Keep if going its way at 2:00 | +$37 | +$63 | −$449 | +$192 |

The biggest fifth and the rest are for no target. Luck's range is about ±$250 to ±$600 a day for
each, so even the best (+$63) is well inside it.

**What holding on made, from the rule's time to the trade's own exit,** a trade on average, no
target:

| Rule | Trades open then | Kept: holding on made | Sold: holding on would have made |
|---|---|---|---|
| Sell everything at 11:00 | 15,412 | | +$1.20 |
| Sell everything at 2:00 | 20,461 | | +$1.06 |
| Keep if going its way at 11:00 | 15,412 | +$5.13 | −$2.18 |
| Keep if going its way at 12:30 | 19,818 | −$4.45 | +$4.64 |
| Keep if going its way at 2:00 | 20,461 | +$5.47 | −$2.92 |
| Keep if busy at 2:00 | 20,461 | +$3.63 | −$1.66 |

## What it means (2026-11-14)

- **Holding on isn't where the money is lost.** A trade still open at 11, 12:30 or 2 made a
  little more by being held to its own exit (+$0.50 to +$2.30 on average), and much more on the
  big days. Selling everything at a set time gained on four days in five and lost it all, and
  more, on the biggest fifth, as giveback.py found. The losses come before: the entries, and the
  stops they hit.
- **The signs tell the two apart a little, not enough to pay.** A trade kept because the day was
  going its way went on to make about $5 more than one sold. That's real money on a few days and
  pennies on most, and the rule still lost a runner now and then. At 12:30 the same sign pointed
  the wrong way (the kept trades lost $4.45). A sign that flips between 11 and 12:30 is
  telling the day's shape, which docs/DAY-TYPES.md found can't be told ahead.
- **None of the 30 is beyond luck.** The nearest, keep a trade at 2 PM only if the day is going
  its way, was +$63 a day held all day, with luck's range from −$208 to +$334.
- **So the answer to "is it worth holding all day?"** On these years, for a trade still open by
  late morning: yes, on average, a little, because the big days pay for the rest. No sign known
  at the time picks out the days it doesn't pay well enough to sell on them.
