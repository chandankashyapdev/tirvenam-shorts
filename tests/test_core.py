import datetime as dt
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from shorts import captions, config, detect, ingest, llm, pipeline, transcribe, upload
from shorts.db import DB


class Units(unittest.TestCase):
    def setUp(self):
        self.cfg = config.load(Path("does-not-exist.yaml"))

    def test_same_url_same_key(self):
        keys = {ingest.source_key(u) for u in (
            "https://www.youtube.com/watch?v=abc123&t=5", "https://youtu.be/abc123?si=x",
            "https://m.youtube.com/live/abc123")}
        self.assertEqual(keys, {"yt:abc123"})

    def test_window_respects_limits(self):
        for peak in (0, 5, 300, 598, 600):
            a, b = detect.window(peak, 600, self.cfg["clips"], [])
            self.assertTrue(20 <= b - a <= 60 and 0 <= a and b <= 600, (peak, a, b))

    def test_window_does_not_cut_speech(self):
        a, b = detect.window(100, 600, self.cfg["clips"],
                             [{"start": 78, "end": 82}, {"start": 110, "end": 114}])
        self.assertTrue(a <= 78 and b >= 114)

    def test_schedule(self):
        tz = ZoneInfo("Asia/Kolkata")
        now = dt.datetime(2026, 12, 24, 12, 45, tzinfo=tz)
        first = upload.next_slot(self.cfg, [], now)
        self.assertEqual(first.strftime("%d %H:%M"), "24 19:00")  # 13:00 is < 30 min away
        taken = [first.isoformat(), first.replace(hour=21, minute=30).isoformat()]
        self.assertEqual(upload.next_slot(self.cfg, taken, now).strftime("%d %H:%M"), "25 13:00")

    def test_metadata_is_sanitised(self):
        m = llm.clean_meta({"title": "<b>" + "x" * 200, "tags": ["a" * 40] * 40,
                            "hashtags": ["#epic win!"]}, "Chan", "Game", "kill")
        self.assertLessEqual(len(m["title"]), 100)
        self.assertNotIn("<", m["title"])
        self.assertLess(sum(len(t) + 3 for t in m["tags"]), 500)
        self.assertIn("#epicwin", m["description"])

    def test_current_word_is_highlighted(self):
        seg = [{"start": 1, "end": 2, "text": "", "words": [{"start": 1, "end": 2, "word": "gg"}]}]
        self.assertIn(r"{\c&H00FFFF&}GG", captions.build(seg, 0, 10, "", "", "Arial"))

    def test_captions_cannot_inject_ass_codes(self):
        seg = [{"start": 1, "end": 2, "text": "", "words": [{"start": 1, "end": 2, "word": "{\\pos(0,0)}hi"}]}]
        self.assertNotIn("{\\pos", captions.build(seg, 0, 10, "", "", "Arial"))


class Selection(unittest.TestCase):
    """select() must keep judging until per_video clips survive, not stop at a fixed pool."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = config.load(Path(self.tmp.name) / "none.yaml")
        self.cfg["clips"]["per_video"] = 3
        self.db = DB(Path(self.tmp.name) / "s.db")
        self.vid = self.db.insert("videos", source="x", source_key="x", status="working")

    def tearDown(self):
        self.db.con.close()
        self.tmp.cleanup()

    def cand(self, start, score, category="kill"):
        return {"start": start, "end": start + 30, "peak": start + 10, "signal": 1.0, "features": {},
                "verdict": {"score": score, "category": category, "what_happens": "x"}}

    def judge_by_start(self, verdicts):
        # select() clears c["verdict"] before judging, so look the verdict up by start time instead
        return lambda cfg, path, c, segments, game: verdicts[c["start"]]

    def test_rejected_candidates_are_replaced(self):
        cands = [self.cand(i * 100, 9 if i >= 6 else 1) for i in range(10)]  # first 6 score low
        verdicts = {c["start"]: c["verdict"] for c in cands}
        with mock.patch.object(pipeline.llm, "available", return_value=True), \
             mock.patch.object(pipeline.llm, "judge", side_effect=self.judge_by_start(verdicts)), \
             mock.patch.object(pipeline.detect, "moment_hashes", return_value=[]):
            keep, _ = pipeline.select(self.cfg, self.db, self.vid, "x.mp4",
                                      [dict(c) for c in cands], [], True)
        self.assertEqual(len(keep), 3)
        self.assertTrue(all(k["verdict"]["score"] >= 3 for k in keep))

    def test_repeat_inside_same_batch_is_dropped(self):
        a = self.cand(100, 9)
        b = self.cand(110, 8)  # overlaps a
        verdicts = {a["start"]: a["verdict"], b["start"]: b["verdict"]}
        with mock.patch.object(pipeline.llm, "available", return_value=True), \
             mock.patch.object(pipeline.llm, "judge", side_effect=self.judge_by_start(verdicts)), \
             mock.patch.object(pipeline.detect, "moment_hashes", return_value=[]):
            keep, _ = pipeline.select(self.cfg, self.db, self.vid, "x.mp4", [a, b], [], True)
        self.assertEqual(len(keep), 1)


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg not installed")
class EndToEnd(unittest.TestCase):
    """Real FFmpeg; Whisper, Ollama and YouTube are replaced by stubs."""

    def test_pipeline_and_upload(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            src = d / "game.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=90",
                            "-f", "lavfi", "-i", "sine=f=200:d=90", "-af",
                            "volume='if(between(t,50,55),1,0.05)':eval=frame", "-c:v", "libx264",
                            "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(src)], check=True)
            (d / "config.yaml").write_text("clips: {per_video: 1}\npublish: {review_required: false}\n")
            cfg = config.load(d / "config.yaml")
            db = DB(cfg["paths"]["data"] / "t.db")
            words = [{"start": 50 + i * .4, "end": 50.3 + i * .4, "word": w}
                     for i, w in enumerate("oh no what a clutch".split())]
            segs = [{"start": 50, "end": 52, "text": "oh no what a clutch!", "words": words}]
            verdict = {"what_happens": "a clutch win", "category": "clutch", "has_payoff": True, "score": 8}
            meta = {"hook": "No way", "title": "1 HP clutch", "description": "d", "tags": [], "hashtags": []}
            with mock.patch.object(transcribe, "transcribe", return_value=segs), \
                 mock.patch.object(llm, "available", return_value=True), \
                 mock.patch.object(llm, "unload"), \
                 mock.patch.object(llm, "chat", side_effect=lambda c, p, schema, images=():
                                   dict(verdict if schema is llm.JUDGE_SCHEMA else meta)):
                self.assertEqual(len(pipeline.process(cfg, db, str(src))), 1)
                self.assertEqual(pipeline.process(cfg, db, str(src)), [])
            clip = db.one("SELECT * FROM clips")
            self.assertEqual((clip["status"], clip["category"]), ("approved", "clutch"))
            self.assertTrue(Path(clip["path"]).stat().st_size > 10000)
            with mock.patch.object(upload, "send", return_value="VIDEOID") as send:
                self.assertEqual(upload.upload_due(cfg, db, service=object()), 1)
                self.assertEqual(upload.upload_due(cfg, db, service=object()), 0)
            status = send.call_args[0][1]["status"]
            self.assertEqual(status["privacyStatus"], "private")
            self.assertTrue(status["publishAt"].endswith("Z"))
            self.assertEqual(db.one("SELECT status FROM clips")["status"], "scheduled")
            db.con.close()


if __name__ == "__main__":
    unittest.main()
