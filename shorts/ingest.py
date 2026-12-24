import hashlib
import shutil
from pathlib import Path
from urllib.parse import parse_qs, urlparse


def is_url(source):
    return str(source).lower().startswith(("http://", "https://"))


def source_key(source):
    """Stable key so the same URL in different spellings is not downloaded twice."""
    if not is_url(source):
        return "file:" + str(Path(source).resolve())
    u = urlparse(source)
    host = u.netloc.lower().removeprefix("www.").removeprefix("m.")
    parts = [p for p in u.path.split("/") if p]
    if host == "youtu.be" and parts:
        return "yt:" + parts[0]
    if host == "youtube.com":
        vid = parse_qs(u.query).get("v", [None])[0]
        if not vid and len(parts) > 1 and parts[0] in ("shorts", "live"):
            vid = parts[1]
        if vid:
            return "yt:" + vid
    return "url:" + source


def fingerprint(path, block=4 * 1024 * 1024):
    """Content hash from size + start, middle and end. Survives renames."""
    path = Path(path)
    size = path.stat().st_size
    h = hashlib.sha256(str(size).encode())
    with path.open("rb") as f:
        for offset in (0, max(size // 2 - block // 2, 0), max(size - block, 0)):
            f.seek(offset)
            h.update(f.read(block))
    return h.hexdigest()


def fetch(source, data_dir):
    """Return a local path. URLs are downloaded with yt-dlp (use only videos you own)."""
    if not is_url(source):
        path = Path(source).resolve()
        if not path.is_file():
            raise FileNotFoundError(path)
        return path
    import yt_dlp
    out = data_dir / "downloads"
    out.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(out).free < 10 * 1024**3:
        raise RuntimeError("less than 10 GB free disk space")
    opts = {"format": "bv*[height<=1440]+ba/b[height<=1440]", "merge_output_format": "mp4",
            "outtmpl": str(out / "%(id)s.%(ext)s"), "noplaylist": True, "retries": 10}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(source, download=True)
        return Path(info["requested_downloads"][0]["filepath"])
