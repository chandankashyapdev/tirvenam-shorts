"""Local web UI:  python -m shorts.webui  (then open http://127.0.0.1:8765)"""
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import webbrowser
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import config, media, pipeline
from .db import DB

PORT = 8765
HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
job = {"proc": None, "name": "", "log": deque(maxlen=400)}
guard = threading.Lock()


def running():
    return job["proc"] is not None and job["proc"].poll() is None


def start(cmd, sources=(), noai=False):
    if cmd not in ("process", "watch", "once", "upload", "learn", "doctor", "auth"):
        raise ValueError("unknown command")
    args = [sys.executable, "-u", "-m", __package__, "watch" if cmd == "once" else cmd]
    if cmd == "once":
        args.append("--once")
    if cmd == "process":
        if not sources:
            raise ValueError("give a file path or URL")
        args += (["--no-ai"] if noai else []) + ["--", *sources]
    with guard:
        if running():
            raise ValueError("another task is running; stop it first")
        job["log"].clear()
        job["name"] = cmd
        job["proc"] = subprocess.Popen(
            args, cwd=config.ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", start_new_session=os.name != "nt",
            env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        threading.Thread(target=lambda p: job["log"].extend(iter(p.stdout.readline, "")),
                         args=(job["proc"],), daemon=True).start()


def stop():
    if not running():
        return
    pid = job["proc"].pid
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True)
    else:
        os.killpg(pid, signal.SIGTERM)  # also stops ffmpeg


def state(cfg, db):
    queue = Path(cfg["paths"]["url_queue"])
    inbox = cfg["paths"]["inbox"]
    inbox.mkdir(parents=True, exist_ok=True)
    return {
        "clips": [dict(r) for r in db.q(
            "SELECT id,status,score,category,reason,title,publish_at,youtube_id,end-start AS secs "
            "FROM clips ORDER BY id DESC")],
        "errors": [f"{r['stage']} {r['ref']}: {r['message'][:200]}" for r in
                   db.q("SELECT * FROM events WHERE level='error' ORDER BY id DESC LIMIT 5")],
        "inbox": [str(p) for p in sorted(inbox.iterdir())
                  if p.suffix.lower() in pipeline.VIDEO_EXT and not p.name.startswith(".")],
        "queue": queue.read_text(encoding="utf-8-sig") if queue.exists() else "",
        "job": job["name"], "running": running(), "log": "".join(job["log"]),
    }


def clip_action(db, d):
    row = db.one("SELECT * FROM clips WHERE id=?", (d["id"],))
    action, status = d["action"], row["status"] if row else None
    editable = status in ("review", "approved", "rejected", "failed")
    if action in ("approve", "reject") and editable:
        good = action == "approve"
        db.update("clips", row["id"], status="approved" if good else "rejected", verdict=int(good))
    elif action == "retry" and status in ("failed", "check_studio"):
        db.update("clips", row["id"], status="approved", publish_at=None, attempts=0)
    elif action == "title" and editable:
        title = d["title"].replace("<", "").replace(">", "").strip()[:100]
        if title:
            db.update("clips", row["id"], title=title)
    else:
        raise ValueError(f"cannot {action} a clip with status {status}")


class Handler(BaseHTTPRequestHandler):
    cfg = None

    def log_message(self, *args):
        pass

    def reply(self, data, code=200, kind="application/json"):
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.headers.get("Host") not in HOSTS:
            return self.reply({"error": "forbidden"}, 403)
        path = urlparse(self.path).path
        if path == "/":
            page = Path(__file__).with_name("webui.html").read_bytes()
            return self.reply(page, kind="text/html; charset=utf-8")
        db = DB(self.cfg["paths"]["data"] / "shorts.db")
        try:
            if path == "/api/state":
                return self.reply(state(self.cfg, db))
            m = re.fullmatch(r"/(video|thumb)/(\d+)", path)
            row = m and db.one("SELECT path FROM clips WHERE id=?", (int(m[2]),))
        finally:
            db.con.close()
        if not row or not Path(row["path"]).is_file():
            return self.reply({"error": "not found"}, 404)
        clip = Path(row["path"])
        if m[1] == "thumb":
            return self.thumb(clip)
        self.video(clip)

    def thumb(self, clip):
        """Poster image for the review card. The first frame of a clip is black (fade-in),
        so take a frame a moment in and cache it next to the clip."""
        jpg = clip.with_suffix(".jpg")
        if not jpg.is_file():
            try:
                t = min(1.5, media.probe(clip)["duration"] / 3)
                jpg.write_bytes(media.frame_jpeg(clip, t, width=360))
            except (RuntimeError, OSError, KeyError, ValueError):
                return self.reply({"error": "no thumbnail"}, 404)
        return self.reply(jpg.read_bytes(), kind="image/jpeg")

    def video(self, path):
        size = path.stat().st_size
        m = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
        a = int(m[1]) if m else 0
        b = min(int(m[2]), size - 1) if m and m[2] else size - 1
        self.send_response(206 if m else 200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(b - a + 1))
        if m:
            self.send_header("Content-Range", f"bytes {a}-{b}/{size}")
        self.end_headers()
        try:
            with path.open("rb") as f:
                f.seek(a)
                left = b - a + 1
                while left > 0 and (chunk := f.read(min(left, 1 << 20))):
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass  # browser stopped loading

    def do_POST(self):
        # the custom header stops other websites from sending commands here
        if self.headers.get("Host") not in HOSTS or self.headers.get("X-Shorts") != "1":
            return self.reply({"error": "forbidden"}, 403)
        url = urlparse(self.path)
        length = int(self.headers.get("Content-Length", 0))
        try:
            if url.path == "/api/upload":
                name = Path(parse_qs(url.query)["name"][0]).name
                if Path(name).suffix.lower() not in pipeline.VIDEO_EXT:
                    raise ValueError("not a video file")
                target = self.cfg["paths"]["inbox"] / name
                if target.exists():
                    raise ValueError("a file with this name is already in the inbox")
                part = target.with_name(name + ".part")
                with part.open("wb") as f:
                    shutil.copyfileobj(_Limited(self.rfile, length), f)
                part.replace(target)
                return self.reply({"ok": True})
            d = json.loads(self.rfile.read(length) or "{}")
            if url.path == "/api/run":
                start(d["cmd"], d.get("sources", []), d.get("noai", False))
            elif url.path == "/api/stop":
                stop()
            elif url.path == "/api/queue":
                q = Path(self.cfg["paths"]["url_queue"])
                q.parent.mkdir(parents=True, exist_ok=True)
                q.write_text(d["text"], encoding="utf-8")
            elif url.path == "/api/clip":
                db = DB(self.cfg["paths"]["data"] / "shorts.db")
                try:
                    clip_action(db, d)
                finally:
                    db.con.close()
            else:
                return self.reply({"error": "not found"}, 404)
            self.reply({"ok": True})
        except (ValueError, KeyError, OSError) as exc:
            self.reply({"error": str(exc)}, 400)


class _Limited:
    """Read only the request body, not beyond it."""

    def __init__(self, f, n):
        self.f, self.n = f, n

    def read(self, size=1 << 20):
        chunk = self.f.read(min(size, self.n)) if self.n else b""
        self.n -= len(chunk)
        return chunk


def main():
    Handler.cfg = config.load()
    Handler.cfg["paths"]["inbox"].mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"Open http://127.0.0.1:{PORT}  (Ctrl+C to quit)")
    webbrowser.open(f"http://127.0.0.1:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop()


if __name__ == "__main__":
    main()
