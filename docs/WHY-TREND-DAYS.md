# Why trend days trend, and how early they can be told

The owner's request (2026-11-08): "I think we should focus on being able to spot these trend
days as early as possible. Can we do some research on why every trend day became a trend?"

This plan was written on 2026-11-08, before any of the facts below was measured on any day,
and is kept as written. What a trend day is comes from docs/TREND-DAYS.md, unchanged: SPY opens
in one quarter of its 9:30 to 4:00 range and closes in the opposite quarter, on a day whose
range is at least the average of the 14 days before.

## The days, split before looking (The One's split)

- **Explore: 2023-2024.** Everything in this file is measured here, as often as needed.
- **Check: 2025 to 2026-11-04.** It isn't looked at while exploring. A rule for spotting trend
  days, written down after exploring and before the check, is checked there once.
- **Kept apart: 2020-2022.** Only for a rule that passed its check, once.

The list of trend-day winners (docs/TREND-DAYS.md) was picked on 2023 to 2026-11-04, so the
check years have already seen it. A trading test of "these strategies on the days a rule flags"
can only be judged fairly on the kept-apart years, or forward.

## Facts, each used only from when it's known

Known before the open (9:30):

1. **Scheduled news:** a Fed decision day (2 PM), a CPI day or a jobs-report day (both 8:30
   AM). The dates come from the Fed's and the Bureau of Labor Statistics' own published
   schedules, known in advance.
2. **The day before:** its range against the 14-day average; whether it was the narrowest of
   the last 7 (NR7); whether it was itself a trend day.
3. **Fear gauge:** VIX's close the day before, and its change over the 5 days before.
4. **Overnight news:** how many stories Alpaca's feed tagged with the index funds from 4 PM
   the day before to 9:25 AM (each from 5 minutes after it was published), against the 20
   days before.
5. **Calendar:** day of the week, and the turn of the month.

Known at the open, or soon after:

6. **The gap:** the open against the close the day before, in units of the 14-day average
   range; whether it opened outside the day before's range.
7. **Expected move:** VIX1D's open against VIX's close the day before (from 9:31).

Known at 9:45, 10:00 and 10:30 (each from that minute on):

8. **The move so far:** from the open, in units of the average range.
9. **The opening range:** high minus low since 9:30, in the same units (the "initial
   balance": practitioners say a narrow one comes before a trend day).
10. **One-sidedness:** the share of minutes since 9:35 that closed on the move's side of VWAP.
11. **An opening drive:** how close the open is to the far end of the range so far (an up
    day that never traded below its open).
12. **The day before's high or low:** whether it's been broken in the move's direction.
13. **Volume:** SPY's volume since 9:30 against the same minutes on the 14 days before.
14. **Other markets agreeing:** how many of QQQ, IWM, DIA and RSP moved the same way as SPY
    since 9:30.
15. **Options:** the share of same-day option volume since 9:30 that was in puts, against the
    14 days before (ThetaData's volume, on the days it's kept).
16. **News since the open:** stories from 9:30 on, each from 5 minutes after it was published.

## How it's judged

- **For each fact and time:** how well it sorts trend days from the rest (the area under the
  curve, AUC: 0.5 is no better than a coin, 1.0 is perfect), with a test against chance
  (Mann-Whitney). The bar is raised for every fact and time tried (Bonferroni).
- **For the move's facts:** how often the move's direction at that time matched the trend
  day's direction.
- **The trend-day rate** in each fact's lowest, middle and highest third of days.
- **Why each trend day trended:** for every trend day in 2023-2024, its scheduled news, its
  gap, its fear gauge and the most common subjects of its headlines. The subjects are counted
  from a fixed list of words: inflation (CPI), the Fed (Fed, Powell, FOMC, rates), jobs
  (payrolls, jobs report), earnings, the biggest companies (Nvidia, Apple, Microsoft, Amazon,
  Alphabet, Meta, Tesla), tariffs and trade, banks, yields and Treasuries, war and
  geopolitics, and oil. They're compared with how often those subjects come up on other days.
  This part looks after the fact on purpose: it's the "why", not a rule.

## What comes after

If some facts sort trend days well by 10:00 or 10:30, a rule built from them is written down
here before the check and run on the check years once. It's judged on how many of the trend
days it caught, how many days it flagged that weren't trend days, and how early. If it passes,
it goes to the kept-apart years. Only then is trading with it tested.

It only measures. Nothing in the bot changes.

## What exploring found (2023-2024, run 2026-11-08)

477 days, 86 of them trend days (42 up, 44 down): 18%, about 1 in 5.5. 45 facts and times were
tried, so the bar for "beyond luck" was raised 45 times. All of it is in
`data/research/trend-why.json`.

**Nothing known before the open told trend days apart.**

| Before the open | Trend days among them | Other days |
|---|---|---|
| Fed decision days | 5 of 16 (31%) | 18% |
| Jobs-report days | 6 of 22 (27%) | 18% |
| CPI days | 3 of 23 (13%) | 18% |
| A big gap (half the usual range or more) | 28 of 134 (21%) | 18% |
| VIX up over the last 5 days (top third) | 23% | 13% in the bottom third |
| A quiet day before (NR7) | 15% | 18% |

None of these was beyond luck. The gap's direction said nothing about the trend's: of the 28
big-gap trend days, 16 went the gap's way and 12 against it. Only 14 of the 86 trend days were
on a Fed, CPI or jobs day. Thursdays had the most (27%) and Mondays the fewest (9%), but with 45
things tried that's within luck.

**The news didn't explain them either.** Counted over each whole day, after the fact, the
subjects of the headlines on trend days were about the same as on other days: the Fed 11.8
stories against 9.3, jobs 2.1 against 1.3, inflation 5.6 against 5.1, war and geopolitics 4.7
against 4.5, the biggest companies 2.7 against 2.6. A few trend days had a clear story (the
bank failures in March 2023, Fed days, the 2024 election), but most had nothing in the
headlines that set them apart. Most trend days come from the market's own buying or selling
pressure, not from a headline that could be seen coming.

**During the morning, only the size of the move by 10:30 was beyond luck.**

| At 10:30 | How well it sorts (AUC; 0.5 is a coin) | Trend days in its top third | Its bottom third |
|---|---|---|---|
| The move since the open | 0.655 (beyond luck) | 30% | 11% |
| The range so far | 0.609 | 23% | 12% |
| Volume against usual | 0.589 | 25% | 13% |
| QQQ, IWM, DIA and RSP all agreeing | 0.592 | 26% (all four) | 15% (one) |

Practitioners' "narrow opening range" was the other way round here: a wider range by 10:30
came before more trend days, not fewer. One-sidedness around VWAP, an opening drive, breaking
the day before's high or low, the options' put share, and news since the open told nothing at
9:45, 10:00 or 10:30.

**The direction is clear early; whether it's a trend day isn't.** On trend days the move
since the open already pointed the trend's way 68% of the time at 9:45, 74% at 10:00 and 85% at
10:30. But flagging the third of days with the biggest move by 10:30 caught 48 of the 86 trend
days (56%, 46 of them the right way) and flagged 111 days that weren't trend days: 3 in 10
flagged days were trend days, against about 2 in 10 of all days. Part of that is built in, since
a trend day opens near one end of its range by definition.

## Where this leaves it

The earliest sign worth anything comes at 10:30, and it's weak: a flagged day is a trend day 3
times in 10. The 11:00 morning-window rule (docs/MORNING-WINDOW.md) was much like it and lost
money on the days it flagged. The next step would be a rule written down here and checked once
on 2025 to 2026-11-04. Since this exploring found little, it would most likely fail, so whether
to spend the check on it is the owner's call.

## Beyond scheduled news: every story in each trend day's 24 hours (2026-11-08)

The owner asked next to look at "any types of news or any reason at all" in the 24 hours of
each trend day. Every story Alpaca's feed tagged with the index funds, from 4 PM the day before
to the 4 PM close, was read for each of the 86 trend days in 2023-2024.

**Read blind, against as many ordinary days.** Writers find a reason for every day's move, so
a reason found on a trend day only counts if it's rarer on other days. 86 ordinary days were
picked at random (fixed seed) and mixed in with the trend days under codes, so which were trend
days wasn't known while reading. Each day got one main cause from a list fixed before reading
(the Fed, economic data, a company's news, bond yields, banks, war and geopolitics, politics,
oil, foreign markets, option flows, or nothing clear), and whether a specific event clearly
drove that day's market. All 172 calls were written down before the codes were matched to the
days. The blinding isn't perfect: some headlines say which way stocks went, and some name their
date. The calls, the key and the headlines are in `data/research/` (`blind_calls.txt`,
`blind_key.json`, `blind_news.json`, `trend-causes-blind.json`).

| Main cause | Trend days (of 86) | Ordinary days (of 86) |
|---|---|---|
| A clear, specific event | **57 (66%)** | **39 (45%)** |
| Nothing clear | 11 | 25 |
| Economic data (CPI, jobs, PCE, PMIs, retail sales, claims) | 26 | 29 |
| The Fed (decisions, Powell, minutes) | 17 | 12 |
| A company's news (Nvidia, Tesla, Meta, TSMC, earnings) | 9 | 8 |
| Bond yields (auctions, 5% Treasuries, the Fitch downgrade) | 6 | 4 |
| War and geopolitics (Israel and Iran, Russia) | 6 | 1 |
| Banks (SVB, Credit Suisse, First Republic, NYCB) | 5 | 1 |
| Politics (the debt ceiling, the election) | 4 | 2 |
| Foreign markets, oil, option flows | 2 | 3 |

Trend days had a clear cause more often than ordinary days, beyond luck (66% against 45%; Fisher
exact test, p = 0.009). No one kind of cause did it on its own: economic data and the Fed were
behind about as many ordinary days as trend days. Shocks (banks, war) leaned toward trend days,
but there were too few of them to tell.

**What it means in odds.** A day with a clear news driver became a trend day about 1 time in 4.
A day without one did about 1 time in 8. A third of trend days had no clear cause at all. And
much of the news came out during the session (Fed decisions at 2 PM, Powell's speeches, stories
breaking mid-morning), so it couldn't have been known at the open.

**Other markets on the same day (after the fact).** On trend days, junk bonds (HYG) and small
companies (IWM) also moved much more than usual: of the days HYG moved twice its usual amount,
45% were trend days. Treasury bonds (IEF) and gold didn't move more than usual. Monthly option
expiration days (4 of 23) and quarter-end weeks (4 of 38) had fewer trend days than average, not
more. A trend day is a broad day of buying or selling risk across the market, not a move in
interest rates.

**In short:** trend days are more often days when something happens, but "something happens"
is common, most of it isn't known by the open, and a third of trend days had nothing at all.
