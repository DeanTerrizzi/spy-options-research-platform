# Thirty swing trades

The owner, 2026-11-14: "come up with maybe 30 new strategies that are swing trades (trades held
for days) that can possibly make money. Do extensive research", and then "actually do it now".

This is the plan, written and committed before any rule was tested on any day. The code is
`src/spy0dte/swing_ideas.py`. It only measures: nothing trades swing positions.

## Where the rules come from

Each is a published rule, written down here as its source (or the most common description of it)
gives it, before testing. None is tuned. Reddit blocks Claude's research tools, so the forum
favorites come from the books, papers and sites forum traders cite: Connors and Alvarez's two
books, Quantified Strategies' write-ups of them, academic papers on calendar and Fed effects, and
the classic trend-following rules.

The seven already on the Swing trades page (swing.py: rsi2-dip, breakout-20, turn-of-month,
fear-spike, double-7s, pre-holiday, opex-week) aren't repeated.

Every rule decides at the day's close from what's known by then, and trades at that close. A rule
holds one position at a time. "Above its 200-day" means SPY's close above its 200-day simple
average.

### Pullbacks in an uptrend (Connors and Alvarez)

From *Short Term Trading Strategies That Work* (2008) and *High Probability ETF Trading* (2009).
All of these trade only while SPY is above its 200-day.
1. **`three-day-high-low`:** three days in a row each with a lower high and a lower low, and a
   close under the 5-day average. Out at a close above the 5-day average.
2. **`rsi-25-75`:** RSI (4) under 25. Out when RSI (4) closes over 55.
3. **`r3`:** RSI (2) down three days in a row, the first of them from under 60, and today under 10.
   Out when RSI (2) closes over 70.
4. **`percent-b`:** Bollinger %b (20 days, 2 deviations) under 0.2 three closes in a row. Out
   when %b closes over 0.8.
5. **`multiple-days-down`:** down on at least 4 of the last 5 days, and a close under the 5-day
   average. Out at a close above it.
6. **`cumulative-rsi`:** the last two days' RSI (2) adding up to under 35. Out when RSI (2)
   closes over 65.
7. **`vix-stretch`:** VIX closing at least 5% over its 10-day average three days in a row. Out
   when SPY's RSI (2) closes over 65.
8. **`vix-rsi`:** VIX's RSI (2) over 90, VIX opening over the day before's close, and SPY's RSI (2)
   under 30. Out when SPY's RSI (2) closes over 65.
9. **`rsi2-short`** (the short side, below the 200-day): RSI (2) over 90 while SPY is under its
   200-day. Out at a close under the 5-day average.

### Other short-term reversals

10. **`ibs-rsi`** (Quantified Strategies' "classical mean reversion"): the day's close in the
    bottom quarter of its range (internal bar strength under 0.25) and RSI (21) under 45. Out at a
    close above the day before's.
11. **`down-three`:** three down closes in a row. Out at the first up close.
12. **`turnaround-tuesday`** (Quantified Strategies): Monday closing at least 1% under Friday.
    Out at Tuesday's close.
13. **`bad-week`** (the short-term reversal, Lehmann 1990 and Jegadeesh 1990): SPY's last five
    days' return in the worst fifth of the past year's five-day returns. Held five days.
14. **`bollinger-lower`** (Bollinger): a close under the lower band (20 days, 2 deviations). Out
    at a close above the 20-day average.

### Trends

15. **`golden-cross`:** the 50-day average above the 200-day. Out when it crosses back under.
16. **`faber-10-month`** (Faber 2007): at a month's last close, SPY above its 10-month average of
    month-end closes: held the next month.
17. **`tsmom-12`** (Moskowitz, Ooi and Pedersen 2012): at a month's last close, SPY's past
    12-month return: up, held long the next month; down, held short.
18. **`new-high`** (after George and Hwang 2004): a close at a new 252-day high. Held 20 days.
19. **`macd-trend`** (Appel): MACD (12, 26, 9) crossing over its signal line while above the
    200-day. Out when it crosses back under.
20. **`turtle-55`** (the Turtles' System 2, Faith 2007): a close over the last 55 days' closes buys,
    out at a close under the last 20 days'. A close under the last 55 days' sells short, out at a
    close over the last 20 days'.
21. **`dual-momentum`** (Antonacci 2014, with long Treasuries as the alternative): at a month's
    last close, SPY's 12-month return above zero and above TLT's: held the next month.
22. **`adx-trend`** (Wilder 1978): ADX (14) over 25 with +DI over −DI. Out when +DI falls under −DI.

### The calendar and the Fed

23. **`fomc-drift`** (Lucca and Moench 2015): bought at the close the day before a scheduled Fed
    decision, sold at the decision day's close.
24. **`fomc-cycle`** (Cieslak, Morse and Vissing-Jorgensen 2019): held through the even weeks of
    the Fed's cycle: trading days −1 to 3, 9 to 13, 19 to 23 and 29 to 33, counting the decision
    day as 0.
25. **`santa-claus`** (Hirsch, *Stock Trader's Almanac*): held from the close before December's
    last five trading days to the close of January's second.
26. **`halloween`** (Bouman and Jacobsen 2002): held from October's last close to April's last
    close.

### Volatility and sentiment

27. **`vix-contango`** (practitioners' term-structure rule): VIX under VIX3M at the close. Out once
    it isn't. No academic test of it for owning the market was found, only descriptions.
28. **`low-volatility`** (after Moreira and Muir 2017): at a month's last close, that month's
    realized volatility under the median of the past twelve months': held the next month.
29. **`put-call-high`** (Simon and Wiggins 2001, contrarian): the 10-day average of SPY options'
    put/call volume (every expiration, from ThetaData) in the top tenth of the past year. Held 20
    days.
30. **`vrp-high`** (Bollerslev, Tauchen and Zhou 2009): VIX squared less SPY's 20-day realized
    variance, in the top fifth of the past year. Held 21 days.

What's known going in: Lucca and Moench's drift and several others are reported to have weakened
after publication. The bad week's reversal was already measured here: set on 1990-2004, it held
on 2005-2015 (docs/MARKET-FACTORS.md), and it was described on 2023-2026. So its check days are
seen days, and that's said with its result.

## How each is traded

Two ways, each judged:
- **As an option:** a long buys the call at the strike nearest SPY's close, a short the put, in
  the first expiration at least 28 days out. Bought at the day's closing ask, sold at the closing
  bid (ThetaData's end-of-day quotes, every SPY option since 2020). An option with 7 days or
  fewer left is sold and the next one bought (a roll). tastytrade's fees on every contract.
- **In shares:** $10,000 of SPY at the close, a cent worse each way, with the SEC's and FINRA's
  fees on every sale.

One position at a time. A trade still open on a period's last day is closed there, so no trade
reaches into the next period.

## The days

- **Explore:** 2020-01-02 to 2022-12-30 (ThetaData's first three years).
- **Check:** 2023-01-03 to 2026-11-06 (its last day), once, for the rules that pass the explore.
  Refused once run.
- **Described:** every rule that needs only closes, on the S&P 500's closes since 1975 (VIX's
  since 1990). That's the decades, before costs, for context only.

## What's judged

Each rule and way (60 in all). It passes when all three hold:
1. **It beats chance:** each trade against the same trade (same way round, same way of trading,
   held as many days) entered on every day of the period. The cautious end of the average
   difference is above zero, allowing for the 60 (`reward_risk._judged`). SPY rises on most
   days, so any rule that buys looks good without this.
2. **It makes money:** its trades added up are positive in both halves.
3. **It has at least 20 trades** in the period.

A rule with fewer than 20 trades over three years can't pass. Most calendar and monthly rules
trade that rarely, so their decades are described instead.

**Described for each:** trades, how many won, the average trade, total, worst trade, days held,
and each year.

## The exploring years, 2020-2022 (2026-11-14)

2020-01-02 to 2022-12-30 (data/research/swing-ideas/explore.json), at the bar for 60.

**None passes, so nothing is checked.** Only 9 rules traded 20 times or more in the three years,
and none of those beat chance beyond luck. The rest trade too rarely to pass at all: 2 to 18
times in three years.

"Against chance, a trade" is each trade less the same trade on every day of the period, with the
range luck allows for the 60 tried. One contract (option) or $10,000 (shares), after costs.

| Rule | Trades | Days held | As an option | Against chance, a trade | In shares | Against chance, a trade |
|---|---|---|---|---|---|---|
| three-day-high-low | 15 | 2 | +$878 | +$60 (−$313 to +$432) | +$847 | +$48 (−$147 to +$243) |
| rsi-25-75 | 16 | 4.5 | +$1,286 | +$74 (−$305 to +$453) | +$1,538 | +$81 (−$81 to +$243) |
| r3 | 14 | 3 | +$1,399 | +$98 (−$319 to +$514) | +$1,182 | +$73 (−$142 to +$289) |
| percent-b | 6 | 16 | +$1,310 | +$152 (−$2,729 to +$3,032) | +$297 | −$15 (−$1,830 to +$1,800) |
| multiple-days-down | 18 | 2 | +$1,460 | +$82 (−$190 to +$354) | +$1,270 | +$62 (−$82 to +$206) |
| cumulative-rsi | 22 | 3 | +$1,811 | +$81 (−$204 to +$367) | +$1,558 | +$61 (−$79 to +$201) |
| vix-stretch | 24 | 2 | +$669 | +$27 (−$255 to +$309) | −$1,054 | −$54 (−$428 to +$320) |
| vix-rsi | 16 | 3 | +$592 | +$35 (−$282 to +$353) | +$441 | +$17 (−$208 to +$242) |
| rsi2-short | 15 | 4 | +$2,564 | +$207 (−$202 to +$617) | +$1,581 | +$120 (−$77 to +$316) |
| ibs-rsi | 39 | 1 | +$2,987 | +$81 (−$127 to +$289) | +$4,375 | +$107 (−$40 to +$254) |
| down-three | 41 | 2 | +$1,569 | +$43 (−$107 to +$193) | +$2,237 | +$49 (−$34 to +$133) |
| turnaround-tuesday | 21 | 1 | +$886 | +$50 (−$271 to +$371) | +$1,673 | +$77 (−$155 to +$309) |
| bad-week | 54 | 5 | −$416 | −$15 (−$305 to +$275) | +$112 | −$13 (−$207 to +$181) |
| bollinger-lower | 14 | 9.5 | +$496 | +$1 (−$600 to +$602) | +$769 | +$16 (−$552 to +$583) |
| golden-cross | 2 | 241.5 | +$1,355 | −$654 (−$152,330 to +$151,023) | +$1,318 | −$828 (−$520,584 to +$518,929) |
| faber-10-month | 4 | 20.5 | +$841 | −$477 (−$6,373 to +$5,418) | +$2,067 | −$241 (−$6,682 to +$6,201) |
| tsmom-12 | 4 | 105 | −$1,371 | −$458 (−$14,788 to +$13,871) | +$469 | −$392 (−$10,128 to +$9,344) |
| new-high | 13 | 20 | +$686 | −$13 (−$569 to +$543) | +$1,007 | +$10 (−$369 to +$388) |
| macd-trend | 24 | 9 | +$137 | −$21 (−$387 to +$345) | +$1,058 | +$11 (−$160 to +$182) |
| turtle-55 | 15 | 26 | +$2,840 | +$165 (−$1,136 to +$1,466) | +$1,150 | +$22 (−$456 to +$500) |
| dual-momentum | 3 | 43 | +$1,768 | −$75 (−$3,242 to +$3,092) | +$802 | −$488 (−$9,554 to +$8,577) |
| adx-trend | 14 | 12 | −$1,777 | −$158 (−$571 to +$255) | −$266 | −$56 (−$289 to +$177) |
| fomc-drift | 23 | 1 | +$1,565 | +$76 (−$140 to +$292) | +$916 | +$37 (−$77 to +$151) |
| fomc-cycle | 72 | 5 | −$2,939 | −$49 (−$233 to +$136) | −$338 | −$21 (−$126 to +$84) |
| santa-claus | 3 | 7 | +$282 | +$83 (−$1,481 to +$1,648) | +$292 | +$78 (−$609 to +$765) |
| halloween | 3 | 124 | −$616 | −$627 (−$47,253 to +$45,999) | +$1,652 | +$79 (−$27,129 to +$27,287) |
| vix-contango | 17 | 18 | +$766 | −$120 (−$956 to +$716) | +$2,061 | −$64 (−$613 to +$485) |
| low-volatility | 2 | 147 | +$2,805 | +$734 (−$386,510 to +$387,978) | +$2,846 | +$591 (−$183,105 to +$184,287) |
| put-call-high | 5 | 20 | −$537 | −$174 (−$3,120 to +$2,773) | +$602 | +$52 (−$1,103 to +$1,208) |
| vrp-high | 19 | 21 | +$946 | −$20 (−$686 to +$645) | +$760 | −$31 (−$642 to +$581) |

- **The pullback rules made money; the trend rules didn't.** Every one of Connors and Alvarez's
  eight long pullback rules made money as an option, and seven in shares. Together, as options,
  they made +$9,404 on 131 trades.
- **But that was all 2021.** As options, the eight together lost $1,058 in 2020 and $4,415 in
  2022, and made $14,877 in 2021, a year that rose steadily. In shares: −$2,472, +$9,272, −$723.
  None of them beat chance beyond luck on its own trades.
- **The trend rules lost to chance.** MACD, the Turtles, the ADX trend and new highs did no
  better than buying on any day.
- **The Fed's calendar:** the pre-announcement drift made money both ways (+$1,565 as options,
  23 trades), within luck. The even weeks of the Fed's cycle lost (−$2,939 as options, 72 trades).
- **The bad week's bounce lost here** (−$416 as options, 54 trades), after holding on 2005-2015.

## The decades, before costs (described)

The S&P 500's closes since 1975 (VIX's since 1990), every rule that needs only those, before any
cost (data/research/swing-ideas/decades.json). "A trade" is the average move in percent; "against
chance" the same, less the same hold on every day. Each decade's column is against chance.

**The 2020s column includes 2023 to 2026, the checking days.** The plan described the decades
whole, so those days are now seen in total for these rules (not by trade, and before costs). A
check of these rules on 2023-2026 would no longer be clean, so a verdict on them should come from
days to come.

| Rule | Trades | A trade | Against chance | 1980s | 1990s | 2000s | 2010s | 2020s |
|---|---|---|---|---|---|---|---|---|
| tsmom-12 | 49 | +10.29% | +3.46% | +1.91% | +9.30% | +18.23% | −3.81% | +11.88% |
| golden-cross | 26 | +17.82% | +2.18% | +6.62% | +8.95% | −0.69% | −4.69% | +8.67% |
| halloween | 52 | +6.78% | +1.90% | +3.32% | +6.56% | −3.90% | +1.98% | +2.25% |
| percent-b | 140 | +1.64% | +0.97% | +0.98% | +1.61% | +0.86% | +1.00% | +0.21% |
| faber-10-month | 39 | +11.03% | +0.76% | +3.53% | +4.75% | +1.59% | −2.28% | +1.77% |
| santa-claus | 51 | +0.92% | +0.63% | +1.06% | +0.36% | +1.32% | +0.01% | −0.00% |
| rsi-25-75 | 325 | +0.74% | +0.51% | +0.29% | +0.81% | +0.61% | +0.51% | +0.69% |
| bollinger-lower | 235 | +0.95% | +0.49% | −0.02% | +1.37% | −0.29% | +0.76% | +0.80% |
| rsi2-short | 162 | +0.28% | +0.47% | +0.14% | −0.52% | +1.41% | +0.39% | +0.52% |
| r3 | 279 | +0.60% | +0.41% | −0.09% | +0.99% | +0.62% | +0.28% | +0.60% |
| turnaround-tuesday | 267 | +0.43% | +0.39% | +0.28% | +0.61% | +0.46% | +0.59% | +0.52% |
| vix-rsi | 277 | +0.55% | +0.39% |  | +0.71% | +0.41% | +0.15% | +0.30% |
| cumulative-rsi | 435 | +0.47% | +0.31% | +0.16% | +0.61% | +0.49% | +0.05% | +0.41% |
| vrp-high | 225 | +1.15% | +0.29% |  | +0.95% | −0.51% | +0.41% | +0.33% |
| vix-stretch | 224 | +0.38% | +0.25% |  | +0.50% | +0.41% | +0.10% | +0.05% |
| multiple-days-down | 418 | +0.35% | +0.22% | +0.12% | +0.43% | +0.24% | +0.04% | +0.58% |
| low-volatility | 106 | +2.68% | +0.17% | +0.18% | −0.18% | −1.08% | +0.11% | +4.26% |
| down-three | 729 | +0.21% | +0.14% | −0.16% | +0.16% | +0.44% | +0.10% | +0.57% |
| bad-week | 799 | +0.33% | +0.12% | +0.34% | +0.52% | −0.25% | +0.10% | +0.14% |
| macd-trend | 392 | +0.35% | −0.10% | +0.32% | −0.55% | −0.04% | −0.01% | −0.13% |
| new-high | 211 | +0.58% | −0.24% | +0.08% | −0.29% | −1.16% | +0.02% | +0.12% |
| turtle-55 | 255 | +0.04% | −0.52% | −0.22% | −0.49% | −0.92% | −1.13% | +0.42% |

- **The pullback rules beat chance in nearly every decade since the 1980s:** %b by about 1% a
  trade (140 trades), RSI 25/75 by 0.5% (325), R3 by 0.4% (279), cumulative RSI by 0.3% (435).
  That's the short-term reversal the research has known for decades, and it's the strongest
  thing here.
- **The trend rules lost to chance:** MACD (−0.10%), new highs (−0.24%), the Turtles (−0.52%).
  On the index, buying breakouts did worse than buying any day.
- **The calendar's best:** Santa Claus beat chance in every decade until the 2010s, then about
  nothing. Halloween averaged +1.9% a hold over chance, but lost in the 2000s.

## What it means (2026-11-14)

- **No rule passes.** Held for days, these rules trade a few times a year, so three years can't
  tell them from luck at a bar for 60.
- **One family stands out: buying pullbacks in an uptrend** (Connors and Alvarez). It beat chance
  on the index in nearly every decade since the 1980s. On 2020-2022, at real option prices, it
  made money, but only in 2021.
- **Trend rules and most calendar rules don't** beat simply owning SPY.
- **A fair verdict on the pullbacks needs new days.** The checking days' total is seen (above).
  The swing desk's forward record (swing.py, the recorded month-out options' 3:55 PM prices) is
  where they'd be judged, from the day they're added, if the owner wants that. From 2026-11-23
  the shares desk (docs/SHARES-DESK.md) keeps five of them (the ones ahead of chance in every
  decade from the 1980s) and the bad week, in SPY's shares, judged once on the days to come.
