# A Raspberry Pi as a backup recorder

Your Mac stays in charge: it records, paper trades, and does all the analysis, as now. The
Pi runs day and night and records the same market data alongside it, so a day (or a few
minutes) your Mac sleeps through isn't lost. Each night your Mac fills any gaps in its own
recording from the Pi's copy; where both recorded, the Mac's data wins and the Pi's is only
used to check it. The Data page's **Backup recorder** card shows how they compare.

What the Pi does:

- **Market hours (9:20 AM-4 PM ET, weekdays):** records SPY, its options, VIX, and the
  related markets, exactly as your Mac does, and makes the morning briefing. It restarts
  the recorder by itself if anything fails.
- **Around the clock:** collects news headlines (every 5 minutes from 4 AM on weekdays),
  takes the pre-market snapshots (7:00-9:10 AM), and fetches the week's economic calendar.
- It never paper trades and never runs the nightly scoring: your Mac does that.
- **It looks after itself, and your Mac looks after it** (steps 9 and 10): it restarts if it
  freezes and updates its system early on Sundays; your Mac tells you if it goes quiet and
  keeps its copy of the bot's code up to date.

## What you need

- The Raspberry Pi 3 Model B.
- A microSD card, 32 GB or more (a "A1" or "A2" card from SanDisk or Samsung lasts longest).
- A microSD card reader for your Mac: the MacBook has only USB-C ports, so a USB-C one.
- Its power supply: 5V 2.5A, micro-USB. An old phone charger may be too weak.
- A network cable from the Pi to your router (steadier than Wi-Fi). Until you have one,
  the Pi can start on Wi-Fi: it switches to the cable by itself once it's plugged in.
- About an hour, the first time.

## 1. Put Raspberry Pi OS on the microSD card (on your Mac)

Which Imager, and which system for the Pi, depends on your Mac's macOS (Apple menu >
About This Mac):

- **macOS 13 or newer:** the current **Raspberry Pi Imager** from
  https://www.raspberrypi.com/software/, and **Raspberry Pi OS Lite (64-bit)**.
- **macOS 12** (this MacBook, in October 2026): **Raspberry Pi Imager 1.9.6**, from
  https://downloads.raspberrypi.com/imager/rpi-imager-1.9.6.dmg, and **Raspberry Pi OS
  (Legacy, 64-bit) Lite**. The current Imager needs macOS 13, and 1.9.6 can't apply its
  settings (Wi-Fi, SSH) to the newest system, so the Pi would start without them.

No desktop either way: the Pi is run from your Mac's Terminal. In Imager 1.9.6 (the current
one asks the same things, a page at a time):

1. **Choose Device:** Raspberry Pi 3.
2. **Choose OS:** Raspberry Pi OS (other), then the system above.
3. **Choose Storage:** the microSD card (in the card reader). Be sure it's the card.
4. Click **Next**, then **Edit Settings**:
   - Services: check **Enable SSH**, choose **Allow public-key authentication only**, and
     paste your Mac's key into the box under it. To copy the key, type in Terminal
     `pbcopy < ~/.ssh/id_ed25519.pub` (if it says there's no such file, make one first
     with `ssh-keygen -t ed25519` and press Return at each question). Your Mac then logs in
     to the Pi without a password.
   - General: hostname `spybot-pi`; username `pi` and a password you'll remember; your
     Wi-Fi's name and password, exactly as written, and country `US` (the Pi 3 only sees
     2.4 GHz Wi-Fi; skip this with a network cable); time zone `America/New_York`,
     keyboard `us`.
5. Save, click **Yes** to use the settings and **Yes** to write, and wait for "Write
   Successful".
6. Put the card in the Pi (underneath, at the end away from the USB ports, metal contacts
   facing the board), connect the network cable if you have one, then plug in the power.
   Give it five minutes: the first start sets itself up and restarts once.

## 2. Connect to the Pi from your Mac

Open **Terminal** on your Mac and type (then press Return):

```sh
ssh pi@spybot-pi.local
```

Type `yes` if it asks about the fingerprint (with the key from step 1 it doesn't ask for a
password). Your prompt changes to `pi@spybot-pi`: everything typed there now runs on the
Pi. (`exit` goes back to the Mac.)

## 3. Install what the Pi needs (on the Pi)

Paste these one at a time; the first can take 10-20 minutes.

```sh
sudo apt update && sudo apt full-upgrade -y
sudo mkdir -p /etc/apt/keyrings
sudo curl -L -o /etc/apt/keyrings/syncthing-archive-keyring.gpg https://syncthing.net/release-key.gpg
echo "deb [signed-by=/etc/apt/keyrings/syncthing-archive-keyring.gpg] https://apt.syncthing.net/ syncthing stable-v2" | sudo tee /etc/apt/sources.list.d/syncthing.list
sudo apt update && sudo apt install -y syncthing
curl -LsSf https://astral.sh/uv/install.sh | sh
source $HOME/.local/bin/env
```

Syncthing comes from its own makers' repository, so it's the same version 2 as the Mac's
app (the system's own copy is older).

## 4. Copy the project and your login (on your Mac)

Open a **second** Terminal window on your Mac (the first is on the Pi), and paste:

```sh
cd ~/Projects/spy-0dte-bot
rsync -a --exclude data --exclude .venv --exclude .git --exclude .env ./ pi@spybot-pi.local:spy-0dte-bot/
scp .env pi@spybot-pi.local:spy-0dte-bot/.env
```

That copies the code, then your tastytrade login (the `.env` file) over the private SSH
connection. Never put `.env` anywhere else.

Back in the **Pi's** window:

```sh
cd ~/spy-0dte-bot
chmod 600 .env
uv sync
```

`uv sync` installs Python and the project's packages (10-30 minutes on a Pi 3).

## 5. Alerts on your phone (optional, recommended)

The Pi has no screen, so it sends its warnings (the recorder keeps failing, no live prices)
to your phone through **ntfy**, a free app.

1. Install **ntfy** on your phone (App Store or Google Play) and subscribe to a topic with a
   long random name only you know, e.g. `spybot-7f3k9q2x` (anyone who knows the name can
   read the messages).
2. On the Pi, add it to `.env` (use your topic name):

   ```sh
   echo 'NTFY_TOPIC=spybot-7f3k9q2x' >> .env
   ```

3. Test it:

   ```sh
   uv run python -c "from spy0dte.recorder import load_env; load_env(); from spy0dte.notify import notify; notify('SPY bot backup', 'Hello from the Pi')"
   ```

   Your phone should buzz. (The same line in your **Mac's** `.env` sends the Mac's warnings
   to your phone too.)

## 6. Check it can reach tastytrade (on the Pi)

```sh
uv run spy0dte-briefing --data data
```

It signs in and builds the morning briefing (any time of day); it should end with "Saved
to data/briefings/". Your Mac and the Pi can both be connected at once: that was tested.

## 7. Start the backup recorder (on the Pi)

```sh
uv run spy0dte-daily install --record-only
sudo loginctl enable-linger pi
uv run spy0dte-daily status
```

The second line keeps it running after you log out and after a restart. From now on it
starts by itself; on a weekday during market hours, `status` shows "Running: yes" and
today's data growing.

## 8. Sync the Pi's data to your Mac (Syncthing)

**On the Pi,** start Syncthing so it runs all the time:

```sh
systemctl --user enable --now syncthing
```

**On your Mac:**

1. Download **Syncthing for macOS** from https://syncthing.net/downloads/ and open it. A
   Syncthing icon appears in the menu bar: choose **Open Web Interface**.
2. There, **Actions > Show ID**, and copy the long ID.

**The Pi's web page** (it only listens on the Pi, so reach it through SSH): in a Mac Terminal
window, run

```sh
ssh -L 8385:localhost:8384 pi@spybot-pi.local
```

and leave it open while you visit http://localhost:8385 in your Mac's browser. There:

1. **Add Remote Device:** paste your Mac's ID, name it "Mac", Save. Accept it on your Mac's
   Syncthing page when it asks.
2. **Add Folder:** label "SPY data", folder path `/home/pi/spy-0dte-bot/data`. Under
   **Sharing**, check the Mac. Under **Advanced**, set **Folder Type** to **Send Only**.
   Under **Ignore Patterns**, add:

   ```
   logs/*.lock
   *.tmp
   ```

   Save.
3. **On your Mac's Syncthing page**, accept the "SPY data" folder, and set its path to
   `/Users/you/Projects/spy-0dte-bot/data/backup/pi` and **Folder Type** to
   **Receive Only** (under Advanced). Save.

Once the first sync is done, the app's **Data** page shows the **Backup recorder** card with
the last sync, and each night's comparison and fills.

## 9. Let the Pi look after itself (on your Mac, once)

In the Mac's Terminal, outside market hours:

```sh
cd ~/Projects/spy-0dte-bot
ssh pi@spybot-pi.local 'sudo sh -s' < docs/pi-looks-after-itself.sh
ssh pi@spybot-pi.local sudo reboot
```

The second line runs a short script on the Pi; the third restarts it (give it two
minutes). It sets up three things:

- **It restarts itself if it freezes.** The Pi's board has a watchdog: a timer the system
  must reset every 15 seconds, or the board restarts it. The recorder then starts again by
  itself (step 7).
- **What it never uses is off:** Bluetooth, and the services for mobile modems and special
  keyboard keys. The screen output stays on: it uses almost nothing, and a monitor is how
  you'd look at a Pi you can't reach over the network.
- **System updates early every Sunday** (3 AM), then a restart, in place of the system's
  own daily updates, which could run during the trading day. It never updates on a weekday
  between 4 AM and 8 PM. Its log is `/var/log/spybot-weekly-update.log` on the Pi.

## 10. Let your Mac look after the Pi (on your Mac, once)

```sh
uv run spy0dte-backup sync --host pi@spybot-pi.local
```

This tells your Mac where the Pi is (kept in `data/backup/recorder.json`) and sends the Pi
the bot's current code. From then on, your Mac's evening run does three things:

- **It waits for the Pi's day.** If your Mac slept through the close, the end of the Pi's
  recording arrives a minute or two after it wakes; the run waits up to five minutes for
  it, so the gaps are filled before the day is scored.
- **It tells you if the Pi's day is missing or cut short,** as a notification (and on your
  phone, if your Mac's `.env` has the ntfy line from step 5). "Nothing has come from it
  since..." means the Pi is off or out of touch: check that it has power and its lights
  are on. "The backup recorder is on, but its recording ... stops at ..." means the Pi is
  fine and the recorder on it isn't: see "If something's wrong" below. A file that neither
  the Pi nor your Mac has isn't counted against the Pi: the market's feed didn't send it.
- **It sends the Pi any code that changed,** so both machines run the same program. New
  code waits beside the old and is swapped in only once it starts on the Pi, and never
  while the Pi is recording: a change that can't run there doesn't stop your backup (you're
  told, and it keeps running the old code).

**And the Pi looks after your Mac in return: a wake-up call.** On a trading day your Mac
tells the Pi it's up every minute, from 8:00 AM (when it's set to wake itself) and for as
long as the bot runs. If the Pi hasn't heard from it by 8:15 AM, your phone gets "Your Mac
doesn't seem to have woken up this morning...", an hour before the bot is due: open the
laptop or press a key. If the bot still hasn't started by 9:25 AM, it gets "No word from
your Mac this morning...": open the laptop, plug it in, and check the Wi-Fi. If the Mac
goes quiet later in the day (asleep, a flat battery, no Wi-Fi), you're told that too, until
3:45 PM, when the bot has closed its positions for the day. A Mac that's asleep can't warn
you itself; the Pi can. It needs the phone alerts from step 5 on the Pi, and you get them
even on a day you meant to leave the laptop closed.

The app shows the same. **Today**'s checklist has a **Backup recorder** line ("On and in
touch", or what's wrong), and the **Data** page's card says when its data last arrived and
how the last code check went.

Your login (`.env`) is never sent by itself. If you change it on your Mac (a new
tastytrade login, say), copy it again with the `scp` line from step 4.

## Updating the Pi's code yourself

It happens each evening (step 10). To do it now, on your Mac:

```sh
uv run spy0dte-backup sync
```

It answers "up to date", "sent 3 changed files", or why it couldn't. The Pi uses the new
code from its next start, within a minute outside market hours.

## If something's wrong

- `uv run spy0dte-daily status` on the Pi shows whether it's installed and running, and the
  end of today's log. The full log is `data/logs/YYYY-MM-DD.log`.
- `systemctl --user status spy0dte-daily.timer` shows the every-minute check is on.
- If `ssh pi@spybot-pi.local` can't find it, look up the Pi's address in your router's
  device list and use `ssh pi@192.168.x.x` instead. If it isn't in the list, it didn't
  join the network: on Wi-Fi, check the name and password given to Imager (letters, case,
  and spaces all count), or connect the network cable.
- "The backup recorder is on, but its recording stops at...": on the Pi,
  `uv run spy0dte-daily status` shows the end of the day's log, which says why. If it's the
  tastytrade login, copy `.env` again (step 4's `scp` line).
- The Data page says its code "couldn't" be sent or is "not updated": the reason follows in
  brackets. `uv run spy0dte-backup sync` on your Mac tries again.
- Its power: `ssh pi@spybot-pi.local vcgencmd get_throttled` should answer `throttled=0x0`.
  Anything else means the power sagged since it started, the usual cause of a Pi that
  freezes or restarts by itself: use a 5V 2.5A supply.
- To stop it for good: `uv run spy0dte-daily uninstall`.
