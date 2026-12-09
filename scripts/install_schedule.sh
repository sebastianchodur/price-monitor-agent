#!/bin/zsh
# Runs monitor.py automatically every day at 9:00 (macOS launchd).
# If the Mac is asleep at 9:00, launchd runs it after wake-up.
# Output goes to logs/monitor.log. Remove with scripts/uninstall_schedule.sh.
set -e
LABEL="com.portfolio.price-monitor"
PROJECT="$(cd "$(dirname "$0")/.." && pwd)"
UV="$(command -v uv || echo /opt/homebrew/bin/uv)"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
mkdir -p "$PROJECT/logs" "$HOME/Library/LaunchAgents"

cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key><string>$LABEL</string>
    <key>WorkingDirectory</key><string>$PROJECT</string>
    <key>ProgramArguments</key>
    <array><string>$UV</string><string>run</string><string>monitor.py</string></array>
    <key>StartCalendarInterval</key>
    <dict><key>Hour</key><integer>9</integer><key>Minute</key><integer>0</integer></dict>
    <key>StandardOutPath</key><string>$PROJECT/logs/monitor.log</string>
    <key>StandardErrorPath</key><string>$PROJECT/logs/monitor.log</string>
    <key>EnvironmentVariables</key>
    <dict><key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string></dict>
</dict>
</plist>
PLIST

launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Naplánované: každý deň o 9:00. Log: $PROJECT/logs/monitor.log"
echo "Spustiť hneď: launchctl kickstart gui/$(id -u)/$LABEL"
