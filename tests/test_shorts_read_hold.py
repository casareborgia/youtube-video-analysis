"""화면 문구를 읽을 시간이 모자란 씬은 나레이션이 끝난 뒤 조금 더 머문다 (line_unread 를 만들지 않는다).

원문 인장(seal) 씬은 번역·출전을 화면에 띄우는데, 씬 길이가 나레이션 길이를 따라가서 읽기 전에 넘어갔다.
"""

import shutil
from unittest.mock import patch

import producer
import shorts_engine
import shorts_review

try:   # unittest discover -s tests 로 돌 때는 최상위 이름을 먼저 쓴다
    from test_shorts_engine import ShortsS2Base, _fake_merge, _fake_synth
except ImportError:
    from tests.test_shorts_engine import ShortsS2Base, _fake_merge, _fake_synth

SEAL = {"kind": "seal", "hanzi": "牛尾熱怒而奔燕軍",
        "translation": "Their tails burned, and in rage they charged the Yan army.",   # 11어절
        "source": "Shiji (c. 94 BC), ch. 82"}                                           # 6어절


class ReadHoldTests(ShortsS2Base):
    def setUp(self):
        super().setUp()
        self.pads = []

        def fake_pad(ff, src, dst, pad):
            self.pads.append(round(pad, 3))
            shutil.copy(src, dst)
            return dst
        for target, name, value in ((producer, "ffmpeg_path", lambda: "ffmpeg"),      # 무음을 붙일 수 있는 환경
                                    (shorts_engine, "_pad_audio", fake_pad),
                                    (shorts_engine, "voice_eq_enabled", lambda: False)):
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def make_job(self, n=3, seal_at=2):
        job = shorts_engine.build_job_from_plan(self.save_plan(n=n)["plan_id"])
        if seal_at:
            job["storyboard"]["scenes"][seal_at - 1].update(SEAL)
        return job

    def build(self, job, seconds):
        return shorts_engine.synthesize_job_audio(job, synth=_fake_synth(True, seconds), merger=_fake_merge, bgm_picker=lambda tid: None)

    def unread(self, job):
        return [f for f in shorts_review.lint_storyboard(job)["findings"] if f["code"] == "line_unread"]

    def test_seal_scene_stays_until_its_text_can_be_read(self):
        job = self.build(self.make_job(), 4.6)
        seal = job["storyboard"]["scenes"][1]
        self.assertGreaterEqual(seal["seconds"], shorts_review.screen_read_seconds(seal))
        self.assertEqual(self.unread(job), [])
        # 붙인 무음 = 숨 고르기 + 머무름
        self.assertAlmostEqual(self.pads[1], seal["seconds"] - seal["narration_seconds"], places=2)
        self.assertGreater(self.pads[1], shorts_engine.SCENE_PAD_SECONDS + 2.0)

    def test_scenes_without_screen_text_keep_the_plain_pad(self):
        job = self.build(self.make_job(), 4.6)
        first, _, last = job["storyboard"]["scenes"]
        for sc in (first, last):
            self.assertAlmostEqual(sc["seconds"], sc["narration_seconds"] + shorts_engine.SCENE_PAD_SECONDS, places=2)
        self.assertEqual([self.pads[0], self.pads[2]], [shorts_engine.SCENE_PAD_SECONDS] * 2)

    def test_scene_already_long_enough_is_not_stretched(self):
        job = self.build(self.make_job(), 8.0)
        seal = job["storyboard"]["scenes"][1]
        self.assertAlmostEqual(seal["seconds"], seal["narration_seconds"] + shorts_engine.SCENE_PAD_SECONDS, places=2)

    def test_hold_is_capped_so_the_screen_does_not_freeze(self):
        job = self.build(self.make_job(), 3.0)   # 나레이션이 너무 짧다 — 다 채우려면 4초 넘게 멈춰야 한다
        seal = job["storyboard"]["scenes"][1]
        self.assertAlmostEqual(seal["seconds"], seal["narration_seconds"] + shorts_engine.SCENE_PAD_SECONDS
                               + shorts_engine.READ_HOLD_MAX_SECONDS, places=2)
        self.assertLess(shorts_engine.SCENE_PAD_SECONDS + shorts_engine.READ_HOLD_MAX_SECONDS, shorts_review.DEAD_STRETCH_SECONDS)

    def test_captions_after_the_hold_start_when_the_next_scene_starts(self):
        job = self.build(self.make_job(), 4.6)
        s1, s2, _ = job["storyboard"]["scenes"]
        third_scene_start = int(round(s1["seconds"] * 1000)) + int(round(s2["seconds"] * 1000))
        words = len(s1["narration"].split()) + len(s2["narration"].split())
        self.assertEqual(job["captions"][words]["startMs"], third_scene_start)

    def test_hold_never_pushes_the_short_past_60_seconds(self):
        job = self.make_job(n=6, seal_at=4)
        job = self.build(job, 8.95)   # 머무름 없이 59.4초 — 남는 0.6초만 쓸 수 있다
        self.assertLessEqual(shorts_engine.total_seconds(job), shorts_engine.MAX_SECONDS)
        seal = job["storyboard"]["scenes"][3]
        self.assertGreaterEqual(seal["seconds"], seal["narration_seconds"] + shorts_engine.SCENE_PAD_SECONDS)
        self.assertNotEqual(job["storyboard"]["end_tag"]["seconds"], 1.5)   # 머무름 때문에 엔드 태그를 줄이지 않는다


class NoFfmpegTests(ShortsS2Base):
    def test_without_ffmpeg_scene_length_follows_the_audio(self):
        job = shorts_engine.build_job_from_plan(self.save_plan(n=3)["plan_id"])
        job["storyboard"]["scenes"][1].update(SEAL)
        job = shorts_engine.synthesize_job_audio(job, synth=_fake_synth(True, 4.6), merger=_fake_merge, bgm_picker=lambda tid: None)
        seal = job["storyboard"]["scenes"][1]
        self.assertAlmostEqual(seal["seconds"], seal["narration_seconds"], places=2)   # 무음을 붙일 수 없으면 소리와 화면이 어긋나지 않게 그대로
