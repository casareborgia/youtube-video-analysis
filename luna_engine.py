# 에이전트 루나(Agent Luna) AI 음악 자동화 코어 모듈
# Lyria 4 음악 생성(실패 시 3.5 → 3 Pro 순으로 대체), 나노바나나 감성 비주얼, ffmpeg 켄번즈 영상 렌더링, 유튜브 업로드
import os
import re
import json
import base64
import time
import glob
import shutil
import subprocess
import urllib.request
import urllib.error
from typing import Optional

import llm_client
import luna_decisions
import producer
import uploader
import vega_engine

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
LUNA_DIR = os.path.join(DATA_DIR, "luna_music")
os.makedirs(LUNA_DIR, exist_ok=True)

# ── 채널 브랜드 상수 (루나의 심야 서재) ─────────────────────────────────────
# 핸들(@...)은 바뀔 수 있고 과거 @음악에이전트-c3j → 현재 @LunaAIMusic-x1s 로 이미 한 번 바뀌었다.
# 설명란의 구독 링크는 절대 깨지지 않는 채널 ID URL 을 쓴다.
LUNA_CHANNEL_ID = "UCowTfbpKpXDBF3Mc50H4iGQ"
LUNA_CHANNEL_SUBSCRIBE_URL = f"https://www.youtube.com/channel/{LUNA_CHANNEL_ID}?sub_confirmation=1"

# ── 장르 및 무드 독립 스펙 (7개 장르 고정: ALLOWED_GENRE_IDS — trend_scout.CORE_LUNA_GENRES·GENRE_BASE_WEIGHTS 와 동기) ───
GENRE_PRESETS = [
    {"id": "lofi", "name": "Lo-Fi / Chillhop", "desc": "따뜻한 바이닐 노이즈와 칠한 비트, 공부/코딩/휴식용 (핵심 주력)"},
    {"id": "piano", "name": "Emotional Piano Solo", "desc": "한 편의 영화 같은 서정적이고 감동적인 피아노 멜로디 (핵심 주력)"},
    {"id": "ambient", "name": "Cinematic Ambient", "desc": "깊은 공간감과 서정적인 패드 사운드, 명상/수면용 (핵심 주력)"},
    {"id": "sleep", "name": "Deep Sleep / Meditation", "desc": "432Hz 델타파 기반의 극도의 이완과 힐링 사운드스케이프 (핵심 주력)"},
    {"id": "jazz", "name": "Late Night Jazz Cafe", "desc": "감미로운 피아노 트리오와 잔잔한 콘트라베이스 (핵심 주력)"},
    {"id": "acoustic", "name": "Warm Acoustic / Folk", "desc": "따스한 핑거스타일 어쿠스틱 기타와 서정적 첼로 선율, 힐링 포크 (핵심 주력)"},
    {"id": "dark-ambient", "name": "Dark Atmospheric Ambient", "desc": "심해와 우주의 신비로운 초저역 펄스, 극도의 딥워크 집중용 (보관)"},
    {"id": "synthwave", "name": "Synthwave / Cyberpunk", "desc": "80년대 레트로 아날로그 신디사이저와 드라이브 비트 (보관)"},
    {"id": "citypop", "name": "Nostalgic City Pop", "desc": "80s 레트로 신스 브라스와 경쾌한 슬랩 베이스, 도심 드라이브 감성 (보관)"},
    {"id": "rnb-chill", "name": "Slow R&B Chillout", "desc": "몽환적인 808 서브 베이스와 세련된 어번 네오소울 건반 그루브 (핵심 주력)"}
]

# 새 곡을 만들 수 있는 장르 — 장르 대표 BGA 룸(SIGNATURE_BGA_MAP)이 각자 있는 7개 (2026-10-23 사용자 확정).
# 다크 앰비언트·신스웨이브·시티팝은 보관 장르라 기존 곡 표시용으로만 남기고 새로 만들지 않는다.
# 레오 브리프·일일 루틴도 이 7개를 돌린다 (trend_scout.CORE_LUNA_GENRES).
ALLOWED_GENRE_IDS = ("lofi", "piano", "ambient", "sleep", "jazz", "acoustic", "rnb-chill")
ACTIVE_GENRE_PRESETS = [g for g in GENRE_PRESETS if g["id"] in ALLOWED_GENRE_IDS]


def ensure_allowed_genre(genre) -> str:
    """생성 요청 장르 id 를 검증한다. 비어 있으면 lofi, 보관·미지원 장르면 ValueError."""
    g = (genre or "lofi").strip()
    if g not in ALLOWED_GENRE_IDS:
        raise ValueError(f"'{g}' 장르는 새 곡으로 만들 수 없습니다 (허용: {', '.join(ALLOWED_GENRE_IDS)})")
    return g

GENRE_SPECS = {
    "lofi": {
        "name": "Lo-Fi / Chillhop",
        "bpm_range": "70-85 BPM",
        "instruments": "warm Fender Rhodes chords, dusty vinyl crackle, gentle acoustic bass, relaxed 75 bpm swing drums, mellow night jazz guitar licks",
        "sound_texture": "warm analog tape saturation, cozy nostalgic bedroom ambience, relaxed chillhop swing",
        "visual_style": "A cozy 16:9 lofi anime illustration of a midnight wooden study desk, a cute calico cat sleeping peacefully curled up next to a glowing green banker desk lamp, an open vintage notebook and sheet music on the desk, a warm ceramic mug with gentle steam rising, soft rain falling outside the large window overlooking blurred night city bokeh, warm amber and cozy brown tones, peaceful and comforting ambiance, Studio Ghibli inspired, hand-drawn feel, highly detailed, no text, no watermark, 8k",
        "vocal_affinity": "optional",
        "vocal_style_hint": "soft whispered chillhop vocals, melodic mumbles, or dreamy vocal chops"
    },
    "ambient": {
        "name": "Cinematic Ambient",
        "bpm_range": "50-65 BPM or beatless",
        "instruments": "lush evolving synthesizer pads, 432Hz harmonic soundscape, deep sub drone, shimmering ethereal reverb textures, subtle calm atmospheric breeze",
        "sound_texture": "vast cosmic space, deep meditative stillness, healing ethereal overtones, no harsh beats, purely transcendent",
        "visual_style": "A cozy 16:9 lofi anime illustration of a peaceful bedroom corner at deep midnight, a large circular window showing a gentle crescent moon and starry night sky, a cute calico cat sleeping curled up on a fluffy blanket beside a small warm bedside nightlight, steaming cup of herbal tea resting on a wooden stool, deep indigo and soft warm gold palette, extreme serenity, sleepy and tranquil mood, Studio Ghibli inspired, hand-drawn feel, highly detailed, no text, no watermark, 8k",
        "vocal_affinity": "none",
        "vocal_style_hint": "purely instrumental or wordless ethereal pad textures, zero spoken lyrics"
    },
    "synthwave": {
        "name": "Synthwave / Cyberpunk",
        "bpm_range": "110-128 BPM",
        "instruments": "vintage analog synthesizers (Juno-106, Moog bassline), driving 16th-note arpeggios, gated reverb 80s LinnDrum snare, punchy cybernetic kick, retro neon synth lead",
        "sound_texture": "80s retro-futuristic night drive, high dynamic energy, pulsing highway groove, analog warmth with modern punch",
        "visual_style": "A cozy 16:9 lofi anime illustration of a retro synth studio desk at midnight, a cute calico cat sleeping peacefully on top of a warm analog synthesizer, subtle neon city skyline glowing outside the window, soft warm purple and amber accents, Studio Ghibli inspired, 8k, no text, no watermark",
        "vocal_affinity": "optional",
        "vocal_style_hint": "80s retro synth-pop vocals, driving and nostalgic, emotive retro chorus"
    },
    "sleep": {
        "name": "Deep Sleep / Meditation",
        "bpm_range": "45-55 BPM or beatless",
        "instruments": "432Hz and 528Hz healing delta-theta brainwave tones, ultra-soft Tibetan singing bowl whispers, warm oceanic ambient pad swell, gentle bedtime rain soundscape, peaceful harp touches",
        "sound_texture": "deep restorative relaxation, zero percussive attack, profound tranquility, anxiety-melting acoustic cocoon",
        "visual_style": "A cozy 16:9 lofi anime illustration of a dreamy midnight sanctuary, a fluffy bed beside a moonlit window, a cute calico cat sleeping deeply curled in a soft nest of blankets, gentle starlight, soothing warm nightlight, deep indigo and lavender hues, tranquil bedtime ambiance, Studio Ghibli inspired, hand-drawn feel, highly detailed, no text, no watermark, 8k",
        "vocal_affinity": "none",
        "vocal_style_hint": "purely instrumental, zero vocal distractions for deep sleep and meditation"
    },
    "jazz": {
        "name": "Late Night Jazz Cafe",
        "bpm_range": "65-80 BPM",
        "instruments": "warm grand piano chords with lyrical improvisation, walking acoustic double bass, brushed jazz snare drum and ride cymbal, muted brass accents",
        "sound_texture": "smoky midnight jazz club, authentic live acoustic ensemble feel, sophisticated soulfulness, intimate cafe warmth",
        "visual_style": "A cozy 16:9 lofi anime illustration of a dimly lit midnight jazz cafe corner, warm amber lighting, an acoustic upright piano, a cute calico cat napping peacefully on a plush armchair, gentle rain outside the cafe window, Studio Ghibli inspired, hand-drawn feel, 8k, no text, no watermark",
        "vocal_affinity": "optional",
        "vocal_style_hint": "intimate smoky late-night jazz cafe vocals, warm velvety tone"
    },
    "piano": {
        "name": "Emotional Piano Solo",
        "bpm_range": "55-75 BPM",
        "instruments": "solo concert grand piano with felt damping intimacy, expressive acoustic hammer and pedal resonance, subtle cinematic string quartet swell in background",
        "sound_texture": "deeply emotional cinematic storytelling, expressive dynamic touch from pianissimo to forte, poignant and heart-touching melody",
        "visual_style": "A cozy 16:9 lofi anime illustration of a vintage dark wooden upright piano resting beside a rain-spattered window at midnight, a small brass desk lamp glowing warmly on top of the piano illuminating open yellowed sheet music, a cute calico cat sleeping curled up soundly on a soft velvet cushion next to the piano pedals, blue moonlight and water droplets on the glass, nostalgic warm storybook aesthetic, gentle tranquility, Studio Ghibli inspired, hand-drawn feel, highly detailed, no text, no watermark, 8k",
        "vocal_affinity": "none",
        "vocal_style_hint": "purely instrumental solo piano, no vocals"
    },
    "citypop": {
        "name": "Nostalgic City Pop",
        "bpm_range": "100-118 BPM",
        "instruments": "vintage DX7 electric piano, punchy slap bassline, warm 80s brass synth stabs, crisp disco-funk drum groove, shimmering chorus guitar",
        "sound_texture": "retro metropolitan evening drive, sparkling city nightscape, nostalgic upbeat breeze, stylish analog warmth",
        "visual_style": "A cozy 16:9 retro anime illustration of an aesthetic 80s room balcony at twilight, a cute calico cat sleeping curled on a rattan chair, retro city skyline and soft sunset pastel colors outside, Studio Ghibli inspired, 8k, no text, no watermark",
        "vocal_affinity": "high",
        "vocal_style_hint": "clear, upbeat, nostalgic and sparkling melodic hook with effortless emotional depth"
    },
    "acoustic": {
        "name": "Warm Acoustic / Folk",
        "bpm_range": "68-85 BPM",
        "instruments": "warm fingerstyle steel-string acoustic guitar, gentle wooden cello resonance, soft shaker and tambourine, subtle ambient birdsong and wind chimes",
        "sound_texture": "sunlit wooden cabin, organic earthiness, soothing emotional comfort, intimate acoustic storytelling",
        "visual_style": "A cozy 16:9 lofi anime illustration of a warm wooden attic study corner with an acoustic guitar leaning on a bookshelf, a cute calico cat sleeping peacefully in a patch of golden afternoon sunlight on a woven rug, warm nostalgic storybook feel, Studio Ghibli inspired, hand-drawn feel, 8k, no text, no watermark",
        "vocal_affinity": "high",
        "vocal_style_hint": "warm emotional indie folk singer-songwriter vocals, heartfelt acoustic storytelling"
    },
    "rnb-chill": {
        "name": "Slow R&B Chillout",
        "bpm_range": "65-80 BPM",
        "instruments": "mellow neo-soul electric keyboard, deep warm 808 sub bass, laid-back trap-soul rimshot and hi-hats, distant filtered vocal ambient chops",
        "sound_texture": "late night rooftop breeze, sensual velvety warmth, slow seductive groove, deep emotional resonance",
        "visual_style": "A cozy 16:9 lofi anime illustration of a warm midnight study balcony overlooking soft city lights, fairy lights glowing gently, a cute calico cat sleeping peacefully on a soft outdoor lounger cushion, warm purple and amber tones, Studio Ghibli inspired, 8k, no text, no watermark",
        "vocal_affinity": "high",
        "vocal_style_hint": "silky smooth contemporary R&B chillout vocals, emotive falsetto, laid-back modern urban groove"
    },
    "dark-ambient": {
        "name": "Dark Atmospheric Ambient",
        "bpm_range": "40-60 BPM or beatless",
        "instruments": "deep resonant sub-bass drone, atmospheric modular synthesis textures, binaural field recordings of deep ocean caves, ethereal reverb trails",
        "sound_texture": "mysterious abyss, zero distraction, ultimate hyper-focus cocoon, profound cinematic depth",
        "visual_style": "A cozy 16:9 lofi anime illustration of a silent moonlit study library at 3 AM, towering dark wooden bookshelves, a cute calico cat sleeping soundly beside an old glowing brass lantern on a massive oak desk, tranquil midnight silence, deep shadows and warm amber focal point, Studio Ghibli inspired, 8k, no text, no watermark",
        "vocal_affinity": "none",
        "vocal_style_hint": "purely instrumental deep focus drone, zero vocals"
    }
}

MOOD_PRESETS = [
    {"id": "dawn", "name": "새벽 감성 (Dawn Solitude)"},
    {"id": "rainy", "name": "비 오는 창가 (Rainy Window)"},
    {"id": "focus", "name": "깊은 몰입 (Deep Focus)"},
    {"id": "dreamy", "name": "몽환적인 우주 (Cosmic Dream)"},
    {"id": "warm", "name": "따뜻한 위로 (Warm Solace)"},
    {"id": "nostalgia", "name": "아련한 그리움 (Nostalgia)"},
    {"id": "bittersweet", "name": "달콤씁쓸한 기억 (Bittersweet)"},
    {"id": "breezy", "name": "선선한 바람 (Breezy Afternoon)"},
    {"id": "reflective", "name": "조용한 사색 (Reflective Silence)"},
    {"id": "cozy", "name": "포근한 안식 (Cozy Haven)"}
]


def detect_vocal_language(text: str = "") -> str:
    """
    주제어나 트렌드 브리프 텍스트를 분석하여 최적의 보컬 언어 코드('ko', 'en', 'ja')를 지능적으로 판별합니다.
    기본값은 한국어('ko')이며, 원클릭 시 사용자가 영문이나 일어로 입력했거나 관련 키워드가 있을 경우에만 전환됩니다.
    """
    if not text:
        return "ko"
    
    t = str(text).lower().strip()
    
    # 1. 명시적 언어 키워드 우선 확인
    if any(k in t for k in ["영어", "english", "영문", "eng"]):
        return "en"
    if any(k in t for k in ["일본어", "japanese", "일어", "j-pop", "jpop"]):
        return "ja"
    if any(k in t for k in ["한국어", "korean", "한글", "국문", "k-pop", "kpop"]):
        return "ko"

    # 2. 문자 스크립트 기반 감지 (유니코드)
    has_korean = bool(re.search(r"[\uac00-\ud7a3]", text))
    has_japanese = bool(re.search(r"[\u3040-\u309f\u30a0-\u30ff]", text))
    
    if has_korean:
        return "ko"
    if has_japanese:
        return "ja"
        
    # 한글/일어가 전혀 없고 알파벳이 주를 이루는 경우 (영문 입력)
    ascii_letters = len(re.findall(r"[a-zA-Z]", text))
    if ascii_letters >= 4:
        return "en"

    return "ko"


# ── 보컬/연주곡 판정 보조 ──────────────────────────────────────────────
# 영문은 단어 경계(\b)로 검사해 "install", "instant" 같은 부분 문자열 오탐을 막는다.
_INST_KEYWORD_PATTERNS_EN = [
    r"\bpiano\s+solo\b",
    r"\bno\s+vocals?\b",
    r"\bwithout\s+vocals?\b",
    r"\binstrumentals?\b",
    r"\binst\b",
    r"\bbgm\b",
]
# 한글은 긴 표현을 먼저 둬야 "피아노 독주"가 "독주"보다 먼저 잡힌다.
_INST_KEYWORDS_KO = [
    "피아노 독주", "피아노 솔로", "노래없이", "보컬없이", "연주곡", "배경음악",
    "독주", "타건", "드론", "연주", "솔로",
]
_VOCAL_KEYWORD_PATTERNS_EN = [r"\bvocals?\b", r"\blyrics\b", r"\bsinging\b"]
_VOCAL_KEYWORDS_KO = ["보컬", "가사", "노랫말", "목소리", "노래"]
# 보컬 키워드 검사 전에 걷어내는 부정형 — "노래없이"에서 "노래"가 잡히는 것을 막는다.
_VOCAL_NEGATION_RE = re.compile(r"(?i)\bno\s+vocals?\b|\bwithout\s+vocals?\b|노래없이|보컬없이")


def _detect_inst_keyword(text: str) -> Optional[str]:
    """연주곡 키워드가 있으면 매칭된 키워드를, 없으면 None을 반환합니다."""
    if not text:
        return None
    for pat in _INST_KEYWORD_PATTERNS_EN:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            return m.group(0).lower()
    for kw in _INST_KEYWORDS_KO:
        if kw in text:
            return kw
    return None


def _detect_vocal_keyword(text: str) -> Optional[str]:
    """보컬 키워드가 있으면 매칭된 키워드를, 없으면 None을 반환합니다."""
    if not text:
        return None
    cleaned = _VOCAL_NEGATION_RE.sub("", text)
    for pat in _VOCAL_KEYWORD_PATTERNS_EN:
        m = re.search(pat, cleaned, re.IGNORECASE)
        if m:
            return m.group(0).lower()
    for kw in _VOCAL_KEYWORDS_KO:
        if kw in cleaned:
            return kw
    return None


def _sanitize_instrumental_lyria_prompt(prompt: str) -> str:
    """연주곡으로 확정된 곡의 Lyria 프롬프트에서 보컬·가사 지시어를 걷어내고 무보컬 지시를 보장합니다."""
    if not prompt:
        return "Masterpiece purely instrumental, no vocals, studio sound quality"
    p = prompt
    p = re.sub(r"(?i)\bsinging\s+in\s+[^,]+", "", p)
    p = re.sub(r"(?i)\b(female|male|korean|english|japanese|expressive|emotional|soulful|clear)?\s*vocals?\b(\s+(hooks?|style|chops?))?", "", p)
    p = re.sub(r"(?i)\b(singing|lyrics|lyrical)\b", "", p)
    p = re.sub(r",\s*(,\s*)+", ", ", p)
    p = re.sub(r"\s+", " ", p).strip(" ,.")
    low = p.lower()
    if "no vocals" not in low and "instrumental" not in low:
        p = f"{p}, purely instrumental, no vocals"
    elif "no vocals" not in low:
        p = f"{p}, no vocals"
    return p


def normalize_leo_brief(leo_brief) -> Optional[dict]:
    """레오 음악 브리프의 필드명을 통일한다.

    trend_scout 가 만드는 음악 브리프는 title_concept / topic / angle / target_audience / keywords 를 쓰고,
    일반 트렌드 리포트는 audience_triggers 를 쓴다. 루나 프롬프트가 어느 쪽을 받아도 빠지는 정보가 없도록
    한 가지 형태로 정리한다. dict 가 아니면 None.
    """
    if not isinstance(leo_brief, dict):
        return None
    kws = leo_brief.get("keywords") or []
    if isinstance(kws, str):
        kws = [k.strip() for k in re.split(r"[,/#\n]", kws) if k.strip()]
    return {
        "title_concept": str(leo_brief.get("title_concept") or "").strip(),
        "topic": str(leo_brief.get("topic") or "").strip(),
        "angle": str(leo_brief.get("angle") or "").strip(),
        "audience": str(leo_brief.get("target_audience") or leo_brief.get("audience_triggers") or "").strip(),
        "keywords": [str(k).strip() for k in kws if str(k).strip()],
        "genre": str(leo_brief.get("genre") or "").strip(),
        "mood": str(leo_brief.get("mood") or "").strip(),
    }


# ── 1. 음악 콘셉트 및 프롬프트 동적 AI 기획 ─────────────────────────────

# 루나 곡 기본 길이(초). 2026-12-17 Lyria 4 전환과 함께 3분 → 5분 (컴필레이션 롱폼용). Lyria 4 범위는 약 45초~5분.
LUNA_SONG_SECONDS = int(os.environ.get("LUNA_SONG_SECONDS", "300"))


def _song_length_words(duration_seconds):
    """기획 프롬프트에 넣을 길이 표현. 300 -> ('5분', 'approx 5 minutes', 5)."""
    total = int(duration_seconds or LUNA_SONG_SECONDS)
    m = max(1, int(round(total / 60)))
    return f"{m}분", f"approx {m} minutes", m


def generate_music_concept(genre="lofi", mood="dawn", custom_topic="", leo_brief=None, vocal_mode="auto",
                           duration_seconds=None):
    """
    LLM(Gemini 3.6 Flash)을 활용하여 장르별 독립 스펙과 레오의 트렌드 브리프를 결합,
    하드코딩 닻내림 없는 독창적인 곡 제목, 감성 서사, 가사(Lyrics, 필요시), Lyria 3 작곡 프롬프트, 앨범아트 프롬프트를 생성합니다.
    """
    len_ko, len_en, len_min = _song_length_words(duration_seconds)
    # 4분 이상이면 8섹션 가사만으로는 길이가 모자라 모델이 같은 후렴을 늘이거나 일찍 끝내므로 간주 구간을 허용한다
    long_form_note = (f" ({len_ko} 길이를 채우도록 [Interlude] 또는 [Instrumental Break] 구간을 1~2개 넣을 것)"
                      if len_min >= 4 else "")
    genre_key = ensure_allowed_genre(genre)  # 보관 장르가 조용히 lofi 로 바뀌거나 그대로 만들어지지 않도록
    genre_spec = GENRE_SPECS[genre_key]
    genre_info = next((g for g in GENRE_PRESETS if g["id"] == genre_key), GENRE_PRESETS[0])
    mood_info = next((m for m in MOOD_PRESETS if m["id"] == mood), MOOD_PRESETS[0])

    # 1. 보컬 모드 및 가사 생성 여부 판정
    #    우선순위: 명시 모드 > 주제 키워드 > 장르 vocal_affinity(none/high) > optional 은 LLM 위임
    #    should_have_lyrics: True(보컬 확정) / False(연주곡 확정) / None(LLM 이 has_lyrics 로 결정)
    v_mode = (vocal_mode or "auto").strip().lower()
    if v_mode in ("lyrics", "vocal", "yes", "true"):
        v_mode = "lyrics"
    elif v_mode in ("instrumental", "inst", "no", "false"):
        v_mode = "instrumental"
    else:
        v_mode = "auto"
    topic_str = f"{custom_topic} {(leo_brief.get('topic', '') if isinstance(leo_brief, dict) else '')}".lower()
    vocal_affinity = str(genre_spec.get("vocal_affinity", "optional")).lower()

    if v_mode == "lyrics":
        should_have_lyrics, vocal_reason = True, "explicit_mode"
    elif v_mode == "instrumental":
        should_have_lyrics, vocal_reason = False, "explicit_mode"
    else:
        vocal_kw = _detect_vocal_keyword(topic_str)
        inst_kw = _detect_inst_keyword(topic_str)
        if vocal_kw:
            should_have_lyrics, vocal_reason = True, f"keyword:{vocal_kw}"
        elif inst_kw:
            should_have_lyrics, vocal_reason = False, f"keyword:{inst_kw}"
        elif vocal_affinity == "none":
            should_have_lyrics, vocal_reason = False, "affinity:none"
        elif vocal_affinity == "high":
            should_have_lyrics, vocal_reason = True, "affinity:high"
        else:
            should_have_lyrics, vocal_reason = None, "llm"

    # 2. 지능형 보컬 언어 감지 및 동기화 (시티팝=일본어, R&B=영어 등 언어 왜곡 원천 차단)
    target_lang = detect_vocal_language(f"{custom_topic} {(leo_brief.get('topic', '') if isinstance(leo_brief, dict) else '')}")

    if target_lang == "ko":
        target_lang_name = "한국어 (Korean)"
        lang_instruction = """- 가사 언어: '한국어(Korean)'로 감성적이고 깊이 있는 노랫말 작성 (장르 분위기에 어울리는 감각적인 영문 훅이나 프레이즈 믹스 가능).
- Lyria 작곡 프롬프트 보컬 지침: 반드시 'emotional Korean female vocals, singing in clear Korean pronunciation, K-citypop / K-indie / K-R&B vocal style'을 명시하여 실제 오디오가 일본어나 영어로 잘못 합성되지 않도록 할 것. (절대 Tokyo, Japanese, American neo-soul 등 외국어 유발 단어를 넣지 말 것!)"""
        lang_lyria_hint = "emotional Korean female vocals, singing in clear Korean lyrics, natural Korean pronunciation, soulful K-indie / K-pop vocal hooks, studio vocal mastering quality, rich analog warmth"
    elif target_lang == "en":
        target_lang_name = "영어 (English)"
        lang_instruction = """- 가사 언어: '영어(English)'로 전곡 가사 작성 ([Verse 1], [Chorus], [Verse 2], [Chorus], [Outro]).
- Lyria 작곡 프롬프트 보컬 지침: 반드시 'expressive English vocals, singing in clear English pronunciation and lyrics'를 명시할 것."""
        lang_lyria_hint = "expressive English vocals, singing in clear English lyrics, lyrical vocal hooks, studio vocal mastering quality, rich analog warmth"
    else:  # 'ja'
        target_lang_name = "일본어 (Japanese)"
        lang_instruction = """- 가사 언어: '일본어(Japanese)'로 감성 노랫말 작성.
- Lyria 작곡 프롬프트 보컬 지침: 반드시 'Japanese female vocals, singing in natural Japanese lyrics'를 명시할 것."""
        lang_lyria_hint = "Japanese female vocals, singing in natural Japanese lyrics, authentic J-pop melodic hooks, studio vocal mastering quality, rich analog warmth"

    # 레오의 트렌드 브리프 정보 결합
    trend_context = ""
    trend_brief_applied = False
    brief = normalize_leo_brief(leo_brief)
    if brief:
        trend_brief_applied = True
        title_line = (
            f"- 레오가 제안한 곡 제목 컨셉: {brief['title_concept']}  ← title 은 이 컨셉의 핵심 이미지·단어를 유지한 채 다듬어 쓸 것 (완전히 다른 제목 금지)\n"
            if brief["title_concept"] else ""
        )
        trend_context = f"""
[★ 에이전트 레오(Leo)의 유튜브 실시간 음악 트렌드 분석 브리프 (이 곡의 기획 원본 — 반드시 그대로 따를 것)]
{title_line}- 곡 테마 & 감성 스토리라인: {brief['topic']}  ← story 는 이 서사를 그대로 구체화할 것 (다른 소재로 바꾸지 말 것)
- 30초 도입부 후킹 앵글: {brief['angle']}  ← lyria_prompt 의 시그니처 리드 악기·인트로 전개는 이 앵글을 그대로 구현할 것
- 타깃 리스너 / 시청자 반응 트리거: {brief['audience']}
- 핵심 트렌드 키워드: {', '.join(brief['keywords'])}
※ 위 브리프는 영감이 아니라 '기획서'입니다. 제목·서사·리드 악기·가사 소재가 브리프와 어긋나면 실패한 결과물로 간주됩니다.
"""

    vocal_style_hint = genre_spec.get("vocal_style_hint", "")
    if should_have_lyrics is True:
        vocal_prompt_section = f"""[보컬 및 가사 요구사항 (중요: 이 곡은 감성 보컬과 가사가 필요한 곡입니다)]
1. 보컬 언어 및 스타일 (목표 언어: {target_lang_name}):
   {lang_instruction}
   - 보컬 스타일 설명(vocal_style): {genre_spec['name']}의 감성과 {target_lang_name} 가창에 어울리는 매력적인 톤 서술.
2. 가사 작성(lyrics):
   - 곡의 서사(story), 감성 무드({mood_info['name']}), 그리고 트렌드 테마에 깊이 공감할 수 있는 웰메이드 감성 노랫말.
   - {len_ko} 완곡(Full-length)을 위한 완성도 높은 악곡 구조: [Verse 1], [Pre-Chorus], [Chorus], [Verse 2], [Chorus], [Bridge], [Final Chorus], [Outro] 구조로 작성할 것. (감정의 고조를 이끄는 [Bridge]와 자연스럽게 여운을 남기는 [Outro] 필수 포함){long_form_note}
3. Lyria 3 작곡 프롬프트(lyria_prompt):
   - 반드시 '영문(English)'으로 작성.
   - 고정된 템플릿 복사를 절대 금지하며, {genre_spec['bpm_range']} 범위 내에서 곡의 무드에 맞는 구체적 BPM(예: 74 BPM, 108 BPM 등)을 지정할 것.
   - {len_ko} 완곡 편성 지침: '{len_en} full-length arrangement, complete narrative song structure with emotional bridge and gentle fading outro'를 포함하여 곡이 중간에 끊기거나 도입부로 루프되지 않고 자연스러운 완곡으로 완결되도록 할 것.
   - 트렌드 브리프의 핵심 정서와 어울리는 독창적인 리드 악기 및 사운드 질감을 생생하게 묘사할 것.
   - 보컬 지침: 반드시 '{lang_lyria_hint}'를 포함하여 텍스트 가사와 실제 음원의 보컬 언어가 100% 일치하도록 작성할 것.
   - 'No vocals', 'instrumental only' 같은 무보컬 지시어를 '절대' 포함하지 말 것!"""

        json_schema_example = f"""{{
  "title": "영문 제목 (한글 부제)",
  "genre": "{genre_spec['name']}",
  "mood": "{mood_info['name']}",
  "story": "감성 서사 2~3문장 (트렌드 테마와 정서 반영)",
  "vocal_language": "{target_lang}",
  "has_lyrics": true,
  "vocal_style": "{target_lang_name} 감성 보컬 스타일 설명",
  "lyria_prompt": "영문 Lyria 작곡 프롬프트 (구체적 BPM, {len_ko} 완곡 구조, 독창적 리드 악기, '{lang_lyria_hint}' 포함)",
  "visual_prompt": "영문 앨범 커버 프롬프트 (16:9 와이드, 시네마틱 감성)",
  "tags": ["태그1", "태그2", "태그3", "태그4", "태그5", "태그6", "태그7", "태그8"],
  "lyrics": "[Verse 1]\\n가사 1절...\\n\\n[Pre-Chorus]\\n빌드업...\\n\\n[Chorus]\\n후렴구...\\n\\n[Verse 2]\\n가사 2절...\\n\\n[Chorus]\\n후렴구...\\n\\n[Bridge]\\n브릿지 감정 고조...\\n\\n[Final Chorus]\\n마지막 후렴...\\n\\n[Outro]\\n아웃트로 여운..."
}}"""
    elif should_have_lyrics is False:
        vocal_prompt_section = f"""[연주곡 요구사항 (순수 인스트루멘털 BGM)]
1. 순수 연주곡(Instrumental):
   - 보컬이 전혀 없는 깊은 집중/수면/휴식용 배경음악입니다.
   - Lyria 3 작곡 프롬프트(lyria_prompt)에 반드시 'No vocals, purely instrumental, studio sound quality, rich analog warmth, {len_en} full-length structure, evolving thematic progression, gentle natural outro fade-out'를 포함할 것.
2. 가사(lyrics) 및 보컬 스타일(vocal_style)은 생성하지 마세요 (null)."""

        json_schema_example = f"""{{
  "title": "영문 제목 (한글 부제)",
  "genre": "{genre_spec['name']}",
  "mood": "{mood_info['name']}",
  "story": "감성 서사 2~3문장 (트렌드 테마와 정서 반영)",
  "vocal_language": null,
  "has_lyrics": false,
  "vocal_style": null,
  "lyria_prompt": "영문 Lyria 작곡 프롬프트 (구체적 BPM, {len_ko} 완곡 악기 편성, 'No vocals, purely instrumental, gentle outro fade-out' 포함)",
  "visual_prompt": "영문 앨범 커버 프롬프트 (16:9 와이드, 시네마틱 감성)",
  "tags": ["태그1", "태그2", "태그3", "태그4", "태그5", "태그6", "태그7", "태그8"],
  "lyrics": null
}}"""
    else:  # vocal_affinity == "optional": 보컬 유무를 LLM 이 곡 성격에 맞춰 결정
        vocal_prompt_section = f"""[보컬 유무 자율 결정 (이 장르는 보컬 곡과 순수 연주곡이 모두 어울립니다)]
1. 곡의 서사와 무드에 비추어 보컬·가사가 필요한지 스스로 판단하고, 반환 JSON 의 "has_lyrics" 에 true/false 를 반드시 명시할 것.
2. 보컬 곡(has_lyrics: true)으로 정했다면 (목표 언어: {target_lang_name}):
   {lang_instruction}
   - 보컬 스타일 설명(vocal_style): {vocal_style_hint or genre_spec['name'] + ' 감성에 어울리는 톤'}.
   - 가사(lyrics): [Verse 1], [Pre-Chorus], [Chorus], [Verse 2], [Chorus], [Bridge], [Final Chorus], [Outro] 구조의 {len_ko} 완곡 가사.{long_form_note}
   - Lyria 3 작곡 프롬프트(lyria_prompt)에 반드시 '{lang_lyria_hint}' 를 포함할 것.
3. 순수 연주곡(has_lyrics: false)으로 정했다면:
   - lyrics, vocal_style, vocal_language 는 모두 null.
   - Lyria 3 작곡 프롬프트에 반드시 'No vocals, purely instrumental, studio sound quality, rich analog warmth, {len_en} full-length structure, gentle natural outro fade-out' 를 포함할 것.
4. 어느 쪽이든 lyria_prompt 는 영문으로, {genre_spec['bpm_range']} 범위의 구체적 BPM 과 {len_ko} 완곡 구조 지침을 포함할 것."""

        json_schema_example = f"""{{
  "title": "영문 제목 (한글 부제)",
  "genre": "{genre_spec['name']}",
  "mood": "{mood_info['name']}",
  "story": "감성 서사 2~3문장 (트렌드 테마와 정서 반영)",
  "vocal_language": "{target_lang} 또는 연주곡이면 null",
  "has_lyrics": "true 또는 false — 반드시 boolean 으로 명시",
  "vocal_style": "보컬 스타일 설명, 연주곡이면 null",
  "lyria_prompt": "영문 Lyria 작곡 프롬프트 (구체적 BPM, {len_ko} 완곡 구조, 보컬 곡이면 '{lang_lyria_hint}', 연주곡이면 'No vocals, purely instrumental' 포함)",
  "visual_prompt": "영문 앨범 커버 프롬프트 (16:9 와이드, 시네마틱 감성)",
  "tags": ["태그1", "태그2", "태그3", "태그4", "태그5", "태그6", "태그7", "태그8"],
  "lyrics": "가사 전문, 연주곡이면 null"
}}"""

    prompt = f"""당신은 따뜻한 휴식과 평온한 수면을 선물하는 유튜브 음악 채널 '루나의 심야 서재(Luna's Midnight Room)'의 수석 총괄 프로듀서이자 작곡가입니다.
새로운 싱글 음원을 위해 주어진 장르 고유의 음악적 정체성을 지키면서, 이전 곡들과 뚜렷하게 구별되는 독창적인 사운드와 작곡 프롬프트를 완성하세요.

[사운드 디자인 기본 참고 (영감 풀 — 그대로 복사하지 말고 창의적으로 재조합할 것)]
- 권장 BPM 범위: {genre_spec['bpm_range']}
- 장르 기본 악기 풀: {genre_spec['instruments']}
- 사운드 질감 & 무드: {genre_spec['sound_texture']}
- 비주얼 기본 톤: {genre_spec['visual_style']}
- 감성 무드: {mood_info['name']}
- 추가 테마/요청: {custom_topic or "리스너의 깊은 몰입과 감정적 해소를 이끄는 완성도 높은 사운드"}
{trend_context}

{vocal_prompt_section}

[★ 음악적 독창성 및 템플릿 복제 방지 절대 원칙 (필독)]
1. 장르 기본 악기 목록을 그대로 복사-붙여넣기하지 마십시오! 매 곡마다 동일한 악기 나열은 금지됩니다.
2. 곡마다 확실한 '시그니처 사운드(Signature Lead Sound)'를 하나 이상 지정하세요:
   - 예: 따뜻한 펠트 피아노, 어쿠스틱 첼로 솔로, 아날로그 신스 벨, 나일론 클래식 기타, 빈티지 로즈(Rhodes) 건반, 아날로그 테이프 워블, 비/바람 앰비언스 등
3. 에이전트 레오의 트렌드 브리프(테마, 시청자 반응, 추천 앵글)의 정서를 악기 선택과 리듬 편곡(그루브)에 직접 녹여내어 독창적인 곡으로 완성하세요.
4. 곡 제목(title): 장르와 무드의 정서를 압축한 감각적인 '영문 제목 (한글 부제)' 형식.
   - 흔해 빠진 클리셰 단어(Starlight, Midnight, Cafe 등)의 기계적 반복을 금지하고 독창적인 단어를 선택할 것.
   - '에이전트 루나'나 'Agent Luna' 같은 수식어는 곡 제목에 절대 넣지 마십시오.
   - 레오의 브리프에 '곡 제목 컨셉'이 있으면 그 컨셉을 기반으로 다듬을 것 (브리프의 핵심 이미지가 제목에 남아 있어야 함).
5. 앨범 커버 프롬프트(visual_prompt): 나노바나나/Imagen 생성용 영문 프롬프트 (16:9 와이드, 8k, no text, no watermark).
   - [★ 채널 시각적 정체성 절대 원칙 (필독)]:
     * 배너 및 프로필의 상징인 '잠자는 삼색 고양이(cute calico cat sleeping peacefully)'와 '따뜻한 심야 서재'를 100% 포함할 것!
     * 화풍은 반드시 'Cozy anime aesthetic, warm 2D lofi illustration, soft storybook style, Studio Ghibli inspired'를 따를 것.
     * [절대 금지]: photorealistic, real photo, hyperrealistic, 3D render, real person 등 실사/3D 키워드는 절대 쓰지 마세요.
     * 구도 가이드: Lo-Fi는 배너 책상 위, Piano는 창가 피아노 옆 방석, Ambient/Sleep은 달밤 침대/창가 코너에서 고양이가 곤히 자고 있는 씬을 묘사할 것.
6. 연관 태그(tags): 장르, 무드, 리스닝 상황을 아우르는 8개 태그 배열.

[반환 형식 — 반드시 순수 JSON만 출력하세요]
{json_schema_example}"""

    messages = [
        {"role": "system", "content": "You are the chief producer of Luna's Midnight Room (루나의 심야 서재). Output pure JSON only."},
        {"role": "user", "content": prompt}
    ]

    concept = None
    try:
        # 완곡 가사 8섹션 이상 + 영문 프롬프트를 한 번에 돌려받으므로 4096 으로는 응답이 잘려 JSON 파싱이 실패하고
        # (Gemini 는 thinking 토큰도 max_output_tokens 에 포함) 브리프와 무관한 폴백 콘셉트가 조용히 쓰이는 사고가 있었다.
        parsed, raw = llm_client.call_llm_json(messages, max_tokens=8192, temperature=0.75)
        if isinstance(parsed, dict) and parsed.get("title"):
            concept = parsed
            concept["concept_source"] = "llm"
            # 판정이 확정된 경우(명시 모드·키워드·affinity) LLM 응답이 이를 덮어쓰지 못한다.
            # optional(None) 일 때만 LLM 의 has_lyrics 를 신뢰한다.
            if should_have_lyrics is None:
                llm_has_lyrics = parsed.get("has_lyrics")
                if isinstance(llm_has_lyrics, str):
                    llm_has_lyrics = llm_has_lyrics.strip().lower() == "true"
                concept["has_lyrics"] = bool(llm_has_lyrics or parsed.get("lyrics"))
            else:
                concept["has_lyrics"] = should_have_lyrics
            if not concept.get("lyria_prompt"):
                concept["lyria_prompt"] = f"Masterpiece {genre_spec['name']} with {genre_spec['instruments']}, {genre_spec['bpm_range']}, {lang_lyria_hint if concept['has_lyrics'] else 'purely instrumental, no vocals'}"
    except Exception as e:
        print(f"[LunaEngine] LLM concept generation error: {e}")

    # 장르별 독립 멀티 Fallback (LLM 불가 시에도 장르 구분이 확실히 되도록 보장)
    if not concept:
        fallback_titles = {
            "lofi": ("Velvet Afterglow (벨벳빛 노을)", "비 내린 오후, 젖은 아스팔트 위로 번지는 주황빛 가로등을 바라보며 나만의 작은 방에서 즐기는 온전한 휴식."),
            "ambient": ("Aetherial Drift (에테르의 유영)", "끝없이 펼쳐진 은하수 사이로 고요히 흘러가는 시간, 온몸의 긴장이 풀리고 우주의 품에 안기는 순간."),
            "synthwave": ("Neon Horizon (네온의 지평선)", "보랏빛 안개가 자욱한 자정의 고속도로, 끝없는 네온 불빛을 가르며 미래로 질주하는 드라이브의 전율."),
            "sleep": ("Cradle of Stars (별들의 요람)", "오늘 하루 무거웠던 모든 생각과 불안을 밤하늘에 띄워 보내고, 부드러운 달빛 속에서 깊은 단잠으로 빠져듭니다."),
            "jazz": ("Blue Hour Reverie (푸른 시간의 몽상)", "오래된 재즈 바 구석, 얼음 녹는 소리와 함께 스며드는 감미로운 피아노 선율이 귓가를 다정하게 스칩니다."),
            "piano": ("Whispering Raindrops (빗방울의 속삭임)", "창가를 두드리는 빗방울 하나하나가 건반 위에 내려앉아, 가슴속 깊이 묻어둔 아련한 기억들을 깨웁니다."),
            "citypop": ("Midnight Expressway (심야의 고속도로)", "차창을 내리고 밤공기를 들이마시면 도시의 불빛들이 별처럼 쏟아져 내립니다. 어디론가 떠나고 싶은 밤의 설렘."),
            "acoustic": ("Forest Whispers (숲의 속삭임)", "나뭇잎 사이로 스며드는 따스한 오후 햇살처럼, 지친 마음에 조용히 스며드는 포근한 통기타 선율."),
            "rnb-chill": ("Purple Moonlight (보랏빛 달빛)", "어둠이 내려앉은 도심의 루프탑, 감미로운 선율 속에 오늘 하루의 무게를 가만히 내려놓습니다."),
            "dark-ambient": ("Abyssal Stillness (심연의 정적)", "빛이 닿지 않는 심해의 바닥, 아주 느린 저음의 맥동만이 남아 모든 잡념을 가라앉히는 깊은 몰입의 시간.")
        }
        f_title, f_story = fallback_titles.get(genre_key, fallback_titles["lofi"])
        # 레오 브리프가 있으면 하드코딩 제목·서사 대신 브리프의 제목 컨셉과 테마를 쓴다.
        # (LLM 이 죽었을 때 브리프와 전혀 무관한 곡이 조용히 만들어지는 것을 막는다)
        if brief:
            if brief["title_concept"]:
                f_title = brief["title_concept"]
            if brief["topic"]:
                f_story = brief["topic"]

        # Fallback 보컬/가사 정의
        fallback_lyrics_map = {
            "citypop": (
                "레트로 시티팝 감성의 맑고 청량한 K-보컬",
                "[Verse 1]\n흘러가는 차창 밖 노란 가로등 불빛\n도심의 소음을 뒤로한 채\n달려가는 심야버스 창가에 기대어\n스쳐가는 바람의 멜로디\n\n[Chorus]\n빛나는 네온사인 우리만의 밤\n달빛 속으로 너를 찾아 달려가\n시간이 멈춘 이 거리에 울려 퍼지는\n영원히 끝나지 않을 시티 팝\n\n[Verse 2]\n새벽 안개 너머로 푸른 바다가 보이고\n어느새 차가워진 손끝을 녹이며\n혼자만의 자유로운 숨을 쉬어\n\n[Chorus]\n빛나는 네온사인 우리만의 밤\n달빛 속으로 너를 찾아 달려가\n시간이 멈춘 이 거리에 울려 퍼지는\n영원히 끝나지 않을 시티 팝\n\n[Outro]\n새벽이 밝아올 때까지\nNeon lights in my heart, forever..."
            ),
            "acoustic": (
                "따스하고 서정적인 어쿠스틱 인디 포크 싱어송라이터 보컬",
                "[Verse 1]\n나뭇잎 사이로 내리는 오후의 햇살\n작은 찻잔에 담긴 따뜻한 온기\n조용히 귀 기울이면 들려오는\n오래된 통기타 소리\n\n[Chorus]\n바람이 전하는 작은 위로를 안고\n지친 마음에 쉬어갈 숲을 건너\n오늘도 괜찮다고 다정하게 속삭이는\n너의 목소리처럼 포근해\n\n[Outro]\n가만히 눈을 감고\n마음의 소릴 따라..."
            ),
            "rnb-chill": (
                "감미로운 팔세토와 그루브가 돋보이는 어번 R&B 보컬",
                "[Verse 1]\n자정이 지난 루프탑 차가운 바람\n보랏빛 도시의 불빛들이 흩날려\n천천히 흐르는 808 베이스 위에\n내 마음을 띄워보내\n\n[Chorus]\nSlow down baby, in this twilight groove\n밤하늘에 번지는 짙은 감정들\n아무 말 없이 그저 느끼면 돼\nThis late night chillout rhythm\n\n[Outro]\nDrifting away in the purple sky..."
            )
        }

        # LLM 없이 optional 장르를 만들 때는 연주곡을 기본값으로 둔다 (폴백 음원도 앰비언트 합성이라 보컬이 없다)
        if should_have_lyrics is None:
            should_have_lyrics, vocal_reason = False, "fallback:instrumental"

        fb_vocal_style = None
        fb_lyrics = None
        if should_have_lyrics:
            if target_lang == "en":
                fb_vocal_style = f"Expressive and soulful English vocals suited for {genre_spec['name']}"
                fb_lyrics = "[Verse 1]\nNeon reflections on the wet street lights\nCruising alone through the quiet heights\nMemories fade in the gentle breeze\n\n[Chorus]\nLost in the rhythm of the city glow\nWatching the midnight traffic flow\nNothing to hold us back anymore\n\n[Outro]\nFading into the dawn..."
            elif target_lang == "ja":
                fb_vocal_style = f"透明感のあるエモーショナルな日本語ボーカル ({genre_spec['name']})"
                fb_lyrics = "[Verse 1]\n夜の街を照らす ネオンの光\n雨上がりの風が 頬をなでてゆく\n\n[Chorus]\n終わらない夜の メロディーに抱かれて\nどこまでも走る ハイウェイ\n\n[Outro]\n朝が来るまで..."
            else:
                fb_vocal_style, fb_lyrics = fallback_lyrics_map.get(
                    genre_key,
                    (f"{genre_spec['name']} 스타일의 감미로운 한국어 보컬", "[Verse 1]\n조용히 흐르는 밤의 선율\n도심의 불빛 속에 번지는 그리움\n\n[Chorus]\n마음에 닿는 따뜻한 노래\n별빛 아래 우리만의 시간\n\n[Outro]\n영원히 기억될 순간...")
                )
            lyria_p = f"Masterpiece {genre_spec['name']} with {genre_spec['instruments']}, {genre_spec['bpm_range']}, {lang_lyria_hint}"
        else:
            lyria_p = f"Masterpiece {genre_spec['name']} with {genre_spec['instruments']}, {genre_spec['bpm_range']}, {genre_spec['sound_texture']}, purely instrumental, no vocals, studio mastering quality"

        if brief and (brief["topic"] or brief["angle"]):
            # 브리프의 테마·앵글을 Lyria 지시문에도 넣어 폴백 음원이 최소한 기획 방향은 따르게 한다
            lyria_p = f"{lyria_p}. Theme: {brief['topic'][:200]}. Intro hook: {brief['angle'][:200]}"

        concept = {
            "title": f_title,
            "genre": genre_spec["name"],
            "mood": mood_info["name"],
            "story": f_story,
            "vocal_language": target_lang if should_have_lyrics else None,
            "has_lyrics": should_have_lyrics,
            "vocal_style": fb_vocal_style,
            "lyrics": fb_lyrics,
            "lyria_prompt": lyria_p,
            "visual_prompt": genre_spec["visual_style"],
            "tags": ["루나의심야서재", "수면음악", "힐링음악", genre_key, mood_info["name"].split(" ")[0], "BGM"]
                    + (["가사", "노래", f"{genre_key.replace('-', '').capitalize()}Vocal"] if should_have_lyrics else ["순수연주곡", "몰입음악"])
                    + (brief["keywords"][:3] if brief else []),
            # LLM 기획이 실패해 템플릿으로 대체됐음을 UI·이력에 남긴다 (사용자가 재생성 여부를 판단할 수 있도록)
            "concept_source": "fallback",
            "concept_warning": (
                "AI 기획(LLM) 응답을 받지 못해 기본 템플릿 콘셉트로 대체됐습니다. "
                + ("레오 브리프의 제목·테마는 유지했지만 " if brief else "")
                + ("가사는 장르 기본 가사입니다. " if should_have_lyrics else "")
                + "결과가 기대와 다르면 LLM 연결을 확인한 뒤 다시 생성해주세요."
            ),
        }

    if concept:
        final_has_lyrics = bool(concept.get("has_lyrics"))
        concept["has_lyrics"] = final_has_lyrics
        concept["trend_brief_applied"] = trend_brief_applied
        concept["vocal_language"] = target_lang if final_has_lyrics else None
        # 판정 근거 기록 — 사후에 "왜 보컬/연주곡이 됐는지" 추적용 (A-3)
        concept["vocal_mode"] = v_mode
        concept["vocal_decision"] = {
            "resolved": "lyrics" if final_has_lyrics else "instrumental",
            "reason": vocal_reason,
        }
        if not final_has_lyrics:
            # 연주곡 확정: LLM 이 끼워 넣은 가사·보컬 설명을 비운다
            concept["lyrics"] = None
            concept["vocal_style"] = None

        # [핵심 안전망] Lyria 프롬프트 오디오 앵커링 원천 정제 및 보컬 언어 강제 동기화
        if concept.get("lyria_prompt"):
            lp = concept["lyria_prompt"]
            # 1. 한국어 모드일 때 일본어/도쿄 편향 키워드 원천 제거 (시티팝 도쿄 앵커링 차단)
            if target_lang == "ko" and final_has_lyrics:
                lp = re.sub(r"\b(80s\s+)?tokyo\s*(city\s*pop)?\b", "retro city pop", lp, flags=re.IGNORECASE)
                lp = re.sub(r"\btokyo\b", "city", lp, flags=re.IGNORECASE)
                lp = re.sub(r"\bjapanese(\s+female|\s+male)?\s+vocals?\b", "Korean female vocals", lp, flags=re.IGNORECASE)

            # 2. 보컬이 필요한 곡인 경우 목표 언어(Korean, English, Japanese) 지침 누락 시 자동 보강
            if final_has_lyrics:
                lp_lower = lp.lower()
                expected_kw = "korean" if target_lang == "ko" else ("english" if target_lang == "en" else "japanese")
                if expected_kw not in lp_lower:
                    lp = f"{lp.rstrip('.')}, {lang_lyria_hint}"
            else:
                # 연주곡 확정: 보컬 힌트 제거 + 무보컬 지시 보장
                lp = _sanitize_instrumental_lyria_prompt(lp)

            # 3. 목표 길이 완곡 및 자연스러운 아웃트로(Fade-out) 종결 지침 보강
            lp_lower = lp.lower()
            if "outro" not in lp_lower and "fade" not in lp_lower:
                lp = f"{lp.rstrip('.')}, full {len_min}-minute complete arrangement, natural ending with gentle outro fade-out"

            concept["lyria_prompt"] = lp

        if trend_brief_applied and brief:
            concept["trend_brief"] = {
                "title_concept": brief["title_concept"],
                "topic": brief["topic"],
                "angle": brief["angle"],
                "audience_triggers": brief["audience"],
                "keywords": brief["keywords"],
            }

    return concept


def _sanitize_lyria_prompt(prompt: str) -> str:
    """Google GenAI Safety 정책(content_blocked)을 유발할 수 있는 민감 어휘를 안전하게 순화합니다."""
    if not prompt:
        return "Cozy melodic lofi ambient music, purely instrumental, 8k"
    
    replacements = [
        (r'\bsub drone\b', 'deep sub bass pad'),
        (r'\bdrone\b', 'deep bass tone'),
        (r'\bthunder\b', 'calm atmospheric breeze'),
        (r'\bhealing\b', 'relaxing soothing'),
        (r'\bmaster quality\b', 'studio sound quality'),
        (r'\bkill\b', 'end'),
        (r'\bdead\b', 'still'),
        (r'\bbullet\b', 'fast note'),
        # 'percussive attack', 'soft attack' 같은 음악 용어(어택)는 유지한다
        (r'(?<!percussive )(?<!soft )(?<!slow )(?<!gentle )(?<!sharp )(?<!transient )\battack\b', 'crescendo'),
        (r'\bweapon\b', 'acoustic instrument'),
        # 'dark ambient' / 'dark atmospheric' 는 장르명이므로 유지한다 (바꾸면 장르 자체가 달라진다)
        (r'\bdark\b(?! ambient\b)(?! atmospheric\b)', 'deep night'),
    ]
    cleaned = prompt
    for pattern, replacement in replacements:
        cleaned = re.sub(pattern, replacement, cleaned, flags=re.IGNORECASE)
    return cleaned


def _ensure_audio_duration(audio_path: str, target_seconds: int = 180) -> float:
    """생성된 음원이 30초 내외의 극단적인 단편 클립 모델일 경우에만
    자연스러운 심리스 루프로 목표 길이(기본 180초 완곡)로 자동 연장합니다.

    주의: 60초(1분) 이상의 음원은 기승전결(Verse-Chorus-Outro)이 완성된 정규 완곡입니다.
    곡 종료 후 도입부가 뜬금없이 재재생되는 어색함을 방지하기 위해 루프를 적용하지 않고
    실제 음원의 자연스러운 아웃트로를 온전히 보존합니다.
    """
    if not os.path.exists(audio_path) or os.path.getsize(audio_path) < 1000:
        return 0.0

    actual_dur = producer.audio_duration(audio_path)
    target_seconds = int(target_seconds or 180)

    # 극단적으로 짧은 단편 클립(예: 30초 클립 프리뷰 모델)인 경우에만 목표 길이 루프 확장 적용
    # 60초 이상의 정상 완곡은 아웃트로 후 도입부 재재생 방지를 위해 원곡 길이 그대로 유지
    CLIP_LOOP_THRESHOLD = 60.0
    if actual_dur and actual_dur < CLIP_LOOP_THRESHOLD:
        print(f"[LunaEngine] 수신된 음원 길이({actual_dur:.1f}초)가 단편 클립 기준({CLIP_LOOP_THRESHOLD}초) 미만이므로 목표 길이분 완곡 심리스 루프로 확장합니다.")
        temp_out = audio_path + ".extended.mp3"
        loops = max(int(target_seconds / actual_dur) + 2, 4)
        fade_out_st = max(target_seconds - 3, 1)

        cmd = [
            "ffmpeg", "-y",
            "-stream_loop", str(loops),
            "-i", audio_path,
            "-t", str(target_seconds),
            "-af", f"afade=t=in:st=0:d=1.5,afade=t=out:st={fade_out_st}:d=3",
            "-b:a", "192k",
            temp_out
        ]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if res.returncode == 0 and os.path.exists(temp_out) and os.path.getsize(temp_out) > 1000:
            shutil.move(temp_out, audio_path)
            actual_dur = producer.audio_duration(audio_path)
            print(f"[LunaEngine] 단편 클립 목표 길이 확장 완료! 최종 길이: {actual_dur:.1f}초")
        elif os.path.exists(temp_out):
            os.remove(temp_out)
    else:
        print(f"[LunaEngine] 완곡 음원 길이 검증 완료: {actual_dur:.1f}초 (자연스러운 아웃트로 보존, 루프 미적용)")

    return actual_dur or float(target_seconds)


# ── 2. Lyria 완곡 음원 생성 (Lyria 4 우선) ──────────────────────────────────────────

_LYRIA_LANG_NAMES = {"ko": "Korean", "en": "English", "ja": "Japanese"}

# Lyria 3.5·4 는 곡 길이를 프롬프트 문장으로 조절한다 (공식 가이드: "controllable using prompt").
# Lyria 4 는 길이 전용 필드가 아예 없고 약 45초~5분 범위를 프롬프트 문장으로만 받는다.
# 기획 지시문에 이미 길이 표현이 있으면 중복으로 붙이지 않는다.
_LYRIA_LENGTH_RE = re.compile(r"\b\d+(\.\d+)?[\s-]*(minutes?|mins?|seconds?|secs?)\b|\b\d+:\d{2}\b", re.IGNORECASE)


def _lyria_length_hint(duration_seconds) -> str:
    """목표 길이를 Lyria 가 읽는 영문 지시로 만든다. 예: 180 -> 'about 3 minutes', 150 -> 'about 2 minutes 30 seconds'."""
    total = max(int(duration_seconds or 0), 0)
    if not total:
        return ""
    m, s = divmod(total, 60)
    parts = []
    if m:
        parts.append(f"{m} minute{'s' if m != 1 else ''}")
    if s:
        parts.append(f"{s} seconds")
    return f"Full-length song, about {' '.join(parts)} long."


def build_lyria_input(track_data, duration_seconds=None) -> str:
    """Lyria Interactions API 에 보낼 최종 입력 텍스트를 만든다.

    Lyria 3·3.5·4 모두 가사를 별도 필드가 아니라 입력 텍스트 안에서 받는다 (음악 지시문 아래에 [Verse]/[Chorus] 태그 가사).
    가사를 넘기지 않으면 모델이 프롬프트 언어(영문)로 즉흥 가사를 지어 부르기 때문에, 설명란에 올라가는 텍스트 가사와
    실제 음원의 노랫말이 전혀 달라지는 사고가 났다. 보컬 곡이면 지시문 뒤에 가사 전문을 그대로 붙이고,
    연주곡이면 가사를 절대 포함하지 않는다. 지시문만 안전 순화(_sanitize_lyria_prompt)하고 가사 본문은 손대지 않는다.
    """
    raw_prompt = (track_data.get("lyria_prompt") or "").strip() or "Cozy melodic lofi ambient music, purely instrumental, 8k"
    direction = _sanitize_lyria_prompt(raw_prompt)
    hint = _lyria_length_hint(duration_seconds)
    if hint and not _LYRIA_LENGTH_RE.search(direction):
        direction = f"{direction.rstrip().rstrip('.')}. {hint}"
    lyrics = (track_data.get("lyrics") or "").strip()
    has_lyrics = bool(track_data.get("has_lyrics")) and bool(lyrics)
    if not has_lyrics:
        return direction
    lang = _LYRIA_LANG_NAMES.get(str(track_data.get("vocal_language") or "").lower(), "")
    lang_note = f" in {lang}" if lang else ""
    return (
        f"{direction.rstrip('.')}.\n\n"
        f"Sing exactly the following lyrics{lang_note}, in order, without changing, translating or adding words. "
        f"Follow the section tags for the song structure.\n\n"
        f"{lyrics}"
    )


def generate_luna_audio(track_data, duration_seconds=LUNA_SONG_SECONDS, progress_cb=None, master_audio=True, mastering_prompt=""):
    """
    Interactions API 로 Lyria 모델(LYRIA_MODELS 순서, 기본 Lyria 4)을 호출하여 완곡 음원을 생성합니다.
    (API 환경이 부재하거나 할당량 제한 시, 고음질 로컬 앰비언트/음악 신디사이저 엔진으로 안전하게 자동 생성)
    master_audio=True 이면 음원 길이 검증 뒤 사운드 엔지니어 베가(vega_engine)가 마스터링을 수행한다.
    """
    def step(pct, msg):
        if progress_cb:
            progress_cb("audio_gen", msg, pct)
        print(f"[{pct}%] [LunaAudio] {msg}")

    track_id = track_data.get("track_id") or f"luna_{int(time.time())}"
    t_dir = os.path.join(LUNA_DIR, track_id)
    os.makedirs(t_dir, exist_ok=True)
    audio_path = os.path.join(t_dir, "audio.mp3")

    # 지시문 + (보컬 곡이면) 가사 전문. 실제로 무엇을 보냈는지 추적할 수 있게 트랙에 남긴다.
    safe_lyria_prompt = build_lyria_input(track_data, duration_seconds)
    track_data["lyria_input"] = safe_lyria_prompt
    wants_vocals = bool(track_data.get("has_lyrics")) and bool((track_data.get("lyrics") or "").strip())
    key = producer.gemini_key()

    step(15, f"Lyria 음악 생성 준비 중 (목표 길이: {duration_seconds}초)...")

    # 1. Google GenAI Lyria 호출 시도 (Interactions API)
    lyria_success = False
    used_model = None
    last_err = ""
    lyria_output_text = ""

    if key:
        step(35, "Google GenAI Lyria 엔진에 작곡 요청 전송 중...")
        for model_name in LYRIA_MODELS:
            attempts = 1 + max(LYRIA_INPUT_BLOCK_RETRIES, 0)
            for attempt in range(1, attempts + 1):
                try:
                    step(40, f"Lyria 작곡 요청 중 ({model_name}{f', 재시도 {attempt - 1}' if attempt > 1 else ''})...")
                    lyria_output_text = _lyria_generate(key, model_name, safe_lyria_prompt, duration_seconds, audio_path) or ""
                    lyria_success = True
                    used_model = model_name
                    if attempt > 1:
                        track_data["lyria_block_retries"] = attempt - 1
                    step(80, f"Lyria 고음질 오디오 수신 완료! ({model_name})")
                    break
                except Exception as e:
                    last_err = f"{model_name}: {str(e)[:180]}"
                    print(f"[LunaEngine] Lyria 실패 -> {last_err}")
                    # 지출 한도 초과(429) 또는 할당량 소진 시 즉각 사용자 안내 예외 발생
                    err_lower = str(e).lower()
                    if "429" in str(e) or "spending cap" in err_lower or "resource_exhausted" in err_lower:
                        raise RuntimeError("Google AI Studio 월간 지출 한도 초과(429) 또는 크레딧 소진으로 AI 작곡이 차단되었습니다. AI Studio(https://ai.studio/spend)에서 한도를 늘려주세요.") from e
                    # 입력 필터 거절은 확률적이므로 같은 모델로 한 번 더 시도한다. 다른 오류는 바로 다음 모델로.
                    if _is_lyria_input_block_error(e) and attempt < attempts:
                        print(f"[LunaEngine] {model_name} 입력 필터 거절(확률적) -> {LYRIA_INPUT_BLOCK_RETRY_DELAY:.0f}초 후 같은 모델 재시도")
                        time.sleep(LYRIA_INPUT_BLOCK_RETRY_DELAY)
                        continue
                    break
            if lyria_success:
                break

        if not lyria_success:
            print(f"[LunaEngine] 모든 Lyria 모델 실패({last_err}) -> 고음질 오토 신스 백업 엔진 가동")

    # 2. 안전 폴백: ffmpeg 정교한 앰비언트 신스 & 칠 사운드스케이프 생성기
    if not lyria_success or not os.path.exists(audio_path) or os.path.getsize(audio_path) < 1000:
        step(50, "로컬 고음질 오디오 하모닉스 생성 엔진 구동 중 (ffmpeg synth)...")
        _generate_fallback_ambient_mp3(audio_path, duration_seconds)
        step(85, "풍성한 칠 사운드스케이프 완곡 렌더링 완료!")

    # 3. 음원 길이 검증: 단편 클립(60초 미만)만 목표 길이로 루프 확장하고, 정상 완곡은 아웃트로 원형 온전히 보존
    step(90, "완곡 음원 길이 및 아웃트로 완결성 검증 중...")
    actual_duration = _ensure_audio_duration(audio_path, duration_seconds)

    track_data["audio_file"] = audio_path
    track_data["audio_url"] = f"/data/luna_music/{track_id}/audio.mp3"
    track_data["duration_seconds"] = int(actual_duration)
    track_data["is_ai_generated"] = bool(lyria_success)
    track_data["ai_model"] = used_model or "Local Synth"
    # 실제 음원에 보컬(가사)이 들어갔는지. 로컬 신스 폴백은 보컬이 없으므로 가사가 있어도 False 다.
    # build_luna_metadata 가 이 값을 보고 설명란에 가사 전문을 넣을지 결정한다.
    track_data["audio_has_vocals"] = bool(lyria_success and wants_vocals)
    track_data["lyrics_in_audio"] = bool(lyria_success and wants_vocals)
    if lyria_output_text:
        track_data["lyria_output_text"] = lyria_output_text[:6000]
    if not lyria_success:
        track_data["fallback_reason"] = last_err

    # 4. 사운드 엔지니어 베가 — 유튜브 규격(-14 LUFS / -1 dBTP) 마스터링. 실패해도 원본으로 계속 진행한다.
    if master_audio and _vega_auto_master_enabled():
        step(92, "사운드 엔지니어 베가 마스터링 시작...")
        vega_engine.master_track(
            track_data, prompt=mastering_prompt or "", use_llm=True,
            luna_dir=LUNA_DIR, genre_spec=GENRE_SPECS.get(vega_engine.resolve_genre_key(track_data.get("genre"))),
            progress_cb=progress_cb,
        )

    step(100, f"에이전트 루나 완곡 음원 준비 완료! ({int(actual_duration)}초)")
    return track_data


def _vega_auto_master_enabled() -> bool:
    """VEGA_AUTO_MASTER=0 이면 자동 마스터링을 끈다 (기본 켜짐)."""
    return (os.environ.get("VEGA_AUTO_MASTER", "1").strip().lower() not in ("0", "false", "off", "no"))


# Lyria 음악 생성 모델 우선순위.
# 계정/티어에 따라 사용 가능한 모델이 다르므로 앞에서부터 순서대로 시도한다.
# (producer.py 의 FALLBACK_IMAGE_MODELS 와 동일한 패턴)
# 2026-12-15 공개된 Lyria 4 를 맨 앞에 둔다: 48kHz 스테레오, 약 45초~5분, 요청당 $0.10(유료 등급 전용).
# 실패하면 기존 3.5 → 3 Pro → 3 Clip 순으로 내려가므로 안전장치는 그대로다.
LYRIA_MODELS = ["lyria-4", "lyria-3.5", "lyria-3-pro-preview", "lyria-3-clip-preview"]

# 길이 필드(response_format.duration_seconds)가 문서에 없는 모델. 길이는 build_lyria_input 의 문장으로만 전달한다.
LYRIA_PROMPT_LENGTH_ONLY_MODELS = {"lyria-4"}

# 사람이 읽는 엔진 이름 (유튜브 설명란 크레딧용)
LYRIA_DISPLAY_NAMES = {
    "lyria-4": "Lyria 4",
    "lyria-3.5": "Lyria 3.5",
    "lyria-3-pro-preview": "Lyria 3 Pro",
    "lyria-3-clip-preview": "Lyria 3 Clip",
}

# Lyria 3.5 의 입력 안전 필터는 확률적으로 동작해 같은 입력이 간헐적으로 "Input blocked" 로 거절된다
# (동일 입력 7회 재전송 전부 통과로 확인, 2026-10-10). 차단된 요청은 생성이 일어나지 않아 과금되지 않으므로
# 구형 모델로 내려가기 전에 같은 모델로 짧게 재시도한다.
LYRIA_INPUT_BLOCK_RETRIES = int(os.environ.get("LYRIA_INPUT_BLOCK_RETRIES", "1"))
LYRIA_INPUT_BLOCK_RETRY_DELAY = float(os.environ.get("LYRIA_INPUT_BLOCK_RETRY_DELAY", "2"))


def _is_lyria_input_block_error(err) -> bool:
    """Lyria 입력 안전 필터 거절인지 판별한다.

    3.5: 400 Input blocked / sensitive words / prohibited use.
    4: error.code 가 prohibited_content / blocklist / content_blocked (거절된 요청은 과금되지 않음).
    """
    m = str(err).lower()
    return any(k in m for k in (
        "input blocked", "sensitive words", "prohibited use",
        "prohibited_content", "content_blocked", "blocklist",
    ))


def _lyria_generate(api_key, model_name, prompt, duration_seconds, out_path):
    """Interactions API 로 Lyria 음악을 생성해 out_path 에 저장한다.

    google-genai SDK 에는 generate_audio() 가 없고, Lyria 는 영상(Omni)과 마찬가지로
    interactions 엔드포인트를 통해 생성된다. producer 의 헬퍼를 그대로 재사용한다.
    """
    client = producer.get_genai_client(api_key)
    response_format = {"type": "audio"}
    if model_name not in LYRIA_PROMPT_LENGTH_ONLY_MODELS:
        response_format["duration_seconds"] = int(duration_seconds)
    payload = {
        "model": model_name,
        "input": [{"type": "text", "text": prompt}],
        "response_format": response_format,
    }
    r = producer._create_interaction(client, api_key, payload)
    r = producer._wait_interaction(client, api_key, r, label="Lyria 음악")

    err = producer._interaction_errors(r)
    status = producer._status_of(r)
    if err:
        raise RuntimeError(f"status={status} {err}")

    block = _find_audio_block(r)
    if not block:
        raise RuntimeError(f"오디오 출력 없음 (status={status})")

    data = block.get("data")
    if data:
        raw = base64.b64decode(data) if isinstance(data, str) else bytes(data)
        with open(out_path, "wb") as f:
            f.write(raw)
    else:
        uri = block.get("uri")
        if not uri:
            raise RuntimeError("오디오 데이터도 URI 도 없음")
        req = urllib.request.Request(
            uri if "alt=media" in uri else uri + ("&" if "?" in uri else "?") + "alt=media",
            headers={"x-goog-api-key": api_key},
        )
        with urllib.request.urlopen(req, timeout=600) as resp, open(out_path, "wb") as f:
            shutil.copyfileobj(resp, f)

    if not os.path.exists(out_path) or os.path.getsize(out_path) < 1000:
        raise RuntimeError("저장된 오디오가 비어 있음")
    return _find_output_text(r)


def _find_output_text(obj) -> str:
    """Lyria 응답의 output_text(모델이 실제로 부른 가사·구조 설명)를 찾는다. 없으면 빈 문자열."""
    if obj is None:
        return ""
    if isinstance(obj, dict):
        for key in ("output_text", "outputText"):
            v = obj.get(key)
            if isinstance(v, str) and v.strip():
                return v.strip()
        for key in ("outputs", "output", "steps", "content", "contents", "parts"):
            v = obj.get(key)
            items = v if isinstance(v, list) else ([v] if isinstance(v, dict) else [])
            for it in items:
                if isinstance(it, dict) and it.get("type") == "text" and isinstance(it.get("text"), str) and it["text"].strip():
                    return it["text"].strip()
                hit = _find_output_text(it)
                if hit:
                    return hit
        return ""
    ot = getattr(obj, "output_text", None)
    if isinstance(ot, str) and ot.strip():
        return ot.strip()
    for it in (getattr(obj, "outputs", None) or []):
        if getattr(it, "type", None) == "text":
            t = getattr(it, "text", None)
            if isinstance(t, str) and t.strip():
                return t.strip()
    return ""


def _find_audio_block(obj):
    """SDK 객체 또는 REST JSON 에서 오디오 출력(data/uri)을 찾는다."""
    if obj is None:
        return None
    if isinstance(obj, dict):
        t = obj.get("type")
        mime = str(obj.get("mime_type") or obj.get("mimeType") or "")
        if (t == "audio" or mime.startswith("audio/")) and (obj.get("data") or obj.get("uri")):
            return obj
        for key in ("output_audio", "outputAudio"):
            if isinstance(obj.get(key), dict):
                return obj[key]
        for key in ("outputs", "output", "steps", "content", "contents", "parts"):
            v = obj.get(key)
            if isinstance(v, list):
                for it in v:
                    hit = _find_audio_block(it)
                    if hit:
                        return hit
            elif isinstance(v, dict):
                hit = _find_audio_block(v)
                if hit:
                    return hit
        return None
    oa = getattr(obj, "output_audio", None)
    if oa is not None and (getattr(oa, "data", None) or getattr(oa, "uri", None)):
        return {"data": getattr(oa, "data", None), "uri": getattr(oa, "uri", None)}
    for it in (getattr(obj, "outputs", None) or []):
        mime = str(getattr(it, "mime_type", "") or "")
        if (getattr(it, "type", None) == "audio" or mime.startswith("audio/")) and (
            getattr(it, "data", None) or getattr(it, "uri", None)
        ):
            return {"data": getattr(it, "data", None), "uri": getattr(it, "uri", None)}
    return None


def _generate_fallback_ambient_mp3(output_path, duration=180):
    """
    외부 API 장애 시에도 즉각 완벽한 감성 앰비언트/로파이 음악을 생성하는 ffmpeg 다중 하모닉스 신스 필터.
    """
    fade_st = max(duration - 3, 1)
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", f"sine=frequency=220:duration={duration}",
        "-f", "lavfi", "-i", f"sine=frequency=330:duration={duration}",
        "-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}",
        "-filter_complex", f"[0:a][1:a][2:a]amix=inputs=3,lowpass=f=850,aecho=0.8:0.88:60:0.4,volume=0.35,afade=t=in:ss=0:d=2,afade=t=out:st={fade_st}:d=2[out]",
        "-map", "[out]",
        "-t", str(duration),
        "-b:a", "192k",
        output_path
    ]
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)


# ── 3. 나노바나나 감성 앨범 커버 생성 ─────────────────────────────────────

def generate_luna_cover(track_data, progress_cb=None):
    """
    나노바나나(Gemini 2.5 / Imagen)를 호출하여 16:9 와이드 감성 앨범 아트를 생성합니다.
    """
    def step(pct, msg):
        if progress_cb:
            progress_cb("cover_gen", msg, pct)
        print(f"[{pct}%] [LunaCover] {msg}")

    track_id = track_data.get("track_id") or f"luna_{int(time.time())}"
    t_dir = os.path.join(LUNA_DIR, track_id)
    os.makedirs(t_dir, exist_ok=True)
    cover_path = os.path.join(t_dir, "cover.jpg")

    # 콘셉트에 비주얼 프롬프트가 없으면 채널 시각 정체성(잠자는 삼색 고양이 + 심야 서재) 기본 씬을 쓴다
    visual_prompt = track_data.get("visual_prompt") or GENRE_SPECS["lofi"]["visual_style"]
    key = producer.gemini_key()

    step(20, "나노바나나 고화질 16:9 감성 앨범 아트 생성 중...")
    if key:
        try:
            raw_bytes, mime = producer._generate_single_image(visual_prompt, "16:9", key)
            with open(cover_path, "wb") as f:
                f.write(raw_bytes)
            track_data["cover_file"] = cover_path
            track_data["cover_url"] = f"/data/luna_music/{track_id}/cover.jpg"
            step(90, "고화질 감성 앨범 아트 저장 완료!")
            return track_data
        except Exception as e:
            print(f"[LunaEngine] 앨범 커버 생성 실패: {e}")

    # 폴백 그라디언트 앨범아트 생성 (안전장치)
    step(60, "아름다운 코스믹 그라디언트 앨범 커버 렌더링 중...")
    _generate_fallback_cover_image(cover_path, track_data.get("title", "루나의 심야 서재"))
    track_data["cover_file"] = cover_path
    track_data["cover_url"] = f"/data/luna_music/{track_id}/cover.jpg"
    step(100, "앨범 아트 준비 완료!")
    return track_data


def _generate_fallback_cover_image(output_path, title):
    """외부 이미지 API 불가 시 우아한 딥 바이올렛 무드 16:9 앨범아트 생성"""
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", "color=c=0x110e1b:s=1920x1080:d=1",
        "-vf", "drawbox=x=160:y=90:w=1600:h=900:color=0x6366f1@0.15:t=fill, "
               "drawbox=x=200:y=130:w=1520:h=820:color=0xa855f7@0.12:t=fill",
        "-vframes", "1",
        output_path
    ]
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)


# ── 4. 장르별 대표 BGA(시그니처 룸) 자동 매핑 및 렌더러 ─────────────────

BGA_ASSETS_DIR = os.path.join(DATA_DIR, "bga_assets")

# 장르별 대표 시그니처 룸 에셋 매핑 (잠자는 삼색 고양이 & 고유 서재/공간)
SIGNATURE_BGA_MAP = {
    "lofi": {
        "video": "bga_lofi_study.mp4",
        "thumbnail": "thumb_lofi_cat.jpg",
        "room_name": "책상 서재 (Lo-Fi)",
    },
    "piano": {
        "video": "bga_piano_moonlight.mp4",
        "thumbnail": "thumb_piano_cat.jpg",
        "room_name": "달밤 창가 피아노 (Piano)",
    },
    "ambient": {
        "video": "bga_ambient_bedroom.mp4",
        "thumbnail": "thumb_ambient_cat.jpg",
        "room_name": "자정의 침실 (Ambient)",
    },
    "sleep": {
        "video": "bga_sleep_sanctuary.mp4",
        "thumbnail": "thumb_sleep_cat.jpg",
        "room_name": "포근한 수면 안식처 (Sleep)",
    },
    "jazz": {
        "video": "bga_jazz_cafe.mp4",
        "thumbnail": "thumb_jazz_cat.jpg",
        "room_name": "심야 재즈 카페 (Jazz)",
    },
    "chill": {
        "video": "bga_chill_balcony.mp4",
        "thumbnail": "thumb_chill_cat.jpg",
        "room_name": "도심 야경 발코니 (Chill)",
    },
    "rnb-chill": {
        "video": "bga_chill_balcony.mp4",
        "thumbnail": "thumb_chill_cat.jpg",
        "room_name": "도심 야경 발코니 (Chill)",
    },
    "acoustic": {
        "video": "bga_acoustic_attic.mp4",
        "thumbnail": "thumb_acoustic_cat.jpg",
        "room_name": "햇살 다락방 서재 (Acoustic)",
    },
}


_MIN_BGA_BYTES = 100_000  # 이보다 작은 mp4 는 깨진 파일로 본다


# ── 계절판 방 (2026-12-19 W4, 결정 3: 방 7개 유지 + 계절판) ─────────────────
# 같은 폴더에 thumb_<방>_cat_<계절>.jpg 가 있으면 그 계절판. 루프 mp4 는 그 그림으로 같은 줌 루프를 만든다.
# 사용자가 그림을 확인한 뒤 seasons.json {"enabled": ["winter"]} 로 켠다. 꺼져 있거나 그림이 없으면 지금 방.
SEASON_KEYS = ("winter",)
SEASONS_FILE = "seasons.json"
_SCENE_SEASON = (("winter", ("겨울", "크리스마스", "연말", "눈 내리는")),)


def season_from_scene(scene: Optional[str]) -> Optional[str]:
    """컴필레이션 제목 앞 장면(트렌드 카드의 계절, 날짜 확인 끝난 것) → 계절판 키."""
    text = str(scene or "")
    return next((key for key, words in _SCENE_SEASON if any(w in text for w in words)), None)


def seasonal_enabled(season: Optional[str], bga_dir: Optional[str] = None) -> bool:
    if season not in SEASON_KEYS:
        return False
    try:
        with open(os.path.join(bga_dir or BGA_ASSETS_DIR, SEASONS_FILE), encoding="utf-8") as f:
            return season in (json.load(f).get("enabled") or [])
    except (OSError, ValueError, AttributeError):
        return False


def seasonal_spec(genre_key: str, season: str) -> Optional[dict]:
    """계절판 파일 이름 (있는지는 보지 않음)."""
    spec = SIGNATURE_BGA_MAP.get(genre_key)
    if not spec or season not in SEASON_KEYS:
        return None
    video, thumb = spec["video"], spec["thumbnail"]
    return {"video": video[:-4] + "_" + season + ".mp4", "thumbnail": thumb[:-4] + "_" + season + ".jpg",
            "room_name": spec["room_name"] + " · " + {"winter": "겨울"}[season]}


def ensure_signature_bga_asset(genre_key: str, spec: Optional[dict] = None) -> Optional[str]:
    """장르 키의 대표 BGA 루프 mp4 가 없거나 깨졌으면 같은 장르 썸네일로 16초 심리스 루프를 만든다.
    (scripts/generate_signature_bga_assets.py 와 같은 줌 루프. mp4 는 gitignore 대상이라 새 클론에는 없다)
    다른 장르 썸네일로 대신 만들면 그 파일명에 엉뚱한 룸이 영구히 박히므로, 해당 장르 썸네일이 없으면 만들지 않는다.
    spec 을 주면(계절판) 그 이름의 그림·영상을 쓴다.
    """
    spec = spec or SIGNATURE_BGA_MAP.get(genre_key)
    if not spec:
        return None
    bga_file = os.path.join(BGA_ASSETS_DIR, spec["video"])
    if os.path.exists(bga_file) and os.path.getsize(bga_file) > _MIN_BGA_BYTES:
        return bga_file

    thumb_file = os.path.join(BGA_ASSETS_DIR, spec["thumbnail"])
    if not os.path.exists(thumb_file):
        return None

    duration_sec, fps = 16, 30
    total_frames = duration_sec * fps
    zoom_expr = f"1.0+0.028*sin(PI*on/{total_frames})"
    tmp_file = bga_file + ".tmp.mp4"  # 렌더 도중 다른 요청이 반쯤 쓰인 파일을 집어가지 않도록 임시 파일 후 교체
    cmd = [
        "ffmpeg", "-y", "-loop", "1", "-i", thumb_file,
        "-vf", (
            f"scale=1920:1080:force_original_aspect_ratio=increase,"
            f"crop=1920:1080,"
            f"zoompan=z='{zoom_expr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={total_frames}:s=1920x1080:fps={fps},"
            f"scale=in_range=full:out_range=limited,format=yuv420p"
        ),
        "-color_range", "tv", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
        "-t", str(duration_sec), "-movflags", "+faststart", tmp_file
    ]
    try:
        os.makedirs(BGA_ASSETS_DIR, exist_ok=True)
        res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        if res.returncode == 0 and os.path.exists(tmp_file) and os.path.getsize(tmp_file) > _MIN_BGA_BYTES:
            os.replace(tmp_file, bga_file)
            print(f"[LunaEngine] 시그니처 BGA 에셋 자동 생성 완료: {bga_file}")
            return bga_file
        print(f"[LunaEngine] BGA 에셋 자동 생성 실패 ({genre_key}): {(res.stderr or '')[-200:].strip()}")
    except Exception as e:
        print(f"[LunaEngine] BGA 에셋 자동 생성 실패 ({genre_key}): {e}")
    finally:
        if os.path.exists(tmp_file):
            os.remove(tmp_file)
    return None


# 장르 텍스트 → 룸 키. 위에서부터 먼저 걸리는 쪽이 이긴다.
# 한 글자·범용어('칠', '잠', '기타'=etc., '힐링')와 채널명/룸 이름에 들어 있는 '서재'는 오매칭을 부르므로 넣지 않는다.
_SIGNATURE_GENRE_KEYWORDS = (
    ("lofi", ("lofi", "lo-fi", "chillhop", "로파이", "칠홉")),
    ("piano", ("piano", "피아노", "건반", "felt", "neoclassical", "뉴에이지")),
    ("sleep", ("sleep", "delta", "meditation", "수면", "명상", "델타", "자장가")),
    ("ambient", ("ambient", "앰비언트", "drone", "드론", "사운드스케이프")),
    ("jazz", ("jazz", "재즈", "swing", "bossa", "스윙", "보사노바")),
    ("acoustic", ("acoustic", "folk", "guitar", "어쿠스틱", "포크", "통기타", "어쿠스틱 기타")),
    # R&B Chill 및 보관 장르(Synthwave, Citypop)는 도심 야경 발코니 룸
    ("chill", ("chill", "rnb", "r&b", "synth", "city pop", "citypop", "시티팝", "신스", "알앤비", "칠아웃")),
)


def resolve_signature_bga(genre: str, ensure_exists: bool = False, season: Optional[str] = None) -> dict:
    """장르 키 또는 텍스트를 분석하여 1:1 대응되는 대표 BGA 영상과 썸네일 경로를 반환합니다.
    ensure_exists=True 면 루프 mp4 가 없을 때 ensure_signature_bga_asset 으로 만든다 (ffmpeg 수십 초 — 렌더·업로드 경로에서만 켠다).
    season(예: "winter")을 주면, 그 계절이 켜져 있고 계절판 그림이 있을 때만 계절판 방을 돌려준다.
    """
    g = (genre or "").strip().lower()
    key = next((k for k, words in _SIGNATURE_GENRE_KEYWORDS if any(w in g for w in words)), "lofi")

    spec = SIGNATURE_BGA_MAP.get(key, SIGNATURE_BGA_MAP["lofi"])
    used_season = None
    if season and seasonal_enabled(season):
        variant = seasonal_spec(key, season)
        if variant and os.path.exists(os.path.join(BGA_ASSETS_DIR, variant["thumbnail"])):
            spec, used_season = variant, season
    bga_file = os.path.join(BGA_ASSETS_DIR, spec["video"])
    thumb_file = os.path.join(BGA_ASSETS_DIR, spec["thumbnail"])

    if ensure_exists:
        bga_file = ensure_signature_bga_asset(key, spec if used_season else None) or bga_file

    return {
        "genre_key": key,
        "season": used_season,
        "room_name": spec["room_name"],
        "video_path": bga_file if os.path.exists(bga_file) and os.path.getsize(bga_file) > _MIN_BGA_BYTES else None,
        "thumbnail_path": thumb_file if os.path.exists(thumb_file) else None,
    }


# render_luna_video 가 남기는 대표 룸 영상 출처 (루프 합성 / 같은 룸 썸네일 켄번즈)
SIGNATURE_VIDEO_SOURCES = ("signature_bga", "signature_thumbnail")


def render_luna_video(track_data, quality="1080p", progress_cb=None):
    """
    장르별 대표 BGA(심리스 루프 영상)를 우선 탐색하여 음원과 완벽히 동기화 합성합니다.
    어떤 상황에서도 장르별 1:1 시그니처 BGA가 유지되도록 다중 방어 로직을 적용합니다.
    """
    def step(pct, msg):
        if progress_cb:
            progress_cb("video_render", msg, pct)
        print(f"[{pct}%] [LunaVideo] {msg}")

    track_id = track_data.get("track_id")
    if not track_id:
        raise ValueError("유효한 트랙 ID가 없습니다.")

    t_dir = os.path.join(LUNA_DIR, track_id)
    audio_path = track_data.get("audio_file") or os.path.join(t_dir, "audio.mp3")
    cover_path = track_data.get("cover_file") or os.path.join(t_dir, "cover.jpg")
    video_path = os.path.join(t_dir, "video.mp4")

    if not os.path.exists(audio_path):
        raise FileNotFoundError(f"음원 파일을 찾을 수 없습니다: {audio_path}")

    duration = producer.audio_duration(audio_path) or track_data.get("duration_seconds") or 180
    genre = track_data.get("genre") or ""

    # 1. 장르별 대표 BGA 심리스 루프 영상 우선 매핑 및 합성 (어떤 상황에서든 1:1 BGA 보장)
    sig = resolve_signature_bga(genre, ensure_exists=True)
    bga_video = sig.get("video_path")

    if bga_video and os.path.exists(bga_video):
        step(20, f"루나의 심야 서재 대표 BGA({sig['room_name']}) 심리스 루프 합성 시작 ({duration:.1f}초)...")
        res_map = {"1080p": (1920, 1080), "720p": (1280, 720), "360p": (640, 360)}
        w, h = res_map.get(quality, (1920, 1080))
        # BGA 에셋에 오디오 스트림이 있어도 음원만 쓰도록 스트림을 명시하고, -t 로 길이를 고정한다
        head = ["ffmpeg", "-y", "-stream_loop", "-1", "-i", bga_video, "-i", audio_path,
                "-map", "0:v:0", "-map", "1:a:0"]
        tail = ["-c:a", "aac", "-b:a", "192k", "-t", f"{duration:.3f}", "-shortest",
                "-movflags", "+faststart", video_path]
        attempts = []
        if quality == "1080p":
            # 에셋이 이미 1080p H.264 라 재인코딩 없이 복사 → 화질 손실 0, 3분 곡도 수 초
            attempts.append(("stream copy", head + ["-c:v", "copy"] + tail))
        attempts.append(("재인코딩", head + [
            "-vf", f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
        ] + tail))
        # 3차 방어: 단순 스케일 재인코딩
        attempts.append(("단순 스케일 재인코딩", head + [
            "-vf", f"scale={w}:{h}",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "22", "-pix_fmt", "yuv420p",
        ] + tail))

        rendered = False
        for label, cmd_bga in attempts:
            proc = subprocess.run(cmd_bga, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
            if proc.returncode == 0 and os.path.exists(video_path) and os.path.getsize(video_path) > _MIN_BGA_BYTES:
                rendered = True
                break
            print(f"[LunaVideo] 대표 BGA {label} 실패 -> 다음 방법 시도: {(proc.stderr or '')[-200:].strip()}")

        if rendered:
            track_data["video_file"] = video_path
            track_data["video_url"] = f"/data/luna_music/{track_id}/video.mp4"
            track_data.pop("video_stale", None)
            track_data["rendered_at"] = time.time()
            track_data["video_source"] = "signature_bga"
            track_data["signature_bga_room"] = sig["room_name"]
            if sig["thumbnail_path"] and os.path.exists(sig["thumbnail_path"]):
                track_data["signature_thumbnail"] = sig["thumbnail_path"]
            save_track(track_data)
            step(100, f"대표 BGA({sig['room_name']}) 비디오 렌더링 완성!")
            return track_data
        print("[LunaVideo] 대표 BGA 루프 합성 실패 -> 시그니처 썸네일 기반 안전 렌더링으로 폴백")

    # 2. BGA 루프 영상 실패 시 같은 룸의 시그니처 썸네일로 켄번즈 (룸은 유지). 썸네일도 없을 때만 앨범 커버.
    use_signature_thumb = bool(sig.get("thumbnail_path"))
    bga_source_img = sig["thumbnail_path"] if use_signature_thumb else cover_path
    if not os.path.exists(bga_source_img):
        raise FileNotFoundError(f"비디오 렌더링에 사용할 소스 이미지를 찾을 수 없습니다: {bga_source_img}")

    step(25, f"시그니처 룸 기반 영상 렌더링 시작 ({duration:.1f}초, {quality})...")

    # 해상도 설정
    res_map = {"1080p": (1920, 1080), "720p": (1280, 720), "360p": (640, 360)}
    w, h = res_map.get(quality, (1920, 1080))
    title_safe = re.sub(r"['\":]", "", track_data.get("title") or "루나의 심야 서재")

    total_frames = int(duration * 25)
    vf_filter = (
        f"scale={w}:{h}, "
        f"zoompan=z='min(zoom+0.00015,1.15)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={total_frames}:s={w}x{h}, "
        f"vignette=PI/4, "
        f"drawtext=text='{title_safe}':fontcolor=0xa5b4fc@0.95:fontsize={h//32}:x=(w-text_w)/2:y=h*0.84:shadowcolor=black@0.6:shadowx=2:shadowy=2, "
        f"fade=t=in:st=0:d=2,fade=t=out:st={max(duration-3, 1)}:d=3"
    )

    cmd = [
        "ffmpeg", "-y",
        "-loop", "1", "-i", bga_source_img,
        "-i", audio_path,
        "-vf", vf_filter,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
        "-c:a", "aac", "-b:a", "192k", "-pix_fmt", "yuv420p",
        "-t", str(duration),
        video_path
    ]

    proc = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if proc.returncode != 0:
        cmd_simple = [
            "ffmpeg", "-y",
            "-loop", "1", "-i", bga_source_img,
            "-i", audio_path,
            "-vf", f"scale={w}:{h},fade=t=in:st=0:d=2,fade=t=out:st={max(duration-3, 1)}:d=3",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
            "-c:a", "aac", "-b:a", "192k", "-pix_fmt", "yuv420p",
            "-t", str(duration),
            video_path
        ]
        subprocess.run(cmd_simple, check=True)

    track_data["video_file"] = video_path
    track_data["video_url"] = f"/data/luna_music/{track_id}/video.mp4"
    track_data.pop("video_stale", None)
    track_data["rendered_at"] = time.time()
    # 루프 영상이 아닌 정지 이미지 켄번즈라 signature_bga 와 구분해 기록한다 (업로드 검증·UI 가 실패를 알아볼 수 있게)
    if use_signature_thumb:
        track_data["video_source"] = "signature_thumbnail"
        track_data["signature_bga_room"] = sig["room_name"]
        track_data["signature_thumbnail"] = sig["thumbnail_path"]
    else:
        track_data["video_source"] = "cover"
        track_data.pop("signature_bga_room", None)
        track_data.pop("signature_thumbnail", None)
    save_track(track_data)

    step(100, f"영상 렌더링 완성 ({sig['room_name'] if use_signature_thumb else '앨범 커버'})!")
    return track_data


# ── 5. 레오 ✕ 루나 알고리즘 SEO & 인게이지먼트 메타데이터 패키징 ─────────────

YT_TITLE_MAX = 100


def genre_title_tag(genre: str) -> str:
    """장르명 → 제목 맨 앞 대괄호 태그([Lo-Fi]/[Piano]/[Sleep]/[Ambient]/[Jazz]/[Chill]/[Acoustic]).

    모바일 피드에서 제목 앞 20자 정도만 보이므로 장르 태그를 전면에 둔다. 매칭 실패 시 채널 주력 장르 Lo-Fi.
    R&B 는 기존 업로드(Unsent Telepathy 등)와 같은 [Chill] 을 쓴다.
    """
    g = (genre or "").lower()
    if "r&b" in g or "rnb" in g:
        return "Chill"
    if "acoustic" in g or "folk" in g:
        return "Acoustic"
    if "lo-fi" in g or "lofi" in g or "chillhop" in g:
        return "Lo-Fi"
    if "piano" in g:
        return "Piano"
    if "sleep" in g or "delta" in g or "meditation" in g:
        return "Sleep"
    if "ambient" in g:
        return "Ambient"
    if "jazz" in g:
        return "Jazz"
    return "Lo-Fi"


def enforce_genre_title_tag(title: str, tag: str) -> str:
    """제목 맨 앞 대괄호 태그를 장르 표준 태그로 맞춘다. 태그가 없으면 붙이고, 다른 태그면 바꾼다."""
    t = (title or "").strip()
    m = re.match(r"^\[[^\]]*\]\s*", t)
    if m:
        t = t[m.end():]
    return f"[{tag}] {t}"


def short_track_title(title: str) -> str:
    """곡명 끝의 괄호 부제를 뗀다: 'Raindroplets on the Zinc Awning (함석지붕 처마를 두드리는 빗방울)' → 'Raindroplets on the Zinc Awning'.

    유튜브 제목은 끝에 '(곡명)' 을 붙이므로, 곡명에 이미 괄호 부제가 있으면 괄호가 이중으로 겹친다.
    떼고 남는 게 없으면 원래 곡명을 그대로 쓴다.
    """
    t = (title or "").strip()
    return re.sub(r"\s*\([^()]*\)\s*$", "", t).strip() or t


def truncate_title(title: str, max_len: int = YT_TITLE_MAX, suffix: str = "") -> str:
    """유튜브 제목을 max_len 안에서 단어 경계로 자른다. suffix 는 항상 보존한다.

    단어 중간("Emotional Pi")에서 끊기지 않도록 마지막 공백·구분자(| · - ( ) 에서 자르고, 끝에 남는 구분 기호는 떼어낸다.
    자를 자리가 너무 앞(절반 이전)이면 그냥 글자 수로 자른다.
    """
    title = (title or "").strip()
    budget = max_len - len(suffix)
    if len(title) <= budget:
        return title + suffix
    head = title[:budget]
    cut = max(head.rfind(" "), head.rfind("|"), head.rfind("("))
    if cut >= budget // 2:
        head = head[:cut]
    head = head.rstrip(" |·-–—,(:")
    return head + suffix


def sanitize_pinned_comment(comment_text: str, default_cta: str = "가장 좋았던 멜로디 순간(타임스탬프)을 남겨주시면 루나가 답글을 전합니다 🌙") -> str:
    """
    유튜브 자동 고정 댓글이 중간에 잘리거나 불완전하게 끝나는 현상을 100% 방지하고,
    항상 완전한 문장 구조와 종결 부호를 갖추도록 정제/복원합니다.
    """
    if not comment_text or not str(comment_text).strip():
        return f"오늘 하루 어떤 순간이 가장 마음에 머무셨나요? 지친 마음에 따뜻한 온기가 깃들기를 바랍니다. {default_cta}"

    text = str(comment_text).strip()

    # 1. 특정 잘림/미완성 어미 패턴 검출 및 온전한 문장으로 복원
    truncate_fixes = [
        (r'루나가\s*(?:답(?:글(?:을?)?)?)?$', '루나가 답글을 전합니다 🌙'),
        (r'남겨주시면\s*$', '남겨주시면 루나가 답글을 전합니다 🌙'),
        (r'타임스탬프(?:로|를)?\s*$', '타임스탬프로 남겨주시면 루나가 답글을 전합니다 🌙'),
        (r'이야기를\s*(?:이곳에\s*)?(?:가만히\s*)?적어두고\s*$', '이야기를 이곳에 가만히 적어두고 가세요. ' + default_cta),
        (r'가장\s*마음에\s*와닿은\s*$', default_cta),
        (r'들려주세요\s*$', '들려주세요. ' + default_cta),
    ]
    for pattern, replacement in truncate_fixes:
        if re.search(pattern, text):
            text = re.sub(pattern, replacement, text)
            break

    # 2. 문장 종결 부호 검사: 마침표, 느낌표, 물음표, 물결, 이모지, 괄호, 한글 종결어미 등
    valid_endings = ('.', '!', '?', '~', '🌙', '✨', '❤️', '💬', '👇', '🎵', ')', '요', '다', '죠', '네', '음')
    if re.search(r"https?://\S+$", text):
        # 링크로 끝나면 문장을 자르지 않는다 — 링크 안의 '?'(예: ?t=90)를 문장 끝으로 보고 잘라 버렸다
        text = text + f" {default_cta}"
    elif not text.endswith(valid_endings):
        # 마지막 불완전한 단어/마디가 있다면 잘라내고 온전한 문장들만 남김
        sentences = re.split(r'([.!?~🌙\n])', text)
        clean_parts = []
        for i in range(0, len(sentences) - 1, 2):
            clean_parts.append(sentences[i] + sentences[i+1])

        recovered = "".join(clean_parts).strip()
        if len(recovered) >= 20:
            text = recovered
            if not text.endswith(valid_endings):
                text += "."
            text = text + f" {default_cta}"
        else:
            text = text + f" 🌙 {default_cta}"

    # 3. 만약 루나 답글 CTA가 아예 없다면 후미에 보충
    if "루나" not in text and "답글" not in text:
        text = text + f" ({default_cta})"

    # 4. 최종 종결 이모지/부호 보장
    if not text.endswith(('🌙', '✨', '❤️', '💬', '👇', '🎵', ')', '.')):
        text += " 🌙"

    return text.strip()


# ── 4b. 하이라이트 숏폼 (9:16) — Phase B ────────────────────────────────
# 외부 API 없이 ffmpeg 만 사용한다. 입력은 항상 베가 마스터 결과(audio.mp3)이고 audio_raw 는 건드리지 않는다.

SHORTS_DEFAULT_DURATION = 45
SHORTS_MIN_DURATION = 15
SHORTS_MAX_DURATION = 59          # 유튜브 쇼츠 판정 상한(60초 미만)
SHORTS_HEAD_SKIP = 10             # 인트로 페이드 구간 제외
SHORTS_TAIL_SKIP = 15             # 아웃트로 페이드 구간 제외
SHORTS_FALLBACK_START = 45        # 측정 실패 시 0:45 부터 (1절 후렴 통계적 위치)
SHORTS_WIDTH, SHORTS_HEIGHT = 1080, 1920
LONGFORM_URL_PLACEHOLDER = "{longform_url}"
PLAYLIST_URL_PLACEHOLDER = "{playlist_url}"

_EBUR_LINE_RE = re.compile(r"t:\s*([0-9.]+)\s+.*?M:\s*(-?[0-9.]+|-inf)")


def _measure_loudness_timeline(audio_path: str) -> list:
    """ffmpeg ebur128 로 1초 단위 평균 순간 음량(M, LUFS) 목록을 만든다. index = 초."""
    cmd = ["ffmpeg", "-hide_banner", "-nostats", "-i", audio_path, "-af", "ebur128=peak=none", "-f", "null", "-"]
    proc = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ebur128 측정 실패: {proc.stderr[-200:]}")
    buckets = {}
    for line in proc.stderr.splitlines():
        m = _EBUR_LINE_RE.search(line)
        if not m:
            continue
        sec = int(float(m.group(1)))
        val = -70.0 if m.group(2) == "-inf" else float(m.group(2))
        buckets.setdefault(sec, []).append(val)
    if not buckets:
        raise RuntimeError("ebur128 출력에서 음량 값을 읽지 못했습니다.")
    n = max(buckets) + 1
    return [sum(buckets[i]) / len(buckets[i]) if i in buckets else -70.0 for i in range(n)]


def pick_highlight_window(levels, duration, total_seconds, head_skip=SHORTS_HEAD_SKIP, tail_skip=SHORTS_TAIL_SKIP):
    """1초 단위 음량 목록에서 평균 음량이 가장 높은 `duration` 초 구간의 시작 초를 고른다.

    시작·끝 페이드 구간은 후보에서 뺀다. 유효한 후보가 없을 만큼 곡이 짧으면 None 을 돌려준다.
    """
    duration = int(duration)
    total = int(min(total_seconds, len(levels)))
    lo = head_skip
    hi = total - tail_skip - duration  # 마지막 허용 시작 초
    if hi < lo:
        return None
    best_start, best_score = None, None
    window_sum = sum(levels[lo:lo + duration])
    for start in range(lo, hi + 1):
        if start > lo:
            window_sum += levels[start + duration - 1] - levels[start - 1]
        if best_score is None or window_sum > best_score:
            best_start, best_score = start, window_sum
    return best_start


def extract_audio_highlight(track_data, duration=SHORTS_DEFAULT_DURATION, start_override=None, progress_cb=None):
    """완곡(베가 마스터본)에서 하이라이트 구간을 잘라 audio_shorts.mp3 로 저장한다."""
    def step(pct, msg):
        if progress_cb:
            progress_cb("shorts_extract", msg, pct)
        print(f"[{pct}%] [LunaShorts] {msg}")

    track_id = track_data.get("track_id")
    if not track_id:
        raise ValueError("유효한 트랙 ID가 없습니다.")
    t_dir = os.path.join(LUNA_DIR, track_id)
    audio_path = track_data.get("audio_file") or os.path.join(t_dir, "audio.mp3")
    if not os.path.exists(audio_path):
        raise FileNotFoundError(f"음원 파일을 찾을 수 없습니다: {audio_path}")

    duration = max(SHORTS_MIN_DURATION, min(SHORTS_MAX_DURATION, int(duration or SHORTS_DEFAULT_DURATION)))
    total = float(producer.audio_duration(audio_path) or track_data.get("duration_seconds") or 180)
    latest_start = max(0.0, total - duration)

    if start_override is not None:
        start = max(0.0, min(float(start_override), latest_start))
        method = "manual"
    else:
        step(10, "구간별 음량 측정 중 (ebur128)...")
        try:
            levels = _measure_loudness_timeline(audio_path)
            picked = pick_highlight_window(levels, duration, total)
            if picked is None:
                raise RuntimeError("곡이 짧아 페이드 제외 구간 안에서 후보를 찾지 못함")
            start, method = float(picked), "energy"
        except Exception as e:
            print(f"[LunaShorts] 에너지 분석 실패 → 기본 구간 사용: {e}")
            start, method = float(min(SHORTS_FALLBACK_START, latest_start)), "fallback"

    end = min(start + duration, total)
    clip_len = max(1.0, end - start)
    out_path = os.path.join(t_dir, "audio_shorts.mp3")
    step(40, f"하이라이트 {start:.0f}s–{end:.0f}s 추출 ({method})...")
    fade_out_at = max(0.0, clip_len - 2)
    cmd = [
        "ffmpeg", "-y", "-ss", f"{start:.3f}", "-t", f"{clip_len:.3f}", "-i", audio_path,
        "-af", f"afade=t=in:st=0:d=1,afade=t=out:st={fade_out_at:.3f}:d=2",
        "-c:a", "libmp3lame", "-b:a", "192k", out_path,
    ]
    proc = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"하이라이트 추출 실패: {proc.stderr[-300:]}")

    shorts = dict(track_data.get("shorts") or {})
    if shorts.get("video_file"):
        shorts["video_stale"] = True  # 구간이 바뀌었으니 이전 숏폼 영상은 다시 렌더해야 한다
    shorts.update({
        "start": round(start, 2), "end": round(end, 2), "duration": round(clip_len, 2), "method": method,
        "audio_file": out_path, "audio_url": f"/data/luna_music/{track_id}/audio_shorts.mp3",
        "extracted_at": time.time(),
    })
    track_data["shorts"] = shorts
    save_track(track_data)
    step(100, "하이라이트 음원 준비 완료")
    return track_data


WAVEFORM_HEIGHT_LONGFORM = 80     # 1080p 기준. 운영 피드백(2026-10-11): 파형이 눈에 띄어 높이·투명도를 크게 낮춤
WAVEFORM_HEIGHT_SHORTS = 110      # 1920 세로 기준


def waveform_overlay_filter(width, height, color="0xa5b4fc@0.35"):
    """오디오 파형 바 필터 조각. 숏폼이 쓰고, 롱폼에도 같은 모양으로 붙일 수 있게 분리해 둔다.
    draw=full 이 필요하다: 기본 draw=scale 은 샘플 밀도에 따라 색을 누적해 지정색(라벤더)이 연두색으로 변한다 (ffmpeg 8.1 확인).
    """
    return f"showwaves=s={width}x{height}:mode=cline:colors={color}:scale=sqrt:rate=25:draw=full"


def _shorts_filter_graph(title_safe, clip_len, with_text=True, with_wave=True):
    w, h = SHORTS_WIDTH, SHORTS_HEIGHT
    fg_w = int(w * 0.85) // 2 * 2
    parts = [
        f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},boxblur=24:2,eq=brightness=-0.22[bg]",
        f"[0:v]scale={fg_w}:-2[fg]",
        f"[bg][fg]overlay=(W-w)/2:(H-h)/2-90[base]",
    ]
    last = "base"
    if with_wave:
        parts.append(f"[1:a]{waveform_overlay_filter(w, WAVEFORM_HEIGHT_SHORTS)}[wave]")
        parts.append(f"[{last}][wave]overlay=0:H-h-170[wv]")
        last = "wv"
    if with_text:
        parts.append(
            f"[{last}]drawtext=text='루나의 심야 서재':fontcolor=white@0.9:fontsize={h//30}:x=(w-text_w)/2:y=h*0.11:shadowcolor=black@0.6:shadowx=2:shadowy=2,"
            f"drawtext=text='{title_safe}':fontcolor=0xa5b4fc@0.95:fontsize={h//42}:x=(w-text_w)/2:y=h*0.15:shadowcolor=black@0.6:shadowx=2:shadowy=2[tx]"
        )
        last = "tx"
    parts.append(f"[{last}]fade=t=in:st=0:d=1,fade=t=out:st={max(clip_len-1.5, 0.5):.2f}:d=1.5,format=yuv420p[v]")
    return ";".join(parts)


def render_luna_shorts_video(track_data, progress_cb=None):
    """하이라이트 음원 + 장르 대표 BGA 로 1080x1920 세로 숏폼 영상을 만든다 (video_shorts.mp4).
    롱폼과 같은 룸을 쓴다: 대표 BGA 루프 영상 → 같은 룸 썸네일(정지) → 앨범 커버 순으로 폴백.
    """
    def step(pct, msg):
        if progress_cb:
            progress_cb("shorts_render", msg, pct)
        print(f"[{pct}%] [LunaShorts] {msg}")

    track_id = track_data.get("track_id")
    if not track_id:
        raise ValueError("유효한 트랙 ID가 없습니다.")
    t_dir = os.path.join(LUNA_DIR, track_id)
    shorts = dict(track_data.get("shorts") or {})
    audio_path = shorts.get("audio_file") or os.path.join(t_dir, "audio_shorts.mp3")
    cover_path = track_data.get("cover_file") or os.path.join(t_dir, "cover.jpg")
    if not os.path.exists(audio_path):
        raise FileNotFoundError("하이라이트 음원이 없습니다. 먼저 [하이라이트 추출]을 실행해주세요.")

    sig = resolve_signature_bga(track_data.get("genre") or "", ensure_exists=True)
    sources = []  # (video_source, 입력 옵션)
    if sig.get("video_path"):
        sources.append(("signature_bga", ["-stream_loop", "-1", "-i", sig["video_path"]]))
    if sig.get("thumbnail_path"):
        sources.append(("signature_thumbnail", ["-loop", "1", "-i", sig["thumbnail_path"]]))
    if os.path.exists(cover_path):
        sources.append(("cover", ["-loop", "1", "-i", cover_path]))
    if not sources:
        raise FileNotFoundError(f"숏폼 배경으로 쓸 대표 BGA·썸네일·앨범 커버가 모두 없습니다: {cover_path}")

    clip_len = float(producer.audio_duration(audio_path) or shorts.get("duration") or SHORTS_DEFAULT_DURATION)
    clip_len = min(clip_len, SHORTS_MAX_DURATION)  # 쇼츠 판정 보장
    out_path = os.path.join(t_dir, "video_shorts.mp4")
    title_safe = re.sub(r"['\":]", "", track_data.get("title") or "루나의 심야 서재")

    def run(input_args, with_text, with_wave):
        cmd = [
            "ffmpeg", "-y", *input_args, "-i", audio_path,
            "-filter_complex", _shorts_filter_graph(title_safe, clip_len, with_text, with_wave),
            "-map", "[v]", "-map", "1:a",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-r", "25",
            "-c:a", "aac", "-b:a", "192k", "-t", f"{clip_len:.3f}", out_path,
        ]
        return subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)

    used_source, proc = None, None
    for source, input_args in sources:
        step(20, f"9:16 숏폼 렌더링 시작 ({clip_len:.1f}초, 배경: {source} / {sig['room_name']})...")
        # 폰트(drawtext) 문제가 흔하므로 롱폼과 같은 방식으로 단순 모드 폴백
        for with_text, with_wave in ((True, True), (False, True), (False, False)):
            proc = run(input_args, with_text, with_wave)
            if proc.returncode == 0:
                used_source = source
                break
            print(f"[LunaShorts] {source} 필터 경고 -> 단순 모드 재시도: {proc.stderr[-150:]}")
        if used_source:
            break
    if not used_source:
        raise RuntimeError(f"숏폼 렌더링 실패: {proc.stderr[-300:]}")

    shorts["video_source"] = used_source
    if used_source in SIGNATURE_VIDEO_SOURCES:
        shorts["signature_bga_room"] = sig["room_name"]
    else:
        shorts.pop("signature_bga_room", None)
    shorts["video_file"] = out_path
    shorts["video_url"] = f"/data/luna_music/{track_id}/video_shorts.mp4"
    shorts["rendered_at"] = time.time()
    shorts.pop("video_stale", None)
    track_data["shorts"] = shorts
    save_track(track_data)
    step(100, f"숏폼 영상 렌더링 완성! ({sig['room_name'] if used_source in SIGNATURE_VIDEO_SOURCES else '앨범 커버'})")
    return track_data


# 채널 개편(루나의 심야 서재) 이전 수식어 — 공개 메타데이터(제목·설명·태그)에 남아 있으면 업로드 전에 재생성한다
BANNED_BRAND_WORDS = ("에이전트 루나", "에이전트루나", "Agent Luna", "AgentLuna", "AGENT LUNA", "AI음악")


def _contains_banned_brand(text) -> bool:
    return any(b.lower() in (text or "").lower() for b in BANNED_BRAND_WORDS)


def metadata_has_banned_brand(meta) -> bool:
    """롱폼·숏폼 제목/설명/태그 어디든 구형 수식어가 있으면 True."""
    meta = meta or {}
    for m in (meta, meta.get("shorts") or {}):
        if _contains_banned_brand(m.get("youtube_title")) or _contains_banned_brand(m.get("youtube_description")):
            return True
        if any(_contains_banned_brand(t) for t in (m.get("youtube_tags") or [])):
            return True
    return False


def build_luna_shorts_metadata(track_data, base_meta):
    """숏폼용 제목·설명·태그·고정 댓글. 롱폼 링크는 업로드 시점에 플레이스홀더를 치환한다."""
    title = (track_data.get("title") or "루나의 심야 서재").strip()
    suffix = " (Highlight) #Shorts"
    yt_title = truncate_title(title, suffix=suffix)

    base_desc = base_meta.get("youtube_description") or track_data.get("story") or ""
    paragraphs = [
        p.strip() for p in base_desc.split("\n\n")
        if p.strip()
        and not p.strip().startswith("[Lyrics")
        and not p.strip().startswith("#")
        and not _LYRIC_SECTION_TAG_RE.match(p.strip())   # 가사 본문 문단([Verse 1]…)이 숏폼 설명에 새지 않도록
        and LYRICS_PLACEHOLDER not in p
    ]
    genre_tag = re.sub(r"[^0-9A-Za-z가-힣]", "", (track_data.get("genre") or "").split("/")[0]) or "Music"
    desc = "\n\n".join(
        [f"🎧 풀버전 👉 {LONGFORM_URL_PLACEHOLDER}"] + paragraphs[:2] + [f"#Shorts #루나의심야서재 #{genre_tag} #수면음악 #힐링음악 #SleepBGM"]
    )

    tags = list(dict.fromkeys((base_meta.get("youtube_tags") or []) + ["Shorts", "YouTubeShorts"]))[:15]
    pinned = sanitize_pinned_comment(
        f"🎧 풀버전은 여기서 👉 {LONGFORM_URL_PLACEHOLDER} {PLAYLIST_URL_PLACEHOLDER}".strip()
    )
    return {"youtube_title": yt_title, "youtube_description": desc, "youtube_tags": tags, "pinned_comment": pinned}


def compilation_link(track_id, compilations_dir=None, now=None):
    """그 곡이 들어간, 이미 공개된 컴필레이션의 곡 시작 지점 링크. 없으면 None.

    2026-11-14 컴필레이션 중심으로 바꾼 뒤 새 곡은 롱폼을 따로 올리지 않는다. 쇼츠 '풀버전' 링크는
    이 곡이 실린 컴필레이션의 그 곡 시작 시각으로 보낸다. 여러 편이면 가장 최근에 공개된 것.
    """
    from datetime import datetime, timezone
    base = compilations_dir or os.path.join(DATA_DIR, "luna_compilations")
    now = now or datetime.now(timezone.utc)
    best = None
    for meta_path in glob.glob(os.path.join(base, "*", "youtube_metadata.json")):
        folder = os.path.dirname(meta_path)
        try:
            with open(os.path.join(folder, "upload_result.json"), encoding="utf-8") as f:
                up = json.load(f)
            with open(meta_path, encoding="utf-8") as f:
                meta = json.load(f)
            when = datetime.fromisoformat(str(up.get("publish_at") or "").replace("Z", "+00:00"))
        except (OSError, ValueError, TypeError):
            continue
        if not up.get("video_id") or when.tzinfo is None or when > now:
            continue
        for row in meta.get("tracks") or []:
            if row.get("track_id") == track_id:
                if best is None or when > best[0]:
                    best = (when, up["video_id"], int(float(row.get("start_seconds") or 0)))
                break
    if best is None:
        return None
    return f"https://youtu.be/{best[1]}?t={best[2]}" if best[2] else f"https://youtu.be/{best[1]}"


def _fill_shorts_placeholders(text, longform_video_id, playlist_id=None, fallback_url=None):
    """롱폼 링크 자리를 채운다. 롱폼이 없으면 fallback_url(컴필레이션 링크), 그것도 없으면 그 줄을 뺀다.
    (예전에는 롱폼이 없을 때 https://youtu.be/None 이 들어갔다)"""
    longform_url = f"https://youtu.be/{longform_video_id}" if longform_video_id else (fallback_url or "")
    playlist_url = f"https://www.youtube.com/playlist?list={playlist_id}" if playlist_id else ""
    out = text or ""
    if not longform_url:
        out = "\n".join(line for line in out.split("\n") if LONGFORM_URL_PLACEHOLDER not in line)
    out = out.replace(LONGFORM_URL_PLACEHOLDER, longform_url)
    out = out.replace(PLAYLIST_URL_PLACEHOLDER, (f"· 재생목록 👉 {playlist_url}" if playlist_url else ""))
    return re.sub(r"[ \t]{2,}", " ", out).strip()


def _shift_publish_at(publish_at, minutes=10):
    """롱폼 예약 시각 + N분. 파싱 실패 시 원본 그대로."""
    if not publish_at:
        return None
    try:
        from datetime import datetime, timedelta
        dt = datetime.fromisoformat(str(publish_at).replace("Z", "+00:00"))
        return (dt + timedelta(minutes=minutes)).isoformat()
    except Exception:
        return publish_at


LYRICS_PLACEHOLDER = "{{LYRICS}}"
YOUTUBE_DESCRIPTION_MAX = 5000
_LYRIC_SECTION_TAG_RE = re.compile(
    r"^\[(verse|pre-chorus|chorus|bridge|final chorus|outro|intro|hook|refrain|interlude|post-chorus)\b", re.IGNORECASE
)
# 가사 섹션 머리말: '[Lyrics / 가사]', '[가사]', 'Lyrics:', '가사 :' 형태만. "가사 한 줄이…" 같은 서사 문장은 건드리지 않는다.
_LYRICS_HEADER_RE = re.compile(r"^\s*(?:\[\s*(?:lyrics|가사)\b|(?:lyrics|가사)\s*[:：/])", re.IGNORECASE)


def _strip_llm_lyrics_section(desc: str) -> str:
    """LLM 이 설명란에 직접 써 넣은 가사 섹션('[Lyrics / 가사]' 머리말부터 다음 비가사 섹션 전까지)을 제거한다.

    LLM 이 가사를 옮겨 쓰면 요약·오탈자·번역이 섞이기 때문에, 그 자리에 코드가 원문을 다시 넣기 위한 전처리다.
    가사 섹션이 없으면 그대로 돌려준다.
    """
    if not desc:
        return desc or ""
    lines = desc.split("\n")
    out = []
    i = 0
    while i < len(lines):
        ln = lines[i]
        if _LYRICS_HEADER_RE.match(ln) and LYRICS_PLACEHOLDER not in ln:
            # 머리말 다음부터 가사 태그/본문을 건너뛰고, 비가사 섹션([Timeline], 해시태그, 구독 안내 등)에서 멈춘다
            j = i + 1
            while j < len(lines):
                cur = lines[j].strip()
                if not cur or _LYRIC_SECTION_TAG_RE.match(cur):
                    j += 1
                    continue
                if cur.startswith("[") or cur.startswith("#") or "구독" in cur or "👉" in cur or cur.startswith("✨"):
                    break
                j += 1
            out.append(LYRICS_PLACEHOLDER)
            i = j
            continue
        out.append(ln)
        i += 1
    text = "\n".join(out)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _insert_exact_lyrics(desc: str, lyrics: str) -> str:
    """설명란에 가사 원문 블록을 정확히 한 번 넣는다. 플레이스홀더 → [Timeline] 앞 → 말미 순으로 위치를 정한다."""
    block = f"[Lyrics / 가사]\n{lyrics.strip()}"
    desc = desc or ""
    if LYRICS_PLACEHOLDER in desc:
        first, *rest = desc.split(LYRICS_PLACEHOLDER)
        desc = first + block + "".join(rest)
    elif "[Timeline]" in desc:
        desc = desc.replace("[Timeline]", f"{block}\n\n[Timeline]", 1)
    else:
        desc = f"{desc.rstrip()}\n\n{block}"
    return re.sub(r"\n{3,}", "\n\n", desc).strip()


def _cap_youtube_description(desc: str, limit: int = YOUTUBE_DESCRIPTION_MAX) -> str:
    """유튜브 설명란 5000자 제한을 넘으면 업로드가 거절되므로 줄 단위로 잘라 맞춘다."""
    desc = desc or ""
    if len(desc) <= limit:
        return desc
    cut = desc[: limit - 2]
    nl = cut.rfind("\n")
    if nl > limit // 2:
        cut = cut[:nl]
    print(f"[LunaEngine] 설명란이 {len(desc)}자로 유튜브 한도({limit})를 넘어 {len(cut)}자로 잘랐습니다.")
    return cut.rstrip() + "\n…"


def build_luna_metadata(track_data):
    """
    에이전트 레오의 유튜브 알고리즘 최적화 공식을 결합하여,
    클릭률(CTR) 극대화 제목, 감성 SEO 설명란(가사 포함), 시청자 반응 유도용 고정 댓글(Pinned Comment)을 생성합니다.
    """
    title = track_data.get("title") or "Velvet Midnight"
    genre = track_data.get("genre") or "Lo-Fi / Chillhop"
    mood = track_data.get("mood") or "새벽 감성"
    # 설명란 사운드 엔진 크레딧: 실제로 음원을 만든 모델을 적는다 (예전에는 늘 "Lyria 3 Pro" 고정이었다)
    _ai_model = str(track_data.get("ai_model") or "")
    if _ai_model in LYRIA_DISPLAY_NAMES:
        engine_credit = f"Google DeepMind {LYRIA_DISPLAY_NAMES[_ai_model]}"
    elif _ai_model and not _ai_model.startswith("lyria"):
        engine_credit = "루나 오토 신스 (로컬)"
    else:
        engine_credit = "Google DeepMind Lyria"
    story = track_data.get("story") or "지친 하루의 끝, 마음을 편안하게 안아주는 루나의 멜로디."
    duration_sec = int(track_data.get("duration_seconds") or 180)
    duration_str = time.strftime('%M:%S', time.gmtime(duration_sec))

    lyrics = (track_data.get("lyrics") or "").strip() or None
    vocal_style = track_data.get("vocal_style")
    has_lyrics = bool(lyrics or track_data.get("has_lyrics"))
    # 음원에 실제로 보컬이 없으면(로컬 신스 폴백 등) 설명란에 가사·보컬 크레딧을 넣지 않는다.
    # 구 트랙(audio_has_vocals 미기록)은 기존처럼 가사가 있으면 넣는다.
    audio_has_vocals = track_data.get("audio_has_vocals")
    if audio_has_vocals is False:
        has_lyrics = False
    include_lyrics = bool(has_lyrics and lyrics)

    lyrics_context = ""
    if include_lyrics:
        preview_lines = [ln for ln in lyrics.splitlines() if ln.strip()][:10]
        lyrics_context = f"""
[보컬 & 가사 정보]
- 보컬 스타일: {vocal_style or '감성 보컬'}
- 가사 발췌 (분위기 참고용 — 설명란에 가사를 직접 옮겨 쓰지 말 것):
{chr(10).join(preview_lines)}
"""

    pinned_cta = (
        "가장 마음에 와닿은 가사 구절이나 멜로디 순간(타임스탬프)을 남겨주시면 루나가 답글을 전합니다 🌙"
        if has_lyrics else
        "가장 마음에 와닿은 멜로디 순간(타임스탬프)을 남겨주시면 루나가 답글을 전합니다 🌙"
    )

    lyrics_guideline = (
        f"   - 3) 가사 자리: 가사를 직접 쓰지 말고, 가사가 들어갈 위치에 '{LYRICS_PLACEHOLDER}' 한 줄만 넣을 것 "
        "(시스템이 원문 가사를 그대로 삽입함. 가사를 요약·수정·번역하면 안 됨)\n"
        if include_lyrics else ""
    )

    # 장르 태그 표준화 (모바일 전면 배치용) — LLM 에 지정하고, 결과 제목에도 강제한다
    fallback_genre_tag = genre_title_tag(genre)
    # 제목 끝 괄호에는 한글 부제를 뺀 곡명만 넣는다 (괄호 이중 방지)
    title_short = short_track_title(title)

    # Gemini를 활용하여 레오의 감성 + 알고리즘 최적화 카피 동적 생성
    prompt = f"""당신은 유튜브 알고리즘 마케팅 전문가 '에이전트 레오(Agent Leo)'입니다.
'루나의 심야 서재(Luna\'s Midnight Room)'의 신곡 발매를 위해 밤/수면/휴식 청자의 클릭률(CTR)과 댓글 참여율을 극대화하는 메타데이터를 작성하세요.

[곡 정보]
- 곡 제목: {title}
- 음악 장르: {genre}
- 감성 무드: {mood}
- 곡 서사 스토리: {story}
- 곡 길이: {duration_str}
{lyrics_context}

[작성 요구사항]
1. 유튜브 제목(youtube_title):
   - '[{fallback_genre_tag}] {{감성/상황 핵심 후킹 문구}} 🌙 {{부제/안식 카피}} ({title_short})' 형식 (최대 70자 이내).
   - 맨 끝 괄호에는 곡명 '{title_short}' 만 그대로 쓰고, 한글 부제나 괄호를 덧붙이지 마세요.
   - [★ 모바일 피드 가독성 최우선 규칙]: 모바일 화면에서는 앞 20~25자만 보이므로, 반드시 맨 앞에 이 곡의 장르 태그 [{fallback_genre_tag}] 를 그대로 쓰고 감성을 파고드는 상황 후킹 문구를 배치하세요! (다른 장르 태그 사용 금지)
   - '에이전트 루나', 'AI음악' 같은 기계적인 수식어는 절대 금지합니다.
   - 예: [Lo-Fi] 차가운 밤을 감싸는 온기 🌙 지친 마음에 건네는 안식 ({title_short})
   - 예: [Piano] 비 내리는 새벽, 생각 비우기 🌧️ 조용한 위로의 선율 ({title_short})
   - 예: [Sleep] 불 끄고 침대에서 듣는 따뜻한 온기 🕯️ 깊은 밤 포근한 잠 ({title_short})
2. 레오의 고정 댓글(pinned_comment):
   - 시청자가 영상을 끝까지 듣고 댓글을 달고 싶게 만드는 따뜻하고 도발적인 질문 (2~3문장).
   - 반드시 완전한 문장으로 종결하고, "{pinned_cta}"로 문장을 끝맺을 것.
3. 감성 설명란(youtube_description):
   - 1) 감성 서사 스토리
   - 2) 크레딧 정보 (음악: 루나의 심야 서재 (Luna's Midnight Room), {f'보컬: 루나 ({vocal_style or "감성 보컬"}), ' if has_lyrics else ''}기획: 에이전트 레오)
{lyrics_guideline}   - 4) 채널 구독 안내 문구
   - 5) [Timeline] (0:00 {title} ~ {duration_str} Outro)
   - 6) 해시태그 8개 (#루나의심야서재 #수면음악 #로파이 #새벽피아노 #힐링음악 #SleepBGM #Chillhop)

[반환 형식 — 순수 JSON만 출력]
{{
  "youtube_title": "유튜브 제목",
  "pinned_comment": "고정 댓글 내용",
  "youtube_description": "전체 설명란 내용"
}}"""

    messages = [
        {"role": "system", "content": "You are Agent Leo, expert in YouTube growth and viral marketing. Output pure JSON only."},
        {"role": "user", "content": prompt}
    ]

    meta_llm = None
    try:
        parsed, _ = llm_client.call_llm_json(messages, max_tokens=2048, temperature=0.7)
        if isinstance(parsed, dict) and parsed.get("youtube_title"):
            meta_llm = parsed
    except Exception as e:
        print(f"[LunaEngine] Leo metadata LLM generation error: {e}")

    if meta_llm:
        llm_title = (meta_llm.get("youtube_title") or "").replace(f"({title})", f"({title_short})")
        yt_title = truncate_title(enforce_genre_title_tag(llm_title, fallback_genre_tag))
        pinned_comment = meta_llm.get("pinned_comment") or f"오늘 하루 어떤 순간이 가장 마음에 머무셨나요? 0:00 {title}의 선율에 지친 마음을 편히 쉬어가세요 🌙 ({pinned_cta})"
        yt_desc = meta_llm.get("youtube_description") or ""

        # 가사는 LLM 산출물을 신뢰하지 않고 코드가 원문을 그대로 넣는다 (LLM 이 가사를 요약·변형·누락하던 문제 차단)
        yt_desc = _strip_llm_lyrics_section(yt_desc)
        if include_lyrics:
            yt_desc = _insert_exact_lyrics(yt_desc, lyrics)
        else:
            yt_desc = yt_desc.replace(LYRICS_PLACEHOLDER, "").strip()
    else:
        # 안전 Fallback: [장르] 감성 문구 🌙 서브 문구 (곡명)
        yt_title = truncate_title(f"[{fallback_genre_tag}] {mood} 🌙 지친 밤을 위한 따뜻한 안식 ({title_short})")
        pinned_comment = f"오늘 하루 어떤 순간이 가장 마음에 머무셨나요? {title}의 선율에 지친 마음을 편히 쉬어가세요 🌙 ({pinned_cta})"

        lyrics_block = f"\n\n[Lyrics / 가사]\n{lyrics}\n" if include_lyrics else ""
        vocal_credit = f"\n보컬: 루나 ({vocal_style or '감성 보컬'})" if has_lyrics else ""

        yt_desc = f"""{story}

음악: 루나의 심야 서재 (Luna's Midnight Room){vocal_credit}
기획 & 디렉팅: 에이전트 레오 (Agent Leo)
사운드 엔진: {engine_credit}
장르: {genre} | 분위기: {mood}{lyrics_block}

🌙 루나의 심야 서재는 매일 밤 당신의 지친 마음을 다독이고 평온한 수면을 선물합니다.
구독과 좋아요로 오늘 밤 서재의 따뜻한 음악 여정에 함께해주세요.
👉 구독하기: {LUNA_CHANNEL_SUBSCRIBE_URL}

[Timeline]
0:00 {title}
{duration_str} Outro

#루나의심야서재 #수면음악 #로파이 #새벽피아노 #힐링음악 #SleepBGM"""

    # 고정 댓글 문장 완결성 및 안전 정제
    pinned_comment = sanitize_pinned_comment(pinned_comment, default_cta=pinned_cta)
    yt_desc = _cap_youtube_description(yt_desc)

    base_tags = ["루나의심야서재", "LunasMidnightRoom", "수면음악", "새벽감성", "로파이", "힐링음악", "BGM", "SleepBGM"]
    if has_lyrics:
        base_tags += ["가사", "Lyrics", "노래", "보컬"]
    else:
        base_tags += ["공부할때듣는음악", "순수연주곡", "피아노연주곡"]

    # 기획 단계(LLM)가 붙인 태그에 구형 수식어('에이전트루나' 등)가 섞여 들어오는 경우가 있어 걸러낸다
    custom_tags = [t for t in (track_data.get("tags") or []) if not _contains_banned_brand(t)]
    merged_tags = list(dict.fromkeys(base_tags + custom_tags))[:15]

    meta = {
        "youtube_title": yt_title,
        "youtube_description": yt_desc,
        "youtube_tags": merged_tags,
        "pinned_comment": pinned_comment,
        "category_id": 10,  # 10: 음악 (Music)
        "privacy_status": "public"
    }
    meta["shorts"] = build_luna_shorts_metadata(track_data, meta)
    return meta


# ── 6. 이력 저장 및 관리 ────────────────────────────────────────────────

def decisions_log_path():
    """결정 기록 파일 — 트랙 폴더와 같은 곳(data/luna_music/decisions.jsonl)에 둔다."""
    return os.path.join(LUNA_DIR, "decisions.jsonl")


def attach_track_decision(track, leo_brief=None, genre=None, mood=None):
    """곡 생성 시 결정 기록(data/luna_music/decisions.jsonl)을 남기고 decision_id·applied_action 을 트랙에 넣는다.
    applied_action 은 실제 생성에 쓴 값(사람이 브리프 추천을 바꿨으면 바꾼 값)이며 업로드 때 applied 이벤트로 다시 기록한다.
    기록 실패는 곡 생성을 막지 않는다."""
    applied = {
        "format": "single",
        "genre": genre,
        "mood": mood,
        "vocal_mode": track.get("vocal_mode") or "auto",
    }
    track["applied_action"] = applied
    try:
        rec = luna_decisions.record_track_decision(track, leo_brief, applied, path=decisions_log_path())
        track["decision_id"] = rec["decision_id"]
    except Exception as e:
        print(f"[LunaEngine] 결정 기록 실패 (곡 생성은 계속): {e}")
    return track


def _record_upload_outcome(track):
    """업로드 후 같은 decision_id 로 video_id·publish_at·실제 적용 값을 덧붙인다. 실패해도 업로드 결과는 그대로."""
    decision_id = track.get("decision_id")
    if not decision_id or not track.get("uploaded_video_id"):
        return
    try:
        luna_decisions.record_applied(
            decision_id,
            applied=track.get("applied_action") or {"format": "single", "genre": None, "mood": track.get("mood"),
                                                    "vocal_mode": track.get("vocal_mode")},
            video_id=track.get("uploaded_video_id"),
            publish_at=track.get("publish_at"),
            track_id=track.get("track_id"),
            path=decisions_log_path(),
        )
    except Exception as e:
        print(f"[LunaEngine] 업로드 결과 기록 실패: {e}")


def save_track(data):
    tid = data.get("track_id")
    if not tid:
        return
    t_dir = os.path.join(LUNA_DIR, tid)
    os.makedirs(t_dir, exist_ok=True)
    json_path = os.path.join(t_dir, "meta.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def load_track(track_id):
    json_path = os.path.join(LUNA_DIR, track_id, "meta.json")
    if not os.path.exists(json_path):
        return None
    try:
        with open(json_path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def list_tracks():
    tracks = []
    for p in glob.glob(os.path.join(LUNA_DIR, "*", "meta.json")):
        try:
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
            meta = d.get("metadata") or {}
            has_lyrics = bool(d.get("has_lyrics") or d.get("lyrics"))
            tracks.append({
                "track_id": d.get("track_id"),
                "title": d.get("title"),
                "genre": d.get("genre"),
                "mood": d.get("mood"),
                "story": d.get("story"),
                "has_lyrics": has_lyrics,
                "vocal_style": d.get("vocal_style"),
                "lyrics": d.get("lyrics"),
                "audio_url": d.get("audio_url"),
                "cover_url": d.get("cover_url"),
                "video_url": d.get("video_url"),
                "duration_seconds": d.get("duration_seconds", 180),
                "created_at": d.get("created_at") or os.path.getmtime(p),
                "uploaded_video_id": d.get("uploaded_video_id"),
                "uploaded_url": d.get("uploaded_url"),
                # 일일 루틴의 '오늘 이미 발행' 판단용 (업로드 시각·예약 공개 시각)
                "uploaded_at": d.get("uploaded_at"),
                "publish_at": d.get("publish_at"),
                "pinned_comment": meta.get("pinned_comment") or d.get("pinned_comment"),
                "comment_posted": d.get("comment_posted", False),
                "studio_comment_url": f"https://studio.youtube.com/video/{d.get('uploaded_video_id')}/comments" if d.get("uploaded_video_id") else "",
                "trend_brief_applied": d.get("trend_brief_applied", False),
                "trend_brief": d.get("trend_brief"),
                # 보컬 판정 근거 (A-3). 구 트랙에는 없으므로 None 그대로 내려준다
                "vocal_mode": d.get("vocal_mode"),
                "vocal_decision": d.get("vocal_decision"),
                "vocal_language": d.get("vocal_language"),
                # 기획 출처(llm/fallback)와 음원 보컬 반영 여부 — 보관함에서도 경고를 보여주기 위함
                "concept_source": d.get("concept_source"),
                "concept_warning": d.get("concept_warning"),
                "audio_has_vocals": d.get("audio_has_vocals"),
                # 하이라이트 숏폼 상태 (Phase B)
                "shorts": d.get("shorts"),
                "bga": d.get("bga"),
                "video_source": d.get("video_source"),
                # 사운드 엔지니어 베가 — 보관함에서 선택해도 마스터링 패널·A/B 비교가 보이도록 함께 내려준다
                "mastering": d.get("mastering"),
                "audio_raw_url": d.get("audio_raw_url"),
                "audio_preview_url": d.get("audio_preview_url"),
                "video_stale": d.get("video_stale", False),
            })
        except Exception:
            continue
    tracks.sort(key=lambda x: x["created_at"] or 0, reverse=True)
    return tracks


# ── 7. 유튜브 루나 채널 원클릭 업로드 & 레오의 고정댓글 자동 등록 ──────────

def recommend_playlist_for_track(track, playlists):
    """
    곡의 장르, 무드, 스토리 및 사운드 스펙을 분석하여
    현재 채널의 플레이리스트 목록 중 가장 어울리는 플레이리스트를 AI(Gemini)로 매칭/추천합니다.
    """
    if not playlists:
        genre_name = track.get("genre", "Lo-Fi").upper()
        mood_name = track.get("mood", "Chill").capitalize()
        return {
            "recommended_playlist_id": None,
            "recommended_playlist_title": None,
            "confidence": 0.0,
            "reason": "현재 채널에 등록된 플레이리스트가 없습니다. 새 플레이리스트를 생성해주세요.",
            "suggested_new_playlist": f"[{genre_name}] {mood_name} Sessions"
        }

    genre = track.get("genre", "")
    mood = track.get("mood", "")
    title = track.get("title", "")
    story = track.get("story", "")

    # 1. 룰 기반 우선 매칭 키워드 (빠른 추천 및 LLM 실패 대비)
    genre_keywords = {
        "lofi": ["chill", "lo-fi", "lofi", "relax", "lullab"],
        "ambient": ["ambient", "zen", "flow", "focus", "ethereal", "space"],
        "synthwave": ["synth", "night", "cyber", "drive", "retro", "neon", "velocity"],
        "sleep": ["sleep", "dream", "night", "lullab", "calm"],
        "jazz": ["jazz", "bar", "coffee", "vintage", "smooth"],
        "piano": ["piano", "acoustic", "soft", "classic", "zen"]
    }

    rule_match_id = None
    target_kw = genre_keywords.get(genre.lower(), ["chill"])
    for pl in playlists:
        p_title = pl.get("title", "").lower()
        if any(kw in p_title for kw in target_kw):
            rule_match_id = pl["id"]
            break
    if not rule_match_id and playlists:
        rule_match_id = playlists[0]["id"]

    # 2. Gemini 3.6 Flash를 활용한 정밀 매칭
    prompt = f"""
당신은 유튜브 음악 채널 전문 큐레이터이자 A&R 매니저입니다.
새로 제작된 곡의 정보와 채널의 플레이리스트 목록을 비교하여 가장 완벽하게 어울리는 플레이리스트 1개를 추천해주세요.

[곡 정보]
- 제목: {title}
- 장르: {genre}
- 감성 무드: {mood}
- 테마 & 스토리: {story}

[채널의 재생목록(Playlists) 목록]
{json.dumps([{"id": p["id"], "title": p["title"], "description": p.get("description", "")} for p in playlists], ensure_ascii=False, indent=2)}

반드시 아래 JSON 형식으로만 응답하세요:
{{
  "recommended_playlist_id": "가장 적합한 플레이리스트 ID",
  "recommended_playlist_title": "해당 플레이리스트 제목",
  "confidence": 0.95,
  "reason": "해당 플레이리스트를 추천한 이유 (1~2문장)"
}}
"""
    try:
        messages = [
            {"role": "system", "content": "너는 유튜브 음악 채널 플레이리스트 큐레이터 AI다. 요청된 JSON 형식만 출력하라."},
            {"role": "user", "content": prompt}
        ]
        raw = llm_client.call_llm(messages=messages, temperature=0.2, json_mode=True)
        clean = raw.strip()
        if "```json" in clean:
            clean = clean.split("```json")[1].split("```")[0].strip()
        elif "```" in clean:
            clean = clean.split("```")[1].split("```")[0].strip()
        res_json = json.loads(clean)
        rec_id = res_json.get("recommended_playlist_id")
        matched_pl = next((p for p in playlists if p["id"] == rec_id), None)
        if matched_pl:
            return {
                "recommended_playlist_id": matched_pl["id"],
                "recommended_playlist_title": matched_pl["title"],
                "confidence": res_json.get("confidence", 0.9),
                "reason": res_json.get("reason", "곡의 무드와 가장 어울리는 플레이리스트입니다.")
            }
    except Exception as e:
        print(f"[LunaEngine] AI 플레이리스트 추천 Fallback: {e}")

    # Fallback 반환
    matched_pl = next((p for p in playlists if p["id"] == rule_match_id), playlists[0])
    return {
        "recommended_playlist_id": matched_pl["id"],
        "recommended_playlist_title": matched_pl["title"],
        "confidence": 0.85,
        "reason": f"곡의 장르({genre}) 및 감성 무드({mood})와 가장 부합하는 플레이리스트입니다."
    }


def _needs_signature_rerender(info, video_path, room_name) -> bool:
    """영상이 없거나, 장르 대표 룸 영상이 아니거나(Veo·Remotion BGA·앨범 커버 등), 낡았거나, 룸이 다르면 True."""
    return (
        not os.path.exists(video_path)
        or info.get("video_source") not in SIGNATURE_VIDEO_SOURCES
        or bool(info.get("video_stale"))
        or info.get("signature_bga_room") != room_name
    )


def _rerender_with_backup(video_path, old_source, render):
    """기존 영상(유료 Veo 생성분 포함)을 1회 백업한 뒤 render() 로 다시 만든다.
    실패한 ffmpeg 가 파일을 반쯤 덮어썼을 수 있어 백업을 되돌리고, 룸이 다른 영상은 올리지 않도록 예외를 던진다.
    """
    backup_path = None
    if os.path.exists(video_path) and old_source not in SIGNATURE_VIDEO_SOURCES:
        stem, ext = os.path.splitext(video_path)
        backup_path = f"{stem}_{old_source or 'unknown'}_backup{ext}"
        if not os.path.exists(backup_path):
            shutil.copy(video_path, backup_path)
    try:
        return render()
    except Exception as ren_err:
        if backup_path and os.path.exists(backup_path):
            shutil.copy(backup_path, video_path)
        raise RuntimeError(f"업로드 전 대표 BGA 렌더링 실패 — 업로드를 중단합니다: {ren_err}") from ren_err


def upload_luna_to_youtube(track_id, privacy_status="public", progress_cb=None, publish_at=None, playlist_id=None, pinned_comment=None, with_shorts=False):
    """
    렌더링된 루나 음악 영상을 유튜브 채널로 업로드하고,
    레오의 인게이지먼트 최적화 고정 댓글(Pinned Comment)을 자동으로 게시하며,
    지정된 재생목록(Playlist)에 자동으로 추가합니다.
    with_shorts=True 면 롱폼 업로드 성공 직후 하이라이트 숏폼을 이어서 올리고 설명·고정 댓글에 롱폼 링크를 넣는다.
    롱폼이 실패하면 숏폼은 시도하지 않고, 숏폼이 실패해도 롱폼 결과는 그대로 돌려준다.
    """
    def step(pct, msg):
        if progress_cb:
            progress_cb("youtube_upload", msg, pct)
        print(f"[{pct}%] [LunaUpload] {msg}")

    track = load_track(track_id)
    if not track:
        raise ValueError("트랙 정보를 찾을 수 없습니다.")

    video_path = track.get("video_file") or os.path.join(LUNA_DIR, track_id, "video.mp4")
    cover_path = track.get("cover_file") or os.path.join(LUNA_DIR, track_id, "cover.jpg")
    audio_path = track.get("audio_file") or os.path.join(LUNA_DIR, track_id, "audio.mp3")
    # [BGA 1:1 보장] 음원이 있는데 영상이 없거나, 장르 룸과 다른 영상(Veo·Remotion BGA·앨범 커버 등)이면 대표 BGA 로 다시 렌더링
    has_audio = os.path.exists(audio_path)
    sig = resolve_signature_bga(track.get("genre") or "", ensure_exists=has_audio)
    if has_audio and _needs_signature_rerender(track, video_path, sig["room_name"]):
        step(10, f"장르({track.get('genre')}) 대표 BGA({sig['room_name']}) 로 영상 재렌더링...")
        track = _rerender_with_backup(video_path, track.get("video_source"), lambda: render_luna_video(track))
        video_path = track.get("video_file") or video_path

    if not os.path.exists(video_path):
        raise FileNotFoundError("렌더링된 비디오 파일이 없습니다. 먼저 비디오를 렌더링해주세요.")

    # 1. 메타데이터 확보: 기존 메타데이터를 우선 쓰되, 제목·설명·태그에 구형 '에이전트 루나' 수식어가 남아 있으면 개편 규격으로 재생성
    existing_meta = track.get("metadata") or {}
    if not existing_meta.get("youtube_title") or metadata_has_banned_brand(existing_meta):
        meta = build_luna_metadata(track)
    else:
        meta = dict(existing_meta)

    # 2. 고정 댓글 우선순위: 사용자 직접 수정 입력값 > 기존 메타데이터 > 트랙 필드
    if pinned_comment and str(pinned_comment).strip():
        meta["pinned_comment"] = str(pinned_comment).strip()
    elif not meta.get("pinned_comment"):
        meta["pinned_comment"] = track.get("pinned_comment") or f"오늘 하루 어떤 순간이 가장 마음에 머무셨나요? 0:00 {track.get('title')}의 선율에 지친 마음을 편히 쉬어가세요 🌙 (가장 좋았던 순간을 타임스탬프로 남겨주세요)"

    # 3. 최종 업로드 전 문장 완결성 자동 정제 (문장 절단 100% 원천 차단)
    meta["pinned_comment"] = sanitize_pinned_comment(meta["pinned_comment"])
    track["metadata"] = meta
    track["pinned_comment"] = meta["pinned_comment"]

    step(20, f"유튜브 채널 업로드 준비 중: '{meta['youtube_title']}'...")
    
    # 썸네일 결정 (장르별 1:1 시그니처 대표 썸네일 최우선 강제 적용)
    thumb_path = sig.get("thumbnail_path") or (cover_path if cover_path and os.path.exists(cover_path) else None)

    result = uploader.upload_video(
        video_path=video_path,
        title=meta["youtube_title"],
        description=meta["youtube_description"],
        tags=meta["youtube_tags"],
        category_id=10,  # 음악 카테고리
        privacy=privacy_status,
        publish_at=publish_at,
        thumbnail_path=thumb_path,
        pinned_comment=meta.get("pinned_comment"),
        playlist_id=playlist_id,
        contains_synthetic_media=True,  # Luna 음원·영상은 모두 AI 생성 (YouTube '변경되거나 합성된 콘텐츠')
        progress=lambda stage, msg, pct: step(20 + int(pct * 0.7), msg)
    )

    track["uploaded_video_id"] = result.get("video_id")
    track["uploaded_url"] = result.get("url")
    track["uploaded_at"] = time.time()
    track["comment_posted"] = result.get("comment_posted", False)
    track["publish_at"] = result.get("publish_at")
    track["playlist_id"] = playlist_id
    track["playlist_added"] = result.get("playlist_added", False)
    save_track(track)
    _record_upload_outcome(track)

    vid = result.get("video_id")
    warnings = list(result.get("warnings", []))

    # 숏폼 연계 업로드 — 롱폼 video_id 가 있어야만 링크를 넣을 수 있으므로 반드시 롱폼 뒤에 온다
    shorts_result = None
    if with_shorts and vid:
        try:
            shorts_result = _upload_luna_shorts(track, meta, vid, privacy_status, publish_at, playlist_id, step)
        except Exception as e:
            shorts = dict(track.get("shorts") or {})
            shorts["upload_error"] = str(e)
            track["shorts"] = shorts
            save_track(track)
            warnings.append(f"숏폼 업로드 실패 (롱폼은 정상): {e}")
            print(f"[LunaUpload] 숏폼 업로드 실패 (롱폼은 정상): {e}")

    pl_msg = f" & 재생목록 추가 완료" if result.get("playlist_added") else ""
    sh_msg = " & 숏폼 업로드 완료" if shorts_result else ""
    step(100, f"루나 유튜브 채널 업로드 및 레오 고정댓글{pl_msg}{sh_msg}! ({result.get('url')})")
    
    studio_comment_url = f"https://studio.youtube.com/video/{vid}/comments" if vid else ""
    comment_notice = (
        "댓글이 등록되었습니다. 유튜브 정책상 '상단 고정'은 유튜브 스튜디오에서 [고정] 버튼을 1회 클릭해주세요."
        if result.get("comment_posted") else ""
    )

    return {
        "status": "success",
        "video_id": vid,
        "url": result.get("url"),
        "title": meta["youtube_title"],
        "pinned_comment": meta.get("pinned_comment"),
        "comment_posted": result.get("comment_posted", False),
        "studio_comment_url": studio_comment_url,
        "comment_notice": comment_notice,
        "publish_at": result.get("publish_at"),
        "playlist_id": playlist_id,
        "playlist_added": result.get("playlist_added", False),
        "warnings": warnings,
        "shorts": shorts_result,
    }


def _upload_luna_shorts(track, longform_meta, longform_video_id, privacy_status, publish_at, playlist_id, step, shift_minutes=10):
    """하이라이트 숏폼 업로드. 롱폼 링크 치환, 공개 시각은 롱폼 +shift_minutes분 (롱폼보다 먼저 공개되지 않도록).
    롱폼이 없으면 그 곡이 실린 공개 컴필레이션의 곡 시작 지점으로 링크한다."""
    track_id = track.get("track_id")
    shorts = dict(track.get("shorts") or {})
    video_path = shorts.get("video_file") or os.path.join(LUNA_DIR, track_id, "video_shorts.mp4")
    # 숏폼도 롱폼과 같은 장르 대표 룸이어야 한다 — 하이라이트 음원이 있으면 아니면 다시 렌더
    shorts_audio = shorts.get("audio_file") or os.path.join(LUNA_DIR, track_id, "audio_shorts.mp3")
    has_audio = os.path.exists(shorts_audio)
    sig = resolve_signature_bga(track.get("genre") or "", ensure_exists=has_audio)
    if has_audio and _needs_signature_rerender(shorts, video_path, sig["room_name"]):
        step(88, f"숏폼을 대표 BGA({sig['room_name']}) 로 재렌더링...")
        track = _rerender_with_backup(video_path, shorts.get("video_source"), lambda: render_luna_shorts_video(track))
        shorts = dict(track.get("shorts") or {})
        video_path = shorts.get("video_file") or video_path
    if not os.path.exists(video_path):
        raise FileNotFoundError("숏폼 영상이 없습니다. 먼저 [하이라이트 추출] → [9:16 렌더]를 실행해주세요.")

    sm = longform_meta.get("shorts") or build_luna_shorts_metadata(track, longform_meta)
    link = None if longform_video_id else compilation_link(track_id)
    desc = _fill_shorts_placeholders(sm["youtube_description"], longform_video_id, playlist_id, link)
    pinned = sanitize_pinned_comment(_fill_shorts_placeholders(sm["pinned_comment"], longform_video_id, playlist_id, link))
    shorts_publish_at = _shift_publish_at(publish_at, minutes=shift_minutes) if shift_minutes else (publish_at or None)

    step(92, f"하이라이트 숏폼 업로드 중: '{sm['youtube_title']}'...")
    res = uploader.upload_video(
        video_path=video_path,
        title=sm["youtube_title"],
        description=desc,
        tags=sm["youtube_tags"],
        category_id=10,
        privacy=privacy_status,
        publish_at=shorts_publish_at,
        thumbnail_path=None,  # 세로 영상엔 16:9 커버 썸네일이 맞지 않아 유튜브 자동 썸네일 사용
        pinned_comment=pinned,
        playlist_id=playlist_id,
        contains_synthetic_media=True,
    )
    shorts["youtube"] = {
        "video_id": res.get("video_id"), "url": res.get("url"),
        "uploaded_at": time.time(), "publish_at": res.get("publish_at"),
        "comment_posted": res.get("comment_posted", False), "longform_video_id": longform_video_id,
        "link_url": link,
    }
    shorts.pop("upload_error", None)
    track["shorts"] = shorts
    save_track(track)
    return {"video_id": res.get("video_id"), "url": res.get("url"), "title": sm["youtube_title"],
            "publish_at": res.get("publish_at"), "comment_posted": res.get("comment_posted", False)}


def _pending_comment_jobs(track):
    """트랙에서 아직 댓글이 안 붙은 업로드(롱폼·숏폼)를 (종류, video_id, 댓글 문구) 로 뽑는다."""
    meta = track.get("metadata") or {}
    jobs = []
    vid = track.get("uploaded_video_id")
    if vid and not track.get("comment_posted"):
        text = track.get("pinned_comment") or meta.get("pinned_comment")
        if text:
            jobs.append(("longform", vid, sanitize_pinned_comment(text)))
    shorts_yt = (track.get("shorts") or {}).get("youtube") or {}
    svid = shorts_yt.get("video_id")
    if svid and not shorts_yt.get("comment_posted"):
        sm = meta.get("shorts") or {}
        if sm.get("pinned_comment"):
            longform_vid = shorts_yt.get("longform_video_id") or vid
            text = _fill_shorts_placeholders(sm["pinned_comment"], longform_vid, track.get("playlist_id"), shorts_yt.get("link_url"))
            jobs.append(("shorts", svid, sanitize_pinned_comment(text)))
    return jobs


def retry_pending_comments(max_age_days=7, dry_run=False):
    """예약 공개라 업로드 때 등록하지 못한 댓글을, 영상이 공개된 뒤 다시 등록한다.

    업로드 시점엔 영상이 비공개라 YouTube 가 댓글을 403 으로 막는다(예약 업로드 31건 전부 실패).
    최근 max_age_days 일 안에 올린 트랙만 보고, 공개(public) 상태이면서 채널 댓글이 아직 없는 영상에만 단다.
    '고정'은 API 로 불가하므로 Studio 에서 직접 해야 한다.
    """
    cutoff = time.time() - float(max_age_days) * 86400
    candidates = []
    for p in glob.glob(os.path.join(LUNA_DIR, "*", "meta.json")):
        try:
            with open(p, encoding="utf-8") as f:
                track = json.load(f)
        except Exception:
            continue
        try:
            uploaded_at = float(track.get("uploaded_at") or 0)
        except (TypeError, ValueError):
            uploaded_at = 0.0
        if uploaded_at < cutoff:
            continue
        for kind, vid, text in _pending_comment_jobs(track):
            candidates.append((track.get("track_id"), kind, vid, text))

    results = []
    if not candidates:
        return {"checked": 0, "posted": 0, "results": results}

    statuses = uploader.get_video_statuses([c[2] for c in candidates])
    posted = 0
    for track_id, kind, vid, text in candidates:
        item = {"track_id": track_id, "kind": kind, "video_id": vid}
        privacy = (statuses.get(vid) or {}).get("privacy")
        if privacy != "public":
            item["status"] = "skipped"
            item["reason"] = "삭제됨" if privacy is None else f"아직 {privacy}"
            results.append(item)
            continue
        try:
            already = uploader.channel_has_own_comment(vid)
            if not already and not dry_run:
                uploader.post_comment(vid, text)
                posted += 1
            item["status"] = "already" if already else ("would_post" if dry_run else "posted")
            if not dry_run:
                track = load_track(track_id) or {}
                if kind == "longform":
                    track["comment_posted"] = True
                else:
                    shorts = dict(track.get("shorts") or {})
                    shorts["youtube"] = dict(shorts.get("youtube") or {}, comment_posted=True)
                    track["shorts"] = shorts
                save_track(track)
        except Exception as e:
            item["status"] = "error"
            item["reason"] = str(e)[:200]
        results.append(item)
    return {"checked": len(candidates), "posted": posted, "results": results}


def upload_luna_shorts_standalone(track_id, privacy_status="public", progress_cb=None, publish_at=None, playlist_id=None):
    """이미 롱폼이 업로드된 트랙(또는 단독)에 대해 숏폼만 유튜브로 업로드한다."""
    def step(pct, msg):
        if progress_cb:
            progress_cb("shorts_upload", msg, pct)
        print(f"[{pct}%] [LunaShortsUpload] {msg}")

    track = load_track(track_id)
    if not track:
        raise ValueError("트랙 정보를 찾을 수 없습니다.")

    longform_video_id = track.get("uploaded_video_id")
    longform_meta = track.get("metadata") or {}
    if not longform_meta.get("youtube_title") or metadata_has_banned_brand(longform_meta):
        longform_meta = build_luna_metadata(track)  # 숏폼 메타가 여기서 파생되므로 구형 수식어가 있으면 새로 만든다

    step(10, "숏폼 업로드 준비 중...")
    res = _upload_luna_shorts(
        track=track,
        longform_meta=longform_meta,
        longform_video_id=longform_video_id,
        privacy_status=privacy_status,
        publish_at=publish_at,
        playlist_id=playlist_id,
        step=step,
        shift_minutes=0,  # 단독 업로드는 롱폼과 함께 올리지 않으므로 정한 시각 그대로 예약한다
    )
    step(100, f"숏폼 업로드 완료! ({res.get('url')})")
    return res

