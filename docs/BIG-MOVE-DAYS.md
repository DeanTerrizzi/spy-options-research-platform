# Why the big days moved

The owner, 2026-11-16, after a day SPY fell 1.9% on the AI chip sell-off and the straddle bought
at 9:46 nearly doubled by 3:45: "we gotta find out how to find these kind of days, do extensive
research on today and any other day I've recorded with the bot with these big moves and figure
out why they moved. Maybe we should start looking at everything 24/7 as well."

This is the plan, written and committed before the case files were made. The research is
`src/spy0dte/big_move_days.py`. It only describes: nothing here trades.

## What it asks

docs/SURPRISE-DAYS.md found that nothing known by 1 PM told, over the years, which days would run
further than the options priced. That was a search over numbers. This is the other way round:
start from the days themselves, every one the bot recorded (2026-09-28 on), read everything that
was known about each from the evening before to the close, and say why it moved. Then set the big
days against the ordinary days that looked the same in the morning. A pattern found that way is
a hypothesis, not a result: 35 days can't prove one.

## Each day's case file (`case`)

From the bot's own recordings, and nothing the bot couldn't have had:

- **What it paid**: the at-the-money straddle at 9:46 (ask) against its bid at 3:45, and SPY's
  net move from 9:45 to 3:45 against the straddle's midpoint (`paid`, `ran`). A **big day** is
  one where the straddle paid; the rest are ordinary.
- **The evening and night before**: SPY after hours, S&P 500 futures (/ES) through the night by
  the half hour (tastytrade's candles, fetched for every recorded day: `fetch_futures`), the
  headlines published overnight and their sources, the morning briefing and the 7:00-9:10
  snapshots (`data/briefings/early/`), VIX and its family at the open.
- **The pre-market**: SPY from 4 AM (data/premarket/), its gap at the open against its usual range.
- **The session's legs**: SPY's day cut into its legs (moves of at least a third of the day's
  range before turning back by a third), each with when it started and ended, its size, the
  related markets alongside (which led: chips, the Nasdaq, small caps, banks, bonds, gold, the
  dollar), SPY's order flow, and the headlines first seen in the 30 minutes before it started and
  during it (each from its `seen` time, never its publish time).
- **The calendar**: the releases and Fed events of the day (data/events.csv), earnings of the
  largest companies that week (from the headlines), the day of the week and of the month.
- **The why, written by hand**: what moved it, as the headlines and markets show, marked as
  hindsight.

## Then, set side by side (`compare`)

- For each big day, the ordinary days whose mornings looked most alike (the overnight futures
  move, the gap, VIX's change, the headline mood, an event that day), and what differed.
- The themes: for each day, the story the headlines told most (counted by fixed words for each
  theme: AI and chips, the Fed and rates, inflation and jobs, tariffs and trade, politics, war,
  credit and banks, earnings, oil), and whether a story that had been running for days moved
  SPY more than a new one.
- What was visible by 9:30, by 9:45 and by 10:30 on the big days and absent on the others.

Anything found is written down as a rule with a date, and judged only on days to come (the
years are spent for big-day rules: docs/BIG-DAYS.md, docs/SURPRISE-DAYS.md), once it has 40
days of its own.

## Looking 24/7

The Mac sleeps at night, so it can't watch around the clock. The backup recorder (the Raspberry
Pi) is always on. What can be watched overnight: S&P 500 and Nasdaq futures (nearly 24 hours,
Sunday 6 PM to Friday 5 PM), the headlines (any hour, weekends too), and VIX futures. Asia's and
Europe's markets are seen through the futures and the headlines. Building it is the owner's
choice once the case files show whether the night told anything; this study only reads what the
bot already has plus /ES's history.

## What the 36 recorded days show (2026-11-16)

The straddle bought at 9:46 paid by 3:45 on 14 of the 36 days from 2026-09-28 to 11-16 (the case
files: data/research/big-move-days/cases.json, the comparison beside them).

### Why each big day moved (hindsight, from the headlines and markets)

| Day | SPY | What moved it |
|---|---|---|
| Mon 10/5 | +0.68% | A quiet night, then a steady climb all day on AI optimism (Nvidia near $6 trillion, the Nasdaq at a record). No one trigger. |
| Fri 10/9 | +0.60% | A rebound from the day before's tech sell-off on OpenAI's revenue worries; banks and the Dow up, chips down. Barely paid. |
| Wed 10/14 | -1.08% | CPI at 8:30; chips fell 2.2% and bonds rose; one leg down from the open to 2 PM. |
| Thu 10/15 | +0.28% | PPI and retail sales; Nasdaq futures had fallen 1.5% overnight on a tech rout, then SPY ran up 1.1% from 9:57 with chips up 3.5%. |
| Fri 10/16 | -1.10% | A calm night (S&P futures +0.16%), then worries about who pays for the AI build-out (CoreWeave and the "neoclouds"): down all day, the Nasdaq -2.1%. |
| Tue 10/20 | +0.32% | A small up leg late in the morning. |
| Thu 10/22 | -1.18% | Meta fell on "AI receipts", oil rose on Iran; chips -2.5%, money into bonds; two legs down. |
| Tue 10/27 | +0.57% | A small up day led by chips. Barely paid. |
| Fri 10/30 | -1.79% | Amazon's and Intel's results fed the AI-spending worry (Alphabet's worst day); a 1.1% gap down, then 1.4% more to 2:53. |
| Mon 11/2 | -0.47% | Up at the open as oil fell, then from 10:27 a chip sell-off (Oracle's $20 billion fundraising, Marvell's $115 billion deal, hedge funds unwinding AI): -1.6% to the close, chips -4.7%. |
| Thu 11/5 | -4.38% | The midterms: the Democrats' sweep raised fears of AI scrutiny, chips crashed in Asia overnight (Korea halted trading), Qualcomm and Arm disappointed. S&P futures held (money moved into the Dow); at the open the selling spread to everything: one leg down all day, chips -7.2%, small caps -4.6%. |
| Mon 11/9 | +2.35% | The rebound; chips +5.1% despite a probe of Nvidia's CEO. |
| Wed 11/11 | +1.31% | CoreWeave's outlook relit the AI trade; chips +3.9% to 1:47. |
| Mon 11/16 | -1.88% | Nvidia's leadership crisis, tighter chip rules, Asia's chip rout overnight; Warsh at noon on the risk of an AI bust; a slide all day. |

### What they had in common

- **One story.** The AI and chip trade drove 12 of the 14; chips moved about twice as far as SPY
  in the day's main leg. But the same story led the headlines on most of the ordinary days too.
- **One way, all day.** On 9 of them the main leg covered 80-98% of the day's range and lasted 4 to
  6.5 hours, and most began within the first half hour. The ordinary days with as wide a range
  went back and forth (11/6: eight legs) or had moved before the open (11/4: +1.15% overnight on
  the midterms, then flat; the straddle lost $298).
- **The night didn't tell.** The biggest days had some of the quietest nights for S&P futures
  (11/5 -0.18%, 10/16 +0.16%, 10/5 -0.01%). The medians of the mornings differ a little (Nasdaq
  futures overnight 0.88% against 0.54%, VIX's change 3.9% against 2.9%), which is nothing at 14
  days against 22.
- **The same morning, both ways.** Today's morning (futures -0.6%, the Nasdaq's -1.3%, VIX up 5.5%,
  bearish news) was nearest 11/10 and 11/12, two days that went nowhere. 11/5's was nearest
  10/13, a flat day.
- **A big day doesn't follow a big day.** After one, the next paid 3 times in 13 (23%), against 14
  in 36 (39%) for any day: the options price the last move in, as surprise_days.py found over the
  years (`E_surprise_1d`).
- **By 10:30 they'd moved more**: half a usual day's range from the open against 0.28, with much
  overlap (11/13 had moved -1.1 by 10:30 and went nowhere; 10/9 and 11/11 hadn't moved at all).

### Against the years

Each of these was already a fact in surprise_days.py, tested on every day since 2016 and found no
better than luck: Nasdaq against S&P since the close before (`B_QQQ_since_close`), chips leading
(`B_SMH_move`), a busy first hour (`C_range_so_far`, `C_move_so_far`), the night's news
(family D), VIX's change (`E_vix_change_1d`). The case files show why: each big day had a reason,
but the reason only shows afterwards. On the morning, the same story and the same readings came
just as often before days that went nowhere.

### Looking 24/7

The headlines are already collected around the clock (every hour of the night has them), and
tastytrade gives the futures' history any time, so the nights above were read in full. They told
nothing the morning didn't. A watcher through the night would add alerts, not foresight; what's
worth adding is keeping each night's futures, since a night not kept is gone.

### Built: keeping the nights, and an overnight watch (2026-11-17)

The owner chose both. Neither trades or changes a trade (`src/spy0dte/night_watch.py`):

- **Keeping.** Each evening the run keeps the one-minute candles of eight futures (S&P 500, Nasdaq,
  Russell 2000, Dow, the 10-year Treasury, oil, gold, VIX; each its most traded month) in
  `data/futures/DAY.csv`, from the 4 PM before the day to its own 4 PM. tastytrade keeps only the
  last 8,000 minutes, about five and a half days. The first keeping had 11/12, 11/13 and 11/16 whole;
  the 30-minute candles above go back to 9/24 for S&P and Nasdaq futures. The same night the owner asked for
  "as much data from around the world and in the US as possible", so it keeps 30: also the 2-, 5-
  and 30-year Treasuries and the ultra bond, the yen, euro, pound, Australian and Canadian dollars,
  franc and peso, silver, copper and platinum, natural gas, gasoline and heating oil, bitcoin and
  ether, corn, soybeans and wheat (every one tastytrade gives candles for that bears on SPY's day;
  it doesn't offer Japan's Nikkei). 11/11 to 11/16 have all 30.
- **Watching.** The backup recorder looks every 5 minutes from 4:05 PM to 9:10 AM while futures trade,
  and tells the owner's phone when S&P futures are 1% from the last 4 PM close (then 2%, 3%...),
  Nasdaq futures 2% (then 3%, 4%...), or S&P futures move 0.75% within half an hour, each once a
  night, with the market headlines first seen in the hour before. The levels come from the 37
  recorded nights' own range: S&P futures reached 1% on about 1 night in 7, Nasdaq futures 2% on
  about 1 in 12, and S&P futures' biggest half hour passed 0.75% on about 1 in 10. A headline alone
  is never an alert: the futures say whether it moved the market.

