# Forced flows: trades someone has to make

The owner, 2026-12-22: "let's do some extensive research on this bot and see how we can improve it
and possibly find an edge."

This is the plan, written and committed before anything in it was computed. The code is
`src/spy0dte/forced_flows.py`. It only measures: nothing here trades.

## Why this, and why it's different

Every study so far asked whether SPY's own candles, options, news or order book tell where it goes
next. None did. This one starts from the other end: **who has to trade, at a known time, whatever the
price?** A pension fund that must hold 60% stocks and 40% bonds has to sell stocks after they've
risen more than bonds, and buy them after they've fallen. A bond index fund has to buy the month's
new Treasuries on the last day of the month. Trades like that push prices for a while, and anyone who
knows they're coming can be there first. That's a reason for an edge, not just a pattern.

Two such flows are published, with rules simple enough to use exactly as written and decades of days
behind them. Neither has ever been looked at in this project.

## 1. Rebalancing (`rebalancing`)

**The source:** Harvey, Mazzoleni and Melone, "The Unintended Consequences of Rebalancing" (NBER
working paper 33554, 2025; read in its version of January 14, 2026). On 1997-09-10 to 2023-03-17 they
find that when their signals say stocks are overweight by one standard deviation, the S&P 500 falls
about 16 hundredths of a percent the next day, and that trading on it made 10.2% a year with a Sharpe
ratio of 1.11 (the S&P's own was 0.35).

**The rule, as published** (their section 4 and appendix B; nothing tuned):

1. Pretend portfolios of 60% S&P 500 and 40% 10-year Treasury notes, whose weights drift each day
   with the two returns.
2. **Threshold:** 26 of them, each put back to 60/40 the day after its stock weight has drifted at
   least δ from 60%, for δ = 0%, 0.1%, ... 2.5%. The signal is the average drift of the 26.
3. **Calendar:** one more, put back to 60/40 on each month's last trading day. Its signal is its drift.
4. **The position** held over the next day is the average of two parts:
   - minus the Threshold signal divided by 1.5%;
   - for the calendar: on each of a month's last five trading days, minus the sign of the Calendar
     signal; on a new month's first trading day, plus the sign it had four trading days before; zero
     on every other day.
5. A position of +0.5 is half the account long stocks and the same amount short Treasuries, and the
   other way round when it's minus.

**First, is the code right?** On the paper's own days, from the S&P 500's closes (Cboe) and the
10-year note's daily return worked out from the Treasury's own 10-year yield (as the paper's
long-history table does it). The check doesn't run unless this gives a Sharpe ratio between 0.8 and
1.4 and, in the paper's regression without its extra controls, coefficients within two standard errors
of its long-history table's (Threshold −0.37, Calendar in the last week −0.26).

**One thing the paper leaves open** (added the same night, before anything was computed): its
appendix B can be read as putting a portfolio back to 60/40 before the next day's return, or after it.
The reading used everywhere here is the one whose signals come nearer the paper's own table of them
(its Table C.1: a day-to-day correlation of 0.61 and a yearly spread of 0.08 for Threshold, 0.91 and
0.16 for Calendar). That table says nothing of what came after a signal, so choosing by it can't
flatter the result.

**The check, once:** 2023-03-20 to 2026-12-22, the days after the paper's data.
- **Traded for real prices:** SPY and IEF (the 7-10 year Treasury fund). Each day's signal is worked
  out from the 3:55 PM prices, every return being from one 3:55 PM to the next (12:55 on a half day),
  and the position is changed at the next minute's first price, a cent a share worse.
- **Costs:** the SEC's and FINRA's fees on every sale, half a percent a year on whatever is held
  short, and what the money would have earned in 3-month Treasury bills on whatever is held long. SPY's
  and IEF's dividends count, paid when short.
- **It passes** if its average day after costs is above zero at one-sided 97.5% (two ideas are
  checked here, so 0.05 / 2), and both halves of the days made money.
- **Described beside it, not judged:** SPY alone (no Treasury leg), each half of the signal, each
  year, the same days without the ten best, and the result before any cost or interest (added the
  same night, before anything was computed: it tells "no edge" from "an edge the costs eat").

**When in the day:** the paper says nothing about it, and it decides whether an option that expires
the same day can use it. Explored on 2016-01-04 to 2023-03-17 with SPY's minutes: SPY's move in each of
four parts of the next day against the position: overnight (3:56 PM to the open), the first hour, the
middle (10:30 to 3:30), and the last part (3:30 to 3:56). A part whose link with the position is above
zero at one-sided 0.05 / 4 is looked at once on the days after 2023-03-17, at 0.05 divided by however
many get there. *(Made stricter the same night, before the check: at 0.05 / 4, the bar it passed.)*

## 2. Treasuries at the end of the month (`month-end`)

**The source:** Hartley and Schwarz, "Predictable End-of-Month Treasury Returns" (2019). On 1990 to
2018, 10-year Treasuries earned about 0.25% over cash in the last three trading days of a month, which
is all they earned over cash: the rest of the month gave nothing. They put it down to index funds and
insurers buying at month-end. Sharpe ratio about 1 after costs.

**The rule:** buy at the close three trading days before the month's last (so it's held for the last
three days), sell at the month's last close.

**The check, once:** January 2019 to November 2026 (95 months), the days after the paper's data.
- **Traded for real prices:** IEF, bought and sold at 3:56 PM's first price, a cent a share worse
  each way, with the fees on the sale, less what the money would have earned in Treasury bills.
- **It passes** if its average month is above zero at one-sided 97.5%, and both halves of the months
  made money.
- **Described beside it:** TLT (20 years and over), the rest of each month held the same way, each year.

## What's known going in

- The rebalancing authors say in a footnote that their results through 2025 "become even stronger".
  So its days to the end of 2025 aren't unknown to the world, only to this project. 2026 is.
- It's a kind of reversal, and this project has already described SPY's bounces after bad days and
  weeks on 2023-2026 (docs/MARKET-FACTORS.md, docs/SWING-IDEAS.md). The rule itself was never computed.
- The month-end effect was already smaller in 2015-2018 than before.
- Published edges fade once they're known. A pass here says it hasn't yet.
- Both would need shares, and the first needs selling short: things the bot doesn't trade. If one
  passes, the next step is a paper record on days to come, not money.

## Before the check: the audit (2026-12-22, 11:37 PM)

The replication and the time of day have run, and the research auditor has been through the study. It
found no peeking and the rules as the paper gives them. What it asked for, all done before the check:

- **Only the part of the day that got there is looked at** on the later days. The code would have
  worked out all four.
- **What the check is made from is locked** once it has run.
- **Only what's judged carries a verdict:** the rebalancing rule, the part of the day that got there,
  and the month's end in IEF.
- **The bar for the part of the day is stricter:** 0.05 / 4, as when it was explored, not 0.05 / 1.
- **A pass for a part of the day is a link, not a trade.** No costs are taken off it, its position
  comes from the 10-year yield and not from IEF, and the average move behind it is small: about 0.04% of
  SPY for a full position. Most of its total on the exploring years came in 2020.
- **A fail won't mean there's no edge.** With about 3.8 years of days and costs of about 2% a year,
  the rebalancing rule would pass only one time in four if it were as strong as in the replication, and
  two in five if as strong as in the paper. The test is honest about luck, and slow.
- Two of SPY's dividends (March 2016 and June 2018) are missing from Alpaca's records. They touch two
  nights of the time-of-day explore, and putting them in changes nothing.

## Judged once

`check` refuses to run twice, and keeps what it found in data/research/forced-flows/check.json. A
changed rule is a new idea, judged on days to come.

# Results (2026-12-22, 11:40 PM)

*(Reworded on 2026-12-23 after the auditor's second look: some sentences said more than the figures do. No
figure or verdict changed.)*

**In short:** one of the three passed. Holding Treasuries for a month's last three trading days earned a
little more than cash over 2019 to 2026, about half of it in 2019 and 2020. The rebalancing rule, the one
with the bigger promise, made nothing after costs on the days since its paper's data ended (March 2023), and
its last-half-hour footprint in SPY isn't there on those days either. **Nothing here gives the bot a
direction for SPY.**

| | Judged on | A day, or month, after costs | t | Both halves up | Verdict |
| --- | --- | --- | --- | --- | --- |
| Rebalancing, SPY against IEF | 944 days | −$0.15 on $25,000 | −0.1 | no | **failed** |
| Its move from 3:30 to 3:56 PM | 930 days | +0.001% | 0.5 | no | **failed** |
| Treasuries at the month's end (IEF) | 95 months | +0.146% | 2.2 | yes | **passed** |

## Was the code right?

On the paper's own days (1997-09-10 to 2023-03-17) the rule made 8.4% a year with a Sharpe ratio of
0.88 (the paper: 10.2% and 1.11), and the regression's two coefficients came out at −0.41 and −0.20 (the
paper's: −0.37 and −0.26). Read the other way, its appendix gives signals further from the paper's own
table (a day-to-day correlation of 0.73 against 0.61), so that reading was dropped, on the signals alone.

## Rebalancing: nothing after costs since March 2023

- **By year, after costs, on $25,000:** 2023 +$663, 2024 +$221, 2025 −$303, 2026 −$723. An ordinary year
  swings by about $1,300, more than any of these.
- **Before any cost** it made $1,656 in all (Sharpe ratio 0.3), $1,077 of it in 2023. The authors' note that
  the results grew stronger through 2025 doesn't show here.
- **The two halves of the signal:** the calendar half +$685, all from before 2025; the drift half −$922.
- **SPY alone,** without the Treasury leg: +$166. Nothing the bot could lean on.
- **When in the day:** on 2016 to early 2023 the push came in the last half hour (t 3.4). On the days
  since, it isn't there (t 0.5).
- **What this doesn't say:** the days are few for an edge this size (it would have passed one time in
  four to two in five). There's no sign of it on these days. That isn't proof it's gone.

## Treasuries at the month's end: small, and shrinking

- **Bought at 3:56 PM three trading days before a month's last, sold at 3:56 PM on the last:** +0.146% a
  month beyond Treasury bills after costs, 54 of 95 months up. On $10,000 that's about $15 a month.
- **It's around those days** (worked out after the check, so it only describes). Moved up to 15 sessions
  earlier or 5 later, the same three-day hold never did as well: one or two sessions away it made 0.08% to
  0.12%, and three away 0.02% or less. Three days at random lost 0.04%. The rest of each month lost 0.34%.
- **It isn't a few lucky months:** without the three best and the three worst it's 0.142%. The middle
  month made 0.114%.
- **It's shrinking:** 0.30% a month in 2019-2020, 0.13% in 2021-2022, 0.10% in 2023-2024 and 0.06% since.
  2026 is down (−1.0% in all). So the honest guess for the months ahead is nearer 0.05% to 0.10%.
- **Since 2021 alone it's within luck:** 0.096% a month (t 1.2). And the paper is dated November 22, 2019, so
  most of 2019 came before it: from 2020 on it's 0.132% (t 1.8), a little under the bar it was judged at (2.0).
- **TLT** (20 years and over, described) made +0.19%, with a much bumpier ride (t 1.4).
- **Chance:** with three things judged here, at least one would pass by luck about 6 times in 100. This
  one had the paper's 29 years behind it first.

## What to do with it

It isn't for the bot: it trades SPY options, and a move of a tenth of a percent in Treasuries is smaller than
what an option on them costs to trade. It's no reason to move money either: since 2021 it's within luck, and on
$10,000 a single month swings by about $66, against the $5 to $15 it might make. The next step is the one the
plan named, a paper record on the months to come (docs/MONTH-END.md).
