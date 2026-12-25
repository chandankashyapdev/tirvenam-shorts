from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parent.parent

DEFAULTS = {
    "paths": {"data": "data", "inbox": "inbox", "url_queue": "queue/urls.txt",
              "templates": "assets/templates", "secrets": "secrets"},
    "channel": {"name": "TirvenamGaming", "game": "", "language": "",
                "made_for_kids": False, "footer": ""},
    "clips": {"per_video": 5, "min_len": 20, "max_len": 60, "lead": 20, "tail": 12,
              "min_gap": 30, "candidates": 60},
    "detect": {"weights": {"loud": 0.8, "onset": 0.5, "motion": 0.6, "flash": 0.4,
                           "speech": 1.0, "events": 1.2, "template": 2.5, "marker": 4.0},
               "audio_events": False, "template_threshold": 0.80,
               "min_vlm_score": 3},
    "whisper": {"model": "small", "device": "auto"},
    "ollama": {"url": "http://127.0.0.1:11434", "model": "qwen3.5:4b", "timeout": 600},
    "render": {"layout": "fit_blur", "foreground_aspect": 1.3333, "facecam": [0.72, 0.02, 0.26, 0.28],
               "font": "Arial Black", "encoder": "auto", "sfx": True, "zoom": True,
               "watermark": True, "outro": {"image": "", "seconds": 4}},
    "publish": {"review_required": True, "timezone": "Asia/Kolkata", "per_day": 2,
                "slots": ["13:00", "19:00", "21:30"], "days_ahead": 3, "category_id": "20",
                "notify_subscribers": True},
}


def _merge(base, extra):
    out = dict(base)
    for key, value in (extra or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def load(path=None):
    path = Path(path) if path else ROOT / "config.yaml"
    user = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    cfg = _merge(DEFAULTS, user)
    base = path.parent.resolve() if path.exists() else ROOT
    for key, value in cfg["paths"].items():
        cfg["paths"][key] = (base / value).resolve()
    outro = cfg["render"]["outro"]
    if outro.get("image"):
        outro["image"] = str((base / outro["image"]).resolve())
    c = cfg["clips"]
    if not 5 <= c["min_len"] <= c["max_len"] <= 180:
        raise ValueError("clips.min_len / max_len must satisfy 5 <= min <= max <= 180")
    if not 1 <= cfg["publish"]["per_day"] <= len(cfg["publish"]["slots"]):
        raise ValueError("publish.per_day must be between 1 and the number of slots")
    return cfg
