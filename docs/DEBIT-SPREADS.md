# Debit spreads instead of single options

Asked on 2026-11-28 by the owner ("sure, we can try to implement all the ideas you think are worth
trying out"), after a ChatGPT review that suggested testing long calls and puts against $1 to $3
wide debit spreads. This plan was written and committed before any of its numbers were worked out.
Code: `src/spy0dte/debit_spreads.py`.

## The question

The option buyers lose mostly to the option's price, the spread and the time value paid. A debit
spread buys the same option and sells one further out of the money against it:
- **For it:** that cuts what's paid.
- **Against it:** the gain is capped at the width, and the big days' runaway winners are what
  have paid for everything else.

Does a debit spread make the strategies' trades better or worse, at real prices?

## What's replayed

The option buyers among the replayable strategies (`real_prices.replayable`, less the credit
spreads). Each is replayed through the bot's own engine at real option prices:
- at the exits in force on 2026-11-27, as they trade now;
- **as they are**, with a single option;
- **with a debit spread** $1, $2 and $3 wide: the trading code's own `debit_width` setting,
  unchanged.

The spread's legs fill together at natural prices (buy at the ask, sell at the bid). The exits
are the strategy's own, in SPY's terms, and a premium exit is read on the spread's value.

## How it's judged

The rule for a variant in `real_prices.py`:
- each width against the strategies as they are, by day, all the option buyers together;
- each day's number is the day's total with the spread minus the day's total as they are;
- judged by `reward_risk._judged`, allowing for 5: these 3 widths and cost_ideas.py's 2 cheaper
  ways (buying at the midpoint, one strike in the money), the same question of a cheaper way to
  hold the same trade.

A **finalist** has:
- its cautious end above zero;
- both halves of the days ahead.

**Described as well, never judged:**
- each strategy's result with each width;
- the biggest fifth of days against the rest;
- the trades' average win and loss.

**Explore** on 2023-01-03 to 2024-12-31.

**Check once** on 2025-01-02 to 2026-11-25, finalists only, at the same bar and the same sign
(`--check`, refused once run). No study has asked about debit spreads on those days.

A finalist that passes is also described on QQQ's days (docs/QQQ.md). Switching it on is the
owner's call, as a new version judged on days to come. It only measures.
