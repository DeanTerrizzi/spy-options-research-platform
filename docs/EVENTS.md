# What scheduled events do to SPY

The owner's ask (2026-11-08): "Keep doing research on the events that move markets, what about
the events, as well as economic data and that economic data's numbers ... probabilities that the
market might move in a certain way depending on past data ... until we find some sort of edge."

This plan was written on 2026-11-08, before any reaction to an event was measured, and is kept as
written. Results are added below it with their date, never by editing what's here.
`event_study.py` does the measuring; it changes no trade.

## The events

Each is placed at the minute it happened, and used by a rule only from when the bot could know it.

- **Economic releases:** every headline giving a release's number against its estimate (Benzinga's,
  through Alpaca: "CPI (MoM) 0.4% vs 0.3% Est."), as day_types.py already reads them.
  - Its minute: the headline's, moved back to the quarter hour when it came up to 3 minutes after
    one (the releases come out on the quarter hour: 8:15, 8:30, 9:45, 10:00).
  - Releases out at the same minute are one **moment**. Its family is its most important
    release's, in this order (fixed now): payrolls, CPI, PCE, PPI, retail sales, GDP, ISM
    manufacturing, ISM services, JOLTS, jobless claims, ADP, consumer confidence (the Conference
    Board's), Michigan sentiment, S&P Global's PMIs, regional Fed surveys, durable goods, housing,
    and the rest as "other".
  - Its **surprise**: that release's number less its estimate, in that series' usual surprises
    before it (day_types.releases' z), signed so that plus is hotter inflation or a stronger
    economy (claims and the unemployment rate turned round).
  - A rule may use a release only from 5 minutes after its headline, as the bot's own headlines.
- **The Fed:** each decision at 2:00 PM and its press conference at 2:30 (trend_why's dates), and
  the minutes three weeks after each meeting, at 2:00.
- **The calendar:** monthly options expiry, quarterly expiry, VIX expiry, the month's first and
  last days (day_types.calendar_of), and the largest companies' earnings mornings
  (day_types.earnings_dates).

## What's measured

All on SPY's minutes (Alpaca's, with its pre-market before 9:30), as a share of the day's usual
range (the average of the 14 days before, as in day_types). Each event is set against the same
minute on days without an event then, so the time of day's own habits don't count as the event's.

1. **How much it moves SPY:** the move in the 5, 30 and 60 minutes from the event, and the day's
   size and type (trend, choppy, quiet), against the same on other days.
2. **Which way:** whether the surprise's sign tells the direction of the first 5 minutes, and of
   the rest of the day after them (the market taking its time to price a number in), and what
   Treasury bonds (TLT) did in those 5 minutes (the market's own reading: rates up or down).
3. **What comes after the first reaction:** whether SPY keeps going the first 5 minutes' way or
   turns, from the 6th minute to 3:55 PM and for the next hour, against the same on other days.
   For a release before the open: the pre-market's move from the release to 9:30, and SPY from
   9:31 to 3:55.
4. **The numbers themselves:** by how big the surprise was (under 0.5, 0.5 to 1.5, over 1.5 of
   its usual), whether the day's releases agreed, and whether bonds and stocks read it alike.
5. **The Fed:** SPY from the open to 2:00, the 2:00 to 2:30 move, and 2:31 to 3:55 against it.
6. **What options charge for it:** the same-day at-the-money straddle at the minute a rule could
   act (the bid and ask from ThetaData's minutes), against what it was worth at 3:59 PM, on event
   days and at the same minute on others. A straddle dearer than the move it was bought for is a
   seller's edge; cheaper, a buyer's.

## The days and the rules for an edge

- **Explore: 2023-2024,** as often as needed.
- **Check: 2025 to 2026-11-04,** once, for the rules written below before it runs. These days were
  spent by the day-type checks twice, so the bar is raised again: each rule must clear 99%
  one-sided (2.326 standard errors), and with more than one rule, 1 in 100 divided by their
  number. A rule passes only if its cautious end is above nothing, after real costs, and both
  halves of the days (by date) are above nothing.
- **Kept apart: 2020-2022,** once, only for a rule that passed. Then the days from 2026-11-09 on.
- A rule is a trade fixed in full before its check: what it waits for, which option, in at the
  ask a minute after it could know, out at the bid at a fixed time or exit, $1 a contract to open
  and the exchange's fees as The One charges them. A changed rule is a new one, checked against a
  higher bar.
- Everything else here describes. Describing isn't an edge: a description with no rule behind it
  is never called one.

## Explore: 2023-2024 (2026-11-08)

483 days (half days and the first 14, with no usual range yet, left out), 780 events. All moves
are in the day's usual range (about 0.8% of SPY then); each family set against the same minute
on days with no event within 15 minutes (`research/events-explore.json`, `event_study.describe`).

**How much each moves SPY,** the first 5 minutes against the same minute on other days, and the
day's size (every day averaged 1.02; 18% trend days, 58% quiet):

| Event | Events | First 5 minutes | Day's size | Trend days | Quiet days |
|---|---|---|---|---|---|
| CPI (8:30) | 23 | 11x | 1.15 | 13% | 39% |
| Payrolls (8:30) | 22 | 10x | 1.30 | 27% | 32% |
| Fed decision (2:00) | 16 | 6x | 1.74 | 31% | 25% |
| PPI (8:30) | 23 | 4.6x | 1.04 | 13% | 61% |
| Fed press conference (2:30) | 16 | 3.7x | 1.74 | 31% | 25% |
| ISM services (10:00) | 22 | 3.3x | 1.07 | 9% | 45% |
| GDP (8:30) | 24 | 3.2x | 1.08 | 17% | 46% |
| PCE (8:30) | 24 | 2.8x | 1.20 | 17% | 50% |
| JOLTS (10:00) | 14 | 2.4x | 1.06 | 21% | 50% |
| ADP (8:15) | 17 | 2.3x | 1.08 | 24% | 53% |
| Fed minutes (2:00) | 13 | 2.0x | 0.86 | 15% | 62% |
| Retail sales (8:30) | 18 | 1.9x | 1.06 | 22% | 56% |
| Michigan sentiment (10:00) | 42 | 1.8x | 1.09 | 17% | 52% |
| Jobless claims (8:30) | 55 | 1.7x | 1.15 | 33% | 47% |
| S&P Global PMIs (9:45) | 66 | 1.6x | 1.06 | 21% | 55% |
| ISM manufacturing (10:00) | 22 | 1.4x | 1.18 | 27% | 50% |
| Housing, regional Fed, the rest | 333 | about 1x | about 1.0 | 19-22% | 58-64% |

**Which way the surprise sends it** (plus is hotter inflation or a stronger economy; Spearman's
rho with SPY's first 5 minutes, and with TLT's):

- Inflation: hotter CPI sent SPY down (rho -0.74, p 0.0001), PPI -0.66, PCE -0.46. Bonds fell
  with it (CPI -0.68): rates up.
- Jobs: in 2023-2024 a stronger number was bad for stocks too ("good news is bad news"):
  payrolls -0.39, ADP -0.43, JOLTS -0.56, fewer jobless claims -0.28. Bonds fell every time
  (payrolls -0.78, ADP -0.90, JOLTS -0.88).
- Sentiment and the regional surveys were the other way: a better Michigan reading sent SPY up
  (+0.38), the regional Fed surveys +0.32.
- **The rest of the day turned against the first reaction** after payrolls (the surprise against
  SPY from the 6th minute to 3:55: +0.50, p 0.02) and CPI (+0.39, p 0.06): a hotter or stronger
  number sent SPY down at 8:30 and up afterwards.

**What came after the first reaction:**

- **Big releases before the open** (payrolls, CPI, PCE, PPI, retail sales, GDP, claims, durable
  goods; 198 events): on other days, SPY's pre-market move from 8:30 to 9:30 carried on into the
  session (+0.09 of a usual range, t 2.4). On these days it was partly undone (-0.08), so they
  differ from ordinary days by -0.18 (t -3.3 by day, the same sign both years). The bigger the
  surprise, the more was undone (-0.11 under half its usual, -0.23 to 1.5 times, -0.46 over).
  An option bought at 9:31 against the pre-market's move made +$15 a trade (t 0.95, +$29 in 2023
  and nothing in 2024): too little after costs to be a rule.
- **Minor releases on the quarter hour, 9:45 to 10:30** (S&P Global's PMIs, housing, the regional
  Fed surveys and the rest: none of day_types' important ones; 216 events): SPY kept going its
  first 5 minutes' way for the rest of the day (+0.14 of a usual range, t 3.6 by day; 61% of
  days). On days with no release then, the same 5 minutes were partly undone (at 9:45: -0.11,
  t -2.3). It held in every quarter of both years, for each family (S&P PMIs, housing, regional
  Fed; "the rest" weakest), both ways, and on days with and without a big release before the
  open.
- **The important releases at 10:00** didn't (126 events: -0.01). ISM services turned against its
  first move (-0.28, t -2.8, 23% of days kept going), JOLTS kept going (+0.25, t 2.3): 14 to 22
  events each.
- **The Fed:** 16 decisions, too few to say which way. Its days were big: a size of 1.74, 31% trend
  days, a quarter quiet.

**What options charged.** The at-the-money same-day straddle bought at 9:31 was worth 0.79 of its
midpoint at the close on ordinary days, so the opening's options are dear. Bought at 10:06 it was
worth about what it cost (1.0). After a big release before the open it was worth 1.02 (the
release's day was priced about right, not overpriced); after the Fed's 2:00 decision, 1.28 (16
days). Buying an at-the-money option either way lost money at every minute measured: the time
it loses by the close outweighs most moves.

**The numbers themselves.** The surprise's size mattered for how much SPY moved and for how much
of the pre-market move the day undid (above). With two years, each series' level and trend
(inflation at 3% or 5%, unemployment rising or falling) is one or two regimes: too few to tell
apart from the years themselves, so not measured yet.

## The rules, fixed before the check (2026-11-08)

Both trade the minor releases' pattern, the only one strong enough on the exploring years to be
worth a check. On every trading day of 2025-01-01 to 2026-11-04 (half days left out):

- **The signal:** the day's first moment on the quarter hour from 9:45 to 10:30 (`QUARTERS`) whose
  releases include none of day_types' important ones (`HIGH_IMPACT`), and no Fed event. Its way:
  SPY's move from the minute to 5 minutes after it (the last trade's price at each). None if
  SPY didn't move. One trade a day at most.
- **Rule 1, shares:** $10,000 of SPY bought (or sold short) that way at the next minute's first
  trade (6 minutes after the release), a cent worse, and closed at 3:55 PM's first trade a cent
  worse, with the SEC's and FINRA's fees on every sale (`the_one.share_fee`). Judged in percent
  of the position.
- **Rule 2, option:** the same-day option $2 in the money from the strike nearest SPY (`IN_THE_MONEY`;
  a call that way up, a put down), bought at its ask in ThetaData's quote 6 minutes after the
  release and sold at its bid at 3:55 (unquoted then: what it was worth at the close), with
  tastytrade's fees (`the_one.fee`). The strike was chosen among $0, 1, 2, 3 and 5 in the money
  on the exploring years ($2: +$34; $3 and $5 about the same; at the money +$15).
- **The bar:** two rules on days spent twice before: each at 1 in 100 divided by two, one-sided
  (2.576 standard errors, `Z_CHECK`). A rule passes if its mean trade less 2.576 standard errors
  is above nothing, and each half of the trades (by date) is above nothing.
- **On the exploring years** (`event_study.rule_trades` on 2023-2024, the same code as the check):
  202 trades. Shares +0.146% a trade (65% won; cautious end +0.046%, both halves above nothing).
  The option +$37 a trade (57% won; cautious end -$2.3: under this bar even there).
- **If one passes:** 2020-2022 once, for it alone, then the days from 2026-11-09. Nothing trades
  on it before the owner says so; shares aren't something the bot trades at all yet.

## The check's verdict: neither rule passed (2026-11-08)

Run once on 2025-01-01 to 2026-11-04 (`research/events-check.json`), 197 trades each:

| Rule | Mean trade | Won | Cautious end (2.576 SE) | Halves | Passed |
|---|---|---|---|---|---|
| 1, shares | +0.044% | 46% | -0.116% | +0.088%, +0.002% | no |
| 2, option $2 in the money | -$3.68 | 39% | -$74.66 | +$12.63, -$19.82 | no |

On the exploring years 65% of the shares trades won; here 46%, a coin's worth. SPY kept going its
first 5 minutes' way after the minor releases in 2023-2024, and not after. It was luck, found by
looking at many groups, as the check is there to tell. So 2020-2022 stay unlooked at.

## What held from one span to the other (2026-11-08)

With both rules checked, the check years can be described too: the same measures on 2025 to
2026-11-04 (459 days, 694 events) beside the exploring years'. A description that held in both is
worth knowing as a probability; it's still no rule.

**Held:**

- **The big releases move SPY most in their first 5 minutes,** in the same order: CPI (11 times a
  normal minute, then 6.7), payrolls (10, then 5.6), PPI (4.6, then 3.9), the Fed's press
  conference (3.7, then 4.6), PCE (2.8, then 2.9), ISM services (3.3, then 2.4). Smaller in
  2025-2026, when other news (tariffs) moved SPY more.
- **Inflation's surprise sets the first 5 minutes' way:** hotter sent SPY down (CPI -0.74, then
  -0.59; PPI -0.66, then -0.67; PCE -0.46, then -0.42).
- **Bonds read a stronger or hotter number as rates up,** nearly every family both times (TLT
  against payrolls -0.78, then -0.65; ADP -0.90, then -0.92; ISM services -0.67, then -0.66).
- **Sentiment and the surveys:** a better number sent SPY up (Michigan +0.38, then +0.29; the
  regional Fed surveys +0.32, then +0.45).
- **Payrolls days are big:** a size of 1.30, then 1.34 (every day: 1.02 and 1.03); a quarter of
  them trend days both times. PCE days 1.20, then 1.17; ISM manufacturing days 1.18, then 1.15.
- **Payrolls days undo the pre-market's move** (-0.33, then -0.28 of a usual range; t -1.8 and
  -1.2): the same way both times, not beyond luck either time.
- **After JOLTS (10:00) SPY kept going its first 5 minutes' way** (+0.25, t 2.3, then +0.25, t 2.0;
  14 and 16 events). Of some 25 families, one holding this well in both by chance is unlikely but
  not rare, and it's a dozen trades a year.
- **The straddle at 9:31 after a big release cost what the day was worth** (1.02, then 1.01 of its
  midpoint), while on other days it cost more than the day was worth (0.79, then 0.92).

**Didn't hold:**

- **Jobs as bad news:** stronger payrolls sent SPY down in 2023-2024 (-0.39) and hardly at all in
  2025-2026 (-0.08); ADP went from -0.43 to +0.26, JOLTS from -0.56 to +0.05, claims from -0.28 to
  -0.03. How SPY reads a jobs number changes with what the Fed is worried about.
- **The rest of payrolls day against its surprise:** +0.50, then -0.34.
- **The Fed's days:** a size of 1.74, then 1.20; the straddle after 2:00 worth 1.28 of its cost,
  then 0.76.
- **CPI days' size:** 1.15, then 0.91.

## What options charge overnight for a release, and whether a surprise can be told (2026-11-08)

Both describe; neither is a rule. `event_study.more`, kept in `research/events-more.json`.

**The night before a big release** (explore, 2023-2024, weeknights only). The next day's
at-the-money straddle at 3:55 PM (ThetaData's options a few days out), out at 9:31 after the
release, every leg at its natural price with tastytrade's fees:

| Night before | Nights | Bought | Sold bare | Sold, covered $5 out | Covered $10 out |
|---|---|---|---|---|---|
| CPI | 24 | -$53 (t -1.7) | +$38 (t 1.2) | +$2 | +$17 |
| Payrolls | 22 | -$47 (t -2.1) | +$31 (t 1.3) | +$4 | +$15 |
| CPI, payrolls, PPI or PCE | 92 | -$30 (t -2.8) | +$16 (t 1.4) | -$6 | +$1 |
| Any big release | 196 | -$15 (t -2.1) | +$0 | -$14 | -$13 |
| Nothing before the open | 110 | -$7 | -$6 | -$14 | -$13 |

Options price the big releases for a little more than they deliver, so a buyer loses. But the
seller's share of that, after the spreads, is too small to tell from luck, and covering the
sold straddle (the only way the bot may sell one) costs more in its extra legs than it keeps.
It's the same answer as the day types' check: the market already prices how big a day will be.

**The numbers themselves** (the releases alone, 2023 to 2026-11-04, no market data):

- **The forecasters lean.** CPI came in above its estimate 18% of the time and below 41% (the
  rest in line), core PCE 9% above and 26% below: economists expected more inflation than came.
  Payrolls came in above 63% of the time, jobless claims below 63%: the jobs market was stronger
  than forecast.
- **A series' surprise hardly follows its last one:** over 2,325 pairs of one month's and the
  next's, rho -0.05. A few series alternate (ISM services -0.43, p 0.004); jobless claims lean
  the same way week to week (+0.17, p 0.02).
- **One release tells another's surprise:** a hot core CPI surprise was followed by a hot core
  PPI surprise a few days later (rho +0.61, p 0.002, 24 pairs; 17 pairs of releases were tried,
  so it holds after correcting for them). S&P Global's services PMI went the other way from ISM
  services (-0.46, p 0.007, not beyond the correction). The rest told nothing, including ADP and
  claims for payrolls.
- **Why that isn't a trade:** PPI's move from 8:30 to 9:30 is about 0.16% of SPY, about $0.80.
  Even if CPI said which way PPI would surprise and the surprise said which way SPY would go, an
  option held overnight to catch it loses more to the night's time decay and its spread than
  that pays.

**The calendar** (explore, SPY's own move): the day of a Fed decision from the close before to
1:55 PM +0.19% (16 days, t 1.3; other days +0.08%); the day before a holiday +0.19% (20 days, t
1.7); the turn of the month (the last day and the first three) no better than other days. In two
years that rose 24% each, these can't be told from the rise itself.

## Where this leaves the search for an edge (2026-11-08)

- The events are known, their sizes are known, and options price them about right, before and
  after. What a release will say can't be told well enough to pay.
- The one pattern strong enough to check (the minor releases' first 5 minutes) was luck.
- Everything since 2023 is now spent for event rules. A new one can only be judged on days
  still to come, or on 2020-2022, which the plan keeps for a rule that has already passed a
  check. Spending those years differently is the owner's call.
