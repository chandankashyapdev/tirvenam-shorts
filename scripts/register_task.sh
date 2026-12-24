#!/bin/bash
# Run the pipeline every 30 minutes while you are logged in.
#   bash scripts/register_task.sh           install
#   bash scripts/register_task.sh remove    uninstall
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LABEL="com.tirvenam.shorts"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
DOMAIN="gui/$(id -u)"

if [ "${1:-}" = "remove" ]; then
    launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
    rm -f "$PLIST"
    echo "removed"
    exit 0
fi

case "$ROOT/" in
    "$HOME/Desktop/"*|"$HOME/Documents/"*|"$HOME/Downloads/"*)
        echo "macOS blocks background jobs from Desktop, Documents and Downloads."
        echo "Move the project, e.g. to $HOME/tirvenam-shorts, re-run install.sh, then run this again."
        exit 1 ;;
esac
[ -x "$ROOT/.venv/bin/python" ] || { echo "Run scripts/install.sh first."; exit 1; }

mkdir -p "$HOME/Library/LaunchAgents" "$ROOT/data"
"$ROOT/.venv/bin/python" - "$ROOT" "$LABEL" "$PLIST" << 'PY'
import plistlib
import sys

root, label, plist = sys.argv[1:]
with open(plist, "wb") as f:
    plistlib.dump({"Label": label,
                   "ProgramArguments": ["/bin/bash", f"{root}/run_background.sh"],
                   "WorkingDirectory": root,
                   "StartInterval": 1800,
                   "RunAtLoad": True}, f)
PY
launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
launchctl bootstrap "$DOMAIN" "$PLIST"
echo "installed; log: $ROOT/data/run.log"
