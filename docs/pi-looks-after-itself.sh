#!/bin/sh
# Lets the backup recorder (a Raspberry Pi) look after itself: docs/raspberry-pi.md, step 9.
# Run it once from your Mac's project folder; running it again changes nothing:
#
#   ssh pi@spybot-pi.local 'sudo sh -s' < docs/pi-looks-after-itself.sh
#   ssh pi@spybot-pi.local sudo reboot
#
# (the restart turns on the first two parts; do it outside market hours).
set -e

# 1. If the Pi freezes, the board restarts it. The Pi's own watchdog allows 15 seconds at most:
#    the system has to check in that often, or it's restarted.
mkdir -p /etc/systemd/system.conf.d
cat > /etc/systemd/system.conf.d/10-spybot-watchdog.conf <<'EOF'
# SPY bot backup recorder: if the Pi hangs, the board restarts it (15 s is the most it allows)
[Manager]
RuntimeWatchdogSec=15
RebootWatchdogSec=2min
EOF

# 2. What the recorder never uses stays off: Bluetooth, the mobile-modem service, hotkeys.
#    (The screen output stays on: it costs almost nothing, and a monitor is how you'd look at
#    a Pi that can't be reached over the network.)
for unit in bluetooth hciuart ModemManager triggerhappy.service triggerhappy.socket; do
    systemctl disable --now "$unit" 2>/dev/null || true
done
if ! grep -q '^dtoverlay=disable-bt' /boot/firmware/config.txt; then
    printf '\n# SPY bot backup recorder: Bluetooth is never used, so its radio stays off (a little less power)\ndtoverlay=disable-bt\n' >> /boot/firmware/config.txt
fi

# 3. System updates early every Sunday, then a restart, in place of the system's own daily
#    ones (which could run during the trading day).
cat > /usr/local/sbin/spybot-weekly-update <<'EOF'
#!/bin/sh
# SPY bot backup recorder: the weekly system update. Run by spybot-weekly-update.timer early
# on Sunday; it refuses to run during a weekday (the recorder and the headlines are busy),
# then restarts the Pi so new system files are in use. The recorder starts again by itself.
set -e
day=$(date +%u)   # 1 Monday ... 7 Sunday
hour=$(date +%H)
if [ "$day" -le 5 ] && [ "$hour" -ge 4 ] && [ "$hour" -lt 20 ]; then
    echo "$(date): not during a trading day; nothing done"
    exit 0
fi
echo "$(date): updating"
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get -y -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold full-upgrade
apt-get -y autoremove
apt-get clean
echo "$(date): done; restarting"
systemctl reboot
EOF
chmod 755 /usr/local/sbin/spybot-weekly-update

cat > /etc/systemd/system/spybot-weekly-update.service <<'EOF'
[Unit]
Description=SPY bot backup recorder: weekly system update, then a restart
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/spybot-weekly-update
StandardOutput=append:/var/log/spybot-weekly-update.log
StandardError=append:/var/log/spybot-weekly-update.log
EOF

cat > /etc/systemd/system/spybot-weekly-update.timer <<'EOF'
[Unit]
Description=SPY bot backup recorder: update the system early every Sunday

[Timer]
OnCalendar=Sun *-*-* 03:00:00
Persistent=false

[Install]
WantedBy=timers.target
EOF

systemctl disable --now apt-daily.timer apt-daily-upgrade.timer 2>/dev/null || true
systemctl daemon-reload
systemctl enable --now spybot-weekly-update.timer

echo "Set up. The watchdog and the Bluetooth change start at the next restart: sudo reboot"
