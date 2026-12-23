"""What to do when: every alert, email and warning the bot can send, and the steps to take.

The bot tells its owner things in several places: a notification on the Mac and the phone,
a line of the morning checklist, a mark in the menu bar, an email from GitHub. Each says
what's wrong in a sentence. This is the other half: what it means, how soon it matters, and
what to do, step by step, written for someone who doesn't live in a terminal.

An entry also names what it answers for in the code: the kinds of alert (`alerts`, as
`daily.alert_once` is given them), the checklist lines (`checks`, the labels `plan.checks`
adds) and the notifications' titles (`titles`). A test reads those out of the code and
fails if one has no entry, so a new alert can't be added without its advice. When what an
alert means or how it's fixed changes, change its entry too.

`for_message` finds the entry for a message that was sent (the Messages page links each to
its advice): by how the message begins (`said`), since several kinds of alert share one
title, and failing that by its title.
"""

from __future__ import annotations

GROUPS = (
    "While the market is open",
    "After the close",
    "On the morning checklist",
    "Email, the menu bar and the app itself",
    "Only news",
)
# How soon an entry matters, and how the app words it
SOON = {
    "now": "Now, while the market is open",
    "today": "Today",
    "whenever": "No rush",
    "nothing": "Nothing to do",
}
# Two things said in several entries (each starts mid-sentence: `_first` begins one with it)
LOG = "open SPY Bot, go to Data & service, and scroll to the day's log at the bottom"
ASK = (
    "copy those lines and ask Claude in VS Code what they mean. Never paste anything from "
    "the .env file: it holds your login"
)


def _first(phrase: str) -> str:
    return phrase[0].upper() + phrase[1:]


# id, what you see, group, where it shows, how soon, what it means, the steps, what it
# answers for in the code
_ENTRIES: tuple[dict, ...] = (
    # --- While the market is open ---
    {
        "id": "mac-not-running",
        "title": "Your phone says your Mac needs attention",
        "group": "While the market is open",
        "where": ("Phone",),
        "soon": "now",
        "means": "The backup recorder (the Pi) hears from your Mac every minute it's awake "
        "on a trading day, from 8:00 AM (when the Mac is set to wake itself) until the bot is "
        "done; before the bot starts, a few seconds awake doesn't count, only a few minutes. "
        "It hasn't heard at all by 8:15 AM (so the Mac didn't wake, and the bot can't "
        "start at 9:20), or not from the bot by 9:25 AM, or it stopped hearing more than six "
        "minutes ago: the Mac is asleep, off, logged out or offline. The Pi keeps recording "
        "the market, but no paper trades are made until the Mac is awake.",
        "steps": (
            "Open the laptop and log in.",
            "Plug in the charger and leave the lid open.",
            "Look at the Wi-Fi mark at the top right of the screen: it should show a connection.",
            "Wait a minute. The bot starts by itself: the menu bar's SPY mark turns to ●, and "
            "the app's Today page says the service is running the paper trader.",
            "Nothing else. Tonight's run fills the minutes the Mac missed from the Pi's "
            "recording; the paper trades missed meanwhile are gone.",
        ),
        "alerts": ("mac-asleep", "mac-late", "mac-quiet"),
        "said": (
            "Your Mac doesn't seem to have woken",
            "No word from your Mac",
            "Your Mac went quiet",
        ),
        "also": ("asleep", "lid", "no word from your mac", "went quiet", "hasn't woken", "8:15"),
    },
    {
        "id": "on-battery",
        "title": "The Mac is on battery",
        "group": "While the market is open",
        "where": ("Phone", "This Mac", "Today's checklist"),
        "soon": "now",
        "means": "The bot is running with the charger unplugged. When the battery runs out, "
        "or the lid closes, the Mac goes to sleep and the bot stops until it wakes. A second "
        "message comes at 25%.",
        "steps": (
            "Plug in the charger.",
            "Leave the lid open until 4 PM.",
            "Before the open the checklist only says this to remind you: there's nothing "
            "wrong yet.",
        ),
        "alerts": ("battery", "battery-low"),
        "said": ("The Mac is on battery", "The battery is at"),
        "checks": ("Power",),
        "also": ("charger", "plug in", "power"),
    },
    {
        "id": "no-prices",
        "title": "No live prices for several minutes",
        "group": "While the market is open",
        "where": ("Phone", "This Mac", "Today's checklist"),
        "soon": "now",
        "means": "Prices stopped arriving from tastytrade for more than three minutes, "
        "nearly always because the Wi-Fi dropped. The bot keeps trying to reconnect by "
        "itself and makes no trades until it has. A drop of a few seconds is normal and "
        "isn't reported.",
        "steps": (
            "Click the Wi-Fi mark at the top right and check you're connected; join your "
            "network again if not.",
            "Wait a minute. On the Today page the checklist's Live prices line goes back to "
            '"Streaming from tastytrade".',
            f"If the internet works and prices still don't come: {LOG}. The last "
            "lines say what the bot is doing.",
            "To start the bot afresh: on Data & service, click Stop for today, then Resume "
            "today. It picks up the day's trades where it left them.",
        ),
        "alerts": ("prices",),
        "said": ("No live prices",),
        "checks": ("Live prices",),
        "also": ("wifi", "wi-fi", "internet", "offline", "reconnect"),
    },
    {
        "id": "keeps-crashing",
        "title": "The bot keeps crashing",
        "group": "While the market is open",
        "where": ("Phone", "This Mac"),
        "soon": "now",
        "means": "The paper trader stopped with an error three times in a row. The service "
        "starts it again each time, waiting a little longer between tries, and the Pi's "
        "recording isn't affected.",
        "steps": (
            f'{_first(LOG)}. The lines just above the last "crashed" say why.',
            "In VS Code's terminal, uv run spy0dte-daily status prints where things stand.",
            "If the lines say the login was refused: on my.tastytrade.com go to Manage, My "
            "Profile, API, OAuth Applications, create a new grant, and put the new refresh "
            "token in the .env file in the project folder. The bot picks it up on its next "
            "try.",
            f"Anything else: {ASK}.",
        ),
        "alerts": ("crashes",),
        "said": ("The bot keeps crashing",),
        "also": ("error", "crashed", "exit code"),
    },
    {
        "id": "cant-start",
        "title": "The bot can't start",
        "group": "While the market is open",
        "where": ("Phone", "This Mac"),
        "soon": "now",
        "means": "The paper trader has no login to use: the two lines TT_SECRET and "
        "TT_REFRESH aren't in the .env file in the project folder (the file is missing, was "
        "renamed, or lost a line). It tries again every minute.",
        "steps": (
            "In VS Code, open the project folder and look for a file named .env beside README.md.",
            "If it's missing: copy .env.example to .env. On my.tastytrade.com go to Manage, "
            "My Profile, API, OAuth Applications, and paste the client secret and a grant's "
            "refresh token into it.",
            "Save the file. The bot starts by itself within a minute.",
            "Never share that file or paste its contents anywhere.",
        ),
        "alerts": ("setup",),
        "said": ("The bot can't start",),
        "also": ("login", "token", ".env", "setup"),
    },
    {
        "id": "service",
        "title": "The service isn't running, isn't installed, or is stopped for today",
        "group": "While the market is open",
        "where": ("Today's checklist", "Menu bar"),
        "soon": "now",
        "means": "The service is the small background program that starts the bot at 9:20 "
        "AM on trading days and the evening run after the close. Stopped for today means "
        "someone pressed Stop for today. Not running during market hours means the bot "
        "should be trading and isn't.",
        "steps": (
            "Stopped for today: on Data & service, click Resume today.",
            "Not installed: in VS Code's terminal, run uv run spy0dte-daily install. It "
            "starts the bot by itself from then on, also after a restart.",
            "Not running during market hours: wait a minute (the service is started again "
            "every minute), then read the day's log at the bottom of Data & service.",
        ),
        "checks": ("Service",),
        "also": ("stopped", "resume", "install", "not running"),
    },
    # --- After the close ---
    {
        "id": "evening-run",
        "title": "A step of the evening run failed, or it stopped part-way",
        "group": "After the close",
        "where": ("Phone", "This Mac", "Today's checklist", "Data page"),
        "soon": "today",
        "means": "After the close the bot scores the day, picks tomorrow's strategies, and "
        "works through its analyses and housekeeping, one step at a time. A step that fails "
        "doesn't stop the others; only the scoring and the picks stop the run. Tomorrow's "
        "trading goes ahead either way, with the latest picks there are.",
        "steps": (
            "Open SPY Bot, go to Data & service, and find the card The evening run: the "
            "step that failed is marked, with its error beside it.",
            "Run it again: in VS Code's terminal, uv run spy0dte-pick. It takes a few "
            "minutes and is safe to run twice. Only outside market hours.",
            "If it stopped without finishing, the Mac slept or was shut during it, or it ran "
            "past the 3 hours it's given (a message says so): running it again is the whole "
            "fix.",
            "If the same step fails again, copy its error from that card and ask Claude "
            "in VS Code what it means.",
        ),
        "checks": ("Evening run",),
        "titles": ("SPY bot: the evening run",),
        "also": ("nightly", "scoring", "picks", "steps failed", "stopped without finishing"),
    },
    {
        "id": "evening-summary",
        "title": "The evening summary",
        "group": "After the close",
        "where": ("Phone", "This Mac", "Messages page"),
        "soon": "nothing",
        "means": "At the end of the evening run, Claude (Anthropic's AI) writes the trading day "
        "in a few plain sentences from what the bot recorded: anything that needs you first, "
        "then how SPY moved, the paper result and what made it, and tomorrow's calendar. It's "
        "told to use only the day's records, with no advice and no forecasts, and each dollar "
        "figure in it is checked against them: one that isn't there is noted at the end. It's "
        "written once a trading day, costs a few cents on your Anthropic account, and "
        "changes no trade.",
        "steps": (
            "If it says something needs you, find that thing on this Help page: its entry has "
            "the steps.",
            "If it notes a figure that isn't in the day's records, go by the app's own numbers "
            "(Today, Yesterday and Performance).",
            "To turn it on, or after making a new key at console.anthropic.com (API keys): in "
            "VS Code's terminal, uv run spy0dte-summary --key, then paste the key and press "
            "Return. It stays hidden, and is saved only if Anthropic accepts it.",
            "If it didn't come, the Data page's card The evening run says why on its last "
            "line (write the evening summary).",
        ),
        "titles": ("SPY bot: the evening summary",),
        "also": ("summary", "claude", "anthropic", "plain english", "api key"),
    },
    {
        "id": "recorder-quiet",
        "title": "The backup recorder has gone quiet, or its day is cut short",
        "group": "After the close",
        "where": ("Phone", "This Mac", "Today's checklist"),
        "soon": "today",
        "means": "The Pi sends what it records to this Mac through a program called "
        "Syncthing. Either nothing has come from it for a while, or the day it sent stops "
        "before the close. Your Mac's own recording isn't affected: the Pi only matters on "
        "a day the Mac misses something.",
        "steps": (
            "Look at the Pi: is it plugged in, with a red light on and a green one "
            "flickering? If not, unplug it, wait ten seconds, and plug it back in. It "
            "starts recording by itself.",
            "On the Mac, look for Syncthing's mark in the menu bar. If it isn't there, open "
            "Syncthing from the Applications folder.",
            "Give it ten minutes, then look at the checklist's Backup recorder line again.",
            "In VS Code's terminal, uv run spy0dte-backup shows each day's two recordings "
            "side by side.",
        ),
        "checks": ("Backup recorder",),
        "titles": ("SPY bot backup recorder",),
        "also": ("pi", "raspberry", "syncthing", "nothing from it", "stops at"),
    },
    {
        "id": "recorder-machine",
        "title": "Something is wrong with the backup recorder's machine",
        "group": "After the close",
        "where": ("Phone", "This Mac", "Today's checklist", "Data page"),
        "soon": "whenever",
        "means": "Each evening the Mac asks the Pi how the machine itself is. It's still "
        "recording, but something about it puts the recording at risk: its power dipped, it "
        "ran too hot and slowed itself down, its card is nearly full, or its clock has "
        "drifted from the Mac's. The Pi keeps a mark of weak power and of slowing down "
        "until it's next restarted.",
        "steps": (
            "Power dipped or too low: use the Pi's own power supply (5 volts, 2.5 amps) on "
            "a short cable, not a phone charger or a computer's USB socket.",
            "Too hot: give it air. Take it out of a closed drawer or a tight case.",
            "Clock adrift: after the close, restart it from VS Code's terminal with ssh "
            "pi@spybot-pi.local sudo reboot. It sets its clock from the internet as it "
            "starts.",
            "Card nearly full or short of memory: ask Claude in VS Code to look at the Pi.",
            "After a fix, uv run spy0dte-backup health in VS Code's terminal asks the Pi "
            "again on the spot.",
        ),
        "checks": ("Backup recorder's machine",),
        "titles": ("SPY bot backup recorder",),
        "said": (
            "Its power",
            "It has slowed",
            "It's at ",
            "Its card",
            "It's short of",
            "Its clock",
        ),
        "also": ("power supply", "temperature", "hot", "clock", "undervoltage", "throttled"),
    },
    {
        "id": "recorder-code",
        "title": "The backup recorder's code was not updated",
        "group": "After the close",
        "where": ("Phone", "This Mac", "Data page"),
        "soon": "whenever",
        "means": "Each evening the Mac sends the Pi any code that changed, so both run the "
        "same program. The new code is tried on the Pi before it's put in place, and this "
        "time it didn't start there or couldn't be installed. The Pi keeps recording with "
        "the code it had.",
        "steps": (
            "Nothing tonight: the next evening run tries again by itself.",
            "If it says so two evenings running, copy the message and ask Claude in VS Code: "
            "the new code needs something the Pi doesn't have.",
        ),
        "titles": ("SPY bot backup recorder",),
        "said": ("Its code was",),
        "also": ("not updated", "sync", "held back"),
    },
    {
        "id": "safe-copy",
        "title": "The safe copy couldn't be made, or didn't come back the same",
        "group": "After the close",
        "where": ("Data page", "Phone"),
        "soon": "today",
        "means": "Each evening the day's recordings are zipped and copied off this Mac (to "
        "your Google Drive), and once a week two days are fetched back and compared with "
        "the originals. A copy that couldn't be made is tried again the next evening. One "
        "that came back different is a real fault and fails the evening run's step.",
        "steps": (
            "Check the internet connection: Google Drive has to be reachable.",
            "In VS Code's terminal, uv run spy0dte-safe-copy shows what's copied and the "
            "last trouble.",
            "To test the copy now, uv run spy0dte-safe-copy verify fetches two days back "
            "and compares them.",
            "If it says Google refused the login, the link to your Drive needs renewing: "
            "ask Claude in VS Code to walk you through it.",
        ),
        "also": ("google drive", "rclone", "restore", "zip", "backup"),
    },
    {
        "id": "poor-day",
        "title": "A day's data is graded usable or poor",
        "group": "After the close",
        "where": ("Data page",),
        "soon": "nothing",
        "means": "Each finished day's recording is checked for gaps and bad prices. Usable "
        "means it has gaps, usually minutes the Mac slept through, which the Pi's recording "
        "fills where it can. Poor means too little was recorded to judge a strategy on, so "
        "that day is set aside.",
        "steps": (
            "Nothing to fix afterwards: a day not recorded is gone.",
            "For the days ahead, keep the Mac plugged in with the lid open from 9:20 AM to "
            "4:05 PM.",
        ),
        "also": ("quality", "gaps", "good"),
    },
    # --- On the morning checklist ---
    {
        "id": "tastytrade",
        "title": "tastytrade couldn't be reached before the open",
        "group": "On the morning checklist",
        "where": ("Today's checklist",),
        "soon": "today",
        "means": "From 7:00 to 9:10 AM the Mac signs in to tastytrade every 15 minutes to "
        "check that the login and the data work, well before the bot needs them at 9:20. "
        "The last try failed, or the Mac was asleep and none has been made today.",
        "steps": (
            "Check the internet connection. It tries again within 15 minutes by itself.",
            "If the line names a login problem (words like invalid or unauthorized): on "
            "my.tastytrade.com go to Manage, My Profile, API, OAuth Applications, create a "
            "new grant, and put the new refresh token in the .env file.",
            "If the Mac was asleep, there's nothing to do: the bot signs in itself at 9:20.",
        ),
        "checks": ("tastytrade",),
        "also": ("login", "pre-market check", "couldn't reach"),
    },
    {
        "id": "strategies",
        "title": "The strategies to trade are out of date, or none exist",
        "group": "On the morning checklist",
        "where": ("Today's checklist",),
        "soon": "today",
        "means": "Either last night's scoring hasn't run yet, so the picks are from an "
        "earlier day, or every strategy that was picked has since been removed or renamed.",
        "steps": (
            "Scoring hasn't run: it catches up by itself when the Mac is awake after the "
            "close. To run it now (outside market hours), uv run spy0dte-pick in VS Code's "
            "terminal.",
            "None exist: on the Strategies page click Back to automatic, or check the "
            "strategies you want and click Trade the checked strategies.",
        ),
        "checks": ("Strategies",),
        "also": ("picks", "stale", "scoring hasn't run"),
    },
    {
        "id": "trading-code",
        "title": "The trading code changed, though it's frozen",
        "group": "On the morning checklist",
        "where": ("Today's checklist",),
        "soon": "today",
        "means": "During a freeze the code that decides trades is meant to stay exactly as "
        "it is, so that every day recorded can be compared with the others. It no longer "
        "matches. Days traded from now on aren't the same experiment as the days before.",
        "steps": (
            "Open What's new and click How it trades: the change at the top is the one.",
            "If it wasn't meant, ask Claude in VS Code to undo it. The bot's tests fail "
            "while it's there.",
            "If it was meant, the freeze has to be ended or moved on purpose: that's your "
            "call, and Claude will ask before doing it.",
        ),
        "checks": ("Trading code",),
        "also": ("freeze", "frozen", "fingerprint"),
    },
    {
        "id": "news-calendar",
        "title": "This week's news calendar hasn't loaded",
        "group": "On the morning checklist",
        "where": ("Today's checklist",),
        "soon": "today",
        "means": "The week's economic releases are fetched when the bot first starts that "
        "week, at 9:20 AM. Before then the line only waits. If it warns after the bot has "
        "started, the calendar's website couldn't be reached, and today the bot won't pause "
        "around big releases as it normally does.",
        "steps": (
            "Check the internet connection.",
            "In VS Code's terminal, uv run spy0dte-events fetches the week now and lists it.",
            "The bot reads the calendar when it starts. To have it use the new one today: "
            "on Data & service, click Stop for today, then Resume today. Otherwise it "
            "fetches it again by itself at tomorrow's start.",
        ),
        "checks": ("News calendar",),
        "also": ("economic", "releases", "forexfactory", "pause"),
    },
    {
        "id": "headlines",
        "title": "Headlines haven't been collected lately",
        "group": "On the morning checklist",
        "where": ("Today's checklist",),
        "soon": "whenever",
        "means": "The Mac collects market headlines every few minutes from 4 AM on trading "
        "days, while it's awake. They feed the morning's mood reading and the reasons given "
        "for sharp moves; no strategy stops without them.",
        "steps": (
            "If the Mac was asleep, nothing: collecting starts again by itself.",
            "If the Mac has been awake all along, check the internet connection.",
        ),
        "checks": ("Headlines",),
        "also": ("news", "rss", "mood"),
    },
    {
        "id": "disk-space",
        "title": "The disk is nearly full",
        "group": "On the morning checklist",
        "where": ("Today's checklist",),
        "soon": "today",
        "means": "Less than 5 GB is free on this Mac. A day's recording takes about 100 MB, "
        "and a full disk stops the recording.",
        "steps": (
            "Empty the Trash, and clear big files you don't need out of Downloads.",
            "Leave the bot's data folder alone: its days are what every result is tested "
            "on. (They're also zipped to your Google Drive each evening.)",
            "The app's Data & service page shows how much each kind of recording takes.",
        ),
        "checks": ("Disk space",),
        "also": ("storage", "free space", "gb free"),
    },
    # --- Email, the menu bar and the app itself ---
    {
        "id": "github-email",
        "title": "An email from GitHub says a run failed",
        "group": "Email, the menu bar and the app itself",
        "where": ("Email",),
        "soon": "whenever",
        "means": "Every time the bot's code is saved to GitHub, GitHub runs the bot's tests "
        "on a machine of its own and emails you if they don't pass. It has nothing to do "
        "with today's trading: the bot on your Mac carries on. Sometimes the failure is "
        "GitHub's own, when none of its machines picked the job up.",
        "steps": (
            "Open your repository's page on github.com and click the Actions tab, then the "
            "entry at the top.",
            'If it mentions a "runner", or shows no steps at all, it never ran: click '
            "Re-run all jobs at the top right.",
            "If a step named Tests or Formatting and lint has a red cross, the code that "
            "was saved has a problem: tell Claude in VS Code that the tests failed on "
            "GitHub.",
            "A green tick beside the entry means it passed.",
        ),
        "also": ("actions", "tests failed", "run failed", "red cross"),
    },
    {
        "id": "menu-bar",
        "title": "The menu bar shows SPY with a triangle",
        "group": "Email, the menu bar and the app itself",
        "where": ("Menu bar",),
        "soon": "today",
        "means": "The mark beside SPY is the bot's state: ● running, ○ off (before 9:20, "
        "after the close, at the weekend), ▲ something needs you. The triangle is the first "
        "line of the morning checklist that isn't right.",
        "steps": (
            "Click SPY in the menu bar: the Checklist line says what it is.",
            "Find that line on this page (type a word of it in the search box) for what to do.",
        ),
        "also": ("triangle", "needs you", "mark"),
    },
    {
        "id": "app-wont-open",
        "title": "SPY Bot won't open, or opens empty",
        "group": "Email, the menu bar and the app itself",
        "where": ("The app",),
        "soon": "whenever",
        "means": "The app only shows what the bot records. The bot is a separate program "
        "and keeps trading whether the app opens or not.",
        "steps": (
            "Quit it (Command-Q) and open it again.",
            "Still not there: in VS Code's terminal, uv run spy0dte-app opens it and prints "
            "any error it meets.",
            f"{_first(ASK)}.",
        ),
        "also": ("blank", "window", "crash"),
    },
    {
        "id": "restarted",
        "title": "The Mac restarted, or you logged out",
        "group": "Email, the menu bar and the app itself",
        "where": ("This Mac",),
        "soon": "today",
        "means": "The bot and the menu-bar mark both start when you log in, not before: a "
        "Mac waiting at its login screen runs neither.",
        "steps": (
            "Log in. That's all: within a minute the service is running again.",
            "In market hours the bot picks up the day's paper trades where it left them.",
        ),
        "also": ("reboot", "log in", "login screen", "update"),
    },
    {
        "id": "sleep",
        "title": "You need to close the lid, or put the Mac to sleep",
        "group": "Email, the menu bar and the app itself",
        "where": ("This Mac",),
        "soon": "nothing",
        "means": "A sleeping Mac runs nothing. In market hours the bot stops and makes no "
        "paper trades until the Mac wakes; the Pi goes on recording, and the evening run "
        "fills the Mac's missing minutes from it. Outside market hours nothing is lost.",
        "steps": (
            "At night: sleep is fine. Leave the lid open and the charger in.",
            "By 9:20 AM on a trading day the Mac has to be awake. To have it wake itself: "
            "Apple menu, System Preferences, Battery, Schedule, tick Start up or wake, "
            "choose Weekdays and 8:00 AM, then Apply. Woken then, the bot keeps it awake "
            "until the close. Sleep it, don't shut it down, and leave the lid open.",
            "If you must close it during the day, open it again when you can: the bot "
            "restarts within a minute, and after the close the evening run catches up.",
        ),
        "also": ("lid", "wake", "schedule", "asleep"),
    },
    # --- Only news ---
    {
        "id": "only-news",
        "title": "Messages that only tell you something",
        "group": "Only news",
        "where": ("Phone", "This Mac"),
        "soon": "nothing",
        "means": "Most of what the bot sends needs no answer. A paper fill and its result "
        '(only when few strategies trade). "Day done", with the day\'s total, how far SPY '
        "moved against the days since 2023, and whether the data is complete: the strategies "
        "that buy options need SPY to move, and on the quietest fifth of days (under about "
        "0.6% from its low to its high) they made money together on about 3 in 100 (measured "
        'on 10/29/2026); they do best on the busiest fifth. "Tomorrow\'s strategies", after '
        'the evening run. "Cheaper fills", once only, the evening the test of buying at the '
        "midpoint is judged (40 days in): it says whether the day trades buy at the midpoint "
        'from the next trading day, as you asked on 10/29, or it stays off. "The week in '
        'review", on Fridays. "Sharp move", when SPY jumps, with the headlines that might '
        'explain it. "Futures overnight", from the backup recorder between 4:05 PM and '
        "9:10 AM: S&P 500 futures have moved 1% from the last close (4 PM, or 1 PM after a "
        "half day), and again at 2%, "
        "3% and on; Nasdaq futures 2% (then 3%, 4%...); or S&P futures 0.75% within half an "
        "hour, each once a night, with the market headlines of the hour before. It's news "
        "only: nothing trades on it, and on the recorded nights the futures told nothing the "
        "morning didn't. To keep it from waking you, mute ntfy at night on your phone (Do Not "
        "Disturb). And "
        'before the open: "your Mac is up", once it has stayed awake a few '
        "minutes on a trading morning (from 8:00 AM; it says so if the Mac is on battery, "
        'and then the charger is worth plugging in), "overnight sentiment", "pre-market '
        'news", and "big economic news today", the releases the bot will pause around. '
        '"Event odds", 5 minutes after an economic release in the session (9:32 for one '
        "before the open) and after a sharp move with news about the Fed, inflation, jobs, "
        "tariffs, war, the banks, oil, yields, the largest companies or earnings: what SPY did "
        "the hour after the closest past events like it since 2020. On past events that lean "
        "came true about half the time, so it tells how far moves like it run, not which way; "
        "the game plan's Event odds card keeps the day's. "
        '"Level break", from 9:46 AM to 3:30 PM: SPY closed a minute beyond three or more of '
        "the game plan's levels within 0.15% of each other (the pre-market's range, the pivots, "
        "yesterday's range, the expected move, the gamma flip and walls) on a day dealers were "
        "short gamma at 9:45, as on 11/17 before SPY fell 1.2% in 23 minutes. It's news only: "
        "nothing trades on it, and it's judged once, at its 30th such break. "
        '"The futures and the big-day flag", once only, about March 2027: whether the 30 '
        "futures kept each night add anything to the 9:45 big-day flag, judged on the 60 days "
        "they've been kept for. News only. "
        "\"SPY's night and the big-day flag\", once only, about late March 2027: whether SPY's "
        "trading between 8 PM and 4 AM (23-hour trading began 12/6/2026) adds anything to the 9:45 "
        "big-day flag, judged on its first 60 days from 12/23. News only. "
        '"The shares desk", once only, at its 100th trade or on 11/22/2028: whether the nine '
        "rules that buy SPY after a fall, kept in $10,000 of its shares each from 11/23/2026, "
        "beat holding SPY as long at random after costs (the Swing trades page). Nothing trades "
        'on it. "The wider desk", once for each of its two families, at 120 bets or on '
        "12/20/2030: whether the rules that buy after a fall, and the rules that buy on fixed "
        "dates, kept in $10,000 of shares of SPY, QQQ, IWM and DIA each from 12/23/2026, beat "
        "holding the same fund as long at random after costs (the Swing trades page). Nothing "
        'trades on it. "Treasuries at the month\'s end", once only, at its 60th month (November '
        "2031): whether 10-year Treasuries held for a month's last three trading days still "
        "beat Treasury bills after costs, on paper from 12/28/2026 (the Swing trades page). "
        '"The switching account", once only, at its 500th day (about the end of 2028): whether '
        "switching each month to the ten strategies that did best lately beats not switching, and "
        "makes money, on paper from 1/4/2027 (the Strategies page).",
        "steps": (),
        "titles": (
            "SPY bot (",
            "SPY bot: event odds",
            "SPY bot: your Mac is up",
            "SPY bot: big economic news today",
            "SPY bot: pre-market news",
            "SPY bot: overnight sentiment",
            "SPY bot: sharp move",
            "SPY bot: futures overnight",
            "SPY bot: level break",
            "SPY bot: the futures and the big-day flag",
            "SPY bot: SPY's night and the big-day flag",
            "SPY bot: the shares desk",
            "SPY bot: the wider desk",
            "SPY bot: Treasuries at the month's end",
            "SPY bot: the switching account",
            "SPY bot: tomorrow's strategies",
            "SPY bot: the week in review",
            "SPY bot: cheaper fills",
        ),
        "also": (
            "fill",
            "bought",
            "sold",
            "day done",
            "sentiment",
            "awake",
            "mac is up",
            "midpoint",
            "cheaper fills",
            "event odds",
            "shares desk",
            "wider desk",
            "treasuries",
            "switching account",
        ),
    },
)


def guide() -> dict:
    """Every entry, grouped, for the app: {"groups": [{"name", "entries": [{"id", "title",
    "where", "soon", "how_soon", "means", "steps", "checks", "also"}]}]}."""
    return {
        "groups": [
            {"name": name, "entries": [entry(e["id"]) for e in _ENTRIES if e["group"] == name]}
            for name in GROUPS
        ]
    }


def entry(wanted: str) -> dict | None:
    """One entry as the app shows it; None if there's none by that id."""
    for e in _ENTRIES:
        if e["id"] == wanted:
            return {
                "id": e["id"],
                "title": e["title"],
                "group": e["group"],
                "where": list(e["where"]),
                "soon": e["soon"],
                "how_soon": SOON[e["soon"]],
                "means": e["means"],
                "steps": list(e["steps"]),
                "checks": list(e.get("checks", ())),
                "also": list(e.get("also", ())),
            }
    return None


def for_message(title: str, message: str) -> str | None:
    """The id of the entry that answers a message that was sent; None if none does."""
    for e in _ENTRIES:
        if message.startswith(e.get("said", ())):
            return e["id"]
    for e in _ENTRIES:
        if not e.get("said") and title.startswith(e.get("titles", ())):
            return e["id"]
    return None


def answers() -> dict[str, set[str]]:
    """What the entries answer for between them: the alert kinds, the checklist lines and
    the notification titles (each a title's start)."""
    return {
        key: {x for e in _ENTRIES for x in e.get(key, ())} for key in ("alerts", "checks", "titles")
    }
