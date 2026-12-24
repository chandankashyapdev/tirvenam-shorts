import json
import subprocess


def run(cmd, **kw):
    proc = subprocess.run(cmd, capture_output=True, **kw)
    if proc.returncode:
        err = proc.stderr.decode("utf-8", "replace")[-1500:]
        raise RuntimeError(f"{cmd[0]} failed: {err}")
    return proc.stdout


def probe(path):
    out = json.loads(run(["ffprobe", "-v", "error", "-print_format", "json",
                          "-show_format", "-show_streams", str(path)]))
    video = next((s for s in out["streams"] if s["codec_type"] == "video"), None)
    if not video:
        raise ValueError(f"no video stream in {path}")
    return {"duration": float(out["format"]["duration"]),
            "width": int(video["width"]), "height": int(video["height"]),
            "has_audio": any(s["codec_type"] == "audio" for s in out["streams"])}


def frame_jpeg(path, t, width=512):
    return run(["ffmpeg", "-v", "error", "-ss", f"{max(t, 0):.2f}", "-i", str(path), "-frames:v", "1",
                "-vf", f"scale={width}:-2", "-f", "image2pipe", "-vcodec", "mjpeg",
                "-strict", "unofficial", "-"])
