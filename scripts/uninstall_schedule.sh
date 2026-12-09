#!/bin/zsh
# Stops the daily run and removes it from launchd.
LABEL="com.portfolio.price-monitor"
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
rm -f "$HOME/Library/LaunchAgents/$LABEL.plist"
echo "Automatické spúšťanie zrušené."
