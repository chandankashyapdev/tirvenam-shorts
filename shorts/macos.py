"""macOS runtime setup."""
import os
import sys

# Later entries win. ffmpeg-full must come first on PATH: Homebrew's plain
# `ffmpeg` has no libass, so captions cannot be burned in with it.
BREW_DIRS = (
    "/usr/local/bin",
    "/opt/homebrew/bin",
    "/usr/local/opt/ffmpeg-full/bin",     # Intel
    "/opt/homebrew/opt/ffmpeg-full/bin",  # Apple Silicon
)


def add_brew_paths():
    if sys.platform != "darwin":
        return
    parts = os.environ.get("PATH", "").split(os.pathsep)
    for folder in BREW_DIRS:
        if os.path.isdir(folder):
            parts = [folder] + [p for p in parts if p != folder]
    os.environ["PATH"] = os.pathsep.join(parts)
