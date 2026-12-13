"""루나 쇼츠 준비 스크립트: 곡 고르기와 한 편씩만 쌓기."""
import importlib.util
import os
import tempfile
import unittest

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("luna_shorts_prep", os.path.join(BASE, "scripts", "luna_shorts_prep.py"))
prep = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(prep)


class PrepTests(unittest.TestCase):
    def setUp(self):
        fd, self.audio = tempfile.mkstemp(suffix=".wav"); os.close(fd)
        self.addCleanup(os.remove, self.audio)

    def t(self, tid, created, **kw):
        base = {"track_id": tid, "title": tid, "created_at": created, "audio_file": self.audio}
        base.update(kw)
        return base

    def test_newest_track_in_public_compilation_first(self):
        tracks = [self.t("old", 1), self.t("new", 3), self.t("nocomp", 4), self.t("mid", 2),
                  self.t("done", 5, shorts={"youtube": {"video_id": "v"}}),
                  self.t("noaudio", 6, audio_file="/nope.wav"), self.t("longform", 7, uploaded_video_id="L")]
        links = {"old": "u1", "new": "u3", "mid": "u2", "done": "x", "noaudio": "x", "longform": "x"}
        picks = prep.candidates(tracks, link=links.get)
        self.assertEqual([(t["track_id"], u) for t, u in picks], [("new", "u3"), ("mid", "u2"), ("old", "u1")])

    def test_waiting_means_queued_but_not_uploaded(self):
        tracks = [self.t("q", 1, shorts={"queued_at": 1.0}), self.t("up", 2, shorts={"queued_at": 1.0, "youtube": {"video_id": "v"}}),
                  self.t("plain", 3)]
        self.assertEqual([t["track_id"] for t in prep.waiting(tracks)], ["q"])


if __name__ == "__main__":
    unittest.main()
