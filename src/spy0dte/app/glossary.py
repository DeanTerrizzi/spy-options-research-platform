"""The glossary: every term the app uses, in plain words, as this bot means it.

Each entry is (id, term, group, text, other names). The app's Glossary page lists them by
group and searches them; a label in the page marked `data-term="id"` shows the entry when
hovered and opens the glossary there when clicked. Definitions say how *this* bot does a
thing (its fills, its limits, its grades) where that's more useful than the textbook's.
Keep them short, and change one here when the thing it describes changes.
"""

from __future__ import annotations

GROUPS = (
    "Options",
    "Prices and costs",
    "Trades and risk",
    "Results",
    "Testing honestly",
    "The market",
    "Indicators",
    "Machine learning",
    "The machinery",
)

_TERMS: tuple[tuple[str, str, str, str, tuple[str, ...]], ...] = (
    # --- Options ---
    (
        "option",
        "Option",
        "Options",
        "A contract giving the right to buy or sell 100 shares at a set price until it expires. "
        "The bot buys and sells options on SPY rather than SPY itself.",
        (),
    ),
    (
        "call",
        "Call",
        "Options",
        "An option that gains when the price rises: the right to buy at the strike. The bot "
        "buys calls when a strategy expects SPY to go up.",
        (),
    ),
    (
        "put",
        "Put",
        "Options",
        "An option that gains when the price falls: the right to sell at the strike. The bot "
        "buys puts when a strategy expects SPY to go down.",
        (),
    ),
    (
        "strike",
        "Strike",
        "Options",
        "The price an option gives the right to buy or sell at. A $650 call pays off above $650.",
        (),
    ),
    (
        "premium",
        "Premium",
        "Options",
        "An option's price, quoted per share. One contract covers 100 shares, so a premium of "
        "$1.20 costs $120.",
        ("option price",),
    ),
    (
        "contract",
        "Contract",
        "Options",
        "One option, covering 100 shares. Each of the bot's trades is one contract (a spread is "
        "one of each of its options).",
        (),
    ),
    (
        "zero-dte",
        "0DTE",
        "Options",
        "Zero days to expiration: options that expire today. They're cheap and move fast, and "
        "they lose what's left of their time value by the close.",
        ("zero DTE", "same-day"),
    ),
    (
        "at-the-money",
        "At the money",
        "Options",
        "An option whose strike is about where SPY is trading now. In the money: the strike is "
        "already on the winning side; out of the money: it isn't yet.",
        ("in the money", "out of the money", "ATM"),
    ),
    (
        "expire",
        "Expiring",
        "Options",
        "At the close a 0DTE option is settled for what it's worth then: the gap between SPY and "
        "its strike if it's in the money, nothing otherwise. The bot closes its positions before "
        "that; one still held is settled this way.",
        ("expiration", "intrinsic value"),
    ),
    (
        "month-out",
        "Month-out option",
        "Options",
        "An option expiring about a month away. The swing desk buys the expiry nearest 30 days, "
        "at least 21 days out, at the strike nearest SPY. It costs far more than a 0DTE option "
        "but loses value to time slowly, so it can be held for days; the desk sells one still "
        "held a week before it expires.",
        ("monthly option",),
    ),
    (
        "credit-spread",
        "Credit spread",
        "Options",
        "Selling one option and buying another further out to cap the loss, taking in money "
        "(the credit) up front. It keeps the credit if SPY stays on the right side, and the "
        "bought option limits what it can lose.",
        ("spread trade", "spreads"),
    ),
    (
        "iron-condor",
        "Iron condor and iron butterfly",
        "Options",
        "Two credit spreads at once, one above and one below the price: a bet that SPY stays "
        "in between. A butterfly sells at the money and collects more; a condor sells further "
        "out and collects less, more often.",
        ("condor", "butterfly"),
    ),
    (
        "straddle",
        "Straddle",
        "Options",
        "A call and a put at the same strike. What an at-the-money straddle costs is what the "
        "market expects SPY to move, up or down, by the close.",
        (),
    ),
    (
        "greeks",
        "Delta, theta, and the other Greeks",
        "Options",
        "How an option's price responds: delta, to a $1 move in SPY (0.5 means 50 cents); theta, "
        "to time passing; gamma, how fast delta itself changes; vega, to a change in implied "
        "volatility.",
        ("delta", "theta", "gamma", "vega"),
    ),
    (
        "greek-split",
        "By the Greeks",
        "Prices and costs",
        "Each paper trade's result at the midpoint, split minute by minute: what SPY's move its "
        "way made at the option's delta, what the option's curve added (gamma), what time took "
        "(theta), and what changes in implied volatility did (vega). With the spread and fees "
        "they account for every dollar.",
        ("P&L by Greek", "Greek split"),
    ),
    (
        "implied-volatility",
        "Implied volatility",
        "Options",
        "How much movement option prices are charging for, as a yearly percentage. High means "
        "options are expensive because a big move is expected.",
        ("IV",),
    ),
    (
        "open-interest",
        "Open interest and volume",
        "Options",
        "Open interest: how many contracts of an option exist, unsettled. Volume: how many "
        "changed hands today.",
        ("volume", "OI"),
    ),
    # --- Prices and costs ---
    (
        "bid-ask",
        "Bid and ask",
        "Prices and costs",
        "The bid is the best price someone will pay right now; the ask, the best price someone "
        "will sell at. You sell at the bid and buy at the ask.",
        ("quote",),
    ),
    (
        "spread",
        "The spread",
        "Prices and costs",
        "The gap between the bid and the ask. Buying at the ask and selling at the bid loses "
        "the gap each round trip: about $1 a trade on the options the bot buys.",
        ("bid-ask spread",),
    ),
    (
        "midpoint",
        "Midpoint",
        "Prices and costs",
        'Halfway between the bid and the ask. What a trade made "at the midpoint" is the idea '
        "itself, before the spread and fees.",
        ("mid",),
    ),
    (
        "fill",
        "Fill",
        "Prices and costs",
        "An order being carried out, and the price it got. The bot's simulated fills are "
        "pessimistic on purpose: it buys at the ask, sells at the bid, a quarter second late.",
        (),
    ),
    (
        "fees",
        "Fees",
        "Prices and costs",
        "What the broker and the exchanges charge per contract. At tastytrade's rates, about "
        "$1.24 for buying and later selling one option.",
        ("commission",),
    ),
    (
        "costs",
        "Costs",
        "Prices and costs",
        "The spread plus the fees: what trading takes whatever the idea was worth, a little over "
        "$2 a trade. They weigh most on trades that move least.",
        (),
    ),
    # --- Trades and risk ---
    (
        "paper-trading",
        "Paper trading",
        "Trades and risk",
        "Trading with pretend money against real, live prices. Everything the bot does is paper "
        "trading: no code here sends a real order.",
        ("paper",),
    ),
    (
        "scalp",
        "Scalp",
        "Trades and risk",
        "A trade held for minutes, after a small move. Most of the bot's strategies were built "
        "as scalps; from November 9, 2026 every one trades as a day trade instead.",
        (),
    ),
    (
        "day-trade",
        "Day trade",
        "Trades and risk",
        "A trade held for up to hours, closed before the day ends. From November 9, 2026 every "
        "strategy trades this way but the credit spreads and vwap-pullback (the baseline): it "
        "ends at its stop, its reward : risk target, or the 3:45 PM close, never on a clock.",
        (),
    ),
    (
        "swing-trade",
        "Swing trade",
        "Trades and risk",
        "A trade held for days rather than minutes or hours. The bot doesn't trade them: its "
        "swing rules decide at 3:55 PM, are tested on SPY's years of history, and are kept on "
        "paper by the swing desk.",
        ("swing",),
    ),
    ("target", "Target", "Trades and risk", "The price at which a strategy takes its profit.", ()),
    (
        "stop",
        "Stop",
        "Trades and risk",
        "The price at which a strategy gives up on a trade and takes the loss.",
        ("stop loss",),
    ),
    (
        "trailing-stop",
        "Trailing stop",
        "Trades and risk",
        "A stop that follows the price as a trade goes well, so some of the gain is kept if it "
        "turns back. Until November 6 most day trades trailed 1.5R behind SPY's best price; "
        "from November 9 none does: each exits on its reward : risk, held to the close.",
        (),
    ),
    (
        "chosen-exits",
        "Exits chosen from its past",
        "Trades and risk",
        "Every 21 trading days the evening run picks for each strategy the exit that did best "
        "on all its past days of minutes. From November 9 it picks a reward : risk (1:1, 1.5:1, "
        "2:1, 3:1 or no target) held to the close; 2:1 for strategies it can't test.",
        ("adaptive exits", "re-chosen exits"),
    ),
    (
        "r",
        "R",
        "Trades and risk",
        "A trade's risk as a unit: the distance from its entry to its stop. A target of 2R is "
        "twice as far away as the stop.",
        ("risk unit", "risk/reward"),
    ),
    (
        "reward-risk",
        "Reward : risk",
        "Trades and risk",
        "How far a trade's target is against its stop: at 2:1 the target is twice the stop's "
        "distance away. A bigger one wins less often and more when it does. From November 9 each "
        "strategy trades the ratio (1:1 to 3:1, or none) that did best on its own past, held to "
        "the close; 2:1 where its past can't choose one.",
        ("risk to reward", "R:R", "reward to risk"),
    ),
    (
        "position",
        "Position",
        "Trades and risk",
        "What's held right now. Flat means holding nothing.",
        ("flat",),
    ),
    (
        "risk-budget",
        "Risk budget",
        "Trades and risk",
        "The Calculator's most to risk on one trade, as a share of the account. A contract risks "
        "what it ties up: an option's cost, a credit spread's width. A trade gets the contracts "
        "that fit; one where even one is over is skipped, not forced in.",
        (),
    ),
    (
        "flatten",
        "Closing out before the close",
        "Trades and risk",
        "The bot opens no new trade in the last 30 minutes and closes everything 15 minutes "
        "before the market does (3:30 and 3:45 PM on a normal day).",
        ("flatten",),
    ),
    (
        "daily-loss-limit",
        "Daily loss limit",
        "Trades and risk",
        "The bot's own brake: once an account is down $200 on the day (after fees, counting "
        "what it still holds), it stops opening trades until tomorrow.",
        (),
    ),
    (
        "one-account",
        "One account",
        "Trades and risk",
        "Every strategy paper trades in an account of its own, which adds up to more than one "
        'real account could do. "One account" replays them through a single account: each '
        "option bought once, a limit on positions held at once, the daily loss limit.",
        (),
    ),
    # --- Results ---
    (
        "pnl",
        "P&L",
        "Results",
        "Profit and loss: what was made or lost. Net means after fees. In the app, blue is up "
        "and red is down, and the sign is always shown.",
        ("profit and loss", "net"),
    ),
    (
        "win-rate",
        "Win rate",
        "Results",
        "The share of trades that made money. On its own it says little: winning often with "
        "small wins and rare big losses still loses.",
        (),
    ),
    (
        "profit-factor",
        "Profit factor",
        "Results",
        "Dollars won for every dollar lost. Above 1 makes money; 0.77 means 77 cents came in "
        "for each dollar that went out.",
        (),
    ),
    (
        "drawdown",
        "Drawdown",
        "Results",
        "The biggest drop from a high point in the running total. It's what a bad stretch "
        "would have felt like.",
        ("worst drawdown",),
    ),
    (
        "equity-curve",
        "Equity curve",
        "Results",
        "The running total after each trade, as a line. Small squares mark the days that began "
        "with changed trading code.",
        (),
    ),
    (
        "sharpe",
        "Sharpe ratio",
        "Results",
        "The average day's result divided by how much the days vary, scaled to a year. Above 1 "
        "is good, but over a handful of days it means next to nothing.",
        (),
    ),
    (
        "green-day",
        "Green day",
        "Results",
        "A day that ended with a profit after fees.",
        ("red day",),
    ),
    # --- Testing honestly ---
    (
        "backtest",
        "Backtest",
        "Testing honestly",
        "Replaying a strategy over recorded days to see what it would have done. The bot's "
        "backtests use the same code and the same pessimistic fills as its live paper trading.",
        (),
    ),
    (
        "scoreboard",
        "Scoreboard",
        "Testing honestly",
        "Every strategy's backtested result on every recorded day, worked out each night.",
        (),
    ),
    (
        "picks",
        "Picks",
        "Testing honestly",
        "The strategies chosen for the next day. Automatic picks are the few that did best over "
        'the last days; "every strategy" trades them all, each in its own paper account.',
        ("picker",),
    ),
    (
        "walk-forward",
        "Walk-forward",
        "Testing honestly",
        "Deciding from earlier days only, then seeing how the decision did on the next day, and "
        "repeating that day after day. It's the only honest way to test a rule for choosing.",
        ("out of sample",),
    ),
    (
        "luck",
        "Luck, and how many things were tried",
        "Testing honestly",
        "Try a hundred strategies and a few will look good by chance alone. So a result is "
        "judged against how many were tried: the more tries, the higher the bar. (Statisticians "
        "call this a Bonferroni correction.)",
        ("overfitting", "Bonferroni", "data mining"),
    ),
    (
        "times-of-day",
        "Times of day",
        "Testing honestly",
        "Every entry the minute history replays since 2023, by the half hour it went in, priced "
        "as the same-day option (each hour's time decay counts), after costs. Each trade is set "
        "against the other trades of its day, judged by day, the bar raised for every half hour "
        "compared. It changes no trade.",
        ("best time to trade", "hours"),
    ),
    (
        "hindsight",
        "Hindsight",
        "Testing honestly",
        "Judging a choice on the same days it was made from. Choosing the strategies that made the "
        "most last year, then looking at last year, always looks good; what counts is how they did "
        "on the days after the choice.",
        ("choosing in hindsight",),
    ),
    (
        "real-prices",
        "Real option prices over the years",
        "Testing honestly",
        "Every day since 2023 replayed through the bot's own engine and fees, at the real bid "
        "and ask of each same-day option by the minute (ThetaData's, checked against the bot's "
        "recordings). Strategies keep their own exits; buyers are also tried with tighter and "
        "breakeven stops. It changes no trade.",
        ("ThetaData", "real prices", "historical options"),
    ),
    (
        "range",
        "The range, and its cautious end",
        "Testing honestly",
        "An average seen over a few days isn't the true average: it could be some way either "
        "side. The range is how far, given how much the days vary and how few there are. The "
        "cautious end is the low side of it; the optimistic end, the high side.",
        ("confidence interval", "cautious end", "optimistic end"),
    ),
    (
        "report-card",
        "Report card",
        "Testing honestly",
        "Each strategy's grade, from its results day by day rather than trade by trade (trades on "
        "one day rise and fall together).",
        ("grade",),
    ),
    (
        "promising",
        "Promising",
        "Testing honestly",
        "A grade: even the cautious end of the strategy's average day is a gain, after allowing "
        "for how many strategies are graded. Rare, and meant to be.",
        (),
    ),
    (
        "unclear",
        "Unclear",
        "Testing honestly",
        "A grade: the strategy's true average day could be a gain or a loss. Not enough yet to "
        "tell skill from luck.",
        (),
    ),
    (
        "losing",
        "Losing",
        "Testing honestly",
        "A grade: even the optimistic end of the strategy's average day is a loss.",
        (),
    ),
    (
        "too-early",
        "Too early",
        "Testing honestly",
        "A grade: fewer than 20 trades over 8 days so far, so no verdict yet.",
        (),
    ),
    (
        "reconcile",
        "Live against the backtest",
        "Testing honestly",
        "Each night the day's live paper trades are matched with the backtest of the same day. "
        "They should nearly agree; a strategy doing worse live than in its backtest is flagged "
        "as drifting.",
        ("drifting", "reconcile"),
    ),
    (
        "conditions",
        "Conditions",
        "Testing honestly",
        "Every backtested trade grouped by a fact known when it was entered (the time, the "
        "trend, the VIX), to see when trades have worked, each group judged strictly against "
        "luck.",
        (),
    ),
    (
        "exit-lab",
        "Exit lab",
        "Testing honestly",
        "Each entry replayed against hundreds of other exits (targets, stops, holding times), "
        "to see whether a different way out would have done better. For exploring; findings are "
        "confirmed with full backtests.",
        (),
    ),
    (
        "candle-test",
        "Candle test",
        "Testing honestly",
        "Strategies replayed over years of SPY's minute candles, long before the bot started "
        "recording. It's an estimate: it can rule an idea out, but it can't prove a profit.",
        ("minute history", "candles column"),
    ),
    (
        "against-chance",
        "Against chance",
        "Testing honestly",
        "What a rule adds to holding as long without it: each swing trade's move set against the "
        "average of every hold of the same length, the same way. SPY rose most years, so any rule "
        "that buys looks good just by holding; only what it adds counts.",
        ("chance",),
    ),
    (
        "swing-desk",
        "Swing desk",
        "Testing honestly",
        "The swing rules kept on paper from the session after each was taken on: every trade is "
        "booked at the recorded 3:55 PM prices of the month-out option nearest SPY, bought at "
        "the ask and sold at the bid, less $1.24 of fees. No backtest can flatter it, and it "
        "builds slowly.",
        ("forward record",),
    ),
    (
        "shares-desk",
        "Shares desk",
        "Testing honestly",
        "Nine published rules that buy SPY after a fall, kept on paper from 11/23/2026 with "
        "$10,000 of SPY's shares each, bought a cent above the 3:55 PM price and sold a cent "
        "below, less the fees on the sale. Judged once, at its 100th trade or on 11/22/2028, "
        "against the same money held as long.",
        ("pullback rules", "dip rules"),
    ),
    (
        "wider-desk",
        "Wider desk",
        "Testing honestly",
        "The shares desk's nine dip rules and the swing desk's calendar and trend rules, kept on "
        "paper from 12/23/2026 in $10,000 of shares each of SPY, QQQ, IWM and DIA. The dips and "
        "the calendar rules are each judged once, at 120 bets or on 12/20/2030.",
        ("wider shares desk",),
    ),
    (
        "month-end",
        "Treasuries at the month's end",
        "Testing honestly",
        "A paper record from 12/28/2026: $10,000 of IEF, a fund of 7- to 10-year Treasuries, "
        "bought three trading days before a month's last and sold on the last, less what "
        "Treasury bills would have earned. The rule's authors put it down to bond funds buying "
        "then. Judged once, at its 60th month.",
        ("IEF", "Treasuries", "month-end rule"),
    ),
    (
        "switching-account",
        "Switching account",
        "Testing honestly",
        "A paper account from 1/4/2027 that switches each month to the ten strategies that made "
        "the most over the last 120 trading days. One version opens nothing after the 9:45 flag on "
        "days it calls quiet, the other trades every day. Each is judged once against ten "
        "average ones, at the 500th day.",
        ("switching", "recent winners", "adaptive"),
    ),
    (
        "drag",
        "Drag",
        "Testing honestly",
        "How much the candle test's estimate overstates a trade, measured on the days that have "
        "both the estimate and the real recording. It's taken off every estimate.",
        (),
    ),
    (
        "look-alikes",
        "Look-alikes",
        "Testing honestly",
        "Strategies that end up in the same trades: the same way round, held at the same time. "
        "A group of them is one idea under several names.",
        ("overlap", "separate ideas"),
    ),
    (
        "trading-code",
        "Trading code",
        "Testing honestly",
        "The code that decides trades, as against analysis and the app. Results before and after "
        "it changes aren't one run, so each day is stamped with a fingerprint of it.",
        ("fingerprint", "code version"),
    ),
    (
        "run",
        "Run",
        "Testing honestly",
        "The days traded under one trading code, from one change to it until the next. "
        'Performance\'s "This run" counts only the run now on: the days before it were '
        "traded by different rules.",
        ("this run",),
    ),
    (
        "freeze",
        "Freeze",
        "Testing honestly",
        "A stretch in which the code that decides trades isn't changed, so the days recorded "
        "can be compared with each other. While one is on, a change to that code fails the "
        "bot's tests.",
        ("code freeze",),
    ),
    (
        "ready-bar",
        "The bar for real money",
        "Testing honestly",
        "What must be true before the bot trades real money, fixed before the results came in "
        "so a lucky run can't move it. Every line of it has to hold.",
        ("ready for real money",),
    ),
    # --- The market ---
    (
        "spy",
        "SPY",
        "The market",
        "A fund that tracks the S&P 500, the 500 largest US companies. Its options are among "
        "the most traded anywhere.",
        ("S&P 500",),
    ),
    (
        "vix",
        "VIX and VIX1D",
        "The market",
        "Cboe's measures of how much movement option prices expect: the VIX over the next "
        "month, VIX1D over the next day. Higher means a bigger move is priced in.",
        ("VIX1D", "VIX9D", "volatility index"),
    ),
    (
        "big-day-flag",
        "The 9:45 big-day flag",
        "The market",
        "Made about 9:47 AM: whether the rest of the day is likely big (top 30% of recent days) "
        "or quiet, from recent ranges, the VIX family, the options' prices and SPY's first 15 "
        "minutes. It tells big days well, but the options already price them, so it's "
        "information, not a reason to buy.",
        ("big-day flag", "big day"),
    ),
    (
        "own-news",
        "News of its own",
        "The market",
        "On the Scanner, a story on Alpaca's news feed (Benzinga's) tagged with one stock and no "
        "other: its earnings, an analyst's rating, a drug trial, a deal, a share offering. A story "
        "about several companies isn't any one's own news. The day's news starts at the close the "
        "session before.",
        ("own news", "stock news", "scanner"),
    ),
    (
        "jolt",
        "Jolt",
        "The market",
        "On the Scanner, a stock that has moved at least a quarter of its usual day's range (its "
        "14-day ATR) since its news came out in the session, or half of it from the close before "
        "for news before the open. These are the moves the stock-news research tests trading on.",
        ("jolts",),
    ),
    (
        "day-kinds",
        "Big days and ordinary days",
        "Results",
        "On the Big & ordinary days page, a big day is one of the biggest fifth of trading days "
        "since 2023 by SPY's high-to-low range against its open; the rest are ordinary. Each "
        "strategy is sorted by whether its trades made money on each kind, at real option prices "
        "after fees. A day's kind is known only after the close.",
        ("ordinary day", "ordinary days"),
    ),
    (
        "day-forecast",
        "The day's odds",
        "The market",
        "A forecast made about 9:12 AM each trading morning of the chances the day is quiet, "
        "choppy or a trend day, and how big it may be, from recent days, the VIX family, the "
        "news, economic releases, the pre-market and markets abroad. Information only.",
        ("day-type forecast", "day odds"),
    ),
    (
        "event-odds",
        "Event odds",
        "The market",
        "When an economic release prints or news jolts SPY in the session, the bot finds the "
        "closest past events like it since 2020 and shows what SPY did the hour after. On past "
        "events their lean was a coin flip: they tell how far, not which way. Information only.",
        ("event card", "event cards"),
    ),
    (
        "day-quiet",
        "Quiet day",
        "The market",
        "A day whose high-to-low range is smaller than the average of the 14 days before. Most "
        "strategies lose on them; the day's odds can often tell one in advance.",
        (),
    ),
    (
        "trend-day",
        "Trend day",
        "The market",
        "A day that opens in one quarter of its high-to-low range and closes in the opposite "
        "quarter, with at least the usual range: it went one way all day. About 1 day in 6.",
        (),
    ),
    (
        "day-choppy",
        "Choppy day",
        "The market",
        "A day with at least the usual range that isn't a trend day: SPY moved a lot but ended "
        "near the middle of its range.",
        (),
    ),
    (
        "expected-move",
        "Expected move",
        "The market",
        "How far options are pricing SPY to travel today, up or down. Before the open it comes "
        "from VIX1D; from 9:45 AM, from what the at-the-money straddle costs.",
        (),
    ),
    (
        "session",
        "The open, the close, and pre-market",
        "The market",
        "The market's regular hours are 9:30 AM to 4:00 PM New York time. Pre-market is the "
        "thin trading before the open. On a few days a year it closes early, at 1 PM.",
        ("pre-market", "half day", "after hours"),
    ),
    (
        "news-pause",
        "News pause",
        "The market",
        "Around a major scheduled release (jobs, inflation, a Fed decision) prices can jump "
        "either way, so the bot closes what it holds and opens nothing from 5 minutes before to "
        "10 minutes after. Pauses under 30 minutes apart are one: on a Fed day nothing opens "
        "from 1:55 to 2:40.",
        ("economic calendar", "high-impact news"),
    ),
    (
        "mood",
        "Headline mood",
        "The market",
        "A rough score of whether the news headlines read as good or bad for the market, from a "
        "list of finance words. Crude on purpose.",
        ("sentiment",),
    ),
    (
        "briefing",
        "Briefing",
        "The market",
        "The picture before the open: how futures and SPY traded overnight, where the VIX is, "
        "and the headlines.",
        ("overnight",),
    ),
    (
        "pivot",
        "Pivot levels",
        "The market",
        "Prices worked out from yesterday's high, low and close that traders watch as possible "
        "turning points: the pivot, and R1 and S1 above and below it.",
        ("R1", "S1", "pivots"),
    ),
    (
        "dealer-gamma",
        "Dealer gamma",
        "The market",
        "An estimate of how the firms on the other side of option trades must hedge as SPY "
        "moves. Strikes with the most of it tend to hold the price (walls); beyond them moves "
        "can speed up.",
        ("gamma walls",),
    ),
    (
        "order-flow",
        "Order flow",
        "The market",
        "Whether trades are happening at the ask (buyers pushing) or the bid (sellers pushing), "
        "estimated from each trade against the quote.",
        (),
    ),
    (
        "breadth",
        "Breadth",
        "The market",
        "How many related markets (tech, small companies, the sectors) are moving the same way "
        "as SPY. A move most of them share is sturdier.",
        (),
    ),
    # --- Indicators ---
    (
        "candle",
        "Candle",
        "Indicators",
        "One period of trading as four prices: the open, high, low and close. Blue closed above "
        "its open, red below. Most strategies decide on one-minute candles.",
        ("bar",),
    ),
    (
        "vwap",
        "VWAP",
        "Indicators",
        "The day's average price weighted by how much traded at each price. Above it, buyers "
        "have had the better of the day; below it, sellers.",
        (),
    ),
    (
        "moving-average",
        "Moving average",
        "Indicators",
        "The average price over the last so many candles. An EMA weights recent candles more. "
        "Price above a rising average is an uptrend.",
        ("EMA", "SMA"),
    ),
    (
        "rsi",
        "RSI",
        "Indicators",
        "A 0-to-100 gauge of how one-sided recent moves have been. Above 70 is stretched "
        "upward, below 30 stretched downward.",
        (),
    ),
    (
        "timeframes",
        "Timeframe",
        "Indicators",
        "How long each candle lasts: a minute, five, fifteen, an hour, a day, a week, a month, a "
        "year. The Today page's Every timeframe card shows each one's trend, what its last "
        "finished candle did, and how often the next closed higher after the same before.",
        ("Every timeframe",),
    ),
    (
        "tf-trend",
        "Trend (a timeframe's)",
        "Indicators",
        "Up when the last close is above its 20-candle average and that is above the 50-candle "
        "one; down when both are the other way round; mixed otherwise. Weeks, months and years "
        "use the S&P 500's closes since 1975.",
        (),
    ),
    (
        "session-size",
        "Next session's size",
        "Indicators",
        "Six patterns on the day before that told how big the next session ran, found on 2016 "
        "to 2020 and held on 2021 to 2026: smaller after an NR7 day, a run of higher closes, a "
        "20-day high or an up trend; bigger after a run of lower closes or a 20-day low. A "
        "size, never a direction.",
        (),
    ),
    (
        "night-session",
        "SPY's night",
        "The market",
        "Since 23-hour trading began on 12/6/2026, SPY trades from 8 PM to 4 AM too. The Today "
        "page shows that night before each session: its move, range and volume, against the usual "
        "nights. Information only: whether it tells the day is judged once, about March 2027.",
        ("23-hour trading", "Overnight session"),
    ),
    (
        "day-review",
        "The day's review",
        "Results",
        "Each evening the bot looks back at the day from every side: SPY's day and the straddle, "
        "what the morning said and what came, the paper trades sorted every way, live against the "
        "backtest, the strategies' own exits like for like, and the live days so far. It "
        "describes; it never changes a rule.",
        ("Day review", "Review"),
    ),
    (
        "fear-greed",
        "Fear and greed",
        "The market",
        "A daily reading from 0 (extreme fear) to 100 (extreme greed), built as CNN's Fear & Greed "
        "Index is described: seven parts (momentum, new highs against lows, breadth, put/call, "
        "VIX, stocks against Treasuries, junk bonds) each ranked against the year before, then "
        "averaged. Information only.",
        ("Fear & Greed", "Fear gauge"),
    ),
    (
        "inside-bar",
        "Inside bar",
        "Indicators",
        "A candle whose high and low both stay within the candle before's: the range narrowing.",
        (),
    ),
    (
        "outside-bar",
        "Outside bar",
        "Indicators",
        "A candle that goes above the candle before's high and below its low.",
        ("Engulfing",),
    ),
    (
        "nr7",
        "NR7",
        "Indicators",
        "A candle with the narrowest range, high to low, of the last seven: a quiet stretch "
        "traders watch for a breakout.",
        ("Narrow range",),
    ),
    (
        "bar-streak",
        "Streak (candles in a row)",
        "Indicators",
        "Closes in a row each higher, or each lower, than the one before. The Every timeframe "
        "card shows three or more.",
        (),
    ),
    (
        "bar-extreme",
        "20-bar high or low",
        "Indicators",
        "A close at the highest, or the lowest, of the last 20 closes on that timeframe.",
        ("Donchian",),
    ),
    (
        "macd",
        "MACD",
        "Indicators",
        "The gap between a fast and a slow moving average: whether momentum is building or fading.",
        (),
    ),
    (
        "atr",
        "ATR",
        "Indicators",
        "The average size of recent candles: how much the price typically moves. Used to set "
        "stops that suit the day. On the Scanner, a stock's ATR is the average of its last 14 "
        "days' ranges: its usual day, which a move is measured against.",
        ("average true range",),
    ),
    (
        "adx",
        "ADX",
        "Indicators",
        "How strongly the price is trending, whichever way. Above 25 is a trend; below 20, "
        "drifting.",
        (),
    ),
    (
        "choppiness",
        "Choppiness",
        "Indicators",
        "Whether the price is travelling or just going back and forth. High means choppy, the "
        "kind of market that stops out trend trades.",
        ("chop",),
    ),
    (
        "trend-30",
        "The 30-minute trend",
        "Indicators",
        "The bigger picture: which way SPY is leaning on 30-minute candles. A filter can keep a "
        "strategy to trades that go with it.",
        ("bigger-picture trend", "higher timeframe"),
    ),
    (
        "opening-range",
        "Opening range",
        "Indicators",
        "The high and low of the first minutes after the open. A break beyond it is a classic "
        "signal that the day has picked a direction.",
        ("ORB",),
    ),
    # --- Machine learning ---
    (
        "model",
        "Model",
        "Machine learning",
        "A program that learns from past trades which facts at entry went with winners and "
        "losers, and gives an opinion on each new trade.",
        (),
    ),
    (
        "feature",
        "Fact at entry",
        "Machine learning",
        "Something known at the moment a trade is entered (the time, the trend, the option's "
        "price) that the model may learn from. Nothing known only afterwards is allowed.",
        ("feature",),
    ),
    (
        "shadow-mode",
        "Shadow mode",
        "Machine learning",
        "The model gives its opinion on every trade and blocks none, so its opinions can be "
        "checked against what happened before it's trusted with anything.",
        (),
    ),
    (
        "helps",
        "Does it help?",
        "Machine learning",
        "The model helps only if the trades it would keep do better than as many picked at "
        'random on the same days. While the average trade loses, skipping any trades "helps", '
        "so losing less proves nothing.",
        ("random picks",),
    ),
    (
        "recipe",
        "Recipe",
        "Machine learning",
        "One version of the machine learning: the facts it looks at and how it learns from "
        "them. Each new recipe is tested again from the start and its live record kept apart, "
        "and every recipe tried raises the bar for calling it helpful, so trying versions "
        "until one looks good can't pass for a finding.",
        (),
    ),
    # --- The machinery ---
    (
        "service",
        "The service",
        "The machinery",
        "The background program that starts the bot at 9:20 AM on weekdays, restarts it if it "
        "fails, and runs the evening run after the close. It needs the Mac awake.",
        (),
    ),
    (
        "evening-run",
        "Evening run",
        "The machinery",
        "After the close: the day is scored for every strategy, tomorrow's are picked, and every "
        "analysis and the housekeeping are done, about twenty steps. Its record is on the Data "
        "page.",
        ("nightly run",),
    ),
    (
        "checklist",
        "Ready to trade",
        "The machinery",
        "The checklist on the Today page: everything the bot needs before the open, each with a "
        "tick or a warning.",
        ("checklist",),
    ),
    (
        "data-quality",
        "Data quality",
        "The machinery",
        "Each recorded day checked for gaps and bad prices and graded good, usable (gaps worth "
        "knowing about), or poor (too little to judge a strategy on).",
        ("good", "usable", "poor"),
    ),
    (
        "backup-recorder",
        "Backup recorder",
        "The machinery",
        "A second machine (a Raspberry Pi) recording the same market data, so minutes this Mac "
        "misses aren't lost. It records only: it never trades.",
        ("Pi", "Raspberry Pi"),
    ),
    (
        "wake-up-call",
        "Wake-up call",
        "The machinery",
        "If this Mac hasn't woken by 8:15 AM on a trading day, if its bot isn't running by "
        "9:25 AM, or if it goes quiet later, the backup recorder tells your phone.",
        (),
    ),
    (
        "safe-copy",
        "Safe copy",
        "The machinery",
        "Each night the recordings and paper trades are copied off this Mac's disk, since a "
        "recorded day can't be recorded again.",
        ("backup",),
    ),
    (
        "restore-test",
        "Restore test",
        "The machinery",
        "Once a week two of the safe copies are fetched back and compared, byte for byte, with "
        "the files here. A copy nobody has tried to bring back isn't known to work.",
        (),
    ),
)


def glossary() -> dict:
    """The entries by group, for the app: {"groups": [{"name", "terms": [{"id", "term",
    "text", "also"}]}]}."""
    return {
        "groups": [
            {
                "name": group,
                "terms": [
                    {"id": i, "term": term, "text": text, "also": list(also)}
                    for i, term, g, text, also in _TERMS
                    if g == group
                ],
            }
            for group in GROUPS
        ]
    }


def term(i: str) -> dict | None:
    """One entry by its id (None if there's none)."""
    return next(
        (
            {"id": k, "term": t, "group": g, "text": x, "also": list(a)}
            for k, t, g, x, a in _TERMS
            if k == i
        ),
        None,
    )
