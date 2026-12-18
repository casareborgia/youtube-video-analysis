"""luna_planner (목적 중심 테마, 90분) 와 주간 컴필레이션의 카드 선택 시험."""
import datetime as dt
import json
import random
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import luna_planner as lp  # noqa: E402
import luna_weekly_compilation as weekly  # noqa: E402


def track(tid, genre, vocal=False, dur=300, mood="calm", title=None):
    return lp.Track(track_id=tid, title=title or tid, genre=genre, mood=mood, duration_s=dur, audio_path="/a/%s.mp3" % tid,
                    video_id=None, vocal=vocal)


class ThemesTest(unittest.TestCase):
    def test_piano_instrumental_fits_study_sleep_and_reading(self):
        self.assertEqual(lp.themes_of(track("p", "Emotional Piano Solo")), ["study_focus", "sleep", "reading_rest"])

    def test_vocal_piano_only_reading(self):
        self.assertEqual(lp.themes_of(track("p", "Emotional Piano Solo", vocal=True)), ["reading_rest"])

    def test_citypop_and_rnb_are_night_drive(self):
        self.assertEqual(lp.themes_of(track("c", "Nostalgic City Pop", vocal=True)), ["night_drive"])
        self.assertEqual(lp.themes_of(track("r", "Slow R&B Chillout")), ["night_drive"])

    def test_outside_channel_genre_has_no_theme(self):
        self.assertEqual(lp.themes_of(track("x", "Hard Rock")), [])


class PlanTest(unittest.TestCase):
    def test_fills_90_minutes_and_skips_short_pool(self):
        tracks = [track("p%02d" % i, "Emotional Piano Solo") for i in range(20)]   # 100분
        plan = lp.plan_theme(tracks, "study_focus")
        self.assertGreaterEqual(plan.duration_s, lp.MIN_S)
        self.assertLessEqual(plan.duration_s, lp.TARGET_S + lp.OVERSHOOT_S)
        self.assertIsNone(lp.plan_theme(tracks[:10], "study_focus"))                 # 50분은 모자람

    def test_max_two_uses_and_less_used_first(self):
        tracks = [track("p%02d" % i, "Emotional Piano Solo") for i in range(20)]
        for t in tracks[:3]:
            t.prior_uses = 2
        tracks[3].prior_uses = 1
        plan = lp.plan_theme(tracks, "sleep")
        ids = [t.track_id for t in plan.tracks]
        self.assertFalse({"p00", "p01", "p02"} & set(ids))
        self.assertEqual(plan.reused, 1)

    def test_mood_alternates_after_head(self):
        tracks = [track("p%02d" % i, "Emotional Piano Solo", mood="a" if i < 10 else "b") for i in range(18)]
        moods = [t.mood for t in lp.plan_theme(tracks, "study_focus").tracks[3:]]
        self.assertTrue(sum(1 for x, y in zip(moods, moods[1:]) if x == y) <= 3)


class CardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cards = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def card(self, day, purposes):
        (self.cards / ("%s-luna.json" % day)).write_text(json.dumps(
            {"axes": {"purpose": {"top": [{"value": p, "share": 0.3} for p in purposes]}}}, ensure_ascii=False), encoding="utf-8")

    def test_first_purpose_with_candidate(self):
        self.card("2026-12-18", ["휴식", "아침"])
        pick = lp.card_theme(["study_focus", "reading_rest"], dt.date(2026, 12, 24), self.cards)
        self.assertEqual((pick["theme"], pick["source"], pick["purpose"]), ("reading_rest", "trend_card", "휴식"))

    def test_skips_purpose_without_candidate(self):
        self.card("2026-12-18", ["드라이브", "공부·집중"])
        self.assertEqual(lp.card_theme(["study_focus"], dt.date(2026, 12, 20), self.cards)["theme"], "study_focus")

    def test_old_or_missing_card_is_none(self):
        self.assertEqual(lp.card_theme(["sleep"], dt.date(2026, 12, 20), self.cards)["source"], "no_card")
        self.card("2026-11-01", ["수면"])
        self.assertIsNone(lp.card_theme(["sleep"], dt.date(2026, 12, 20), self.cards)["theme"])

    def test_latest_card_wins(self):
        self.card("2026-12-11", ["수면"])
        self.card("2026-12-18", ["공부·집중"])
        self.assertEqual(lp.card_theme(["sleep", "study_focus"], dt.date(2026, 12, 20), self.cards)["theme"], "study_focus")


class FakeBuilder:
    def select_week(self, plan, week=None, publish_date=None):
        return plan[0]

    def build(self, entry, out_dir, render_video=True):
        out_dir = Path(out_dir)
        (out_dir / "youtube_metadata.json").write_text(json.dumps({"youtube_title": "t", "duration_seconds": 5400, "tracks": []}),
                                                       encoding="utf-8")
        (out_dir / "render_report.json").write_text("{}", encoding="utf-8")
        return {"youtube_title": "t", "duration_seconds": 5400, "tracks": []}


class WeeklyCardChoiceTest(unittest.TestCase):
    def test_card_choice_is_recorded_with_probability_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, log = Path(tmp) / "comp", Path(tmp) / "decisions.jsonl"
            root.mkdir()
            cands = [{"theme": t, "week": 1, "publish_date": "2026-12-26", "label": t,
                      "tracks": [{"track_id": "x", "title": "x", "audio_path": "/a"}]} for t in ("study_focus", "reading_rest")]
            pick = {"theme": "reading_rest", "card": "/c/2026-12-18-luna.json", "purpose": "휴식"}
            try:
                weekly.prepare("2026-12-26", root=root, rng=random.Random(0), candidates_fn=lambda d: cands,
                               builder=FakeBuilder(), decisions_path=log, choose_fn=lambda c, d: pick)
            except Exception:
                pass  # 렌더 뒤 단계(가짜 빌더)는 이 시험의 대상이 아님
            state = json.loads((root / "2026-12-26_reading_rest" / "decision.json").read_text(encoding="utf-8"))
            self.assertEqual((state["source"], state["probability"], state["purpose"]), ("trend_card", 1.0, "휴식"))
            rec = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines() if x.strip()][0]
            self.assertEqual(rec["source"], "trend_card")
            self.assertEqual(rec["context"]["card"], "/c/2026-12-18-luna.json")



class DurationLabelTest(unittest.TestCase):
    def test_half_hours_and_minutes(self):
        import create_luna_compilation as c
        self.assertEqual(c.duration_label(5410), "[1.5 Hours Playlist]")
        self.assertEqual(c.duration_label(5035), "[83 Min Playlist]")
        self.assertEqual(c.duration_label(3620), "[1 Hour Playlist]")
        self.assertEqual(c.duration_label(7200), "[2 Hours Playlist]")


class CardSceneTitleTest(unittest.TestCase):
    def write(self, folder, season, share=0.6, weather="밤 눈"):
        import json as _j
        (Path(folder) / "2026-12-18-luna.json").write_text(_j.dumps({"axes": {
            "season_event": {"top": [{"value": "없음", "share": 0.3}, {"value": season, "share": share}]},
            "time_weather": {"top": [{"value": weather, "share": 0.4}]}}}, ensure_ascii=False), encoding="utf-8")

    def test_scene_from_card_with_date_guard(self):
        import tempfile
        d = tempfile.mkdtemp()
        today = dt.date(2026, 12, 20)
        self.assertIsNone(lp.card_title_scene("2026-12-26", today, Path(d)))
        self.write(d, "겨울")
        self.assertEqual(lp.card_title_scene("2026-12-26", today, Path(d)), "눈 내리는 겨울밤")
        self.write(d, "겨울", weather="밤 맑음")
        self.assertEqual(lp.card_title_scene("2026-12-26", today, Path(d)), "겨울밤")
        self.write(d, "크리스마스")
        self.assertEqual(lp.card_title_scene("2026-12-19", today, Path(d)), "크리스마스 밤")
        self.assertIsNone(lp.card_title_scene("2026-12-26", today, Path(d)))  # 크리스마스 지남
        self.write(d, "겨울", share=0.1)
        self.assertIsNone(lp.card_title_scene("2026-12-26", today, Path(d)))

    def test_title_puts_the_scene_first(self):
        import build_compilation_from_plan as b
        items = [{"title": "A", "start": 0, "first_release": False}]
        meta = b.build_youtube_metadata({"theme": "study_focus", "scene": "눈 내리는 겨울밤"}, items, 5400)
        self.assertTrue(meta["youtube_title"].startswith("[1.5 Hours Playlist] 눈 내리는 겨울밤, 공부할 때 듣는"), meta["youtube_title"])
        self.assertLessEqual(len(meta["youtube_title"]), 100)
        plain = b.build_youtube_metadata({"theme": "study_focus"}, items, 5400)
        self.assertTrue(plain["youtube_title"].startswith("[1.5 Hours Playlist] 공부할 때 듣는"))


if __name__ == "__main__":
    unittest.main()
