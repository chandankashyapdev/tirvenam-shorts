#!/bin/bash
# One background pass. Used by launchd (scripts/register_task.sh).
cd "$(dirname "$0")" || exit 1
mkdir -p data
export PYTHONUTF8=1
exec .venv/bin/python -m shorts watch --once >> data/run.log 2>&1
