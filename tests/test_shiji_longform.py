"""Shiji 롱폼: episode.json 하나로 만드는 공통 스크립트 (shiji_longform/longform.py).

EP.01·02 는 옛 스크립트(코드에 박힌 대본·장면)로 만들어 2026-12-05 공개했다. 옮긴 뒤에도 같은 결과가 나오는지
커밋된 자막·길이 기록과 공개된 챕터 시각으로 확인한다.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

BASE = Path(__file__).resolve().parent.parent / "shiji_longform"
_spec = importlib.util.spec_from_file_location("longform", BASE / "longform.py")
lf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lf)

EPISODES = ("ep01-hanshin", "ep02-qin-fall")


class PublishedEpisodesTests(unittest.TestCase):
    def test_episodes_load_and_reproduce_subtitles_and_durations(self):
        for key in EPISODES:
            with self.subTest(key=key):
                ep_dir = BASE / key
                ep = lf.load_episode(ep_dir)
                durations = json.loads((ep_dir / "durations.json").read_text(encoding="utf-8"))
                new_durations, srt = lf.timing(ep, {c["id"]: c["audio_dur"] for c in durations["chapters"]})
                self.assertEqual(new_durations, durations)
                self.assertEqual(srt, (ep_dir / "subtitles_en_full.srt").read_text(encoding="utf-8"))

    def test_chapter_marks_match_what_was_published(self):
        # 작업기록_ShijiFiles_롱폼2편_업로드.md 의 챕터 타임스탬프
        published = {
            "ep01-hanshin": ["00:00", "01:25", "03:45", "05:03", "07:55", "10:19"],
            "ep02-qin-fall": ["00:00", "01:08", "03:19", "05:41", "07:37", "09:08"],
        }
        for key, marks in published.items():
            durations = json.loads((BASE / key / "durations.json").read_text(encoding="utf-8"))
            self.assertEqual([m[:5] for m in lf.chapter_marks(durations)], marks)
        self.assertEqual(lf.chapter_marks(json.loads((BASE / "ep02-qin-fall" / "durations.json").read_text()))[1],
                         "01:08 1. 상앙 — 자신이 만든 법에 죽은 설계자 (작법자폐)")

    def test_shot_plan_fills_each_chapter(self):
        ep_dir = BASE / "ep02-qin-fall"
        ep = lf.load_episode(ep_dir)
        durations = json.loads((ep_dir / "durations.json").read_text(encoding="utf-8"))
        plan = lf.shot_plan(ep, durations)
        self.assertEqual(sum(len(s) for _, s in plan), 25)
        for (cid, specs), ch in zip(plan, durations["chapters"]):
            self.assertAlmostEqual(sum(s["dur"] for s in specs), ch["audio_dur"] + ch["pad"], places=2)
        self.assertEqual([(s["type"], s["src"], s["dur"]) for s in plan[0][1]][:2],
                         [("flow", "flow_clips/01.mp4", 17.741), ("flow", "flow_clips/05.mp4", 16.473)])


def minimal(**over):
    ep = {"chapters": [{"id": "c0", "title": "00:00 시작", "ko": "나레이션", "en_lines": ["Line one.", "Two."],
                        "shots": [{"type": "img", "src": "scenes/a.png", "w": 1}]}]}
    ep["chapters"][0].update(over)
    return ep


class ValidateTests(unittest.TestCase):
    def test_minimal_is_valid(self):
        self.assertEqual(lf.validate(minimal()), [])

    def test_problems_are_listed(self):
        self.assertTrue(lf.validate({"chapters": []}))
        bad = lf.validate(minimal(ko="", en_lines=[""], shots=[{"type": "veo", "src": "/abs.mp4"}, {"type": "img", "src": "../x.png", "w": 0}]))
        text = "\n".join(bad)
        for needle in ("ko", "en_lines", "type", "상대 경로", "w 는"):
            self.assertIn(needle, text)
        dup = minimal(); dup["chapters"].append(dict(dup["chapters"][0]))
        self.assertIn("겹칩니다", "\n".join(lf.validate(dup)))

    def test_distribute_keeps_minimum_and_last_takes_rest(self):
        out = lf.distribute_shots([{"w": 1}, {"w": 1}, {"w": 2}], 10.0)
        self.assertEqual([s["dur"] for s in out], [2.5, 2.5, 5.0])
        self.assertEqual(lf.distribute_shots([{"w": 100}, {"w": 1}], 10.0)[1]["dur"], 2.0)


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        (self.tmp / "episode.json").write_text(json.dumps(minimal()), encoding="utf-8")

    def test_check_reports_missing_files(self):
        self.assertEqual(lf.main(["check", str(self.tmp)]), 1)
        (self.tmp / "scenes").mkdir(); (self.tmp / "scenes" / "a.png").write_bytes(b"x")
        self.assertEqual(lf.main(["check", str(self.tmp)]), 0)

    def test_bad_episode_and_usage(self):
        (self.tmp / "episode.json").write_text("{}", encoding="utf-8")
        self.assertEqual(lf.main(["check", str(self.tmp)]), 1)
        self.assertEqual(lf.main(["nope", str(self.tmp)]), 2)

    def test_assemble_refuses_when_scene_files_missing(self):
        with self.assertRaises(lf.EpisodeError):
            lf.assemble(lf.load_episode(self.tmp), self.tmp)

    def test_assemble_command_sequence(self):
        ep_dir = self.tmp
        (ep_dir / "scenes").mkdir(); (ep_dir / "scenes" / "a.png").write_bytes(b"x")
        (ep_dir / "durations.json").write_text(json.dumps({"total_sec": 5.7, "chapters": [{"id": "c0", "title": "t", "audio_dur": 5.0, "pad": 0.7}]}))
        calls = []
        with patch.object(lf, "run", side_effect=lambda c: calls.append([str(x) for x in c])):
            out = lf.assemble(lf.load_episode(ep_dir), ep_dir)
        self.assertEqual(len(calls), 5)  # 장면 1 + 이어 붙이기 + 나레이션 + BGM 섞기 + 자막 넣은 완성본
        self.assertEqual(Path(calls[-1][-1]), out)
        self.assertIn("mov_text", calls[-1])


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg 필요")
class RealRenderTests(unittest.TestCase):
    def test_tiny_episode_renders_with_audio_and_subtitles(self):
        tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        ff = lambda *a: subprocess.run(["ffmpeg", "-y", "-v", "error", *map(str, a)], check=True)
        (tmp / "scenes").mkdir(); (tmp / "flow_clips").mkdir(); (tmp / "audio_full").mkdir()
        ff("-f", "lavfi", "-i", "color=c=0x445566:s=640x360:d=1", "-frames:v", "1", tmp / "scenes" / "a.png")
        ff("-f", "lavfi", "-i", "testsrc=s=1280x720:d=2:r=24", "-pix_fmt", "yuv420p", tmp / "flow_clips" / "01.mp4")
        ff("-f", "lavfi", "-i", "sine=frequency=300:duration=3", "-c:a", "libmp3lame", tmp / "audio_full" / "c0.mp3")
        ff("-f", "lavfi", "-i", "sine=frequency=110:duration=2", "-ac", "2", tmp / "bgm_epic.wav")
        ep = minimal(shots=[{"type": "flow", "src": "flow_clips/01.mp4", "w": 1}, {"type": "img", "src": "scenes/a.png", "w": 1}])
        ep["output"] = "out.mp4"
        (tmp / "episode.json").write_text(json.dumps(ep), encoding="utf-8")
        dur = lf.probe_duration(tmp / "audio_full" / "c0.mp3")
        durations, srt = lf.timing(ep, {"c0": dur})
        (tmp / "durations.json").write_text(json.dumps(durations)); (tmp / "subtitles_en_full.srt").write_text(srt)
        out = lf.assemble(lf.load_episode(tmp), tmp)
        streams = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height", "-of", "json", str(out)], text=True)
        kinds = [s["codec_type"] for s in json.loads(streams)["streams"]]
        self.assertEqual(sorted(kinds), ["audio", "subtitle", "video"])
        self.assertIn('"width": 1920', streams)
        self.assertAlmostEqual(lf.probe_duration(out), durations["total_sec"], delta=0.5)


if __name__ == "__main__":
    unittest.main()
