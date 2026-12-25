# TirvenamGaming local Shorts pipeline

Gameplay video in, reviewed and scheduled YouTube Shorts out. All AI runs on your PC.

## macOS
Keep the project in `~/tirvenam-shorts` (not Desktop, Documents or Downloads).

    bash scripts/install.sh
    source .venv/bin/activate
    python -m shorts doctor
    python -m shorts process ~/Movies/match.mp4
    python -m shorts review
    python -m shorts auth          # needs secrets/client_secret.json
    python -m shorts upload
    bash scripts/register_task.sh  # background mode

- Needs `ffmpeg-full`; Homebrew's plain `ffmpeg` cannot burn captions.
- Whisper runs on the CPU on Mac, so long recordings take a while.
- The Mac must be awake and Ollama running while clips are processed.
- If your Google OAuth consent screen is in "Testing", sign-in expires after 7 days.

## Install (Windows 10/11)
    powershell -ExecutionPolicy Bypass -File scripts\install.ps1
    .\.venv\Scripts\activate
    python -m shorts doctor

## First run
1. Set `channel.game` in `config.yaml`.
2. `python -m shorts process D:\Videos\match.mkv`
3. `python -m shorts review`   (y approve, n reject, t edit title)
4. Put your OAuth desktop client file at `secrets\client_secret.json`, then `python -m shorts auth`
5. `python -m shorts upload`

## Background mode
Drop recordings into `inbox\` or add URLs to `queue\urls.txt`, then run
`powershell -ExecutionPolicy Bypass -File scripts\register_task.ps1`. Log: `data\run.log`.

## Commands
process, watch, review, approve ID, reject ID, upload, retry ID, status, learn, doctor, auth

## Better detection
- Banner templates: PNG crops in `assets\templates\<game>\` (cut from 480x270 screenshots).
- Manual marks: `match.mkv.markers.txt` next to the video, one time per line (e.g. 12:41).
- After 40+ reviews: `python -m shorts learn`.


## More clips from long videos
- `clips.per_video`: how many clips to keep per video (default 12).
- `clips.candidates`: how many moments the AI judges per video (default 60). Higher finds more, but takes longer.
- `detect.min_vlm_score`: lower (e.g. 2) keeps more clips; higher is stricter.
- `detect.audio_events: true` listens for gunfire, explosions and shouts. Install once: `pip install -r requirements-events.txt`.
- Each run logs why candidates were dropped, e.g. `kept 9 of 60 candidates; dropped: {'menu': 20, 'low_score': 25, 'repeat': 6}`.
  Use that line to tune the settings above.
- For the biggest gain, add kill-banner crops to `assets/templates/<game>/`.

## Tests
    python -m unittest tests.test_core

Tested on Linux with real FFmpeg; Whisper, Ollama and YouTube calls were stubbed.
Not yet run on a real Mac, on Windows or with a GPU. Never commit `secrets\`.
Only process videos you own or have permission to use.
# tirvenam-shorts
