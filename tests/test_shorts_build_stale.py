"""멈춘 쇼츠 빌드가 서버를 다시 켤 때까지 그 편을 막지 않는다 (2026-12-06 Sun Bin 편)."""
import unittest
from unittest.mock import patch

import app as app_module


class StaleBuildTests(unittest.TestCase):
    def setUp(self):
        app_module._shorts_building.clear()
        app_module._shorts_build_started.clear()
        self.addCleanup(app_module._shorts_building.clear)
        self.addCleanup(app_module._shorts_build_started.clear)

    def test_recent_build_is_not_stale(self):
        app_module._shorts_building.add("s1")
        app_module._shorts_build_started["s1"] = 1000.0
        self.assertFalse(app_module._shorts_build_is_stale("s1", now=1000.0 + app_module.SHORTS_BUILD_STALE_S - 1))

    def test_old_build_is_stale(self):
        app_module._shorts_build_started["s1"] = 1000.0
        self.assertTrue(app_module._shorts_build_is_stale("s1", now=1000.0 + app_module.SHORTS_BUILD_STALE_S + 1))

    def test_unknown_start_is_not_stale(self):
        # 시작 시각을 모르면(옛 방식) 멈췄다고 단정하지 않는다
        self.assertFalse(app_module._shorts_build_is_stale("s1", now=10**12))

    def test_old_worker_finishing_late_keeps_new_build_marked(self):
        app_module._shorts_building.add("s1")
        app_module._shorts_build_started["s1"] = 2000.0   # 새 빌드
        with patch.object(app_module.shorts_engine, "load_job", return_value=None):
            app_module._run_shorts_build_worker("s1", {}, token=1000.0)   # 옛 빌드가 늦게 끝남
        self.assertIn("s1", app_module._shorts_building)
        self.assertEqual(app_module._shorts_build_started["s1"], 2000.0)

    def test_worker_clears_its_own_mark(self):
        app_module._shorts_build_started["s1"] = 2000.0
        with patch.object(app_module.shorts_engine, "load_job", return_value=None):
            app_module._run_shorts_build_worker("s1", {}, token=2000.0)
        self.assertNotIn("s1", app_module._shorts_building)
        self.assertNotIn("s1", app_module._shorts_build_started)


if __name__ == "__main__":
    unittest.main()
