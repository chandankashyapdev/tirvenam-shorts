"""Cheap per-half-second signals computed over the whole video."""
import subprocess
from pathlib import Path

import cv2
import numpy as np

HOP = 0.5
SR = 16000
HYPE = {"oh", "no", "yes", "wow", "omg", "what", "lets", "go", "insane", "clutch", "nice", "dead",
        "kill", "boss", "run", "bro", "wait", "crazy", "noooo", "yess", "arey", "bhai", "gaya"}
EVENT_LABELS = ("laughter", "shout", "yell", "screaming", "cheering", "explosion", "gunshot",
                "gunfire", "machine gun", "artillery", "fusillade", "bang", "boom", "smash", "whoop")


def bins_for(duration):
    return max(int(np.ceil(duration / HOP)), 1)


def audio_pcm(path):
    proc = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(SR),
                           "-f", "f32le", "-"], capture_output=True, check=True)
    return np.frombuffer(proc.stdout, dtype=np.float32)


def audio_signals(pcm, n):
    size = int(SR * HOP)
    need = n * size
    x = np.zeros(need, np.float32)
    x[:min(need, len(pcm))] = pcm[:need]
    db = 20 * np.log10(np.sqrt(np.mean(x.reshape(n, size) ** 2, axis=1)) + 1e-6)
    onset = np.maximum(np.diff(db, prepend=db[0]), 0)
    return db, onset


def video_signals(path, n, templates=(), threshold=0.8):
    """Decode at 4 fps. Returns motion, flash, template hits and the horizontal motion centre."""
    w, h, fps = 480, 270, 4
    proc = subprocess.Popen(["ffmpeg", "-v", "error", "-hwaccel", "auto", "-i", str(path), "-an",
                             "-vf", f"fps={fps},scale={w}:{h},format=gray", "-f", "rawvideo", "-"],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    motion, flash, hits = np.zeros(n), np.zeros(n), np.zeros(n)
    centre = np.full(n, 0.5)
    prev, i = None, 0
    cols = np.linspace(0, 1, w)
    while True:
        buf = proc.stdout.read(w * h)
        if len(buf) < w * h:
            break
        frame = np.frombuffer(buf, np.uint8).reshape(h, w)
        k = min(int(i / fps / HOP), n - 1)
        if prev is not None:
            diff = cv2.absdiff(frame, prev).astype(np.float32)
            motion[k] = max(motion[k], diff.mean())
            flash[k] = max(flash[k], float(frame.mean()) - float(prev.mean()))
            col = np.maximum(diff - 12, 0).sum(axis=0)
            if col.sum() > 0:
                centre[k] = float((col * cols).sum() / col.sum())
        for tpl in templates:
            if tpl.shape[0] <= h and tpl.shape[1] <= w:
                score = cv2.matchTemplate(frame, tpl, cv2.TM_CCOEFF_NORMED).max()
                if np.isfinite(score) and score >= threshold:
                    hits[k] = 1.0
        prev, i = frame, i + 1
    proc.stdout.close()
    proc.wait()
    if proc.returncode or i == 0:
        raise RuntimeError("video decoding failed")
    return motion, np.maximum(flash, 0), hits, centre


def load_templates(folder, game):
    """PNG crops of kill banners / victory text, cut from a 480x270 version of your gameplay."""
    folder = Path(folder) / game if game else Path(folder)
    found = []
    for p in sorted(folder.glob("*.png")):
        img = cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_GRAYSCALE)
        if img is not None and img.std() > 5:
            found.append(img)
    return found


def speech_signal(segments, n):
    s = np.zeros(n)
    for seg in segments:
        for word in seg["words"]:
            token = "".join(c for c in word["word"].lower() if c.isalnum())
            k = min(int(word["start"] / HOP), n - 1)
            s[k] += 1.0 if token in HYPE else 0.1
        if seg["text"].strip().endswith("!"):
            s[min(int(seg["end"] / HOP), n - 1)] += 0.8
    return np.minimum(s, 2.0) / 2.0


def marker_signal(path, n):
    """Optional '<video>.markers.txt': one timestamp per line (seconds or H:MM:SS)."""
    s = np.zeros(n)
    f = Path(str(path) + ".markers.txt")
    if f.exists():
        for line in f.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            t = 0.0
            for part in line.split()[0].split(":"):
                t = t * 60 + float(part)
            if 0 <= t / HOP < n:
                s[int(t / HOP)] = 1.0
    return s


def event_signal(pcm, n):
    """Optional: laughter, shouting, explosions via the AST AudioSet model (needs torch)."""
    import torch
    from transformers import pipeline
    clf = pipeline("audio-classification", model="MIT/ast-finetuned-audioset-10-10-0.4593",
                   device=0 if torch.cuda.is_available() else -1, function_to_apply="sigmoid")
    s = np.zeros(n)
    win, step = 4 * SR, 2 * SR
    for start in range(0, max(len(pcm) - win, 1), step):
        result = clf({"raw": pcm[start:start + win].copy(), "sampling_rate": SR}, top_k=15)
        score = max((r["score"] for r in result
                     if any(label in r["label"].lower() for label in EVENT_LABELS)), default=0)
        a, b = int(start / SR / HOP), int((start + win) / SR / HOP)
        s[a:min(b, n)] = np.maximum(s[a:min(b, n)], score)
    del clf
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    return s
