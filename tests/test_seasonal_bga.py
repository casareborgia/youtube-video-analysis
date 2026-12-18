"""W4: 계절판 방 — 켜져 있고 그림이 있을 때만 쓰고, 아니면 지금 방 (2026-12-19)."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import luna_engine  # noqa: E402


class SeasonalBgaTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.dp = patch.object(luna_engine, "BGA_ASSETS_DIR", self.tmp)
        self.dp.start()
        for name in ("thumb_piano_cat.jpg", "bga_piano_moonlight.mp4"):
            with open(os.path.join(self.tmp, name), "wb") as f:
                f.write(b"x" * 200_000)

    def tearDown(self):
        self.dp.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def put(self, name):
        with open(os.path.join(self.tmp, name), "wb") as f:
            f.write(b"w" * 200_000)

    def enable(self, *seasons):
        with open(os.path.join(self.tmp, "seasons.json"), "w", encoding="utf-8") as f:
            json.dump({"enabled": list(seasons)}, f)

    def test_scene_maps_to_winter(self):
        for scene in ("눈 내리는 겨울밤", "크리스마스 밤", "한 해를 보내는 연말 밤", "겨울밤"):
            self.assertEqual(luna_engine.season_from_scene(scene), "winter", scene)
        self.assertIsNone(luna_engine.season_from_scene("봄밤"))
        self.assertIsNone(luna_engine.season_from_scene(None))

    def test_winter_room_only_when_enabled_and_picture_exists(self):
        res = luna_engine.resolve_signature_bga("piano", season="winter")
        self.assertIsNone(res["season"])                                  # 그림 없음
        self.put("thumb_piano_cat_winter.jpg"); self.put("bga_piano_moonlight_winter.mp4")
        res = luna_engine.resolve_signature_bga("piano", season="winter")
        self.assertIsNone(res["season"])                                  # 아직 안 켬
        self.assertTrue(res["video_path"].endswith("bga_piano_moonlight.mp4"))
        self.enable("winter")
        res = luna_engine.resolve_signature_bga("piano", season="winter")
        self.assertEqual(res["season"], "winter")
        self.assertTrue(res["video_path"].endswith("bga_piano_moonlight_winter.mp4"))
        self.assertTrue(res["thumbnail_path"].endswith("thumb_piano_cat_winter.jpg"))
        self.assertIn("겨울", res["room_name"])
        self.assertIsNone(luna_engine.resolve_signature_bga("piano")["season"])  # 계절을 안 주면 지금 방

    def test_missing_winter_loop_is_made_from_the_winter_picture(self):
        self.enable("winter"); self.put("thumb_piano_cat_winter.jpg")
        with patch.object(luna_engine, "ensure_signature_bga_asset", return_value="made.mp4") as ens:
            luna_engine.resolve_signature_bga("piano", ensure_exists=True, season="winter")
        self.assertEqual(ens.call_args[0][1]["thumbnail"], "thumb_piano_cat_winter.jpg")
        self.assertEqual(ens.call_args[0][1]["video"], "bga_piano_moonlight_winter.mp4")

    def test_broken_switch_file_means_off(self):
        self.put("thumb_piano_cat_winter.jpg")
        with open(os.path.join(self.tmp, "seasons.json"), "w") as f:
            f.write("{oops")
        self.assertIsNone(luna_engine.resolve_signature_bga("piano", season="winter")["season"])


if __name__ == "__main__":
    unittest.main()
