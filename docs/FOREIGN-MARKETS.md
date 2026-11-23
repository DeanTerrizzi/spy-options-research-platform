# Markets abroad and the days that pay

The owner, 2026-11-17: "let's look into foreign markets too and see if we can find something that
helps us spot big days as well."

This is the plan, written and committed before any of it was tested. The research is
`src/spy0dte/foreign_markets.py`. It only measures: nothing here trades.

## What it asks

docs/SURPRISE-DAYS.md asked whether a day SPY runs further than its options priced could be told
by 9:45 from seven families of facts, and found nothing beyond luck. None of those families looked
abroad. (docs/DAY-TYPES.md did, for how big a day is: four funds' moves before the open, AUC 0.55,
which the options already priced.) The case files (docs/BIG-MOVE-DAYS.md) found Asia's chip sell-offs
on the nights before 11/5 and 11/16. So this asks one question: **by 9:45, does what markets abroad
did tell which days the same-day straddle will pay, beyond what SPY's options already priced?**

## The targets

surprise_days.py's own, at 9:45, unchanged: `pays` (the at-the-money straddle bought at 9:46 at the
ask is worth more at 3:45's bid, after fees) and `runs` (SPY's net move from 9:45 to 3:45 beats the
straddle's midpoint), from data/research/surprise-days/days.json, with their VIX-priced versions
(`pays_vix`, `runs_vix`) as the agreement the screen asks for.

## The facts (family W), each known by 9:45, fixed before any was looked at

Every one is used only from when it was known.

- **Country funds** (US-listed, so their prices are SPY's own clock; Alpaca's minutes, 3:55 PM the
  trading day before to 9:45, `FUNDS`): Asia: EWJ (Japan), EWT (Taiwan), EWY (Korea), FXI (China),
  EWH (Hong Kong), INDA (India), EWA (Australia); Europe: EWG (Germany), EWU (UK), EZU (the euro
  area); broad: EEM (emerging markets), EFA (the developed world outside North America). By 9:45
  each has traded on Asia's whole session and Europe's morning. For each: its move from the close
  before to its last trade before 9:45, signed (`W_<fund>_move`), and its size against its usual
  (`W_<fund>_size`: the move's size over the mean size of its close-to-close moves on the 20
  trading days before). 24 facts.
- **Together** (from those): the mean size of the Asia funds (`W_asia_size`), of the Europe funds
  (`W_europe_size`), of all 12 (`W_world_size`), the largest (`W_world_max`), all 12's mean size
  less SPY's own (SPY's move from the close to 9:44 over its usual the same way:
  `W_world_over_spy`, abroad moved more than here), the mean signed move over usual
  (`W_world_signed`), and the share moving SPY's way since the close (`W_world_agree`). 7 facts.
- **Taiwan's index** (TAIEX, from the Taiwan Stock Exchange's own monthly files; it closes at 1:30
  PM Taipei, 12:30 or 1:30 AM in New York, so a day's session is over before New York's of the
  same date): its day's change (`W_taiex_move`), size against the 20 sessions before
  (`W_taiex_size`), range against usual (`W_taiex_range`), and opening gap against usual
  (`W_taiex_gap`). 4 facts. A day Taiwan didn't trade has none.
- **VSTOXX**, Europe's VIX (STOXX's free file; it closes at 11:30 AM New York, so only the close
  the day before): its level (`W_vstoxx`), against VIX's close the same day (`W_vstoxx_vix`), and its
  change over 1 and 5 days (`W_vstoxx_chg1`, `W_vstoxx_chg5`). 4 facts.
- **Cboe's gauges abroad** (Cboe's free files, the close the day before: VXEEM emerging markets,
  VXEFA the developed world, VXFXI China, VXEWZ Brazil): each against VIX (`W_<name>_vix`) and its
  1-day change (`W_<name>_chg1`). 8 facts.

47 facts. Europe's index itself and Japan's aren't here: STOXX's full Euro Stoxx 50 file needs a
login, Nikkei's file has moved, and Stooq and Yahoo forbid robots, so they aren't fetched any other way.

## How it's judged

As surprise_days.py judges, with its functions:

- **One fact at a time** (`screen`): each fact against each target, walk-forward (`walk_scores`: its
  rank among the training days before, its sign chosen on them, refit every 21 days). A finalist's
  AUC has its cautious end above 0.5 at the bar for every try so far (surprise_days' 1,788 and these
  98), both halves of the days above 0.5, and the VIX-priced target agreeing (AUC above 0.5).
- **Together** (`models`): family W alone and with the volatility regime (E, the family that came
  nearest), each linear and boosted (`model_walk`), 4 models, judged by `judge_forecast` and
  `_is_finalist` (the flagged fifth's straddle and strategies' money each above as many random days',
  one-sided 5%).

That's 94 screened (47 × 2) and 4 models: 98 tries, the bar at 1,886.

## The days

- **Exploring:** 2020-01-02 to 2024-12-31, as often as needed.
- **The check:** 2025-01-02 to 2026-09-25, once, finalists only, each frozen as the exploring years
  left it (a fact's sign and ranks from the days before each check day, as in the walk; a model
  fitted on the exploring years). The recorded days from 2026-09-28 on are left out: their case files
  were read with their foreign news. A finalist passes if, on the check days, its AUC's cautious end
  is above 0.5 at one-sided 5% over the number of finalists, both halves are above 0.5, and its
  flagged fifth's straddle beats as many random check days' (p under 5% over the number of
  finalists). `check` refuses to run twice.
- **Afterwards:** every fact is described on the check days too, apart, and a passing one is judged
  on days to come, once it has 40 flagged days.

## Also described (hindsight)

For each of the 36 recorded days (2026-09-28 to 11-16), the funds', Taiwan's and the gauges' readings
beside whether it paid, as docs/BIG-MOVE-DAYS.md did for the night.

## What it found (2026-11-17)

**No finalist on 2020-2024.** Of the 47 facts, the best told the paying days at AUC 0.54 to 0.56
(Europe's VIX's level and its week's change, the Taiwan fund's move by 9:45: a sell-off abroad leans
a little towards a paying day), none near the bar (cautious ends 0.43 to 0.47). The four models did
no better (AUC 0.52 to 0.54); on their flagged fifth the straddle lost $1 to $14 a day against $19
on any day, within luck (p 0.07 to 0.33).

**The check ran with none** (431 days, 2025-01-02 to 2026-09-25), and every fact was described
there: the same 0.53 to 0.57 (Cboe's Europe-Asia gauge against VIX 0.566, Taiwan's index's change
0.557). On the recorded days (hindsight, 36 days), Taiwan's day was twice its usual size before the
days that paid (median 2.0 against 0.9), Asia's funds a little bigger (0.93 against 0.73); with 14
days against 22, and the years' 0.55, that's the story of 11/5 and 11/16, not a rule.

**What it comes to:** what happened abroad by 9:45 doesn't tell the days that pay, beyond what SPY's
options already price, any better than what happened here. 2020 to 2026-09-25 are spent for these
facts: a rule built from them is judged on days to come.

