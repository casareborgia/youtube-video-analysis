"""루나 가사·프롬프트 동기화 버그 수정 테스트 (fix/prompt-lyrics-mismatch).

버그 1) 레오 브리프(title_concept/topic/angle/target_audience)가 루나 콘셉트 프롬프트에 빠지거나
       LLM 실패 시 브리프와 무관한 템플릿 곡이 조용히 만들어짐.
버그 2) Lyria 호출에 가사가 전달되지 않아 음원 노랫말과 설명란 가사가 다름.
       + 설명란 가사를 LLM 이 옮겨 쓰면서 요약·변형됨.
       + 백업 신스(보컬 없음) 음원인데 설명란에 가사가 올라감.
LLM·Lyria·ffmpeg 호출은 전부 모킹한다.
"""

import base64
import os
import tempfile
import unittest
from unittest.mock import patch

import luna_engine
import producer

LYRICS_KO = "[Verse 1]\n창틀에 번진 빗물 자국\n푸른 도면 위로 흐르네\n\n[Chorus]\n번져버린 선들을 따라\n지난 계절의 너를 보낸다\n\n[Outro]\n비가 그치면..."

LEO_BRIEF = {
    "brief_id": 1,
    "title_concept": "Waterlogged Blueprint (물기 젖은 청사진)",
    "genre": "piano", "genre_name": "Neoclassical Piano",
    "mood": "rainy", "mood_name": "비 오는 창가 (Rainy Window)",
    "topic": "빗물에 번져버린 미완의 건축 도면을 바라보며 지난 계절의 약속을 떠나보내는 순간",
    "angle": "펠트 피아노 타건음과 빗방울 필드 레코딩으로 시작, 4마디째 첼로 보잉",
    "target_audience": "빗소리를 배경 삼아 감정을 정리하는 리스너",
    "keywords": ["펠트피아노", "빗물자국", "미완의도면"],
}


def _llm_concept(**overrides):
    base = {
        "title": "Bleeding Blueprints (빗물에 번진 청사진)",
        "story": "서사",
        "has_lyrics": True, "vocal_language": "ko", "vocal_style": "soft Korean vocals",
        "lyrics": LYRICS_KO,
        "lyria_prompt": "Felt piano ballad, 62 BPM, emotional Korean female vocals, singing in clear Korean lyrics, gentle outro fade-out",
        "visual_prompt": "cover", "tags": ["a"],
    }
    base.update(overrides)
    return base, "raw"


# ── 버그 1: 레오 브리프 반영 ──────────────────────────────────────────────
class LeoBriefIntoConceptTests(unittest.TestCase):
    def test_normalize_maps_music_brief_fields(self):
        b = luna_engine.normalize_leo_brief(LEO_BRIEF)
        self.assertEqual(b["title_concept"], LEO_BRIEF["title_concept"])
        self.assertEqual(b["audience"], LEO_BRIEF["target_audience"])
        self.assertEqual(b["keywords"], LEO_BRIEF["keywords"])
        # 일반 트렌드 리포트형(audience_triggers) 도 받는다
        self.assertEqual(luna_engine.normalize_leo_brief({"audience_triggers": "x"})["audience"], "x")
        self.assertIsNone(luna_engine.normalize_leo_brief("not a dict"))

    def test_prompt_contains_title_concept_angle_audience(self):
        captured = {}

        def fake_llm(messages, **kw):
            captured["prompt"] = messages[-1]["content"]
            captured["max_tokens"] = kw.get("max_tokens")
            return _llm_concept()

        with patch.object(luna_engine.llm_client, "call_llm_json", side_effect=fake_llm):
            c = luna_engine.generate_music_concept(genre="piano", mood="rainy", leo_brief=LEO_BRIEF, vocal_mode="lyrics")
        p = captured["prompt"]
        for needle in (LEO_BRIEF["title_concept"], LEO_BRIEF["topic"], LEO_BRIEF["angle"], LEO_BRIEF["target_audience"], "펠트피아노"):
            self.assertIn(needle, p)
        self.assertIn("기획서", p)                       # 브리프를 '영감'이 아닌 기획서로 지시
        self.assertGreaterEqual(captured["max_tokens"], 8192)  # 응답 잘림 → 폴백 사고 방지
        self.assertEqual(c["concept_source"], "llm")
        self.assertEqual(c["trend_brief"]["title_concept"], LEO_BRIEF["title_concept"])
        self.assertEqual(c["trend_brief"]["audience_triggers"], LEO_BRIEF["target_audience"])

    def test_llm_failure_keeps_brief_title_and_topic_and_flags_fallback(self):
        with patch.object(luna_engine.llm_client, "call_llm_json", side_effect=RuntimeError("down")):
            c = luna_engine.generate_music_concept(genre="piano", mood="rainy", leo_brief=LEO_BRIEF, vocal_mode="auto")
        self.assertEqual(c["title"], LEO_BRIEF["title_concept"])
        self.assertEqual(c["story"], LEO_BRIEF["topic"])
        self.assertEqual(c["concept_source"], "fallback")
        self.assertIn("템플릿", c["concept_warning"])
        self.assertIn("펠트피아노", c["tags"])
        self.assertIn("Theme:", c["lyria_prompt"])

    def test_archived_genres_are_rejected_instead_of_falling_back_to_lofi(self):
        # 보관 장르(대표 BGA 룸이 따로 없음)는 새 곡으로 만들지 않는다 — 예전엔 조용히 만들어지거나 lofi 템플릿으로 떨어졌다
        for genre in ("dark-ambient", "synthwave", "citypop", "kpop"):
            with patch.object(luna_engine.llm_client, "call_llm_json") as llm:
                with self.assertRaises(ValueError, msg=genre):
                    luna_engine.generate_music_concept(genre=genre, mood="focus", vocal_mode="auto")
            llm.assert_not_called()

    def test_allowed_genres_match_signature_rooms_and_presets(self):
        self.assertEqual(set(luna_engine.ALLOWED_GENRE_IDS),
                         {"lofi", "piano", "ambient", "sleep", "jazz", "acoustic", "rnb-chill"})
        self.assertEqual([g["id"] for g in luna_engine.ACTIVE_GENRE_PRESETS
                          if g["id"] not in luna_engine.ALLOWED_GENRE_IDS], [])
        rooms = {luna_engine.resolve_signature_bga(luna_engine.GENRE_SPECS[g]["name"])["genre_key"]
                 for g in luna_engine.ALLOWED_GENRE_IDS}
        self.assertEqual(rooms, {"lofi", "piano", "ambient", "sleep", "jazz", "acoustic", "chill"})  # 7개 룸 1:1


# ── 버그 2: Lyria 입력에 가사 포함 ───────────────────────────────────────
class LyriaInputTests(unittest.TestCase):
    def test_vocal_track_input_has_direction_then_exact_lyrics(self):
        track = {"lyria_prompt": "Felt piano ballad, 62 BPM, Korean female vocals", "has_lyrics": True,
                 "lyrics": LYRICS_KO, "vocal_language": "ko"}
        inp = luna_engine.build_lyria_input(track)
        self.assertTrue(inp.startswith("Felt piano ballad"))
        self.assertIn("Sing exactly the following lyrics in Korean", inp)
        self.assertIn(LYRICS_KO, inp)                     # 가사 원문이 한 글자도 바뀌지 않고 들어간다
        self.assertLess(inp.index("62 BPM"), inp.index("[Verse 1]"))

    def test_instrumental_track_input_has_no_lyrics(self):
        track = {"lyria_prompt": "Felt piano, no vocals", "has_lyrics": False, "lyrics": LYRICS_KO}
        inp = luna_engine.build_lyria_input(track)
        self.assertNotIn("[Verse", inp)
        self.assertNotIn("Sing exactly", inp)

    def test_sanitizer_touches_direction_but_not_lyrics(self):
        track = {"lyria_prompt": "dark drone pad", "has_lyrics": True, "vocal_language": "en",
                 "lyrics": "[Verse 1]\nIn the dark I hear the drone of the city"}
        inp = luna_engine.build_lyria_input(track)
        self.assertTrue(inp.startswith("deep night deep bass tone pad"))      # 지시문은 순화
        self.assertIn("In the dark I hear the drone of the city", inp)         # 가사는 원문 유지

    def test_length_hint_added_when_direction_has_no_length(self):
        track = {"lyria_prompt": "Felt piano, no vocals", "has_lyrics": False}
        inp = luna_engine.build_lyria_input(track, 180)
        self.assertEqual(inp, "Felt piano, no vocals. Full-length song, about 3 minutes long.")
        self.assertIn("about 2 minutes 30 seconds", luna_engine.build_lyria_input(track, 150))

    def test_length_hint_skipped_when_direction_already_has_length(self):
        for p in ("R&B, approx 3 minutes full-length", "lofi, 2-minute song", "ambient, 150 seconds", "jazz [0:00 - 0:10] intro"):
            inp = luna_engine.build_lyria_input({"lyria_prompt": p, "has_lyrics": False}, 180)
            self.assertNotIn("Full-length song, about", inp, p)

    def test_length_hint_precedes_lyrics(self):
        track = {"lyria_prompt": "Felt piano ballad, Korean female vocals", "has_lyrics": True,
                 "lyrics": LYRICS_KO, "vocal_language": "ko"}
        inp = luna_engine.build_lyria_input(track, 180)
        self.assertLess(inp.index("about 3 minutes"), inp.index("[Verse 1]"))
        self.assertIn(LYRICS_KO, inp)

    def test_lyria_generate_sends_lyrics_in_input_and_returns_output_text(self):
        sent = {}

        def fake_create(client, api_key, payload):
            sent["payload"] = payload
            return {"id": "it1", "status": "completed",
                    "outputs": [{"type": "text", "text": "[Verse 1]\n창틀에 번진 빗물 자국"},
                                {"type": "audio", "data": base64.b64encode(b"\x00" * 4000).decode()}]}

        track = {"lyria_prompt": "Felt piano ballad, 62 BPM", "has_lyrics": True, "lyrics": LYRICS_KO, "vocal_language": "ko"}
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(producer, "get_genai_client", return_value=None), \
             patch.object(producer, "_create_interaction", side_effect=fake_create), \
             patch.object(producer, "_wait_interaction", side_effect=lambda c, k, r, **kw: r):
            out = os.path.join(tmp, "a.mp3")
            text = luna_engine._lyria_generate("key", "lyria-3.5", luna_engine.build_lyria_input(track), 180, out)
            self.assertTrue(os.path.getsize(out) >= 4000)
        self.assertEqual(sent["payload"]["model"], "lyria-3.5")
        self.assertIn(LYRICS_KO, sent["payload"]["input"][0]["text"])
        self.assertIn("창틀에 번진", text)

    def _capture_payload(self, model):
        sent = {}

        def fake_create(client, api_key, payload):
            sent["payload"] = payload
            return {"id": "it1", "status": "completed",
                    "outputs": [{"type": "audio", "data": base64.b64encode(b"\x00" * 4000).decode()}]}

        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(producer, "get_genai_client", return_value=None), \
             patch.object(producer, "_create_interaction", side_effect=fake_create), \
             patch.object(producer, "_wait_interaction", side_effect=lambda c, k, r, **kw: r):
            luna_engine._lyria_generate("key", model, "Felt piano. Full-length song, about 3 minutes long.", 180,
                                        os.path.join(tmp, "a.mp3"))
        return sent["payload"]

    def test_lyria4_is_first_choice(self):
        self.assertEqual(luna_engine.LYRIA_MODELS[0], "lyria-4")
        self.assertIn("lyria-3.5", luna_engine.LYRIA_MODELS[1:])

    def test_lyria4_payload_has_no_duration_field(self):
        payload = self._capture_payload("lyria-4")
        self.assertEqual(payload["model"], "lyria-4")
        self.assertEqual(payload["response_format"], {"type": "audio"})
        self.assertIn("about 3 minutes", payload["input"][0]["text"])

    def test_lyria35_payload_keeps_duration_field(self):
        payload = self._capture_payload("lyria-3.5")
        self.assertEqual(payload["response_format"].get("duration_seconds"), 180)

    def test_generate_luna_audio_records_lyria_input_and_vocal_flags(self):
        track = {"track_id": "luna_test_sync", "lyria_prompt": "Felt piano ballad, 62 BPM", "has_lyrics": True,
                 "lyrics": LYRICS_KO, "vocal_language": "ko"}

        def fake_gen(key, model, prompt, dur, out_path):
            with open(out_path, "wb") as f:
                f.write(b"\x00" * 5000)
            return "[Verse 1] 창틀에 번진 빗물 자국"

        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(luna_engine, "LUNA_DIR", tmp), \
             patch.object(producer, "gemini_key", return_value="k"), \
             patch.object(luna_engine, "_lyria_generate", side_effect=fake_gen), \
             patch.object(luna_engine, "_ensure_audio_duration", return_value=180.0), \
             patch.object(luna_engine.vega_engine, "master_track", return_value=None):
            t = luna_engine.generate_luna_audio(track, duration_seconds=180, master_audio=False)
        self.assertIn(LYRICS_KO, t["lyria_input"])
        self.assertTrue(t["audio_has_vocals"])
        self.assertTrue(t["lyrics_in_audio"])
        self.assertIn("창틀에 번진", t["lyria_output_text"])

    def test_synth_fallback_marks_audio_without_vocals(self):
        track = {"track_id": "luna_test_fb", "lyria_prompt": "x", "has_lyrics": True, "lyrics": LYRICS_KO, "vocal_language": "ko"}

        def fake_synth(path, duration=180):
            with open(path, "wb") as f:
                f.write(b"\x00" * 5000)

        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(luna_engine, "LUNA_DIR", tmp), \
             patch.object(producer, "gemini_key", return_value=None), \
             patch.object(luna_engine, "_generate_fallback_ambient_mp3", side_effect=fake_synth), \
             patch.object(luna_engine, "_ensure_audio_duration", return_value=180.0):
            t = luna_engine.generate_luna_audio(track, duration_seconds=180, master_audio=False)
        self.assertFalse(t["is_ai_generated"])
        self.assertFalse(t["audio_has_vocals"])
        self.assertTrue(t["has_lyrics"])   # 가사 텍스트 자체는 남겨 UI 에서 볼 수 있다


# ── Lyria 3.5 입력 필터 확률적 차단 → 같은 모델 재시도 ────────────────────
class LyriaInputBlockRetryTests(unittest.TestCase):
    BLOCK = RuntimeError("Error code: 400 - {'error': {'message': \"Input blocked: The prompt could not be submitted. The prompt contains sensitive words that violate Google's Generative AI Prohibited Use policy\"}}")

    def _run(self, side_effect):
        track = {"track_id": "luna_retry", "lyria_prompt": "City pop, 108 BPM", "has_lyrics": True, "lyrics": LYRICS_KO, "vocal_language": "ko"}
        calls = []

        def fake_gen(key, model, prompt, dur, out_path):
            calls.append(model)
            r = side_effect(len(calls))
            if isinstance(r, Exception):
                raise r
            with open(out_path, "wb") as f:
                f.write(b"\x00" * 5000)
            return ""

        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(luna_engine, "LUNA_DIR", tmp), \
             patch.object(luna_engine, "LYRIA_INPUT_BLOCK_RETRY_DELAY", 0), \
             patch.object(producer, "gemini_key", return_value="k"), \
             patch.object(luna_engine, "_lyria_generate", side_effect=fake_gen), \
             patch.object(luna_engine, "_ensure_audio_duration", return_value=180.0), \
             patch.object(luna_engine.vega_engine, "master_track", return_value=None):
            t = luna_engine.generate_luna_audio(track, duration_seconds=180, master_audio=False)
        return t, calls

    def test_lyria4_block_codes_are_detected(self):
        for code in ("prohibited_content", "content_blocked", "blocklist"):
            self.assertTrue(luna_engine._is_lyria_input_block_error(RuntimeError(f"status=failed [{{'code': '{code}'}}]")), code)

    def test_is_block_error_detector(self):
        self.assertTrue(luna_engine._is_lyria_input_block_error(self.BLOCK))
        self.assertFalse(luna_engine._is_lyria_input_block_error(RuntimeError("status=failed internal error")))

    def test_block_then_pass_stays_on_first_model(self):
        t, calls = self._run(lambda n: self.BLOCK if n == 1 else None)
        self.assertEqual(calls, ["lyria-4", "lyria-4"])
        self.assertEqual(t["ai_model"], "lyria-4")
        self.assertEqual(t["lyria_block_retries"], 1)

    def test_block_twice_falls_to_next_model(self):
        t, calls = self._run(lambda n: self.BLOCK if n <= 2 else None)
        self.assertEqual(calls, ["lyria-4", "lyria-4", "lyria-3.5"])
        self.assertEqual(t["ai_model"], "lyria-3.5")
        self.assertNotIn("lyria_block_retries", t)

    def test_non_block_error_does_not_retry_same_model(self):
        t, calls = self._run(lambda n: RuntimeError("status=failed internal") if n == 1 else None)
        self.assertEqual(calls, ["lyria-4", "lyria-3.5"])

    def test_quota_error_still_raises_immediately(self):
        with self.assertRaises(RuntimeError) as cm:
            self._run(lambda n: RuntimeError("429 RESOURCE_EXHAUSTED spending cap"))
        self.assertIn("지출 한도", str(cm.exception))


# ── 버그 2: 설명란 가사는 원문 그대로 ────────────────────────────────────
class DescriptionLyricsTests(unittest.TestCase):
    def _track(self, **kw):
        t = {"title": "Bleeding Blueprints", "genre": "Emotional Piano Solo", "mood": "비 오는 창가", "story": "서사",
             "has_lyrics": True, "lyrics": LYRICS_KO, "vocal_style": "soft", "duration_seconds": 170}
        t.update(kw)
        return t

    def test_llm_placeholder_is_replaced_with_exact_lyrics(self):
        llm = ({"youtube_title": "T", "pinned_comment": "질문입니다.",
                "youtube_description": f"스토리\n\n작곡: 루나\n\n{luna_engine.LYRICS_PLACEHOLDER}\n\n[Timeline]\n0:00 X\n\n#a #b"}, "raw")
        with patch.object(luna_engine.llm_client, "call_llm_json", return_value=llm):
            meta = luna_engine.build_luna_metadata(self._track())
        d = meta["youtube_description"]
        self.assertNotIn(luna_engine.LYRICS_PLACEHOLDER, d)
        self.assertIn(f"[Lyrics / 가사]\n{LYRICS_KO}", d)
        self.assertEqual(d.count("[Lyrics / 가사]"), 1)
        self.assertLess(d.index("[Lyrics / 가사]"), d.index("[Timeline]"))

    def test_llm_paraphrased_lyrics_are_replaced_by_original(self):
        paraphrased = "[Lyrics / 가사]\n[Verse 1]\n창가에 번진 빗물 흔적\n파란 도면 위로 흐른다\n\n[Chorus]\n흐려진 선을 따라 널 보낸다"
        llm = ({"youtube_title": "T", "pinned_comment": "질문입니다.",
                "youtube_description": f"스토리\n\n{paraphrased}\n\n[Timeline]\n0:00 X\n\n#a"}, "raw")
        with patch.object(luna_engine.llm_client, "call_llm_json", return_value=llm):
            meta = luna_engine.build_luna_metadata(self._track())
        d = meta["youtube_description"]
        self.assertNotIn("창가에 번진 빗물 흔적", d)        # LLM 변형 가사 제거
        self.assertIn("창틀에 번진 빗물 자국", d)            # 원문 가사 삽입
        self.assertEqual(d.count("[Lyrics / 가사]"), 1)
        self.assertIn("[Timeline]", d)
        self.assertIn("#a", d)

    def test_llm_omitted_lyrics_are_inserted_before_timeline(self):
        llm = ({"youtube_title": "T", "pinned_comment": "질문입니다.",
                "youtube_description": "스토리\n\n[Timeline]\n0:00 X"}, "raw")
        with patch.object(luna_engine.llm_client, "call_llm_json", return_value=llm):
            meta = luna_engine.build_luna_metadata(self._track())
        d = meta["youtube_description"]
        self.assertIn(LYRICS_KO, d)
        self.assertLess(d.index("[Lyrics"), d.index("[Timeline]"))

    def test_prompt_does_not_ask_llm_to_copy_full_lyrics(self):
        captured = {}

        def fake(messages, **kw):
            captured["p"] = messages[-1]["content"]
            raise RuntimeError("down")

        long_lyrics = "\n".join(f"[Verse {i}]\n가사 줄 {i}" for i in range(1, 15)) + "\n\n[Outro]\n마지막 여운"
        with patch.object(luna_engine.llm_client, "call_llm_json", side_effect=fake):
            luna_engine.build_luna_metadata(self._track(lyrics=long_lyrics))
        self.assertIn(luna_engine.LYRICS_PLACEHOLDER, captured["p"])
        self.assertIn("가사 줄 1", captured["p"])
        self.assertNotIn("마지막 여운", captured["p"])   # 전문이 아닌 발췌(앞 10줄)만 제공
        self.assertIn("직접 옮겨 쓰지 말 것", captured["p"])

    def test_fallback_description_has_exact_lyrics(self):
        with patch.object(luna_engine.llm_client, "call_llm_json", side_effect=RuntimeError("down")):
            meta = luna_engine.build_luna_metadata(self._track())
        self.assertIn(f"[Lyrics / 가사]\n{LYRICS_KO}", meta["youtube_description"])
        self.assertIn("보컬: 루나", meta["youtube_description"])

    def test_vocal_less_audio_drops_lyrics_and_vocal_credit(self):
        with patch.object(luna_engine.llm_client, "call_llm_json", side_effect=RuntimeError("down")):
            meta = luna_engine.build_luna_metadata(self._track(audio_has_vocals=False))
        d = meta["youtube_description"]
        self.assertNotIn("[Lyrics", d)
        self.assertNotIn("보컬:", d)
        self.assertNotIn("가사", meta["youtube_tags"])
        self.assertIn("순수연주곡", meta["youtube_tags"])

    def test_legacy_track_without_flag_still_includes_lyrics(self):
        with patch.object(luna_engine.llm_client, "call_llm_json", side_effect=RuntimeError("down")):
            meta = luna_engine.build_luna_metadata(self._track())   # audio_has_vocals 키 없음 (구 트랙)
        self.assertIn("[Lyrics / 가사]", meta["youtube_description"])

    def test_description_capped_to_youtube_limit(self):
        long_lyrics = "\n".join(f"[Verse {i}]\n" + "가" * 200 for i in range(40))
        with patch.object(luna_engine.llm_client, "call_llm_json", side_effect=RuntimeError("down")):
            meta = luna_engine.build_luna_metadata(self._track(lyrics=long_lyrics))
        self.assertLessEqual(len(meta["youtube_description"]), luna_engine.YOUTUBE_DESCRIPTION_MAX)

    def test_shorts_description_excludes_lyric_body_paragraphs(self):
        base = {"youtube_description": f"스토리\n\n[Lyrics / 가사]\n[Verse 1]\n가사1\n\n[Chorus]\n가사2\n\n[Timeline]\n0:00", "youtube_tags": []}
        m = luna_engine.build_luna_shorts_metadata({"title": "X", "genre": "Lo-Fi / Chillhop"}, base)
        self.assertNotIn("가사2", m["youtube_description"])
        self.assertNotIn("[Chorus]", m["youtube_description"])
        self.assertIn("스토리", m["youtube_description"])


class SanitizerMusicTermTests(unittest.TestCase):
    def test_music_terms_survive_safety_sanitizer(self):
        out = luna_engine._sanitize_lyria_prompt("Dark Atmospheric Ambient, dark ambient drone, zero percussive attack, soft attack pads, a dark alley attack")
        self.assertIn("Dark Atmospheric Ambient", out)
        self.assertIn("dark ambient", out)
        self.assertIn("percussive attack", out)
        self.assertIn("soft attack", out)
        self.assertIn("deep night alley crescendo", out)   # 장르·음악 용어가 아닌 곳만 순화
        self.assertNotIn("drone", out)


class StripHelperTests(unittest.TestCase):
    def test_strip_keeps_non_lyric_sections(self):
        desc = "소개\n\n[Lyrics / 가사]\n[Verse 1]\n라라\n\n[Chorus]\n룰루\n\n✨ 구독해주세요\n\n[Timeline]\n0:00 A\n\n#tag"
        out = luna_engine._strip_llm_lyrics_section(desc)
        self.assertNotIn("라라", out)
        self.assertIn(luna_engine.LYRICS_PLACEHOLDER, out)
        self.assertIn("✨ 구독해주세요", out)
        self.assertIn("[Timeline]", out)
        self.assertIn("#tag", out)

    def test_strip_ignores_story_sentence_starting_with_gasa(self):
        desc = "가사 한 줄 한 줄이 빗물처럼 스며드는 곡입니다.\n\n[Timeline]\n0:00 A"
        self.assertEqual(luna_engine._strip_llm_lyrics_section(desc), desc)

    def test_strip_handles_colon_header(self):
        desc = "소개\n\nLyrics:\n[Verse 1]\n라라\n\n#tag"
        out = luna_engine._strip_llm_lyrics_section(desc)
        self.assertNotIn("라라", out)
        self.assertIn("#tag", out)

    def test_strip_without_lyrics_is_noop(self):
        desc = "소개\n\n[Timeline]\n0:00 A"
        self.assertEqual(luna_engine._strip_llm_lyrics_section(desc), desc)


class EngineCreditTests(unittest.TestCase):
    """설명란 사운드 엔진 크레딧은 실제 생성 모델을 따른다 (LLM 실패 시 폴백 설명란)."""

    def _desc(self, **kw):
        t = {"title": "T", "genre": "Emotional Piano Solo", "mood": "m", "story": "s"}
        t.update(kw)
        with patch.object(luna_engine.llm_client, "call_llm_json", side_effect=RuntimeError("llm down")):
            return luna_engine.build_luna_metadata(t)["youtube_description"]

    def test_lyria4_credit(self):
        self.assertIn("사운드 엔진: Google DeepMind Lyria 4", self._desc(ai_model="lyria-4"))

    def test_fallback_model_credit(self):
        self.assertIn("사운드 엔진: Google DeepMind Lyria 3.5", self._desc(ai_model="lyria-3.5"))

    def test_local_synth_credit(self):
        self.assertIn("사운드 엔진: 루나 오토 신스 (로컬)", self._desc(ai_model="Local Synth"))

    def test_old_track_without_model(self):
        d = self._desc()
        self.assertIn("사운드 엔진: Google DeepMind Lyria", d)
        self.assertNotIn("Lyria 3 Pro", d)


if __name__ == "__main__":
    unittest.main()


class SongLengthTests(unittest.TestCase):
    """2026-12-17 롱폼용 기본 곡 길이 3분 → 5분."""

    def _prompt(self, vocal_mode, **kw):
        captured = {}

        def fake_llm(messages, **k):
            captured["prompt"] = messages[-1]["content"]
            return _llm_concept()

        with patch.object(luna_engine.llm_client, "call_llm_json", side_effect=fake_llm):
            luna_engine.generate_music_concept(genre="piano", mood="rainy", leo_brief=LEO_BRIEF, vocal_mode=vocal_mode, **kw)
        return captured["prompt"]

    def test_default_is_five_minutes(self):
        self.assertEqual(luna_engine.LUNA_SONG_SECONDS, 300)
        import inspect
        self.assertEqual(inspect.signature(luna_engine.generate_luna_audio).parameters["duration_seconds"].default, 300)

    def test_concept_prompt_uses_five_minutes_by_default(self):
        for mode in ("lyrics", "instrumental", "auto"):
            p = self._prompt(mode)
            self.assertIn("5분 완곡", p, mode)
            self.assertNotIn("3분", p, mode)
            self.assertNotIn("approx 3 minutes", p, mode)

    def test_vocal_prompt_allows_interlude_for_long_songs(self):
        self.assertIn("[Interlude]", self._prompt("lyrics"))
        self.assertNotIn("[Interlude]", self._prompt("lyrics", duration_seconds=180))

    def test_concept_prompt_follows_requested_length(self):
        p = self._prompt("instrumental", duration_seconds=180)
        self.assertIn("approx 3 minutes", p)
        self.assertNotIn("5분", p)

    def test_length_words(self):
        self.assertEqual(luna_engine._song_length_words(300), ("5분", "approx 5 minutes", 5))
        self.assertEqual(luna_engine._song_length_words(None)[2], 5)
