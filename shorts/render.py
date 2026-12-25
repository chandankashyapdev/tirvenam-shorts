"""9:16 rendering with FFmpeg."""
import functools
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np

from . import captions, media
from .signals import HOP

FPS = 30


def has_filter(name):
    out = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True)
    return any(line.split()[1:2] == [name] for line in out.stdout.splitlines())


@functools.lru_cache(maxsize=None)
def pick_encoder(choice="auto"):
    """Test each hardware encoder with a tiny encode; being listed is not enough."""
    options = {
        "h264_nvenc": ["-preset", "p5", "-rc", "vbr", "-cq", "20", "-b:v", "0"],
        "h264_amf": ["-quality", "quality", "-rc", "cqp", "-qp_i", "20", "-qp_p", "22"],
        "h264_qsv": ["-global_quality", "21"],
        "h264_videotoolbox": ["-b:v", "12M", "-allow_sw", "1"],  # macOS hardware encoder
        "libx264": ["-preset", "medium", "-crf", "19"],
    }
    names = list(options) if choice == "auto" else [choice]
    for name in names:
        test = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=640x640:d=0.2",
                               "-c:v", name, "-f", "null", "-"], capture_output=True)
        if test.returncode == 0:
            return name, tuple(options.get(name, []))
    raise RuntimeError(f"no working H.264 encoder among {names}")


def _write_wav(path, samples, sr=48000):
    data = (np.clip(samples, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(sr)
        f.writeframes(data.tobytes())


def make_sfx(folder, sr=48000):
    """Synthesise our own whoosh and impact, so there is nothing to license."""
    rng = np.random.default_rng(7)
    n = int(0.45 * sr)
    noise = np.convolve(rng.standard_normal(n), np.ones(24) / 24, mode="same")
    _write_wav(folder / "whoosh.wav", noise * np.sin(np.linspace(0, np.pi, n)) ** 2 * 1.2)
    t = np.arange(int(0.5 * sr)) / sr
    boom = np.sin(2 * np.pi * (90 * t - 50 * t * t)) * np.exp(-7 * t)
    _write_wav(folder / "impact.wav", boom * 0.6)


def crop_path(centre, start, end):
    """Smoothed horizontal camera keyframes, one every 2 seconds."""
    keys, x = [], None
    for t in np.arange(0, end - start + 2, 2.0):
        a = max(int((start + t - 2) / HOP), 0)
        b = min(int((start + t + 2) / HOP) + 1, len(centre))
        target = float(np.median(centre[a:b])) if b > a else 0.5
        target = 0.5 + (target - 0.5) * 0.7  # games keep the action near the middle
        x = target if x is None else x + float(np.clip(target - x, -0.12, 0.12))
        keys.append((float(t), round(x, 4)))
    return keys


def crop_expression(keys):
    expr = f"{keys[-1][1]}"
    for (t0, x0), (t1, x1) in reversed(list(zip(keys, keys[1:]))):
        expr = f"if(lt(t,{t1}),{x0}+({x1 - x0:.4f})*(t-{t0})/{t1 - t0},{expr})"
    return f"max(0,min(iw-ow,iw*({expr})-ow/2))"


def layout_filter(cfg, info, keys):
    layout = cfg["layout"]
    if info["height"] > info["width"]:  # already vertical
        return "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920[base]"
    if layout == "smart_crop":
        return ("[0:v]crop=w=trunc(ih*9/16/2)*2:h=ih:"
                f"x='{crop_expression(keys)}':y=0,scale=1080:1920[base]")
    if layout == "split":
        x, y, w, h = cfg["facecam"]
        return ("[0:v]split=2[c][g];"
                f"[c]crop=iw*{w}:ih*{h}:iw*{x}:ih*{y},scale=1080:640:force_original_aspect_ratio=increase,"
                "crop=1080:640[top];"
                "[g]scale=1080:1280:force_original_aspect_ratio=increase,crop=1080:1280[bottom];"
                "[top][bottom]vstack[base]")
    if layout != "fit_blur":
        raise ValueError(f"unknown layout {layout}")
    aspect = cfg["foreground_aspect"]
    return ("[0:v]split=2[b][f];"
            "[b]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,boxblur=8:2,"
            "scale=1080:1920,eq=brightness=-0.08[bg];"
            f"[f]crop=w='min(iw,trunc(ih*{aspect}/2)*2)':h=ih,scale=1080:-2[fg];"
            "[bg][fg]overlay=(W-w)/2:(H-h)/2[base]")


def outro_active(cfg, dur):
    """The end card is used only if an image exists and it fits inside the clip."""
    img = cfg.get("outro", {}).get("image")
    secs = min(float(cfg.get("outro", {}).get("seconds", 0)), dur * 0.4)
    return bool(img) and Path(img).is_file() and secs > 0.5


def render(cfg, src, clip, segments, hook, watermark, centre, out):
    info = media.probe(src)
    dur = clip["end"] - clip["start"]
    peak = min(max(clip["peak"] - clip["start"], 0), dur)
    out = Path(out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    encoder, enc_args = pick_encoder(cfg["encoder"])
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "c.ass").write_text(captions.build(segments, clip["start"], clip["end"], hook,
                                                  watermark if cfg["watermark"] else "", cfg["font"]),
                                   encoding="utf-8")
        cmd = ["ffmpeg", "-y", "-v", "error", "-ss", f"{clip['start']:.3f}", "-t", f"{dur:.3f}",
               "-i", str(Path(src).resolve())]
        video = layout_filter(cfg, info, crop_path(centre, clip["start"], clip["end"])) + f";[base]fps={FPS}"
        if cfg["zoom"]:
            p = int(peak * FPS)
            video += (f",zoompan=z='1+0.10*max(0,1-abs(on-{p})/{int(0.8 * FPS)})':"
                      f"x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d=1:s=1080x1920:fps={FPS}")
        use_outro = outro_active(cfg, dur)
        final_label = "[vm]" if use_outro else "[v]"
        video += (f",setsar=1,ass=c.ass,fade=t=in:st=0:d=0.15,fade=t=out:st={dur - 0.3:.2f}:d=0.3,"
                  f"format=yuv420p{final_label}")
        inputs = 1
        audio = []
        if info["has_audio"]:
            audio.append("[0:a]aresample=48000,aformat=channel_layouts=stereo[a0]")
        else:
            audio.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{dur:.3f}[a0]")
        mix = ["[a0]"]
        if cfg["sfx"]:
            make_sfx(tmp)
            for name, at, gain in (("whoosh", 0.0, 0.35), ("impact", max(peak - 0.05, 0), 0.45)):
                cmd += ["-i", str(tmp / f"{name}.wav")]
                ms = int(at * 1000)
                audio.append(f"[{inputs}:a]volume={gain},aformat=channel_layouts=stereo,"
                             f"adelay={ms}|{ms}[s{inputs}]")
                mix.append(f"[s{inputs}]")
                inputs += 1
        if use_outro:
            outro_secs = min(float(cfg["outro"]["seconds"]), dur * 0.4)
            cmd += ["-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.3f}", "-i", str(cfg["outro"]["image"])]
            video += (f";[{inputs}:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
                      f"setsar=1,format=yuv420p[o];"
                      f"[vm][o]overlay=0:0:enable='gte(t,{dur - outro_secs:.3f})',format=yuv420p[v]")
        audio.append(f"{''.join(mix)}amix=inputs={len(mix)}:duration=first:normalize=0,"
                     f"loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000,afade=t=out:st={dur - 0.3:.2f}:d=0.3[a]")
        partial = out.with_suffix(".part.mp4")
        cmd += ["-filter_complex", ";".join([video, *audio]), "-map", "[v]", "-map", "[a]",
                "-c:v", encoder, *enc_args, "-c:a", "aac", "-b:a", "192k", "-t", f"{dur:.3f}",
                "-movflags", "+faststart", str(partial)]
        media.run(cmd, cwd=tmp)
        partial.replace(out)
    return out
