# The shares desk

The owner, 2026-11-21: "sure", to keeping a forward record of the slower test suggested that
day: trades held for days in SPY's shares, where trading costs are tiny, on the one pattern the
research found holding up over decades, SPY bouncing after a fall.

This is the plan, written before any of its days, and before its code. The code is
`src/spy0dte/shares_desk.py`. It only measures: nothing trades.

## Why

- Same-day options are priced about right during the session. The same-day straddle at the money,
  bought at 9:46 and sold at 3:45, came out at +$3.90 a day at the midpoint (give or take $8.40)
  over 968 days since 2023 (docs/ROADMAP.md). So the spread decides, and SPY's direction within a
  day is a coin flip.
- Over days, one pattern held: SPY tends to bounce after a fall (the short-term reversal). Five of
  the thirty swing rules beat chance in every decade from the 1980s to the 2020s on the S&P 500's
  closes (docs/SWING-IDEAS.md). The bad week held on 2005-2015, the one rule about direction that
  passed its check (docs/MARKET-FACTORS.md). It's small: a few tenths of a percent a trade beyond
  chance, before costs.
- In shares a round trip costs about two cents a share and a few cents of fees, about 0.003% of
  $10,000. A same-day option's round trip costs a few percent. The swing desk already keeps three
  of these rules as month-out options; this keeps them, and six more, in shares.
- Every year since 1975 has been seen for these rules (the decades table includes 2023 to 2026),
  so only days to come can judge them.

## The rules

Nine, each exactly as already coded, none changed or tuned:

- From the swing desk (`swing.py`): `rsi2-dip`, `double-7s` and `fear-spike`.
- From the thirty (`swing_ideas.py`), the rules that buy SPY after a fall, read only SPY's prices,
  and beat chance in every decade from the 1980s to the 2020s (decades.json): `percent-b`,
  `rsi-25-75`, `cumulative-rsi`, `multiple-days-down` and `turnaround-tuesday`.
- The bad week (`bad-week`).

Left out: `r3`, `down-three` and `bollinger-lower` (behind chance in the 1980s); `vix-rsi` and
`vix-stretch` (they read VIX's close, which comes at 4:15 PM, after the decision); the rest (they
don't buy after a fall). Every one of the nine only buys.

## How a trade is booked

- Each rule decides at 3:55 PM (12:55 on a half day) from what's known then: the closes before, and
  the 3:55 price standing for the day's close (VIX only up to the day before's close, for
  fear-spike), as the swing desk does. A test holds the six from `swing_ideas.py` to the same
  trades as their own code when the 3:55 price is the close.
- Each rule has its own $10,000: whole shares, bought a cent above SPY's 3:55 PM price and sold a
  cent below it at 3:55 PM the day the rule lets go, less the SEC's and FINRA's fees on the sale
  (tastytrade charges no commission on shares).
- One position at a time for each rule, and a rule that sells doesn't buy again that day.
- From Monday 2026-11-23: a trade counts only if its rule bought on or after that day. A position
  a rule would have opened before then is followed to its end, so the rule's next trade comes
  when it would have, but it isn't counted.
- An open trade is valued at the latest 3:55 PM price, less a cent and the fees.
- The prices are SPY's minute history (`history.py`), the same series the swing desk reads.

## Against chance

Each trade is set against the same $10,000 bought at 3:55 PM on every day of the record and held
as many days, with the same costs. SPY rises most years, so anything that buys looks good; what
counts is what a rule adds to holding as long.

## The judgment, once

- The trades bought in the same week (Monday to Friday) count as one bet, their results against
  chance averaged: several rules buying the same fall are one bet, not several.
- When: the first evening the desk has 100 closed trades in at least 20 bets, or the first evening
  its prices reach 2028-11-22, whichever comes first.
- It passes only if all three hold:
  1. the cautious end (one-sided, 95%) of the average bet against chance is above zero;
  2. its trades made money in total, after costs;
  3. the first half of its trades and the second half (by the day bought) each made money.
- On 2028-11-22 with fewer than 20 bets, the verdict is "too few to tell".
- Only the desk is judged. Each rule is described the same way beside it, and judged by nothing.
- The owner is told that evening ("SPY bot: the shares desk"). The verdict is kept
  (data/history/shares-desk-verdict.json) and never judged again.
- Passing trades nothing: what comes next is the owner's call. Not passing means the edge is too
  small to tell from luck on these days; a new forward test would need its own rule, written down
  first and judged on the days after it.

## Described beside it

- The same $10,000 held in SPY from the record's first day: what any of this has to beat.
- For `rsi2-dip`, `double-7s` and `fear-spike`, their swing desk records as month-out options.

## What it can't tell

- It's slow. On 2016-2026 the nine traded about 68 times a year between them, in about 24
  different weeks (counted only, not their results), so the 100th trade comes in about a year and
  a half, as about 35 weekly bets.
- It has little power. The decades' edge is a few tenths of a percent a trade beyond chance, and a
  trade held a few days moves about 2.5% either way. With about 35 weekly bets, the cautious end
  clears zero only if the edge is bigger than the decades say, so the likely verdict is "unclear".
- It tests the pattern with $10,000 of shares a rule, nothing about leverage, options or more money.

## Read its verdict with this in mind (2026-12-22)

Its rule stays as written; this only says how to read what it gives. The research auditor found,
on the wider desk's plan (docs/WIDER-DESK.md), that a weekly bet here isn't independent of the next:
the dip rules hold for days, and in most pairs of back-to-back weeks with trades, some of both
weeks' trades were open on the same days. That makes the cautious end look surer than it is, so a
"beats chance" here is weaker evidence than its 95% says. The wider desk counts trades open on the
same days as one bet.
