"""루나 하이라이트 숏폼 파이프라인 테스트 (Phase B — feat/luna-shorts-highlight).

- pick_highlight_window: 합성 음량 곡선에서 최대 에너지 구간 선택, 페이드 제외, 짧은 곡 처리
- extract_audio_highlight: 측정 실패 폴백(45s), 수동 시작, ffmpeg 인자, track_data.shorts 기록
- build_luna_shorts_metadata / 플레이스홀더 치환
- upload_luna_to_youtube(with_shorts=True): 롱폼→숏폼 순서, 링크 삽입, 공개 시각 지연, 부분 실패 처리
- (ffmpeg 있을 때만) 실제 9:16 렌더 → 1080x1920, 60초 미만
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import luna_engine
import uploader


def _levels(total=180, loud_from=50, loud_to=95):
    """앞뒤는 조용(-40 LUFS), [loud_from, loud_to) 는 큼(-10 LUFS)."""
    return [(-10.0 if loud_from <= s < loud_to else -40.0) for s in range(total)]


class PickHighlightWindowTests(unittest.TestCase):
    def test_picks_loudest_window(self):
        start = luna_engine.pick_highlight_window(_levels(), 45, 180)
        self.assertIsNotNone(start)
        # 45초 창이 큰 구간(50~95) 안에 완전히 들어가야 한다
        self.assertEqual(start, 50)

    def test_respects_head_and_tail_skip(self):
        # 0~44 초가 가장 큰 경우에도 head_skip(10) 전에는 시작하지 않는다
        lv = _levels(180, 0, 45)
        self.assertGreaterEqual(luna_engine.pick_highlight_window(lv, 45, 180), 10)
        # 마지막 45초가 가장 큰 경우 tail_skip(15) 를 침범하지 않는다
        lv = _levels(180, 135, 180)
        start = luna_engine.pick_highlight_window(lv, 45, 180)
        self.assertLessEqual(start + 45, 180 - 15)

    def test_too_short_returns_none(self):
        self.assertIsNone(luna_engine.pick_highlight_window(_levels(60, 10, 30), 45, 60))


class ExtractHighlightTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.lp = patch.object(luna_engine, "LUNA_DIR", self.tmp); self.lp.start(); self.addCleanup(self.lp.stop)
        os.makedirs(os.path.join(self.tmp, "luna_t"))
        self.audio = os.path.join(self.tmp, "luna_t", "audio.mp3")
        open(self.audio, "wb").write(b"\x00" * 10)
        self.track = {"track_id": "luna_t", "title": "T", "audio_file": self.audio, "duration_seconds": 180}
        self.calls = []

        def fake_run(cmd, **kw):
            self.calls.append(cmd)
            class R: returncode = 0; stderr = ""
            return R()
        self.rp = patch.object(luna_engine.subprocess, "run", side_effect=fake_run); self.rp.start(); self.addCleanup(self.rp.stop)
        self.dp = patch.object(luna_engine.producer, "audio_duration", return_value=180.0); self.dp.start(); self.addCleanup(self.dp.stop)

    def test_fallback_when_measurement_fails(self):
        with patch.object(luna_engine, "_measure_loudness_timeline", side_effect=RuntimeError("no ffmpeg")):
            out = luna_engine.extract_audio_highlight(self.track, duration=45)
        sh = out["shorts"]
        self.assertEqual((sh["start"], sh["end"], sh["method"]), (45.0, 90.0, "fallback"))
        cmd = self.calls[-1]
        self.assertIn("-ss", cmd); self.assertEqual(cmd[cmd.index("-ss") + 1], "45.000")
        self.assertEqual(cmd[cmd.index("-t") + 1], "45.000")
        self.assertTrue(cmd[-1].endswith("audio_shorts.mp3"))
        self.assertIn("afade=t=in", cmd[cmd.index("-af") + 1])
        # 입력은 마스터본(audio.mp3) — audio_raw 가 아니다
        self.assertEqual(cmd[cmd.index("-i") + 1], self.audio)
        # meta.json 에 저장됐는지
        saved = json.load(open(os.path.join(self.tmp, "luna_t", "meta.json"), encoding="utf-8"))
        self.assertEqual(saved["shorts"]["method"], "fallback")

    def test_energy_method_uses_loudest_window(self):
        with patch.object(luna_engine, "_measure_loudness_timeline", return_value=_levels()):
            out = luna_engine.extract_audio_highlight(self.track, duration=45)
        self.assertEqual(out["shorts"]["method"], "energy")
        self.assertEqual(out["shorts"]["start"], 50.0)

    def test_manual_start_override_and_clamp(self):
        out = luna_engine.extract_audio_highlight(self.track, duration=45, start_override=170)
        sh = out["shorts"]
        self.assertEqual(sh["method"], "manual")
        self.assertEqual(sh["start"], 135.0)  # 180-45 로 클램프
        self.assertLessEqual(sh["end"], 180.0)

    def test_duration_clamped_below_60(self):
        out = luna_engine.extract_audio_highlight(self.track, duration=90, start_override=0)
        self.assertLessEqual(out["shorts"]["duration"], 59)

    def test_reextract_marks_existing_video_stale(self):
        self.track["shorts"] = {"video_file": "x.mp4", "video_url": "/x.mp4"}
        out = luna_engine.extract_audio_highlight(self.track, duration=45, start_override=10)
        self.assertTrue(out["shorts"]["video_stale"])


class ShortsMetadataTests(unittest.TestCase):
    def test_title_has_shorts_tag_and_fits_100(self):
        track = {"title": "A" * 120, "genre": "Lo-Fi / Chillhop", "story": "s"}
        base = {"youtube_description": "p1\n\np2\n\np3\n\n[Lyrics / 가사]\nla", "youtube_tags": ["a"]}
        m = luna_engine.build_luna_shorts_metadata(track, base)
        self.assertLessEqual(len(m["youtube_title"]), 100)
        self.assertTrue(m["youtube_title"].endswith("#Shorts"))
        self.assertIn(luna_engine.LONGFORM_URL_PLACEHOLDER, m["youtube_description"])
        self.assertIn("#Shorts", m["youtube_description"])
        self.assertIn("#LoFi", m["youtube_description"])
        self.assertNotIn("[Lyrics", m["youtube_description"])
        self.assertIn("Shorts", m["youtube_tags"]); self.assertIn("YouTubeShorts", m["youtube_tags"])
        self.assertIn(luna_engine.LONGFORM_URL_PLACEHOLDER, m["pinned_comment"])

    def test_build_luna_metadata_includes_shorts_block(self):
        with patch.object(luna_engine.llm_client, "call_llm_json", side_effect=RuntimeError("down")):
            meta = luna_engine.build_luna_metadata({"title": "X", "genre": "Lo-Fi / Chillhop"})
        self.assertIn("shorts", meta)
        self.assertTrue(meta["shorts"]["youtube_title"].endswith("#Shorts"))

    def test_placeholder_fill(self):
        s = f"풀버전 {luna_engine.LONGFORM_URL_PLACEHOLDER} {luna_engine.PLAYLIST_URL_PLACEHOLDER}"
        self.assertEqual(luna_engine._fill_shorts_placeholders(s, "VID1"), "풀버전 https://youtu.be/VID1")
        self.assertIn("playlist?list=PL9", luna_engine._fill_shorts_placeholders(s, "VID1", "PL9"))

    def test_shift_publish_at(self):
        self.assertIsNone(luna_engine._shift_publish_at(None))
        self.assertEqual(luna_engine._shift_publish_at("2026-10-10T09:00:00+09:00"), "2026-10-10T09:10:00+09:00")


class UploadWithShortsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.lp = patch.object(luna_engine, "LUNA_DIR", self.tmp); self.lp.start(); self.addCleanup(self.lp.stop)
        d = os.path.join(self.tmp, "luna_u"); os.makedirs(d)
        for name in ("video.mp4", "video_shorts.mp4", "cover.jpg"):
            open(os.path.join(d, name), "wb").write(b"\x00")
        self.track = {
            "track_id": "luna_u", "title": "Song", "genre": "Lo-Fi / Chillhop",
            "video_file": os.path.join(d, "video.mp4"), "cover_file": os.path.join(d, "cover.jpg"),
            "metadata": {"youtube_title": "Long", "youtube_description": "desc", "youtube_tags": ["t"], "pinned_comment": "pin"},
            "shorts": {"video_file": os.path.join(d, "video_shorts.mp4"), "start": 45, "end": 90},
        }
        luna_engine.save_track(self.track)
        self.calls = []

    def _fake_upload(self, fail_on_call=None):
        def f(**kw):
            self.calls.append(kw)
            n = len(self.calls)
            if fail_on_call == n:
                raise RuntimeError("quota")
            return {"video_id": f"VID{n}", "url": f"https://youtu.be/VID{n}", "publish_at": kw.get("publish_at"), "comment_posted": True, "warnings": []}
        return f

    def test_longform_then_shorts_with_link_and_delay(self):
        with patch.object(uploader, "upload_video", side_effect=self._fake_upload()):
            res = luna_engine.upload_luna_to_youtube("luna_u", privacy_status="private", publish_at="2026-10-10T09:00:00+09:00", playlist_id="PL1", with_shorts=True)
        self.assertEqual(len(self.calls), 2)
        self.assertTrue(self.calls[0]["video_path"].endswith("video.mp4"))
        second = self.calls[1]
        self.assertTrue(second["video_path"].endswith("video_shorts.mp4"))
        self.assertIn("https://youtu.be/VID1", second["description"])
        self.assertIn("https://youtu.be/VID1", second["pinned_comment"])
        self.assertIn("playlist?list=PL1", second["pinned_comment"])
        self.assertTrue(second["title"].endswith("#Shorts"))
        self.assertEqual(second["publish_at"], "2026-10-10T09:10:00+09:00")  # 롱폼보다 뒤
        self.assertEqual(second["privacy"], "private")
        self.assertIsNone(second["thumbnail_path"])
        self.assertEqual(res["video_id"], "VID1")
        self.assertEqual(res["shorts"]["video_id"], "VID2")
        saved = luna_engine.load_track("luna_u")
        self.assertEqual(saved["shorts"]["youtube"]["longform_video_id"], "VID1")

    def test_longform_and_shorts_declare_synthetic_media(self):
        # Luna 음원·영상은 모두 AI 생성 → YouTube '변경되거나 합성된 콘텐츠' 표시를 켠다
        with patch.object(uploader, "upload_video", side_effect=self._fake_upload()):
            luna_engine.upload_luna_to_youtube("luna_u", with_shorts=True)
        self.assertEqual(len(self.calls), 2)
        self.assertTrue(all(c.get("contains_synthetic_media") is True for c in self.calls))

    def test_standalone_shorts_declares_synthetic_media(self):
        with patch.object(uploader, "upload_video", side_effect=self._fake_upload()):
            luna_engine.upload_luna_shorts_standalone("luna_u")
        self.assertIs(self.calls[0].get("contains_synthetic_media"), True)

    def test_default_without_shorts_is_single_upload(self):
        with patch.object(uploader, "upload_video", side_effect=self._fake_upload()):
            res = luna_engine.upload_luna_to_youtube("luna_u")
        self.assertEqual(len(self.calls), 1)
        self.assertIsNone(res["shorts"])

    def test_shorts_failure_keeps_longform_result(self):
        with patch.object(uploader, "upload_video", side_effect=self._fake_upload(fail_on_call=2)):
            res = luna_engine.upload_luna_to_youtube("luna_u", with_shorts=True)
        self.assertEqual(res["status"], "success")
        self.assertEqual(res["video_id"], "VID1")
        self.assertIsNone(res["shorts"])
        self.assertTrue(any("숏폼" in w for w in res["warnings"]))
        saved = luna_engine.load_track("luna_u")
        self.assertEqual(saved["uploaded_video_id"], "VID1")
        self.assertIn("quota", saved["shorts"]["upload_error"])

    def test_longform_failure_skips_shorts(self):
        with patch.object(uploader, "upload_video", side_effect=self._fake_upload(fail_on_call=1)):
            with self.assertRaises(RuntimeError):
                luna_engine.upload_luna_to_youtube("luna_u", with_shorts=True)
        self.assertEqual(len(self.calls), 1)

    def test_missing_shorts_video_is_reported_not_fatal(self):
        os.remove(os.path.join(self.tmp, "luna_u", "video_shorts.mp4"))
        with patch.object(uploader, "upload_video", side_effect=self._fake_upload()):
            res = luna_engine.upload_luna_to_youtube("luna_u", with_shorts=True)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(res["video_id"], "VID1")
        self.assertIsNone(res["shorts"])

    def test_standalone_shorts_upload_success(self):
        with patch.object(uploader, "upload_video", side_effect=self._fake_upload()):
            res = luna_engine.upload_luna_shorts_standalone("luna_u")
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(res["video_id"], "VID1")
        self.assertEqual(res["url"], "https://youtu.be/VID1")
        saved = luna_engine.load_track("luna_u")
        self.assertEqual(saved["shorts"]["youtube"]["video_id"], "VID1")


def _compilation(base, name, video_id, publish_at, tracks):
    d = os.path.join(base, name); os.makedirs(d)
    json.dump({"video_id": video_id, "publish_at": publish_at}, open(os.path.join(d, "upload_result.json"), "w"))
    json.dump({"tracks": [{"track_id": t, "start_seconds": s} for t, s in tracks]}, open(os.path.join(d, "youtube_metadata.json"), "w"))


class CompilationLinkTests(unittest.TestCase):
    """컴필레이션 중심으로 바꾼 뒤 롱폼이 없는 곡의 쇼츠 링크 (예전에는 youtu.be/None)."""

    def setUp(self):
        from datetime import datetime, timezone
        self.base = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, self.base, ignore_errors=True)
        self.now = datetime(2026, 12, 14, 0, 0, tzinfo=timezone.utc)
        _compilation(self.base, "old", "OLD", "2026-11-01T22:00:00+09:00", [("a", 0.0), ("b", 179.97)])
        _compilation(self.base, "new", "NEW", "2026-12-12T22:00:00+09:00", [("b", 511.64)])
        _compilation(self.base, "future", "FUT", "2026-12-19T22:00:00+09:00", [("c", 60.0)])
        os.makedirs(os.path.join(self.base, "not_uploaded"))
        json.dump({"tracks": [{"track_id": "d", "start_seconds": 1}]}, open(os.path.join(self.base, "not_uploaded", "youtube_metadata.json"), "w"))

    def link(self, tid):
        return luna_engine.compilation_link(tid, self.base, self.now)

    def test_latest_public_compilation_with_start_time(self):
        self.assertEqual(self.link("b"), "https://youtu.be/NEW?t=511")
        self.assertEqual(self.link("a"), "https://youtu.be/OLD")  # 0초는 t 없이

    def test_not_yet_public_or_not_uploaded_or_absent_gives_none(self):
        self.assertIsNone(self.link("c"))
        self.assertIsNone(self.link("d"))
        self.assertIsNone(self.link("zzz"))

    def test_fill_uses_fallback_or_drops_the_line(self):
        s = "🎧 3분 풀버전 👉 {longform_url}\n\n본문"
        self.assertEqual(luna_engine._fill_shorts_placeholders(s, None, None, "https://youtu.be/NEW?t=5"),
                         "🎧 3분 풀버전 👉 https://youtu.be/NEW?t=5\n\n본문")
        out = luna_engine._fill_shorts_placeholders(s, None)
        self.assertNotIn("None", out); self.assertNotIn("youtu.be", out); self.assertIn("본문", out)
        self.assertEqual(luna_engine._fill_shorts_placeholders("👉 {longform_url}", "V", None, "https://x"), "👉 https://youtu.be/V")


class StandaloneScheduleAndLinkTests(UploadWithShortsTests):
    def test_standalone_keeps_exact_time_and_links_compilation(self):
        with patch.object(luna_engine, "compilation_link", return_value="https://youtu.be/CMP?t=90"), \
             patch.object(uploader, "upload_video", side_effect=self._fake_upload()):
            luna_engine.upload_luna_shorts_standalone("luna_u", privacy_status="private", publish_at="2026-12-15T21:00:00+09:00")
        call = self.calls[0]
        self.assertEqual(call["publish_at"], "2026-12-15T21:00:00+09:00")  # +10분 하지 않는다
        self.assertIn("https://youtu.be/CMP?t=90", call["description"])
        self.assertNotIn("youtu.be/None", call["description"] + call["pinned_comment"])
        self.assertEqual(luna_engine.load_track("luna_u")["shorts"]["youtube"]["link_url"], "https://youtu.be/CMP?t=90")

    def test_comment_retry_uses_saved_link(self):
        t = luna_engine.load_track("luna_u")
        t["metadata"]["shorts"] = {"pinned_comment": "풀버전 👉 {longform_url}"}
        t["shorts"]["youtube"] = {"video_id": "S1", "comment_posted": False, "longform_video_id": None, "link_url": "https://youtu.be/CMP?t=90"}
        [(kind, vid, text)] = luna_engine._pending_comment_jobs(t)
        self.assertEqual((kind, vid), ("shorts", "S1"))
        self.assertTrue(text.startswith("풀버전 👉 https://youtu.be/CMP?t=90 "))  # 링크 안의 ?t= 가 잘리지 않는다

    def test_pinned_comment_ending_with_link_keeps_link_whole(self):
        out = luna_engine.sanitize_pinned_comment("🎧 3분 풀버전은 여기서 👉 https://youtu.be/CMP?t=511")
        self.assertIn("https://youtu.be/CMP?t=511 ", out)
        self.assertTrue(out.endswith("🌙"))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg 필요")
class RealFfmpegRenderTests(unittest.TestCase):
    def test_render_produces_vertical_short_video(self):
        tmp = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        d = os.path.join(tmp, "luna_r"); os.makedirs(d)
        audio = os.path.join(d, "audio.mp3"); cover = os.path.join(d, "cover.jpg")
        subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=6", "-c:a", "libmp3lame", "-b:a", "96k", audio], check=True, capture_output=True)
        subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=0x334455:s=640x360:d=1", "-frames:v", "1", cover], check=True, capture_output=True)
        track = {"track_id": "luna_r", "title": "Render Test", "audio_file": audio, "cover_file": cover, "duration_seconds": 6}
        assets = os.path.join(tmp, "assets"); os.makedirs(assets)  # 대표 BGA 에셋이 없는 환경 → 앨범 커버 폴백
        with patch.object(luna_engine, "LUNA_DIR", tmp), patch.object(luna_engine, "BGA_ASSETS_DIR", assets):
            track = luna_engine.extract_audio_highlight(track, duration=15, start_override=1)
            track = luna_engine.render_luna_shorts_video(track)
        self.assertEqual(track["shorts"]["video_source"], "cover")
        out = track["shorts"]["video_file"]
        self.assertTrue(os.path.exists(out))
        probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height:format=duration", "-of", "json", out], capture_output=True, text=True, check=True)
        info = json.loads(probe.stdout)
        self.assertEqual((info["streams"][0]["width"], info["streams"][0]["height"]), (1080, 1920))
        self.assertLess(float(info["format"]["duration"]), 60)
        # 실제 ebur128 측정 경로도 한 번 태운다
        with patch.object(luna_engine, "LUNA_DIR", tmp):
            levels = luna_engine._measure_loudness_timeline(audio)
        self.assertGreaterEqual(len(levels), 5)

    def test_render_uses_genre_signature_bga_loop(self):
        """숏폼 배경도 롱폼과 같은 장르 대표 BGA 루프 영상을 쓴다."""
        tmp = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        d = os.path.join(tmp, "luna_p"); os.makedirs(d)
        assets = os.path.join(tmp, "assets"); os.makedirs(assets)
        audio = os.path.join(d, "audio.mp3")
        subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=6", "-c:a", "libmp3lame", "-b:a", "96k", audio], check=True, capture_output=True)
        subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=s=640x360:d=2:r=25", "-pix_fmt", "yuv420p",
                        os.path.join(assets, "bga_piano_moonlight.mp4")], check=True, capture_output=True)
        track = {"track_id": "luna_p", "title": "Piano Test", "genre": "Emotional Piano Solo", "audio_file": audio, "duration_seconds": 6}
        with patch.object(luna_engine, "LUNA_DIR", tmp), patch.object(luna_engine, "BGA_ASSETS_DIR", assets), \
                patch.object(luna_engine, "_MIN_BGA_BYTES", 0):
            track = luna_engine.extract_audio_highlight(track, duration=15, start_override=1)
            track = luna_engine.render_luna_shorts_video(track)
        self.assertEqual(track["shorts"]["video_source"], "signature_bga")
        self.assertEqual(track["shorts"]["signature_bga_room"], "달밤 창가 피아노 (Piano)")
        probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height:format=duration",
                                "-of", "json", track["shorts"]["video_file"]], capture_output=True, text=True, check=True)
        info = json.loads(probe.stdout)
        self.assertEqual((info["streams"][0]["width"], info["streams"][0]["height"]), (1080, 1920))
        self.assertAlmostEqual(float(info["format"]["duration"]), 6, delta=0.5)  # 2초 루프가 음원 길이만큼 반복


if __name__ == "__main__":
    unittest.main()
