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

## What it found (2026-11-29)

Explored on 2023-01-03 to 2024-12-31: 497 days, about 80,600 trades at each width. The kept result
is `data/research/debit-spreads/explore.json`.
- **The strategies:** 106 option buyers were asked. 105 ran: stressed-breakout reads VIX, and
  these days' replays have no VIX minutes. 104 traded: pre-fed-drift made no trade on these days.
- **The order of things** (from a research audit on 2026-11-29): the plan was committed at 23:59
  on 11/28, and the replay began at 00:07. The code was committed at 00:14, 6½ minutes later. What
  changed in those minutes, if anything, isn't recorded. The rule was the plan's, and the explore's
  result came at 03:37. The one change since is to how the result is printed.

**No width was a finalist: each did worse than single options, though none beyond luck at the bar
for 5.** The check ran with none (`check.json`), so 2025-2026 stay unspent for debit spreads.

| | A day against as they are | Cautious end to best | Halves | Strategies better / worse |
|---|---|---|---|---|
| $1 wide | −$478 | −$994 to +$38 | −$299, −$655 | 10 / 94 |
| $2 wide | −$237 | −$648 to +$175 | −$90, −$383 | 16 / 88 |
| $3 wide | −$117 | −$437 to +$204 | −$14, −$219 | 33 / 71 |

The trades, described, at one contract each:

| | Total | A trade | Won | Average win | Average loss |
|---|---|---|---|---|---|
| As they are | −$89,657 | −$1.11 | 23% | $98.20 | −$31.07 |
| $1 wide | −$327,141 | −$4.06 | 29% | $21.79 | −$14.70 |
| $2 wide | −$207,281 | −$2.57 | 25% | $48.80 | −$19.67 |
| $3 wide | −$147,675 | −$1.84 | 24% | $68.97 | −$23.73 |

- **The cap costs the big days** (described, never judged: a day's range is known only after its
  close, so this can't pick the days ahead). On the biggest fifth of days a $1 spread made $5,033
  a day less than single options ($2: −$3,750; $3: −$2,518). On the other four days in five it
  made more ($1: +$670; $2: +$648; $3: +$488), and that wasn't enough.
- **What it saves and what it costs.** A $1 spread halves the average loss ($31 to $15) but cuts the
  average win from $98 to $22. Its two legs also pay two spreads and two fees. The wider the
  spread, the nearer it comes to the single option.
- **The strategies** (picked from 104 in hindsight: described, never judged). Those helped most
  were the trend pullbacks (htf-pullback, combo-htf-fisher,
  +$4,003 to +$4,278 at $3). Those hurt most were deans-strategy (−$9,407 at $1), vwap-pullback
  and fisher-turn.

**What it means:** cheaper isn't better here. Selling the far option cuts what's paid, but the
strategies' money comes from the few trades that run far, and a spread caps exactly those.

A new debit-spread idea is judged on days to come, and its plan should name a holdout. 2020-2022
are already spent for the 58 paper winners (docs/PAPER-WINNERS.md), which share many of these
strategies.
