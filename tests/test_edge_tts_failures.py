"""edge-tts 실패를 숨기지 않는다 — Qwen 기본 화자로 넘어가지 않고 실패 이유를 그대로 알린다."""
import asyncio
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import tts_service


class _FakeCommunicate:
    """edge_tts.Communicate 대역. 문장에 '실패' 가 들어 있으면 네트워크 오류를 낸다."""

    def __init__(self, text, voice=None, rate=None, pitch=None, boundary=None):
        self.text = text

    async def save(self, path):
        if "실패" in self.text:
            raise ConnectionError("speech.platform.bing.com 에 연결할 수 없습니다")
        with open(path, "wb") as f:
            f.write(b"mp3")

    async def stream(self):
        yield {"type": "audio", "data": b"partial"}
        raise ConnectionError("스트림이 끊겼습니다")


class SynthesizeSpeechEdgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        p = patch.object(tts_service, "AUDIO_DIR", self.tmp)
        p.start()
        self.addCleanup(p.stop)
        # Qwen 실행으로 넘어가면 안 된다
        p = patch.object(tts_service.subprocess, "run", side_effect=AssertionError("Qwen 으로 넘어가면 안 된다"))
        self.qwen_run = p.start()
        self.addCleanup(p.stop)

    def test_edge_failure_is_reported_not_replaced_by_qwen(self):
        stale = self.tmp / "t_scene_01.mp3"
        stale.write_bytes(b"old")
        with patch.object(tts_service.edge_tts, "Communicate", _FakeCommunicate):
            res = tts_service.TTSService.synthesize_speech("연결 실패 시험 문장", voice_id="edge_injoon", scene_index=1, topic_slug="t")
        self.assertEqual(res["status"], "error")
        self.assertEqual(res["engine"], "edge-tts")
        self.assertIn("ConnectionError", res["message"])
        self.assertFalse(stale.exists())
        self.qwen_run.assert_not_called()

    def test_empty_file_is_not_success(self):
        async def empty(text, voice_code=None, rate=None, output_file=None, **kw):
            open(output_file, "wb").close()
            return output_file
        with patch.object(tts_service.TTSService, "synthesize_edge_tts_single", side_effect=empty):
            res = tts_service.TTSService.synthesize_speech("빈 파일 시험 문장", voice_id="edge_sunhi", scene_index=2, topic_slug="t")
        self.assertEqual(res["status"], "error")
        self.assertFalse((self.tmp / "t_scene_02.mp3").exists())

    def test_unknown_voice_is_rejected(self):
        res = tts_service.TTSService.synthesize_speech("목소리 시험 문장", voice_id="no_such_voice", scene_index=3, topic_slug="t")
        self.assertEqual(res["status"], "error")
        self.assertIn("no_such_voice", res["message"])
        self.qwen_run.assert_not_called()

    def test_edge_success(self):
        with patch.object(tts_service.edge_tts, "Communicate", _FakeCommunicate):
            res = tts_service.TTSService.synthesize_speech("정상 시험 문장", voice_id="edge_injoon", scene_index=4, topic_slug="t")
        self.assertEqual(res["status"], "success")
        self.assertEqual(res["engine"], "edge-tts")
        self.assertTrue((self.tmp / res["filename"]).exists())


class EdgeWordBoundaryFailureTests(unittest.TestCase):
    def test_broken_stream_removes_partial_file_and_raises(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        out = os.path.join(d, "n.mp3")
        with patch.object(tts_service.edge_tts, "Communicate", _FakeCommunicate):
            with self.assertRaises(ConnectionError):
                asyncio.run(tts_service.TTSService.synthesize_edge_tts_single(
                    "단어 타이밍 시험 문장", output_file=out, with_word_boundaries=True))
        self.assertFalse(os.path.exists(out))   # 반쯤 쓴 파일이 남지 않는다


_DEFAULT_DELAYS = tuple(tts_service.EDGE_RETRY_DELAYS)   # 시험이 0초로 바꾸기 전의 실제 값


class _FlakyCommunicate:
    """edge_tts.Communicate 대역. 처음 fail_times 번은 소리를 돌려주지 않고(NoAudioReceived) 그다음부터 정상."""

    calls = 0
    fail_times = 0
    error = None   # 주면 NoAudioReceived 대신 이 예외를 낸다

    def __init__(self, text, voice=None, rate=None, pitch=None, boundary=None):
        self.text = text

    def _attempt(self):
        cls = type(self)
        cls.calls += 1
        if cls.calls <= cls.fail_times:
            raise cls.error or tts_service.edge_tts.exceptions.NoAudioReceived("No audio was received.")

    async def save(self, path):
        self._attempt()
        with open(path, "wb") as f:
            f.write(b"mp3")

    async def stream(self):
        self._attempt()
        yield {"type": "WordBoundary", "offset": 1_000_000, "duration": 3_000_000, "text": "hello"}
        yield {"type": "audio", "data": b"mp3"}


class EdgeNoAudioRetryTests(unittest.TestCase):
    """Edge 가 가끔 소리 없이 끊는다(NoAudioReceived). 한 장면 때문에 편 전체가 실패하지 않게 몇 번 다시 시도한다."""

    def setUp(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        self.out = os.path.join(d, "n.mp3")
        _FlakyCommunicate.calls = 0
        _FlakyCommunicate.fail_times = 0
        _FlakyCommunicate.error = None
        p = patch.object(tts_service.edge_tts, "Communicate", _FlakyCommunicate)
        p.start()
        self.addCleanup(p.stop)
        p = patch.object(tts_service, "EDGE_RETRY_DELAYS", (0, 0, 0))
        p.start()
        self.addCleanup(p.stop)

    def _run(self, **kw):
        return asyncio.run(tts_service.TTSService.synthesize_edge_tts_single("hello there", output_file=self.out, **kw))

    def test_word_boundary_path_retries_until_audio_arrives(self):
        _FlakyCommunicate.fail_times = 2
        res = self._run(with_word_boundaries=True)
        self.assertEqual(_FlakyCommunicate.calls, 3)
        self.assertEqual(res["file"], self.out)
        self.assertTrue(res["captions"])
        self.assertGreater(os.path.getsize(self.out), 0)

    def test_plain_path_retries_until_audio_arrives(self):
        _FlakyCommunicate.fail_times = 1
        self.assertEqual(self._run(), self.out)
        self.assertEqual(_FlakyCommunicate.calls, 2)
        self.assertGreater(os.path.getsize(self.out), 0)

    def test_gives_up_after_all_attempts_and_reports_the_real_error(self):
        _FlakyCommunicate.fail_times = 99
        with self.assertRaises(tts_service.edge_tts.exceptions.NoAudioReceived):
            self._run(with_word_boundaries=True)
        self.assertEqual(_FlakyCommunicate.calls, 4)   # 첫 시도 + 재시도 3번
        self.assertFalse(os.path.exists(self.out))

    def test_waits_longer_before_each_retry(self):
        _FlakyCommunicate.fail_times = 99
        waits = []

        async def fake_sleep(seconds):
            waits.append(seconds)
        with patch.object(tts_service, "EDGE_RETRY_DELAYS", (2, 4, 8)), \
             patch.object(tts_service.asyncio, "sleep", fake_sleep):
            with self.assertRaises(tts_service.edge_tts.exceptions.NoAudioReceived):
                asyncio.run(tts_service.TTSService.synthesize_edge_tts_single("hello there", output_file=self.out))
        self.assertEqual(waits, [2, 4, 8])

    def test_default_tries_eight_times(self):
        # 다국어 목소리는 새 문장의 절반쯤이 끊긴다 — 4번으로는 한 편이 자주 실패했다
        self.assertEqual(len(_DEFAULT_DELAYS), 7)   # 첫 시도 + 재시도 7번

    def test_other_errors_are_not_retried(self):
        _FlakyCommunicate.fail_times = 99
        _FlakyCommunicate.error = ConnectionError("연결할 수 없습니다")
        with self.assertRaises(ConnectionError):
            self._run(with_word_boundaries=True)
        self.assertEqual(_FlakyCommunicate.calls, 1)


_DEFAULT_TIMEOUT = tts_service.EDGE_ATTEMPT_TIMEOUT_S   # 시험이 바꾸기 전의 실제 값


class _HangingCommunicate:
    """edge_tts.Communicate 대역. 처음 hang_times 번은 연결만 열고 아무것도 보내지 않는다(끝없이 기다림)."""

    calls = 0
    hang_times = 0

    def __init__(self, text, voice=None, rate=None, pitch=None, boundary=None):
        self.text = text

    async def _attempt(self):
        cls = type(self)
        cls.calls += 1
        if cls.calls <= cls.hang_times:
            await asyncio.sleep(3600)

    async def save(self, path):
        with open(path, "wb") as f:
            f.write(b"")
        await self._attempt()
        with open(path, "wb") as f:
            f.write(b"mp3")

    async def stream(self):
        await self._attempt()
        yield {"type": "WordBoundary", "offset": 1_000_000, "duration": 3_000_000, "text": "hello"}
        yield {"type": "audio", "data": b"mp3"}


class EdgeHangTimeoutTests(unittest.TestCase):
    """2026-12-06 Sun Bin 편: Edge 가 아무것도 보내지 않아 빌드가 끝나지 않았다. 한 번 시도에 시간 제한을 둔다."""

    def setUp(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        self.out = os.path.join(d, "n.mp3")
        _HangingCommunicate.calls = 0
        _HangingCommunicate.hang_times = 0
        for name, val in (("Communicate", _HangingCommunicate),):
            p = patch.object(tts_service.edge_tts, name, val)
            p.start()
            self.addCleanup(p.stop)
        for name, val in (("EDGE_RETRY_DELAYS", (0, 0)), ("EDGE_ATTEMPT_TIMEOUT_S", 0.05)):
            p = patch.object(tts_service, name, val)
            p.start()
            self.addCleanup(p.stop)

    def test_hanging_attempt_times_out_and_retries(self):
        _HangingCommunicate.hang_times = 1
        res = asyncio.run(tts_service.TTSService.synthesize_edge_tts_single(
            "hello there", output_file=self.out, with_word_boundaries=True))
        self.assertEqual(_HangingCommunicate.calls, 2)
        self.assertEqual(res["file"], self.out)

    def test_plain_path_hang_leaves_no_empty_file_and_retries(self):
        _HangingCommunicate.hang_times = 1
        self.assertEqual(asyncio.run(tts_service.TTSService.synthesize_edge_tts_single(
            "hello there", output_file=self.out)), self.out)
        self.assertGreater(os.path.getsize(self.out), 0)

    def test_gives_up_with_timeout_when_it_never_answers(self):
        _HangingCommunicate.hang_times = 99
        with self.assertRaises(asyncio.TimeoutError):
            asyncio.run(tts_service.TTSService.synthesize_edge_tts_single("hello there", output_file=self.out))
        self.assertEqual(_HangingCommunicate.calls, 3)
        self.assertFalse(os.path.exists(self.out))

    def test_default_timeout_is_set(self):
        self.assertGreater(_DEFAULT_TIMEOUT, 10)


class BatchEdgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        for name, sub in (("AUDIO_DIR", "audio"), ("ZIP_DIR", "zips")):
            (self.tmp / sub).mkdir()
            p = patch.object(tts_service, name, self.tmp / sub)
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(tts_service, "merge_audio_files", lambda files, out: True)
        p.start()
        self.addCleanup(p.stop)
        p = patch.object(tts_service.edge_tts, "Communicate", _FakeCommunicate)
        p.start()
        self.addCleanup(p.stop)

    def test_partial_failure_marks_only_failed_scene(self):
        scenes = [{"scene_num": 1, "narration": "첫 번째 정상 장면"}, {"scene_num": 2, "narration": "두 번째 실패 장면"}]
        res = tts_service.TTSService.generate_all_scenes_audio_batch(scenes, "주제", voice_id="edge_injoon")
        self.assertEqual(res["status"], "success")
        self.assertEqual([e["scene_num"] for e in res["errors"]], [2])
        ok, bad = res["scenes_audio"]
        self.assertTrue(ok["audio_url"])
        self.assertIsNone(bad["audio_url"])
        self.assertIn("ConnectionError", bad["error"])

    def test_all_failed_is_error_and_stale_files_do_not_count(self):
        topic_dir = tts_service.AUDIO_DIR / "주제"
        topic_dir.mkdir()
        (topic_dir / "scene_01.mp3").write_bytes(b"old")   # 지난번 결과
        scenes = [{"scene_num": 1, "narration": "첫 번째 실패 장면"}]
        res = tts_service.TTSService.generate_all_scenes_audio_batch(scenes, "주제", voice_id="edge_injoon")
        self.assertEqual(res["status"], "error")
        self.assertIn("ConnectionError", res["message"])
        self.assertFalse((topic_dir / "scene_01.mp3").exists())


class SceneEndpointTests(unittest.TestCase):
    """/api/tts/generate-scene 은 이벤트 루프 안에서 asyncio.run() 을 부르면 안 된다 (서버에서 edge-tts 가 항상 실패하던 원인)."""

    def test_edge_voice_works_through_api(self):
        from fastapi.testclient import TestClient
        import app as app_module
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        with patch.object(tts_service, "AUDIO_DIR", tmp), \
             patch.object(tts_service.edge_tts, "Communicate", _FakeCommunicate), \
             patch.object(tts_service.subprocess, "run", side_effect=AssertionError("Qwen 으로 넘어가면 안 된다")):
            r = TestClient(app_module.app).post("/api/tts/generate-scene", json={
                "text": "정상 시험 문장", "voice_id": "edge_injoon", "scene_index": 1, "topic_slug": "t"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["engine"], "edge-tts")


if __name__ == "__main__":
    unittest.main()
