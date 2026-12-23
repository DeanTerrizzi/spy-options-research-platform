# Treasuries at the month's end: the paper record

The owner, 2026-12-22: "let's do some extensive research on this bot and see how we can improve it
and possibly find an edge."

This is the plan, written and committed on 2026-12-23, before the record's first trade. The code is
`src/spy0dte/month_end.py`. It only keeps a record: nothing here trades.

## Why this

Of the night's studies, one rule passed its one check (docs/FORCED-FLOWS.md): 10-year Treasuries bought three
trading days before a month's last and sold on the last. Over 95 months it made 0.146% a month more than
Treasury bills, after costs (t 2.2). It's small and has been shrinking: about half of it came in 2019 and 2020,
it's within luck since 2021 (0.096%, t 1.2), it made 0.06% a month since 2025, and 2026 lost money. That study
named the next step, a paper record on the months to come. This is it.

## The rule, unchanged

- **Bought:** IEF, a fund of 7- to 10-year Treasuries, at 3:56 PM three trading days before the month's last
  trading day. **Sold** at 3:56 PM on the last one. On a day the market closes at 1 PM, 12:56 PM.
- **The money:** $10,000 of whole shares each month, bought a cent above the price and sold a cent below it, with
  the SEC's and FINRA's fees on the sale. A dividend paid in between counts.
- **What's kept** is the month's result in percent of the money, less what the same money would have earned
  those days in 3-month Treasury bills: the study's own arithmetic (`forced_flows._held`).
- **From December 2026:** the first is bought Monday, December 28 and sold Thursday, December 31.

## Judged once

At the **60th month** (November 2031), on these months alone:

- **Still there:** the average month is above zero at one-sided 0.05.
- **Not seen:** the average month is zero or less.
- **Unclear:** anything between.

*(December 23, 2026, before the first trade: "not seen" was called "gone". The bar is the same; the word said too
much. If the rule still makes 0.10% a month, 60 months would average zero or less about one time in eight by
luck alone, and at 0.05% a month, more than one time in four.)*

The owner is told, and the verdict is kept and never redone. Nothing changes in the rule before then: a changed
rule is a new idea.

## What's known going in

- **"Unclear" is the likeliest end.** A month swings by about 0.66%, so 60 months can place the average only within
  about 0.14% either way. If the rule is as strong as over the 95 months, it gets there about one time in two;
  if it's as weak as since 2025, about one in six.
- **It's worth little either way.** At 0.05% to 0.10% a month, $10,000 makes $5 to $10 more a month than bills would.
- **Why keep it, then?** It costs nothing, and it's the one published rule to pass its check here after costs, on
  the years after its paper's data. Months to come are the only fair way to learn more, even if slowly.
- It isn't for the bot, which trades SPY options.
