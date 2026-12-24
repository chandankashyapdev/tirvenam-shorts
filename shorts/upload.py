"""YouTube Data API upload with scheduled publishing."""
import datetime as dt
import json
import random
import time
from pathlib import Path
from zoneinfo import ZoneInfo

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
STOP_REASONS = ("quotaExceeded", "uploadLimitExceeded", "rateLimitExceeded", "dailyLimitExceeded")


def credentials(cfg, interactive=False):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    folder = cfg["paths"]["secrets"]
    token, client = folder / "token.json", folder / "client_secret.json"
    if interactive:
        if not client.exists():
            raise FileNotFoundError(f"put your OAuth desktop client file at {client}")
        creds = InstalledAppFlow.from_client_secrets_file(str(client), SCOPES).run_local_server(
            port=0, access_type="offline", prompt="consent")
    else:
        if not token.exists():
            raise RuntimeError("not signed in: run  python -m shorts auth")
        creds = Credentials.from_authorized_user_file(str(token), SCOPES)
        if not creds.valid:
            creds.refresh(Request())
    folder.mkdir(parents=True, exist_ok=True)
    token.write_text(creds.to_json(), encoding="utf-8")
    return creds


def next_slot(cfg, taken, now=None):
    """First free slot at least 30 minutes ahead, respecting per_day. `taken` = ISO strings."""
    pub = cfg["publish"]
    tz = ZoneInfo(pub["timezone"])
    now = now or dt.datetime.now(tz)
    used = [dt.datetime.fromisoformat(t.replace("Z", "+00:00")).astimezone(tz) for t in taken]
    for day in range(pub["days_ahead"] + 1):
        date = now.astimezone(tz).date() + dt.timedelta(days=day)
        if sum(u.date() == date for u in used) >= pub["per_day"]:
            continue
        for slot in sorted(pub["slots"]):
            hour, minute = map(int, slot.split(":"))
            when = dt.datetime(date.year, date.month, date.day, hour, minute, tzinfo=tz)
            if when >= now + dt.timedelta(minutes=30) and all(abs((when - u).total_seconds()) > 60 for u in used):
                return when
    return None


def body(cfg, clip, publish_at):
    return {
        "snippet": {"title": clip["title"], "description": clip["description"],
                    "tags": json.loads(clip["tags"]), "categoryId": cfg["publish"]["category_id"]},
        "status": {"privacyStatus": "private",  # required for publishAt
                   "publishAt": publish_at.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                   "selfDeclaredMadeForKids": cfg["channel"]["made_for_kids"],
                   "containsSyntheticMedia": False},
        "paidProductPlacementDetails": {"hasPaidProductPlacement": False},
    }


def send(service, payload, path, notify):
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload
    media = MediaFileUpload(str(path), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
    request = service.videos().insert(part="snippet,status,paidProductPlacementDetails", body=payload,
                                      media_body=media, notifySubscribers=notify)
    response, failures = None, 0
    while response is None:
        try:
            _, response = request.next_chunk()
            failures = 0
        except (HttpError, OSError) as exc:
            status = getattr(getattr(exc, "resp", None), "status", None)
            if status is not None and status < 500:
                raise
            failures += 1
            if failures > 6:
                raise
            time.sleep(2 ** failures + random.random())
    return response["id"]


def upload_due(cfg, db, service=None):
    # A crash mid-upload may or may not have created the video: never retry blindly.
    for row in db.q("SELECT id FROM clips WHERE status='uploading'"):
        db.update("clips", row["id"], status="check_studio")
        db.log("error", "upload", row["id"], "interrupted upload: check YouTube Studio, then `retry`")
    done = 0
    while True:
        clip = db.one("SELECT * FROM clips WHERE status='approved' ORDER BY score DESC LIMIT 1")
        if not clip:
            break
        taken = [r["publish_at"] for r in db.q(
            "SELECT publish_at FROM clips WHERE publish_at IS NOT NULL AND status IN ('scheduled','check_studio')")]
        slot = next_slot(cfg, taken)
        if slot is None:
            break
        if not Path(clip["path"]).is_file():
            db.update("clips", clip["id"], status="failed")
            db.log("error", "upload", clip["id"], "rendered file is missing")
            continue
        if service is None:
            from googleapiclient.discovery import build
            service = build("youtube", "v3", credentials=credentials(cfg), cache_discovery=False)
        payload = body(cfg, clip, slot)
        db.update("clips", clip["id"], status="uploading", publish_at=payload["status"]["publishAt"],
                  attempts=clip["attempts"] + 1)
        try:
            youtube_id = send(service, payload, clip["path"], cfg["publish"]["notify_subscribers"])
        except Exception as exc:
            text = str(exc)
            limited = any(r in text for r in STOP_REASONS)
            status = "approved" if limited or clip["attempts"] < 2 else "failed"
            db.update("clips", clip["id"], status=status, publish_at=None)
            db.log("error", "upload", clip["id"], text)
            break  # try again on the next run
        db.update("clips", clip["id"], status="scheduled", youtube_id=youtube_id)
        db.log("info", "upload", clip["id"], f"https://youtu.be/{youtube_id} publishes {slot.isoformat()}")
        done += 1
    return done
