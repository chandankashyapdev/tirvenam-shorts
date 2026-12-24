#!/bin/bash
# Start the web panel; installs everything on the first run (macOS).
cd "$(dirname "$0")" || exit 1
[ -x .venv/bin/python ] || bash scripts/install.sh || exit 1
export PYTHONUTF8=1
exec .venv/bin/python -m shorts.webui
