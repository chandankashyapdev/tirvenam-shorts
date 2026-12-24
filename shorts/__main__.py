import argparse
import os
import shutil
import subprocess
import sys
import time

from . import config, llm, pipeline, render, upload
from .db import DB


class Lock:
    """One background run at a time. The OS releases it if the process dies."""

    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.f = open(path, "a+")

    def __enter__(self):
        try:
            if os.name == "nt":
                import msvcrt
                self.f.seek(0)
                msvcrt.locking(self.f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            sys.exit("another run is already active")

    def __exit__(self, *exc):
        self.f.close()


def open_file(path):
    if os.name == "nt":
        os.startfile(path)
    elif sys.platform == "darwin":
        subprocess.run(["open", path], check=False)
    else:
        subprocess.run(["xdg-open", path], check=False)


def review(db):
    rows = db.q("SELECT * FROM clips WHERE status='review' ORDER BY score DESC")
    if not rows:
        print("nothing to review")
    for r in rows:
        print(f"\n#{r['id']} {r['category']} score {r['score']:.2f}  {r['end'] - r['start']:.0f}s\n"
              f"  {r['reason']}\n  title: {r['title']}\n  {r['path']}")
        open_file(r["path"])
        while True:
            a = input("[y] approve  [n] reject  [t] edit title  [s] skip  [q] quit: ").strip().lower()
            if a == "t":
                title = input("new title: ").replace("<", "").replace(">", "").strip()[:100]
                if title:
                    db.update("clips", r["id"], title=title)
                continue
            break
        if a == "q":
            return
        if a in ("y", "n"):
            db.update("clips", r["id"], status="approved" if a == "y" else "rejected", verdict=int(a == "y"))


def doctor(cfg):
    ok = True

    def check(name, good, fix=""):
        nonlocal ok
        ok &= bool(good)
        print(f"{'OK  ' if good else 'FAIL'} {name}" + ("" if good else f"  -> {fix}"))

    mac = sys.platform == "darwin"
    ffmpeg_fix = "brew install ffmpeg-full" if mac else "winget install Gyan.FFmpeg"
    check("ffmpeg", shutil.which("ffmpeg"), ffmpeg_fix)
    check("ffprobe", shutil.which("ffprobe"), ffmpeg_fix)
    if shutil.which("ffmpeg"):
        check("ffmpeg caption filter (libass)", render.has_filter("ass"), ffmpeg_fix)
    check("deno (for YouTube downloads)", shutil.which("deno"),
          "brew install deno" if mac else "winget install DenoLand.Deno")
    for module in ("cv2", "faster_whisper", "yt_dlp", "googleapiclient", "google_auth_oauthlib"):
        try:
            __import__(module)
            check(module, True)
        except ImportError:
            check(module, False, "pip install -r requirements.txt")
    check(f"Ollama model {cfg['ollama']['model']}", llm.available(cfg["ollama"]),
          f"start Ollama, then: ollama pull {cfg['ollama']['model']}")
    if shutil.which("ffmpeg"):
        print("     video encoder:", render.pick_encoder(cfg["render"]["encoder"])[0])
    check("YouTube sign-in", (cfg["paths"]["secrets"] / "token.json").exists(), "python -m shorts auth")
    return ok


def run_once(cfg, db, use_ai=True):
    for source in pipeline.scan_queue(cfg):
        if pipeline.register(db, source, cfg) is not None:
            pipeline.process(cfg, db, source, use_ai)
    if db.one("SELECT 1 FROM clips WHERE status IN ('approved','uploading')"):
        try:
            upload.upload_due(cfg, db)
        except Exception as exc:
            db.log("error", "upload", "-", exc)


def main(argv=None):
    p = argparse.ArgumentParser(prog="shorts", description="Local gaming Shorts generator")
    p.add_argument("--config")
    sub = p.add_subparsers(dest="cmd", required=True)
    pr = sub.add_parser("process", help="make clips from files or URLs")
    pr.add_argument("sources", nargs="+")
    pr.add_argument("--no-ai", action="store_true", help="signals only (quick test)")
    w = sub.add_parser("watch", help="process inbox + URL queue and upload, repeatedly")
    w.add_argument("--every", type=int, default=15, help="minutes")
    w.add_argument("--once", action="store_true")
    for name in ("review", "status", "upload", "auth", "doctor", "learn"):
        sub.add_parser(name)
    for name in ("approve", "reject", "retry"):
        sub.add_parser(name).add_argument("ids", nargs="+", type=int)
    args = p.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):  # Hindi titles must not crash a cp1252 console
        stream.reconfigure(errors="replace")
    cfg = config.load(args.config)
    if args.cmd == "doctor":
        sys.exit(0 if doctor(cfg) else 1)
    if args.cmd == "auth":
        upload.credentials(cfg, interactive=True)
        print("signed in")
        return
    db = DB(cfg["paths"]["data"] / "shorts.db")
    lock = Lock(cfg["paths"]["data"] / "run.lock")
    if args.cmd == "process":
        with lock:
            for source in args.sources:
                pipeline.process(cfg, db, source, not args.no_ai)
    elif args.cmd == "watch":
        with lock:
            while True:
                try:
                    run_once(cfg, db)
                except Exception as exc:
                    db.log("error", "watch", "-", exc)
                if args.once:
                    break
                time.sleep(args.every * 60)
    elif args.cmd == "upload":
        with lock:
            print(upload.upload_due(cfg, db), "uploaded")
    elif args.cmd == "review":
        review(db)
    elif args.cmd == "learn":
        pipeline.learn(cfg, db)
    elif args.cmd == "status":
        for r in db.q("SELECT id,status,score,category,publish_at,title FROM clips ORDER BY id"):
            print(f"{r['id']:>4} {r['status']:<12} {r['score']:.2f} {r['category']:<10} {r['publish_at'] or '-':<21} {r['title']}")
        for r in db.q("SELECT * FROM events WHERE level='error' ORDER BY id DESC LIMIT 5"):
            print("recent error:", r["stage"], r["ref"], r["message"][:200])
    else:
        for i in args.ids:
            if args.cmd == "retry":
                db.update("clips", i, status="approved", publish_at=None, attempts=0)
            else:
                good = args.cmd == "approve"
                db.update("clips", i, status="approved" if good else "rejected", verdict=int(good))


if __name__ == "__main__":
    main()
