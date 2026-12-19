"""주간 컴필레이션 재생목록 자동 선택(2026-12-19)."""
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
spec = importlib.util.spec_from_file_location("upload_luna_compilation_pl", ROOT / "scripts" / "upload_luna_compilation.py")
upload = importlib.util.module_from_spec(spec)
spec.loader.exec_module(upload)

SLEEP = upload.PLAYLISTS["sleep"][0]
STUDY = upload.PLAYLISTS["study"][0]
LOFI = upload.PLAYLISTS["lofi"][0]


def meta(title, theme="calm_instrumental"):
    return {"youtube_title": title + " | 루나의 심야 서재", "theme": theme}


class PickPlaylistTest(unittest.TestCase):
    def test_purpose_word_in_title_wins(self):
        self.assertEqual(upload.pick_playlist(meta("공부할 때 듣는 밤의 연주곡", "city_night"))[0], STUDY)
        self.assertEqual(upload.pick_playlist(meta("잠들기 전 듣는 피아노", "city_night"))[0], SLEEP)

    def test_channel_name_in_title_is_ignored(self):
        # '루나의 심야 서재'의 '서재'가 집중·서재 재생목록으로 끌어가지 않게
        self.assertEqual(upload.pick_playlist(meta("불 꺼진 도시의 밤 시티팝", "city_night"))[0], LOFI)

    def test_theme_fallback(self):
        self.assertEqual(upload.pick_playlist(meta("생각을 비우는 밤의 연주곡 (피아노·로파이)"))[0], SLEEP)
        self.assertEqual(upload.pick_playlist(meta("밤에 혼자 듣는 감성 보컬", "kindie_vocal"))[0], LOFI)

    def test_unknown_theme_gives_none(self):
        pid, name, why = upload.pick_playlist(meta("눈 내리는 겨울밤", "mystery"))
        self.assertIsNone(pid)
        self.assertIn("없음", why)


class AddMissingPlaylistTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.res = Path(self.tmp.name) / "upload_result.json"

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, **kw):
        self.res.write_text(json.dumps({"video_id": "vid1", "playlist_added": False, "playlist_id": None, **kw}))

    def test_dry_run_changes_nothing(self):
        self.write()
        calls = []
        out = upload.add_missing_playlist(self.res, meta("밤의 연주곡"), False, adder=lambda p, v: calls.append(1))
        self.assertIn("dry-run", out)
        self.assertEqual(calls, [])
        self.assertFalse(json.loads(self.res.read_text())["playlist_added"])

    def test_execute_adds_and_records(self):
        self.write()
        calls = []
        out = upload.add_missing_playlist(self.res, meta("밤의 연주곡"), True,
                                          adder=lambda p, v: calls.append((p, v)) or {"status": "success"})
        self.assertEqual(calls, [(SLEEP, "vid1")])
        saved = json.loads(self.res.read_text())
        self.assertTrue(saved["playlist_added"])
        self.assertEqual(saved["playlist_id"], SLEEP)
        self.assertIn("success", out)

    def test_already_added_is_left_alone(self):
        self.write(playlist_added=True, playlist_id=STUDY)
        calls = []
        out = upload.add_missing_playlist(self.res, meta("밤의 연주곡"), True, adder=lambda p, v: calls.append(1))
        self.assertEqual(calls, [])
        self.assertIn("이미", out)


if __name__ == "__main__":
    unittest.main()
