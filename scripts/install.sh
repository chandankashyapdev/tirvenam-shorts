#!/bin/bash
# macOS setup. Run from anywhere:  bash scripts/install.sh
set -euo pipefail
cd "$(dirname "$0")/.."

if ! command -v brew >/dev/null 2>&1; then
    echo "Homebrew is missing. Install it from https://brew.sh and run this again."
    exit 1
fi

brew install python@3.12 ffmpeg-full deno
if ! command -v ollama >/dev/null 2>&1 && [ ! -d /Applications/Ollama.app ]; then
    brew install --cask ollama-app
fi

"$(brew --prefix python@3.12)/bin/python3.12" -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt

open -a Ollama 2>/dev/null || true
OLLAMA="$(command -v ollama || echo /Applications/Ollama.app/Contents/Resources/ollama)"
for _ in $(seq 1 30); do
    "$OLLAMA" list >/dev/null 2>&1 && break
    sleep 2
done
"$OLLAMA" pull qwen3.5:4b

.venv/bin/python -m shorts doctor || echo "Fix the FAIL lines above (YouTube sign-in is expected on first install)."
