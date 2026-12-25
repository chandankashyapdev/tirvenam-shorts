import json
from pathlib import Path

import numpy as np

from . import detect, ingest, llm, media, render, signals, transcribe

VIDEO_EXT = {".mp4", ".mkv", ".mov", ".webm", ".flv", ".avi"}


def register(db, source, cfg):
    """Return the video row to process, or None if it was already handled."""
    key = ingest.source_key(source)
    row = db.one("SELECT * FROM videos WHERE source_key=?", (key,))
    if row and (row["status"] == "done" or row["attempts"] >= 3):
        return None
    if not row:
        vid = db.insert("videos", source=str(source), source_key=key, status="new")
        row = db.one("SELECT * FROM videos WHERE id=?", (vid,))
    return row


def analyse(cfg, db, path, info, use_ai):
    n = signals.bins_for(info["duration"])
    pcm = signals.audio_pcm(path) if info["has_audio"] else np.zeros(0, np.float32)
    sig = {}
    sig["loud"], sig["onset"] = signals.audio_signals(pcm, n)
    templates = signals.load_templates(cfg["paths"]["templates"], cfg["channel"]["game"])
    sig["motion"], sig["flash"], sig["template"], centre = signals.video_signals(
        path, n, templates, cfg["detect"]["template_threshold"])
    segments = []
    if use_ai and info["has_audio"]:
        segments = transcribe.transcribe(path, cfg["whisper"], cfg["channel"]["language"])
    sig["speech"] = signals.speech_signal(segments, n)
    sig["marker"] = signals.marker_signal(path, n)
    if cfg["detect"]["audio_events"] and len(pcm):
        try:
            sig["events"] = signals.event_signal(pcm, n)
        except ImportError as exc:
            db.log("warn", "events", "-", f"audio events off, install requirements-events.txt ({exc})")
    return sig, segments, centre


def is_repeat(db, video_id, cand, hashes, kept=()):
    """True if the candidate overlaps or repeats a clip already made or already kept in this run."""
    for other in kept:
        if detect.overlaps(cand["start"], cand["end"], other["start"], other["end"]):
            return True
        if detect.same_moment(hashes, other["hashes"]):
            return True
    for row in db.q("SELECT * FROM clips WHERE status!='failed'"):
        if row["video_id"] == video_id:
            if detect.overlaps(cand["start"], cand["end"], row["start"], row["end"]):
                return True
        elif detect.same_moment(hashes, json.loads(row["hashes"] or "[]")):
            return True
    return False


def select(cfg, db, video_id, path, cands, segments, use_ai, weights_sum=None):
    """Judge the whole candidate pool, then keep the best ones that are not repeats.

    Stops only when `per_video` clips are kept, so a rejected candidate is replaced by the next
    one instead of leaving the video short. The log says why each rejected candidate was dropped.
    """
    have_llm = use_ai and llm.available(cfg["ollama"])
    if use_ai and not have_llm:
        db.log("warn", "judge", video_id, "Ollama model not available: signal-only ranking, review required")
    min_score = cfg["detect"]["min_vlm_score"]
    stats = {"judge_error": 0, "menu": 0, "low_score": 0, "repeat": 0}
    for c in cands:
        c["verdict"] = None
        if have_llm:
            try:
                c["verdict"] = llm.judge(cfg["ollama"], path, c, segments, cfg["channel"]["game"])
            except Exception as exc:
                stats["judge_error"] += 1
                db.log("warn", "judge", video_id, exc)
        v = c["verdict"]
        c["score"] = 0.5 * c["signal"] + 0.5 * v["score"] / 10 if v else c["signal"] * 0.5
    keep = []
    for c in sorted(cands, key=lambda c: c["score"], reverse=True):
        v = c["verdict"]
        forced = c["features"].get("marker", 0) > 0
        if v and not forced:
            if v["category"] == "menu":
                stats["menu"] += 1
                continue
            if v["score"] < min_score:
                stats["low_score"] += 1
                continue
        c["hashes"] = detect.moment_hashes(path, c["peak"])
        if is_repeat(db, video_id, c, c["hashes"], keep):
            stats["repeat"] += 1
            continue
        keep.append(c)
        if len(keep) >= cfg["clips"]["per_video"]:
            break
    db.log("info", "judge", video_id,
           f"kept {len(keep)} of {len(cands)} candidates (per_video={cfg['clips']['per_video']}); "
           f"dropped: {stats}")
    return keep, have_llm


def process(cfg, db, source, use_ai=True):
    row = register(db, source, cfg)
    if row is None:
        print(f"skip (already processed or failed 3 times): {source}")
        return []
    vid = row["id"]
    db.update("videos", vid, status="working", attempts=row["attempts"] + 1)
    try:
        path = ingest.fetch(source, cfg["paths"]["data"])
        fp = ingest.fingerprint(path)
        twin = db.one("SELECT * FROM videos WHERE fingerprint=? AND id!=?", (fp, vid))
        if twin:
            db.update("videos", vid, status="done", path=str(path))
            db.log("info", "ingest", vid, f"same file as video {twin['id']}; skipped")
            return []
        info = media.probe(path)
        db.update("videos", vid, fingerprint=fp, path=str(path), duration=info["duration"])
        sig, segments, centre = analyse(cfg, db, path, info, use_ai)
        ccfg = cfg["clips"]
        cands = detect.candidates(sig, cfg["detect"]["weights"], info["duration"], segments, ccfg,
                                  ccfg["candidates"])
        keep, have_llm = select(cfg, db, vid, path, cands, segments, use_ai)
        made = [make_clip(cfg, db, vid, path, c, segments, centre, have_llm) for c in keep]
        if have_llm:
            llm.unload(cfg["ollama"])
        made = [m for m in made if m]
        if keep and not made:
            raise RuntimeError("every clip failed to render")
        db.update("videos", vid, status="done")
        db.log("info", "process", vid, f"{len(made)} clips from {len(cands)} candidates")
        return made
    except Exception as exc:
        db.update("videos", vid, status="failed")
        db.log("error", "process", vid, f"{type(exc).__name__}: {exc}")
        return []


def make_clip(cfg, db, vid, path, c, segments, centre, have_llm):
    channel, game = cfg["channel"]["name"], cfg["channel"]["game"]
    verdict = c["verdict"] or {"category": "highlight", "what_happens": "a high-energy gameplay moment"}
    meta = None
    if have_llm:
        try:
            meta = llm.metadata(cfg["ollama"], channel, game, verdict,
                                llm.spoken(segments, c["start"], c["end"]), cfg["channel"]["footer"])
        except Exception as exc:
            db.log("warn", "metadata", vid, exc)
    meta = meta or llm.clean_meta({"title": f"{game or 'Gameplay'} highlight | {channel}",
                                   "hook": "Watch this", "description": f"Gameplay from {channel}."},
                                  channel, game, verdict["category"], cfg["channel"]["footer"])
    out = cfg["paths"]["data"] / "clips" / f"v{vid}_{int(c['start'])}-{int(c['end'])}.mp4"
    try:
        render.render(cfg["render"], path, c, segments, meta["hook"], channel, centre, out)
    except Exception as exc:
        db.log("error", "render", vid, exc)
        return None
    auto = have_llm and not cfg["publish"]["review_required"]
    cid = db.insert("clips", video_id=vid, start=c["start"], end=c["end"], peak=c["peak"],
                    score=round(c["score"], 4), category=verdict["category"],
                    reason=verdict["what_happens"], features=c["features"], hashes=c["hashes"],
                    path=str(out), title=meta["title"], description=meta["description"],
                    tags=meta["tags"], status="approved" if auto else "review")
    return cid


def learn(cfg, db):
    """Re-weight the signals from your approve / reject decisions (small logistic regression)."""
    rows = db.q("SELECT features, verdict FROM clips WHERE verdict IS NOT NULL")
    good = sum(r["verdict"] for r in rows)
    if len(rows) < 40 or good < 10 or len(rows) - good < 10:
        print(f"need 40+ reviews with 10+ of each kind; have {len(rows)} ({good} approved)")
        return None
    base = cfg["detect"]["weights"]
    names = list(base)
    x = np.array([[json.loads(r["features"]).get(n, 0) for n in names] for r in rows])
    y = np.array([r["verdict"] for r in rows], float)
    prior = np.array([base[n] for n in names], float)
    w, bias = prior.copy(), 0.0
    for _ in range(3000):
        p = 1 / (1 + np.exp(-(x @ w + bias)))
        w -= 0.1 * (x.T @ (p - y) / len(y) + 0.05 * (w - prior))
        bias -= 0.1 * float(np.mean(p - y))
    learned = {n: round(float(max(v, 0)), 3) for n, v in zip(names, w)}
    print("Paste under detect.weights in config.yaml:")
    for name, value in learned.items():
        print(f"    {name}: {value}")
    return learned


def scan_queue(cfg):
    sources = []
    inbox = cfg["paths"]["inbox"]
    inbox.mkdir(parents=True, exist_ok=True)
    import time
    for p in sorted(inbox.iterdir()):
        # skip files that OBS or a copy is still writing
        # "._name.mp4" files are macOS metadata, not videos
        if not p.name.startswith(".") and p.suffix.lower() in VIDEO_EXT and time.time() - p.stat().st_mtime > 120:
            sources.append(str(p))
    q = Path(cfg["paths"]["url_queue"])
    if q.exists():
        sources += [s.strip() for s in q.read_text(encoding="utf-8-sig").splitlines()
                    if s.strip() and not s.startswith("#")]
    return sources
