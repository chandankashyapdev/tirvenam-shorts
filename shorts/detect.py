"""Turn signals into candidate windows, and remove repeats."""
import cv2
import numpy as np

from . import media
from .signals import HOP

SPARSE = ("speech", "events", "template", "marker")


def normalise(name, x):
    if name in SPARSE:
        return np.clip(x, 0, 1)
    med = np.median(x)
    mad = 1.4826 * np.median(np.abs(x - med))
    scale = max(mad, float(np.std(x)) * 0.5, 1e-6)
    return np.clip((x - med) / scale, 0, 6) / 6


def smooth(x, seconds):
    k = max(int(seconds / HOP), 1)
    if k >= len(x):
        return x
    return np.convolve(x, np.ones(k) / k, mode="same")


def combine(signals, weights):
    parts = {}
    for name, raw in signals.items():
        x = normalise(name, raw)
        if name in SPARSE:  # spread a single hit over a few seconds
            x = np.array([x[max(i - 4, 0):i + 5].max() for i in range(len(x))])
        parts[name] = smooth(x, 3)
    total = sum(weights.get(n, 0) * p for n, p in parts.items())
    return total, parts


def window(peak, duration, cfg, segments):
    lo, hi = cfg["min_len"], cfg["max_len"]
    start, end = peak - cfg["lead"], peak + cfg["tail"]
    for seg in segments:  # do not cut a sentence in half
        if seg["start"] < start < seg["end"]:
            start = seg["start"] - 0.3
        if seg["start"] < end < seg["end"]:
            end = seg["end"] + 0.4
    start = max(start, 0.0)
    end = min(end, duration)
    if end - start < lo:
        end = min(start + lo, duration)
        start = max(end - lo, 0.0)
    if end - start > hi:
        start = max(min(peak - hi * 0.65, end - hi), 0.0)
        start = max(start, peak - hi + 5)
        end = min(start + hi, duration)
    return round(start, 2), round(end, 2)


def candidates(signals, weights, duration, segments, cfg, limit):
    total, parts = combine(signals, weights)
    out, taken = [], []
    floor = np.percentile(total, 70)
    for i in np.argsort(total)[::-1]:
        if total[i] <= max(floor, 0.05) or len(out) >= limit:
            break
        t = (i + 0.5) * HOP
        if any(abs(t - p) < cfg["min_gap"] for p in taken):
            continue
        taken.append(t)
        start, end = window(t, duration, cfg, segments)
        if any(overlaps(start, end, c["start"], c["end"]) for c in out):
            continue
        feats = {n: round(float(p[i]), 3) for n, p in parts.items()}
        out.append({"start": start, "end": end, "peak": round(float(t), 2),
                    "signal": float(total[i]), "features": feats})
    if out:
        best = out[0]["signal"]
        for c in out:
            c["signal"] = c["signal"] / best
    return out


def overlaps(a0, a1, b0, b1, limit=0.35):
    inter = min(a1, b1) - max(a0, b0)
    return inter > limit * min(a1 - a0, b1 - b0)


def dhash(jpeg):
    img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_GRAYSCALE)
    if img is None or img.std() < 12:  # black / flat frames match everything
        return None
    small = cv2.resize(img, (9, 8), interpolation=cv2.INTER_AREA)
    bits = (small[:, 1:] > small[:, :-1]).flatten()
    return int("".join("1" if b else "0" for b in bits), 2)


def moment_hashes(path, peak):
    return [h for h in (dhash(media.frame_jpeg(path, peak + o, 320)) for o in (-3, -1.5, 0, 1.5, 3))
            if h is not None]


def same_moment(a, b, max_bits=4):
    matches = sum(any(bin(x ^ y).count("1") <= max_bits for y in b) for x in a)
    return matches >= 3
