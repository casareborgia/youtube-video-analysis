import os
import re
import sys
import json
import gc
import time
import urllib.parse
import asyncio
import subprocess
import shutil
from datetime import datetime
from typing import Optional, List, Dict, Any
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, BackgroundTasks, UploadFile, File, Form, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse
from pydantic import BaseModel
import pandas as pd
import yt_dlp

import llm_client
import scene_store
import concept_packs
from tts_service import TTSService, AUDIO_DIR, VOICES_DIR, ZIP_DIR, EDGE_PRESETS, QWEN_PRESETS
from prompt_generator import (
    PromptGenerator,
    STYLE_PRESETS,
    SUPPORTED_MODELS,
    SUPPORTED_LANGUAGES
)
import trend_scout
import channel_builder
import marketing
import producer
import uploader
import luna_engine
import vega_engine
import vega_feedback
import choonsik_bga
import shorts_engine
import shorts_publish
import threads_client
import capcut_builder
import engagement_automation
import social_store
import x_client
import content_service
import publish_service
import reply_service
import scheduler_service
from api.autonomous_routes import router as autonomous_router
from services.scheduler_cron import global_scheduler

app = FastAPI(title="TubeInsight AI — 유튜브 영상 완전 분석 & 8초 비디오 AI 기획 스튜디오")
app.include_router(autonomous_router)

# ==========================================
# 제로트러스트 보안 헤더 미들웨어
# ==========================================
@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(self), geolocation=()"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "img-src 'self' data: https://i.ytimg.com https://*.youtube.com https://*.ggpht.com; "
        "style-src 'self' 'unsafe-inline' https://cdnjs.cloudflare.com https://fonts.googleapis.com; "
        "font-src 'self' https://cdnjs.cloudflare.com https://fonts.gstatic.com; "
        "script-src 'self' 'unsafe-inline' https://cdnjs.cloudflare.com; "
        "media-src 'self' blob: data:; "
        "connect-src 'self';"
    )
    return response

# ==========================================
# 제로트러스트 입력 검증 헬퍼 (Never Trust, Always Verify)
# ==========================================
VIDEO_ID_REGEX = re.compile(r'^[a-zA-Z0-9_-]{5,30}$')
SAFE_FILENAME_REGEX = re.compile(r'^[a-zA-Z0-9_.\-가-힣]+$')

def verify_video_id(video_id: str) -> str:
    """video_id 파라미터가 안전한 유튜브 ID 형식인지 엄격 검증"""
    if not video_id or not VIDEO_ID_REGEX.match(video_id):
        raise HTTPException(status_code=400, detail="유효하지 않거나 안전하지 않은 영상 ID 형식입니다.")
    return video_id

def verify_youtube_url(url: str) -> str:
    """SSRF 방지를 위해 신뢰할 수 있는 공식 유튜브 도메인만 허용"""
    if not url or not isinstance(url, str):
        raise HTTPException(status_code=400, detail="URL이 입력되지 않았습니다.")

    url_clean = url.strip()
    allowed_domains = ["youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "music.youtube.com"]
    match = re.match(r'^https?://([^/]+)', url_clean)
    if not match:
        raise HTTPException(status_code=400, detail="유효한 HTTP/HTTPS URL 형식이 아닙니다.")

    domain = match.group(1).lower()
    if not any(domain == d or domain.endswith("." + d) for d in allowed_domains):
        raise HTTPException(status_code=400, detail="공식 유튜브(youtube.com, youtu.be) URL만 분석할 수 있습니다.")
    return url_clean

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)
STATIC_DIR = BASE_DIR / "static"
STATIC_DIR.mkdir(exist_ok=True)

INDEX_FILE = DATA_DIR / "metadata_index.json"

def load_index() -> List[Dict[str, Any]]:
    """메타데이터 인덱스를 로드하고, 실제 파일이 삭제된 고아 데이터는 자동 동기화/정리"""
    if not INDEX_FILE.exists():
        return []
    try:
        with open(INDEX_FILE, "r", encoding="utf-8") as f:
            raw_index = json.load(f)

        valid_index = []
        is_changed = False
        for item in raw_index:
            v_id = item.get("id")
            if not v_id:
                is_changed = True
                continue
            meta_file = DATA_DIR / f"{v_id}_metadata.json"
            if meta_file.exists():
                report_file = DATA_DIR / f"{v_id}_리포트.txt"
                item["has_report"] = report_file.exists()
                valid_index.append(item)
            else:
                is_changed = True

        if is_changed:
            save_index(valid_index)

        return valid_index
    except Exception:
        return []

def save_index(index_data: List[Dict[str, Any]]):
    with open(INDEX_FILE, "w", encoding="utf-8") as f:
        json.dump(index_data, f, ensure_ascii=False, indent=2)

class AnalyzeRequest(BaseModel):
    url: str
    extract_subtitles: bool = True
    extract_comments: bool = True
    max_comments: int = 100
    auto_generate_ai_report: bool = False
    max_playlist_items: Optional[int] = 10

class LLMSelectRequest(BaseModel):
    backend: str = "auto"  # auto | lmstudio | ollama

class LLMSelectModelRequest(BaseModel):
    model: Optional[str] = None  # None이면 자동 선택으로 초기화

class PromptCustomTopicRequest(BaseModel):
    topic: str
    scene_count: int = 6
    model: str = "google_flow"
    aspect_ratio: str = "16:9"
    style_key: str = "photorealistic_8k"
    custom_subject: Optional[str] = ""
    language: Optional[str] = "korean"
    angle: Optional[str] = ""  # 트렌드 추천 주제의 차별화 앵글 (선택)
    concept_key: Optional[str] = None  # 컨셉 팩 (미지정 시 기본 팩)

class PromptExportRequest(BaseModel):
    scenes: List[Dict[str, Any]]
    format: str = "autoflow_txt"  # autoflow_txt | csv | json
    video_title: Optional[str] = "prompt_batch"

class TTSSceneRequest(BaseModel):
    text: str
    voice_id: str = "edge_injoon"
    scene_index: int = 1
    topic_slug: Optional[str] = "scene"
    language: Optional[str] = "korean"

class TTSBatchRequest(BaseModel):
    scenes: List[Dict[str, Any]]
    voice_id: str = "edge_injoon"
    topic: Optional[str] = "custom_topic"
    language: Optional[str] = "korean"

def format_duration(seconds: Optional[int]) -> str:
    if not seconds:
        return "00:00"
    m, s = divmod(seconds, 60)
    h, m = divmod(m, 60)
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"

# ==========================================
# LLM 실시간 상태 및 제어 API
# ==========================================
@app.get("/api/llm/status")
async def get_llm_status():
    """LM Studio & Ollama 실행 상태 및 활성 모델 확인"""
    probes = llm_client.probe_all()
    pref = llm_client.get_preference()
    active_backend = llm_client.detect_backend()

    return {
        "status": "success",
        "backends": probes,
        "preference": pref,
        "active": active_backend
    }

@app.post("/api/llm/select")
async def select_llm_backend(req: LLMSelectRequest):
    """사용자가 선호하는 LLM 백엔드 전환 설정"""
    try:
        saved_pref = llm_client.set_preference(req.backend)
        return {"status": "success", "preference": saved_pref}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.get("/api/llm/models")
async def get_llm_models():
    """Gemini(클라우드), LM Studio & Ollama(로컬) 전체 모델 목록 반환"""
    probes = llm_client.probe_all()
    current_model = llm_client.get_selected_model()
    all_models = []
    ordered_backends = [
        ("gemini", "Google Gemini (클라우드)"),
        ("lmstudio", "LM Studio"),
        ("ollama", "Ollama"),
    ]
    for backend_key, backend_label in ordered_backends:
        info = probes.get(backend_key)
        if not info:
            continue
        for m in info.get("models", []):
            all_models.append({
                "id": m,
                "name": m,
                "backend": backend_key,
                "backend_label": backend_label,
                "online": info.get("online", False),
            })
    return {
        "status": "success",
        "models": all_models,
        "selected_model": current_model,
        "backends": probes,
    }

@app.post("/api/llm/select-model")
async def select_llm_model(req: LLMSelectModelRequest):
    """Ollama / LM Studio 에서 원하는 특정 모델을 직접 지정"""
    saved = llm_client.set_selected_model(req.model)
    active = llm_client.detect_backend()
    return {
        "status": "success",
        "selected_model": saved,
        "active": active,
    }

# ==========================================
# 유튜브 영상 분석 API
# ==========================================
@app.post("/api/analyze")
async def analyze_youtube(req: AnalyzeRequest):
    """유튜브 단일 영상 또는 재생목록의 메타데이터 및 댓글 심층 분석"""
    try:
        safe_url = verify_youtube_url(req.url)
        from analyze import analyze_video
        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(None, analyze_video, safe_url)

        # 인덱스 갱신
        vid = result["id"]
        info = result["info"]
        index = load_index()
        index = [item for item in index if item.get('id') != vid]
        index.insert(0, {
            "id": vid,
            "title": info.get("title"),
            "channel": info.get("channel"),
            "channel_follower_count": info.get("channel_follower_count", 0),
            "upload_date": info.get("upload_date", ""),
            "duration_string": info.get("duration_string", "00:00"),
            "view_count": info.get("view_count", 0),
            "like_count": info.get("like_count", 0),
            "comment_count": info.get("comment_count", 0),
            "comments_extracted": len(result.get("comments", [])),
            "has_ai_report": bool(result.get("report")),
            "analyzed_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "url": safe_url,
            "thumbnail": info.get("thumbnail")
        })
        save_index(index)

        return {"status": "success", "count": 1, "data": [result]}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.get("/api/history")
async def get_history():
    index = load_index()
    return {"status": "success", "total": len(index), "data": index}

@app.get("/api/metadata/{video_id}")
async def get_metadata_detail(video_id: str):
    safe_id = verify_video_id(video_id)
    file_path = DATA_DIR / f"{safe_id}_metadata.json"
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="해당 영상의 메타데이터를 찾을 수 없습니다.")
    with open(file_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    report_file = DATA_DIR / f"{safe_id}_리포트.txt"
    if report_file.exists():
        try:
            with open(report_file, "r", encoding="utf-8") as rf:
                data["ai_report"] = rf.read()
                data["report"] = data["ai_report"]
                data["has_ai_report"] = True
        except Exception:
            pass

    return {"status": "success", "data": data}

@app.get("/api/ai-report/{video_id}/download")
async def download_ai_report(video_id: str):
    safe_id = verify_video_id(video_id)
    report_file = DATA_DIR / f"{safe_id}_리포트.txt"
    if not report_file.exists():
        raise HTTPException(status_code=404, detail="생성된 AI 리포트가 없습니다.")
    return FileResponse(
        report_file,
        filename=f"{safe_id}_리포트.txt",
        media_type="text/plain; charset=utf-8"
    )

@app.delete("/api/metadata/{video_id}")
async def delete_metadata(video_id: str):
    """영상 및 연관 파일 완전 삭제"""
    clean_vid = urllib.parse.unquote(video_id).strip()
    safe_vid = re.sub(r'[^A-Za-z0-9_-]', '', clean_vid)

    if not clean_vid and not safe_vid:
        raise HTTPException(status_code=400, detail="유효하지 않은 영상 ID입니다.")

    gc.collect()

    deleted_files = []
    failed_files = []

    # DATA_DIR 전체 하위 경로(rglob) 대상 검색
    targets = set()
    for p in DATA_DIR.rglob("*"):
        if p.is_file():
            name = p.name
            if (clean_vid and clean_vid in name) or (safe_vid and safe_vid in name):
                targets.add(p)

    for p in targets:
        try:
            p.unlink()
            deleted_files.append(str(p.relative_to(DATA_DIR)))
        except Exception as e:
            print(f"[Delete Error] Failed to remove {p}: {e}")
            failed_files.append(str(p.relative_to(DATA_DIR)))

    # metadata_index.json에서 삭제 대상 항목 확실하게 제거
    raw_index = []
    if INDEX_FILE.exists():
        try:
            with open(INDEX_FILE, "r", encoding="utf-8") as f:
                raw_index = json.load(f)
        except Exception as e:
            print(f"[Index Load Error] {e}")

    new_index = [
        item for item in raw_index 
        if item.get('id') != clean_vid and item.get('id') != safe_vid
    ]
    save_index(new_index)

    # 핵심 메타데이터 파일 삭제 실패 시 500 에러 처리
    meta_file1 = DATA_DIR / f"{clean_vid}_metadata.json"
    meta_file2 = DATA_DIR / f"{safe_vid}_metadata.json"
    if meta_file1.exists() or meta_file2.exists():
        raise HTTPException(
            status_code=500,
            detail=f"영상 데이터 파일 삭제에 실패했습니다. (오류 파일: {', '.join(failed_files)})"
        )

    return {
        "status": "success",
        "deleted_files": deleted_files,
        "failed_files": failed_files
    }

# ==========================================
# AI 프롬프트 스튜디오 API
# ==========================================
@app.get("/api/prompt/strengths")
async def get_prompt_strengths():
    strengths = PromptGenerator.extract_common_strengths(DATA_DIR)
    return {"status": "success", "data": strengths}

@app.get("/api/prompt/options")
async def get_prompt_options():
    return {
        "models": {k: {"name": v["name"], "description": v["description"], "default_aspect": v["default_aspect"]} for k, v in SUPPORTED_MODELS.items()},
        "style_presets": STYLE_PRESETS,
        "languages": SUPPORTED_LANGUAGES,
        "aspect_ratios": [
            {"value": "16:9", "label": "16:9 (Landscape - YouTube / Cinema)"},
            {"value": "9:16", "label": "9:16 (Portrait - Shorts / Reels / TikTok)"},
            {"value": "1:1", "label": "1:1 (Square - Instagram Feed)"},
            {"value": "21:9", "label": "21:9 (Cinemascope - Ultra-wide)"}
        ]
    }

@app.get("/api/prompt/concepts")
async def get_concept_packs():
    """선택 가능한 컨셉 팩 목록."""
    return {
        "status": "success",
        "default": concept_packs.DEFAULT_CONCEPT,
        "data": concept_packs.list_packs(),
    }


@app.post("/api/prompt/generate-custom")
async def generate_custom_topic_prompts(req: PromptCustomTopicRequest):
    """8초 단위 씬 대본 및 AI 영상 생성 프롬프트 창작"""
    if not req.topic or not req.topic.strip():
        raise HTTPException(status_code=400, detail="새로운 영상 주제(Topic)를 입력해주세요.")

    try:
        loop = asyncio.get_event_loop()
        # 인자 추가 시 위치가 어긋나지 않도록 키워드로 전달한다
        result = await loop.run_in_executor(
            None,
            lambda: PromptGenerator.generate_prompts_from_custom_topic(
                topic=req.topic.strip(),
                scene_count=req.scene_count,
                model=req.model,
                aspect_ratio=req.aspect_ratio,
                style_key=req.style_key,
                custom_subject=req.custom_subject or "",
                language=req.language or "korean",
                data_dir=DATA_DIR,
                angle=req.angle or "",
                concept_key=req.concept_key,
            )
        )
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"프롬프트 생성 실패: {str(e)}")

@app.post("/api/prompt/export")
async def export_prompts(req: PromptExportRequest):
    """AutoFlow-Pro 호환 TXT, CSV, JSON 형식으로 내보내기"""
    if not req.scenes:
        raise HTTPException(status_code=400, detail="내보낼 씬 데이터가 없습니다.")

    title_slug = re.sub(r'[^a-zA-Z0-9가-힣_-]', '_', req.video_title or "prompt_batch")
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    if req.format == "autoflow_txt":
        txt_content = PromptGenerator.export_autoflow_txt(req.scenes)
        filename = f"autoflow_prompts_{title_slug}_{timestamp}.txt"
        return PlainTextResponse(
            content=txt_content,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'}
        )
    elif req.format == "csv":
        csv_content = PromptGenerator.export_csv_data(req.scenes, req.video_title)
        filename = f"prompts_smart_task_{title_slug}_{timestamp}.csv"
        return PlainTextResponse(
            content=csv_content,
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'}
        )
    else:
        json_content = json.dumps(req.scenes, ensure_ascii=False, indent=2)
        filename = f"prompts_workflow_{title_slug}_{timestamp}.json"
        return PlainTextResponse(
            content=json_content,
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'}
        )

# ==========================================
# 하이브리드 TTS & 음성 스튜디오 API
# ==========================================
@app.get("/api/tts/voices")
async def get_tts_voices():
    voices = TTSService.get_registered_voices()
    return {"status": "success", "data": voices}

@app.post("/api/tts/upload-voice")
async def upload_voice_clone(
    voice_file: UploadFile = File(...),
    voice_name: str = Form("내 목소리"),
    ref_text: str = Form("")
):
    allowed_exts = {".wav", ".mp3", ".m4a", ".ogg"}
    orig_name = Path(voice_file.filename or "voice.wav").name
    file_ext = Path(orig_name).suffix.lower()
    if file_ext not in allowed_exts:
        raise HTTPException(status_code=400, detail="오디오 파일(.wav, .mp3, .m4a)만 업로드할 수 있습니다.")

    safe_name = re.sub(r'[^a-zA-Z0-9_.-]', '_', orig_name)
    temp_path = DATA_DIR / f"temp_{safe_name}"
    try:
        content = await voice_file.read()
        if len(content) > 30 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="음성 파일 크기는 최대 30MB를 초과할 수 없습니다.")

        with open(temp_path, "wb") as f:
            f.write(content)

        res = TTSService.register_my_voice(temp_path, voice_name=voice_name[:30], ref_text=ref_text[:300])
        if temp_path.exists():
            temp_path.unlink()
        return res
    except HTTPException:
        if temp_path.exists():
            temp_path.unlink()
        raise
    except Exception as e:
        if temp_path.exists():
            temp_path.unlink()
        raise HTTPException(status_code=500, detail=f"보이스 등록 실패: {str(e)}")

@app.post("/api/tts/generate-scene")
def generate_scene_tts(req: TTSSceneRequest):
    """단일 씬 음성 합성 (Edge-TTS 고속 또는 Qwen-TTS)

    일반 함수로 두어 FastAPI 가 스레드에서 돌리게 한다. synthesize_speech 가 asyncio.run() 으로 edge-tts 를
    부르므로, async 엔드포인트(이벤트 루프 안)에서 부르면 항상 실패한다(전에는 그 실패가 Qwen 으로 조용히 대체됐다).
    """
    if not req.text or not req.text.strip():
        raise HTTPException(status_code=400, detail="합성할 텍스트가 없습니다.")

    slug = re.sub(r'[^a-zA-Z0-9가-힣_-]', '_', req.topic_slug or "scene")[:20]
    res = TTSService.synthesize_speech(
        text=req.text.strip(),
        voice_id=req.voice_id,
        scene_index=req.scene_index,
        topic_slug=slug,
        language=req.language or "korean"
    )
    if res.get("status") == "error":
        raise HTTPException(status_code=500, detail=res.get("message", "음성 합성 실패"))
    return res

@app.post("/api/tts/generate-all-scenes")
async def generate_all_scenes_tts(req: TTSBatchRequest):
    """전체 씬 일괄 고속 병렬 합성 + 마스터 오디오 병합 + 원클릭 ZIP 번들 생성"""
    if not req.scenes:
        raise HTTPException(status_code=400, detail="합성할 씬 목록이 없습니다.")

    try:
        loop = asyncio.get_event_loop()
        res = await loop.run_in_executor(
            None,
            TTSService.generate_all_scenes_audio_batch,
            req.scenes,
            req.topic or "custom_topic",
            req.voice_id
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"일괄 음성 합성 실패: {str(e)}")
    if res.get("status") == "error":   # 모든 씬 실패 — 이유를 화면까지 전달한다
        raise HTTPException(status_code=500, detail=res.get("message") or "일괄 음성 합성 실패")
    return res

@app.get("/api/audio/{filename:path}")
async def get_audio_file(filename: str):
    """오디오 스트리밍 서빙 (하위 폴더 포함 안전 검증)"""
    file_path = (AUDIO_DIR / filename).resolve()
    if not file_path.is_relative_to(AUDIO_DIR.resolve()) or not file_path.exists():
        raise HTTPException(status_code=404, detail="오디오 파일을 찾을 수 없습니다.")

    media_type = "audio/mpeg" if file_path.suffix.lower() == ".mp3" else "audio/wav"
    return FileResponse(file_path, media_type=media_type)

@app.get("/api/audio/zip/{filename}")
async def download_audio_zip(filename: str):
    """원클릭 일괄 다운로드 ZIP 번들 서빙 (Path Traversal 방어)"""
    safe_name = Path(filename).name
    file_path = (ZIP_DIR / safe_name).resolve()
    if not file_path.is_relative_to(ZIP_DIR.resolve()) or not file_path.exists():
        raise HTTPException(status_code=404, detail="요청한 ZIP 파일을 찾을 수 없습니다.")

    return FileResponse(
        file_path,
        filename=safe_name,
        media_type="application/zip"
    )

@app.get("/api/export/csv")
async def export_csv():
    index = load_index()
    if not index:
        raise HTTPException(status_code=404, detail="저장된 메타데이터가 없습니다.")

    full_data = []
    for item in index:
        v_id = item.get('id')
        detail_path = DATA_DIR / f"{v_id}_metadata.json"
        if detail_path.exists():
            try:
                with open(detail_path, "r", encoding="utf-8") as f:
                    d = json.load(f)
                    info = d.get("info", d)
                    full_data.append({
                        "ID": d.get("id"),
                        "제목": info.get("title"),
                        "채널": info.get("channel"),
                        "구독자수": info.get("channel_follower_count", 0),
                        "업로드일자": info.get("upload_date"),
                        "재생시간": info.get("duration_string", "00:00"),
                        "조회수": info.get("view_count"),
                        "좋아요수": info.get("like_count"),
                        "댓글수": info.get("comment_count"),
                        "AI리포트생성여부": "생성됨" if (DATA_DIR / f"{v_id}_리포트.txt").exists() else "미생성",
                        "영상URL": d.get("url"),
                        "분석일시": item.get("analyzed_at")
                    })
            except Exception:
                continue

    df = pd.DataFrame(full_data)
    csv_file = DATA_DIR / "youtube_metadata_export.csv"
    df.to_csv(csv_file, index=False, encoding="utf-8-sig")
    return FileResponse(
        csv_file,
        filename=f"youtube_metadata_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv",
        media_type="text/csv"
    )

@app.post("/api/open-folder")
async def open_data_folder():
    try:
        subprocess.run(["open", str(DATA_DIR)], check=True)
        return {"status": "success", "message": "Finder에서 data 폴더를 열었습니다."}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"폴더 열기 실패: {str(e)}")

# ==========================================
# Phase 1: 트렌드 스카우터 API
# ==========================================
class TrendAnalyzeRequest(BaseModel):
    category_id: str = "0"
    trends_payload: Optional[Dict[str, Any]] = None

@app.get("/api/trends/top20")
async def get_trends_top20(category_id: str = Query("0"), region_code: str = Query("KR")):
    """카테고리별 실시간 인기 급상승 영상 Top 20 조회"""
    try:
        data = trend_scout.fetch_top20_trends(category_id=category_id, region_code=region_code)
        return data
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"트렌드 조회 실패: {e}")

@app.post("/api/trends/analyze")
async def analyze_trends(req: TrendAnalyzeRequest):
    """실시간 급상승 Top 영상 기반 알고리즘 인사이트 리포트 생성"""
    try:
        loop = asyncio.get_event_loop()
        payload = req.trends_payload
        if not payload:
            payload = await loop.run_in_executor(
                None, lambda: trend_scout.fetch_top20_trends(category_id=req.category_id)
            )
        result = await loop.run_in_executor(None, trend_scout.analyze_trends_with_llm, payload)
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"트렌드 분석 실패: {e}")


# ==========================================
# Phase 1: 채널 빌더 & 레오의 채널 진단 API
# ==========================================
class ChannelGenRequest(BaseModel):
    topic: str
    lang: str = "ko"
    audio_lang: Optional[str] = None
    audience: Optional[str] = ""
    tone: Optional[str] = ""
    persona_type: Optional[str] = "character"
    concept: Optional[str] = ""
    category_id: Optional[int] = 27

class ChannelBrandingApplyRequest(BaseModel):
    description: Optional[str] = None
    keywords: Optional[List[str]] = None
    default_language: Optional[str] = "ko"

@app.get("/api/channel/check-handle")
async def check_handle(handle: str = Query(...)):
    """유튜브 실시간 핸들(@) 중복 확인"""
    available, msg = channel_builder.check_handle_availability(handle)
    return {"available": available, "message": msg, "handle": handle}

@app.post("/api/channel/generate")
async def generate_channel(req: ChannelGenRequest):
    """8대 채널 세팅 AI 기획 자동 생성 (명세서 8대 규격 준수)"""
    try:
        loop = asyncio.get_event_loop()
        plan = await loop.run_in_executor(None, lambda: channel_builder.generate_channel_setup(
            topic=req.topic,
            lang=req.lang or "ko",
            audience=req.audience or req.concept or "",
            tone=req.tone or "",
            persona_type=req.persona_type or "character",
            audio_lang=req.audio_lang or req.lang or "ko"
        ))
        return plan
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"채널 기획 실패: {e}")

@app.post("/api/channel/apply-branding")
async def apply_channel_branding(req: ChannelBrandingApplyRequest):
    """YouTube Data API channels.update 를 통한 채널 설명란 및 키워드 원클릭 자동 등록"""
    try:
        res = uploader.update_channel_branding(
            description=req.description,
            keywords=req.keywords,
            default_language=req.default_language or "ko"
        )
        return res
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"채널 브랜딩 등록 실패: {e}")

@app.get("/api/channel/my-status")
async def get_channel_diagnostics():
    """로그인된 내 채널 통계 및 에이전트 레오의 알고리즘 성장 진단"""
    try:
        diag = channel_builder.get_my_channel_diagnostics()
        return diag
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"채널 진단 실패: {e}")

@app.get("/api/channel/history")
async def get_channel_history():
    """저장된 채널 기획서 목록 조회"""
    return channel_builder.list_plans()

@app.get("/api/channel/plan/{plan_id}")
async def get_channel_plan(plan_id: str):
    """특정 채널 기획서 상세 조회"""
    plan = channel_builder.get_plan(plan_id)
    if not plan:
        raise HTTPException(status_code=404, detail="채널 기획서를 찾을 수 없습니다.")
    return plan


# ==========================================
# Phase 3: 원소스 멀티유즈(OSMU) 마케팅 엔진 API
# ==========================================
class MarketingGenRequest(BaseModel):
    topic: str
    context: Optional[str] = ""
    mode: Optional[str] = "all"  # all | threads | blog | newsletter
    tone: Optional[str] = "viral_hook"
    audience: Optional[str] = "크리에이터, 직장인, 마케터"
    platform: Optional[str] = "threads"
    thread_count: Optional[int] = 5
    blog_length: Optional[str] = "medium"  # 엔진에 길이 파라미터가 없어 현재 사용되지 않음
    blog_platform: Optional[str] = "general"  # naver | tistory | medium_velog | general
    campaign_type: Optional[str] = "educational"

def _run_marketing(mode: str, req: "MarketingGenRequest"):
    """마케팅 생성 본체 (블로킹 LLM 호출 — executor 에서 실행된다)"""
    if mode == "threads":
        return marketing.generate_threads_x(
            topic=req.topic,
            context=req.context or "",
            platform=req.platform or "threads",
            tone=req.tone or "viral_hook",
            count=req.thread_count or 5,
            audience=req.audience or "크리에이터, 직장인, 마케터"
        )
    if mode == "blog":
        return marketing.generate_seo_blog(
            topic=req.topic,
            context=req.context or "",
            platform_target=req.blog_platform or "general",
            tone=req.tone or "professional",
            audience=req.audience or "전문가 및 일반 독자"
        )
    if mode == "newsletter":
        return marketing.generate_newsletter(
            topic=req.topic,
            context=req.context or "",
            campaign_type=req.campaign_type or "educational",
            audience=req.audience or "구독자 및 충성 팬"
        )
    return marketing.generate_all_marketing(
        topic=req.topic,
        context=req.context or "",
        options={
            "thread_platform": req.platform or "threads",
            "thread_tone": req.tone or "viral_hook",
            "thread_count": req.thread_count or 5,
            "audience": req.audience or "크리에이터, 직장인, 마케터",
            "blog_platform": req.blog_platform or "general",
            "campaign_type": req.campaign_type or "video_launch",
        }
    )

@app.post("/api/marketing/generate")
async def generate_marketing_content(req: MarketingGenRequest):
    """멀티채널 마케팅(스레드, 블로그, 뉴스레터) 올인원 생성"""
    try:
        mode = req.mode or "all"
        loop = asyncio.get_event_loop()
        res = await loop.run_in_executor(None, _run_marketing, mode, req)
        entry_id = marketing.save_entry(req.topic, mode, res)
        return {"status": "success", "id": entry_id, "mode": mode, "result": res}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"마케팅 생성 실패: {e}")

@app.get("/api/marketing/history")
async def get_marketing_history():
    """마케팅 보관함 목록"""
    return marketing.list_marketing_history()

@app.get("/api/marketing/{entry_id}")
async def get_marketing_item(entry_id: str):
    """마케팅 포스트 상세 조회"""
    item = marketing.load_entry(entry_id)
    if not item:
        raise HTTPException(status_code=404, detail="마케팅 문서를 찾을 수 없습니다.")
    return item


# ==========================================
# Phase 4: 영상 자동 제작 (Producer) & 유튜브 업로더 API
# ==========================================
_producer_jobs: Dict[str, Dict[str, Any]] = {}

class ProducerBuildRequest(BaseModel):
    plan_id: str
    resolution: Optional[str] = "1080p"
    burn_subtitles: Optional[bool] = True
    subtitle_style: Optional[str] = "clean"
    fit_narration: Optional[bool] = True
    transition: Optional[str] = "fade"
    sfx_volume: Optional[float] = 0.35
    generate_images: Optional[bool] = True  # 미디어가 없는 씬을 Gemini 이미지로 먼저 채운다

def _run_build_worker(job_id: str, plan_dict: dict, options: dict):
    # 이미지 생성은 전체 진행률의 앞 40%, 합성이 뒤 60% 를 차지하도록 배분한다
    span = {"base": 0, "scale": 1.0}

    def on_progress(step, msg, pct):
        p = pct if pct is not None else 0
        _producer_jobs[job_id] = {
            "status": "processing",
            "step": step,
            "message": msg,
            "percent": int(span["base"] + p * span["scale"])
        }

    image_result = None
    try:
        if options.pop("generate_images", False):
            span["base"], span["scale"] = 0, 0.40
            try:
                image_result = producer.generate_images(plan_dict, progress=on_progress)
            except Exception as img_err:
                # 이미지가 없어도 플레이스홀더로 합성은 가능하므로 중단하지 않는다
                image_result = {"generated": [], "errors": [{"slot": "-", "error": str(img_err)[:200]}]}
        span["base"], span["scale"] = (40, 0.60) if image_result else (0, 1.0)

        res = producer.build_video(plan_dict, options=options, progress=on_progress)
        if image_result:
            res["images_generated"] = image_result.get("generated", [])
            res["image_errors"] = image_result.get("errors", [])
            for e in image_result.get("errors", []):
                res.setdefault("warnings", []).append(
                    f"이미지 생성 실패(슬롯 {e.get('slot')}): {str(e.get('error'))[:120]}"
                )
        _producer_jobs[job_id] = {
            "status": "completed",
            "percent": 100,
            "message": "영상 합성이 완료되었습니다.",
            "result": res
        }
    except Exception as e:
        _producer_jobs[job_id] = {
            "status": "failed",
            "percent": 0,
            "message": f"합성 실패: {str(e)}"
        }

class ScenePlanSaveRequest(BaseModel):
    batch: Dict[str, Any]
    scene_seconds: Optional[float] = 8.0


@app.post("/api/scenes/save")
async def save_scene_plan(req: ScenePlanSaveRequest):
    """씬 기획 결과를 영상 합성이 읽을 수 있는 기획서로 저장한다."""
    if not (req.batch or {}).get("scenes"):
        raise HTTPException(status_code=400, detail="저장할 씬이 없습니다. 먼저 씬 기획을 생성해주세요.")
    plan = scene_store.build_plan(req.batch, scene_seconds=req.scene_seconds or 8.0)
    plan_id = scene_store.save_plan(plan)
    return {
        "status": "success",
        "plan_id": plan_id,
        "scene_count": len(plan["structured_scenes"]),
        "audio_count": len(plan["audio_data"]["scenes_audio"]),
    }


@app.get("/api/scenes/list")
async def list_scene_plans():
    """저장된 씬 기획서 목록 (영상 합성 탭 선택용)."""
    return {"status": "success", "data": scene_store.list_plans()}


@app.get("/api/scenes/{plan_id}")
async def get_scene_plan(plan_id: str):
    plan = scene_store.load_plan(plan_id)
    if not plan:
        raise HTTPException(status_code=404, detail="씬 기획서를 찾을 수 없습니다.")
    return {"status": "success", "data": plan}


@app.delete("/api/scenes/{plan_id}")
async def remove_scene_plan(plan_id: str):
    if not scene_store.delete_plan(plan_id):
        raise HTTPException(status_code=404, detail="씬 기획서를 찾을 수 없습니다.")
    return {"status": "success", "message": "씬 기획서를 삭제했습니다."}


def _resolve_plan(plan_id: str):
    """씬 기획서 -> 채널 기획서 -> output 디렉토리 순으로 조회한다."""
    plan = scene_store.load_plan(plan_id)
    if plan:
        return plan
    plan = channel_builder.get_plan(plan_id)
    if plan:
        return plan
    plan_file = OUTPUT_DIR / f"{plan_id}.json"
    if plan_file.exists():
        with open(plan_file, "r", encoding="utf-8") as f:
            return json.load(f)
    return None


@app.post("/api/producer/build")
async def build_video_endpoint(req: ProducerBuildRequest, background_tasks: BackgroundTasks):
    """ffmpeg 기반 영상 합성 작업 시작 (BackgroundTasks)"""
    plan = _resolve_plan(req.plan_id)
    if not plan:
        raise HTTPException(status_code=404, detail="합성할 기획서(plan_id)를 찾을 수 없습니다.")
    if not plan.get("structured_scenes"):
        raise HTTPException(
            status_code=400,
            detail="이 기획서에는 씬 데이터가 없습니다. 3단계에서 씬을 기획한 뒤 [영상 합성용으로 저장]을 눌러주세요."
        )

    job_id = f"job_{int(time.time() * 1000)}"
    _producer_jobs[job_id] = {
        "status": "queued",
        "percent": 0,
        "message": "영상 합성 대기 중..."
    }

    options = {
        "resolution": req.resolution or "1080p",
        "burn_subtitles": req.burn_subtitles,
        "subtitle_style": req.subtitle_style or "clean",
        "fit_narration": req.fit_narration,
        "transition": req.transition or "fade",
        "sfx_volume": req.sfx_volume or 0.35,
        "generate_images": bool(req.generate_images)
    }

    background_tasks.add_task(_run_build_worker, job_id, plan, options)
    return {"status": "success", "job_id": job_id}

class ProducerImagesRequest(BaseModel):
    plan_id: str
    slots: Optional[List[str]] = None


@app.post("/api/producer/images")
async def generate_plan_images(req: ProducerImagesRequest):
    """저장된 기획서의 씬 이미지를 Gemini 로 생성한다 (합성과 별개로 단독 실행)."""
    plan = _resolve_plan(req.plan_id)
    if not plan:
        raise HTTPException(status_code=404, detail="기획서를 찾을 수 없습니다.")
    if not plan.get("structured_scenes"):
        raise HTTPException(status_code=400, detail="이 기획서에는 씬 데이터가 없습니다.")
    try:
        loop = asyncio.get_event_loop()
        res = await loop.run_in_executor(
            None, lambda: producer.generate_images(plan, slots=req.slots)
        )
        return {"status": "success", **res}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"이미지 생성 실패: {e}")


@app.get("/api/producer/status/{job_id}")
async def get_producer_status(job_id: str):
    """영상 합성 진행 상태 조회"""
    job = _producer_jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="작업 ID를 찾을 수 없습니다.")
    return job

# ==========================================
# 쇼츠(9:16) 파이프라인 API — 작업계획서_쇼츠_자동화_Shorts_Reels.md S-2
# 모든 경로의 ID 는 shorts_engine._safe_id 로 검증한다. 이미지 생성(Gemini 과금)은 confirm=true 일 때만.
# ==========================================
_shorts_building: set = set()   # 빌드 중인 shorts_id (중복 빌드 방지)
_shorts_build_started: Dict[str, float] = {}   # shorts_id → 이번 빌드를 시작한 시각(빌드마다 다른 표)
# 이 시간이 지나도 '빌드 중'이면 작업이 멈춘 것으로 보고 새 빌드를 허락한다.
# (2026-12-06 Sun Bin 편: 음성 합성에서 멈춘 빌드가 서버를 다시 켤 때까지 그 편을 막았다)
SHORTS_BUILD_STALE_S = float(os.getenv("SHORTS_BUILD_STALE_S", str(2 * 60 * 60)))


class ShortsJobCreateRequest(BaseModel):
    plan_id: str
    platforms: Optional[List[str]] = None   # 기본 ["youtube_shorts"]
    voice_id: Optional[str] = None          # 기본 edge_injoon
    language: Optional[str] = None          # korean | english — 없으면 목소리에서 정한다(기본 korean)


class ShortsStoryboardRequest(BaseModel):
    hook_text: Optional[str] = None
    scenes: Optional[List[Dict[str, Any]]] = None   # [{scene_num, narration?, seconds?, motion?}]
    end_tag: Optional[Dict[str, Any]] = None        # {text?, subtext?, seconds?}


class ShortsBuildRequest(BaseModel):
    confirm: Optional[bool] = False     # 이미지 생성 과금 승인
    renderer: Optional[str] = None      # remotion | ffmpeg (기본 SHORTS_RENDERER)
    voice_id: Optional[str] = None
    confirm_lint: Optional[bool] = False  # 린트 위험 점수 4.0 이상(fail)이어도 빌드 진행 (결정 ⑦: 경고+확인)


def _shorts_job_or_404(shorts_id: str) -> dict:
    try:
        sid = shorts_engine._safe_id(shorts_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    job = shorts_engine.load_job(sid)
    if not job:
        raise HTTPException(status_code=404, detail="쇼츠 잡을 찾을 수 없습니다.")
    return job


def _shorts_build_is_stale(shorts_id: str, now: Optional[float] = None) -> bool:
    started = _shorts_build_started.get(shorts_id)
    return started is not None and ((now or time.time()) - started) > SHORTS_BUILD_STALE_S


def _run_shorts_build_worker(shorts_id: str, options: dict, token: Optional[float] = None):
    _shorts_building.add(shorts_id)
    try:
        job = shorts_engine.load_job(shorts_id)
        if job:
            shorts_engine.build_job(job, options=options)
    except Exception as e:
        job = shorts_engine.load_job(shorts_id)
        if job:
            job["status"] = "failed"
            job["error"] = f"빌드 실패: {str(e)[:300]}"
            shorts_engine.save_job(job)
    finally:
        # 멈췄다고 보고 새 빌드를 허락한 뒤에 옛 빌드가 늦게 끝나면, 새 빌드의 표시를 지우지 않는다
        if token is None or _shorts_build_started.get(shorts_id) == token:
            _shorts_building.discard(shorts_id)
            _shorts_build_started.pop(shorts_id, None)


@app.get("/api/shorts/usage")
async def get_shorts_usage():
    """오늘 이미지 사용량·상한·편당 상한·렌더러."""
    u = shorts_engine.usage_summary()
    u.update({"remotion_available": shorts_engine.remotion_available(), "default_renderer": shorts_engine.default_renderer(),
              "gemini_key_set": bool(producer.gemini_key())})
    return u


@app.get("/api/shorts/plans")
async def list_shorts_plans():
    """쇼츠로 만들 수 있는 9:16 씬 기획서만."""
    return {"status": "success", "data": [p for p in scene_store.list_plans() if (p.get("aspect_ratio") or "16:9") == "9:16"]}


@app.post("/api/shorts/jobs")
async def create_shorts_job(req: ShortsJobCreateRequest):
    """9:16 씬 기획서 → 쇼츠 잡(job.json). 합계 60초 초과 시 마지막 씬부터 줄이고 warnings 에 남긴다."""
    try:
        job = shorts_engine.build_job_from_plan(req.plan_id, platforms=req.platforms, voice_id=req.voice_id,
                                                language=req.language)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"쇼츠 잡 생성 실패: {e}")
    return {"status": "success", "shorts_id": job["shorts_id"], "data": job, "estimate": shorts_engine.estimate_images(job)}


@app.get("/api/shorts/jobs")
async def list_shorts_jobs():
    jobs = shorts_engine.list_jobs()
    for j in jobs:
        j["building"] = j.get("shorts_id") in _shorts_building
    return {"status": "success", "data": jobs}


@app.get("/api/shorts/jobs/{shorts_id}")
async def get_shorts_job(shorts_id: str):
    job = _shorts_job_or_404(shorts_id)
    return {"status": "success", "data": job, "building": job["shorts_id"] in _shorts_building}


@app.put("/api/shorts/jobs/{shorts_id}/storyboard")
async def update_shorts_storyboard(shorts_id: str, req: ShortsStoryboardRequest):
    """스토리보드 카드 편집(훅·씬 나레이션/길이/모션·엔드 태그). 빌드 중에는 거부."""
    job = _shorts_job_or_404(shorts_id)
    if job["shorts_id"] in _shorts_building:
        raise HTTPException(status_code=409, detail="빌드 중인 잡은 편집할 수 없습니다.")
    try:
        job = shorts_engine.update_storyboard(job, hook_text=req.hook_text, scenes=req.scenes, end_tag=req.end_tag)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"스토리보드 수정 실패: {e}")
    return {"status": "success", "data": job}


@app.get("/api/shorts/jobs/{shorts_id}/lint")
async def lint_shorts_job(shorts_id: str):
    """U-1 렌더 전 린트(비용 0)를 다시 돌려 저장하고 돌려준다. 지적 P0/P1/P2 + 슬라이드쇼 위험 점수."""
    job = _shorts_job_or_404(shorts_id)
    lint = shorts_engine.refresh_lint(job)
    if job["shorts_id"] not in _shorts_building:
        shorts_engine.save_job(job)
    return {"status": "success", "lint": lint}


class ShortsPublishRequest(BaseModel):
    channel_id: Optional[str] = None     # 없으면 SHORTS_YOUTUBE_CHANNEL_ID — 루나 채널은 거부
    title: Optional[str] = None
    description: Optional[str] = None
    publish_at: Optional[str] = None     # 예약(비공개 + publishAt)
    playlist_id: Optional[str] = None


class ShortsPrivacyRequest(BaseModel):
    privacy: str                         # private | unlisted | public


@app.post("/api/shorts/jobs/{shorts_id}/publish/youtube")
async def publish_shorts_youtube(shorts_id: str, req: ShortsPublishRequest):
    """P-5 S-3: 쇼츠를 유튜브에 비공개로 올린다(AI 합성 표시·아동용 아님). 발행 잠금·채널 가드·중복 업로드는 409."""
    job = _shorts_job_or_404(shorts_id)
    if job["shorts_id"] in _shorts_building:
        raise HTTPException(status_code=409, detail="빌드 중인 잡은 발행할 수 없습니다.")
    try:
        job = shorts_publish.publish_youtube(job, channel_id=req.channel_id, title=req.title, description=req.description,
                                             publish_at=req.publish_at, playlist_id=req.playlist_id)
    except shorts_publish.PublishRefused as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"유튜브 업로드 실패: {e}")
    return {"status": "success", "data": job}


@app.post("/api/shorts/jobs/{shorts_id}/publish/youtube/privacy")
async def set_shorts_youtube_privacy(shorts_id: str, req: ShortsPrivacyRequest):
    """업로드한 쇼츠의 공개 범위를 바꾼다(사람이 확인한 뒤 public)."""
    job = _shorts_job_or_404(shorts_id)
    try:
        job = shorts_publish.set_youtube_privacy(job, req.privacy)
    except shorts_publish.PublishRefused as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"공개 범위 변경 실패: {e}")
    return {"status": "success", "data": job}


class ShortsReviewOverrideRequest(BaseModel):
    reason: str


@app.post("/api/shorts/jobs/{shorts_id}/review")
async def review_shorts_job(shorts_id: str):
    """U-4 렌더 후 리뷰를 다시 돌린다(비용 0): 확인 시트 3장(씬·이음새·폰 폭) + 지적. P0 면 needs_review."""
    job = _shorts_job_or_404(shorts_id)
    if job["shorts_id"] in _shorts_building:
        raise HTTPException(status_code=409, detail="빌드 중인 잡은 리뷰할 수 없습니다.")
    if not (job.get("render") or {}).get("file"):
        raise HTTPException(status_code=400, detail="렌더 결과가 없습니다.")
    job = shorts_engine.run_review(job)
    return {"status": "success", "data": job, "review": job.get("review")}


@app.post("/api/shorts/jobs/{shorts_id}/review/override")
async def override_shorts_review(shorts_id: str, req: ShortsReviewOverrideRequest):
    """렌더 후 리뷰 P0 를 알고도 진행 — 사유를 기록하고 qc_passed 로 돌린다."""
    job = _shorts_job_or_404(shorts_id)
    try:
        job = shorts_engine.override_review(job, req.reason)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"status": "success", "data": job}


@app.get("/api/shorts/jobs/{shorts_id}/estimate")
async def estimate_shorts_images(shorts_id: str):
    """빌드 전 예상 이미지 장수·비용·오늘 사용량 (과금 확인 모달용)."""
    job = _shorts_job_or_404(shorts_id)
    return {"status": "success", "estimate": shorts_engine.estimate_images(job)}


@app.post("/api/shorts/jobs/{shorts_id}/build")
async def build_shorts_job(shorts_id: str, req: ShortsBuildRequest, background_tasks: BackgroundTasks):
    """빌드 시작(BackgroundTasks). 이미지가 필요한데 confirm 이 없으면 시작하지 않고 estimate 만 돌려준다(과금 가드).
    진행률: 이미지 0~40% / 음성 40~60% / 렌더 60~97% / QC ~100% — GET /api/shorts/jobs/{id} 의 data.progress."""
    job = _shorts_job_or_404(shorts_id)
    sid = job["shorts_id"]
    if sid in _shorts_building:
        if not _shorts_build_is_stale(sid):
            raise HTTPException(status_code=409, detail="이미 빌드 중입니다.")
        print(f"[shorts] {sid}: 빌드가 {SHORTS_BUILD_STALE_S / 3600:.1f}시간 넘게 끝나지 않아 멈춘 것으로 보고 다시 빌드합니다",
              file=sys.stderr, flush=True)
        _shorts_building.discard(sid)
    lint = shorts_engine.refresh_lint(job)
    shorts_engine.save_job(job)
    if lint.get("needs_confirm") and not req.confirm_lint:
        return {"status": "lint_confirm_required", "shorts_id": sid, "lint": lint,
                "message": f"슬라이드쇼 위험 점수 {lint['risk']['score']} (fail). 그래도 빌드하려면 confirm_lint=true 로 다시 요청하세요."}
    est = shorts_engine.estimate_images(job)
    if est["needed"] > 0:
        if not est["allowed"]:
            raise HTTPException(status_code=429 if "상한" in est["reason"] else 400, detail=est["reason"])
        if not req.confirm and est.get("backend") != "comfyui":   # 로컬 ComfyUI 는 비용 0 — 과금 확인이 필요 없다
            return {"status": "confirm_required", "shorts_id": sid, "estimate": est,
                    "message": f"Gemini 이미지 {est['needed']}장 (≈ ${est['usd']}) 생성을 승인하려면 confirm=true 로 다시 요청하세요."}
    options = {"confirm": bool(req.confirm), "renderer": req.renderer, "voice_id": req.voice_id}
    job["status"] = "assets"
    job["progress"] = {"stage": "queued", "message": "빌드 대기 중...", "percent": 0, "at": time.time()}
    job.pop("error", None)
    shorts_engine.save_job(job)
    token = time.time()
    _shorts_building.add(sid)
    _shorts_build_started[sid] = token
    background_tasks.add_task(_run_shorts_build_worker, sid, options, token)
    return {"status": "started", "shorts_id": sid, "estimate": est}


@app.delete("/api/shorts/jobs/{shorts_id}")
async def delete_shorts_job(shorts_id: str):
    job = _shorts_job_or_404(shorts_id)
    if job["shorts_id"] in _shorts_building:
        raise HTTPException(status_code=409, detail="빌드 중인 잡은 삭제할 수 없습니다.")
    shorts_engine.delete_job(job["shorts_id"])
    return {"status": "success", "message": "쇼츠 잡을 삭제했습니다."}


@app.get("/api/youtube/status")
async def get_youtube_status():
    """유튜브 OAuth 인증 및 연동 채널 상태 조회"""
    return uploader.status()

@app.get("/api/youtube/auth/login")
async def youtube_auth_login(background_tasks: BackgroundTasks, force: bool = False):
    """
    유튜브 OAuth 브라우저 인증을 시작합니다.
    uploader.authorize()가 로컬 서버를 열어 브라우저 로그인을 처리하므로
    백그라운드 스레드에서 실행하고 즉시 안내 메시지를 반환합니다.
    """
    st = uploader.status()
    if not st.get("libs"):
        raise HTTPException(
            status_code=503,
            detail="구글 API 패키지가 없습니다. 터미널에서 'pip install google-api-python-client google-auth-oauthlib'를 실행해주세요."
        )
    if not st.get("client_secret"):
        raise HTTPException(
            status_code=503,
            detail="data/youtube/client_secret.json 파일이 없습니다. Google Cloud Console에서 OAuth 클라이언트(데스크톱 앱) JSON을 받아 저장해주세요."
        )
    # force=true 이면 이미 연결돼 있어도 새 채널을 추가로 연결한다
    if st.get("authorized") and not force:
        ch = st.get("channel") or {}
        return JSONResponse({
            "status": "already_authorized",
            "message": f"이미 '{ch.get('title', '알 수 없음')}' 채널이 연결되어 있습니다.",
            "channel": ch,
            "channels": st.get("channels", [])
        })
    # 브라우저 팝업 OAuth — 별도 스레드에서 블로킹 실행
    import concurrent.futures
    loop = asyncio.get_event_loop()
    try:
        result = await loop.run_in_executor(None, uploader.authorize)
        ch = result.get("channel") or {}
        return JSONResponse({
            "status": "success",
            "message": f"'{ch.get('title', '알 수 없음')}' 채널이 연결되었습니다.",
            "channel": ch,
            "channels": result.get("channels", [])
        })
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"유튜브 인증 실패: {e}")

@app.post("/api/youtube/auth/disconnect")
async def youtube_auth_disconnect(channel_id: Optional[str] = None):
    """channel_id를 주면 해당 채널만, 생략하면 모든 채널의 연결을 해제합니다."""
    res = uploader.disconnect(channel_id)
    if channel_id:
        msg = "선택한 채널의 연결이 해제되었습니다."
    else:
        msg = "모든 유튜브 채널 연결이 해제되었습니다."
    return {"status": "success", "message": msg, "channels": res.get("channels", [])}


@app.get("/api/youtube/channels")
async def list_youtube_channels():
    """연결된 모든 유튜브 채널 목록과 현재 활성 채널을 반환합니다."""
    return {
        "status": "success",
        "active_channel_id": uploader.get_active_channel_id(),
        "channels": uploader.list_channels()
    }


@app.post("/api/youtube/channels/select")
async def select_youtube_channel(channel_id: str):
    """업로드·브랜딩에 사용할 활성 채널을 전환합니다."""
    try:
        uploader.set_active_channel(channel_id)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {
        "status": "success",
        "active_channel_id": channel_id,
        "channels": uploader.list_channels()
    }


class YoutubeUploadRequest(BaseModel):
    video_file: str
    title: str
    description: Optional[str] = ""
    tags: Optional[List[str]] = []
    category_id: Optional[str] = "28"
    privacy_status: Optional[str] = "unlisted"
    thumbnail_file: Optional[str] = None
    pinned_comment: Optional[str] = None
    publish_at: Optional[str] = None
    playlist_id: Optional[str] = None
    channel_id: Optional[str] = None

@app.post("/api/youtube/upload")
async def upload_youtube_video(req: YoutubeUploadRequest):
    """YouTube Data API v3 원클릭 영상, 썸네일, 고정댓글, 재생목록 업로드"""
    st = uploader.status(req.channel_id)
    if not st.get("authorized"):
        raise HTTPException(status_code=401, detail="YouTube OAuth 계정 인증이 필요합니다.")

    try:
        res = uploader.upload_video(
            video_path=req.video_file,
            title=req.title,
            description=req.description or "",
            tags=req.tags or [],
            category_id=req.category_id or "28",
            privacy=req.privacy_status or "unlisted",
            publish_at=req.publish_at,
            thumbnail_path=req.thumbnail_file,
            pinned_comment=req.pinned_comment,
            channel_id=req.channel_id,
            playlist_id=req.playlist_id
        )
        return {"status": "success", "channel": st.get("channel"), "result": res}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"유튜브 업로드 실패: {e}")


# ==========================================
# Phase 6: 에이전트 루나(Agent Luna) AI 음악 자동화 API
# ==========================================
class LunaTrackGenerateRequest(BaseModel):
    genre: str = "lofi"
    mood: str = "dawn"
    custom_topic: Optional[str] = ""
    duration_seconds: Optional[int] = None   # 비우면 luna_engine.LUNA_SONG_SECONDS (기본 300초)
    leo_brief: Optional[dict] = None
    vocal_mode: Optional[str] = "auto"
    master_audio: Optional[bool] = True          # 베가 자동 마스터링 (기본 켜짐)
    mastering_prompt: Optional[str] = ""         # 베가에게 전달할 마스터링 지시 (선택)

class LunaMasterRequest(BaseModel):
    track_id: str
    prompt: Optional[str] = ""                   # 예: "저음을 더 단단하게, 스트리밍용 -14 LUFS"
    use_llm: Optional[bool] = True               # False 면 장르 프리셋만 적용

class VegaPreferenceFeedbackRequest(BaseModel):
    track_id: str
    event: Optional[str] = "preference"
    choice: str                                  # "raw" | "master"

class LunaRenderVideoRequest(BaseModel):
    track_id: str
    quality: Optional[str] = "1080p"

class LunaUploadRequest(BaseModel):
    track_id: str
    privacy_status: Optional[str] = "public"
    publish_at: Optional[str] = None
    playlist_id: Optional[str] = None
    pinned_comment: Optional[str] = None
    with_shorts: Optional[bool] = False          # 하이라이트 숏폼 연계 업로드 (기본 꺼짐, 업로드 할당량 2배)

class LunaCommentRetryRequest(BaseModel):
    max_age_days: Optional[float] = 7            # 최근 N일 안에 올린 트랙만 (오래된 영상에 한꺼번에 달리지 않도록)
    dry_run: Optional[bool] = False

class LunaShortsExtractRequest(BaseModel):
    track_id: str
    duration: Optional[int] = 45                 # 15~59초
    start_override: Optional[float] = None       # 수동 시작 초 (None 이면 에너지 분석)

class LunaShortsRenderRequest(BaseModel):
    track_id: str

class LunaShortsUploadRequest(BaseModel):
    track_id: str
    privacy_status: Optional[str] = "public"
    publish_at: Optional[str] = None
    playlist_id: Optional[str] = None

class LunaBgaPlanRequest(BaseModel):
    track_id: str

class LunaBgaGenerateRequest(BaseModel):
    track_id: str
    confirm: Optional[bool] = False       # True 가 아니면 400
    dry_run: Optional[bool] = False

class LunaBgaRenderRequest(BaseModel):
    track_id: str
    with_waveform: Optional[bool] = False
    upscale: Optional[bool] = True
    renderer: Optional[str] = None

class LunaBgaRenderRemotionRequest(BaseModel):
    track_id: str

class CreatePlaylistRequest(BaseModel):
    title: str
    description: Optional[str] = ""
    privacy_status: Optional[str] = "public"

class AddPlaylistItemRequest(BaseModel):
    playlist_id: str
    video_id: str

class BatchAssignPlaylistsRequest(BaseModel):
    assignments: List[dict]  # [{"video_id": "...", "playlist_id": "...", "track_id": "..."}]

@app.get("/api/luna/presets")
async def get_luna_presets():
    """루나 장르 및 무드 프리셋 목록"""
    return {
        "genres": luna_engine.ACTIVE_GENRE_PRESETS,  # 보관 장르는 새 곡 선택지에서 뺀다
        "moods": luna_engine.MOOD_PRESETS
    }

@app.get("/api/trends/music-for-luna")
async def get_music_trends_for_luna(region: str = "KR", refresh: bool = False, cached_only: bool = False):
    """
    [레오 1단계] 유튜브 실시간 음악 차트를 분석하여 루나 맞춤형 '음악 기획 브리프 3선'을 반환합니다.
    - cached_only=1: 저장된 마지막 결과만 돌려준다 (API 호출 없음). 없으면 status="empty", analysis=null.
    - refresh=1: TTL 과 무관하게 새로 수집한다 (YouTube API + Gemini 호출 → 비용 발생).
    - 둘 다 아니면 TTL(LEO_MUSIC_BRIEF_TTL_HOURS, 기본 6시간) 안의 캐시를 재사용하고, 지났을 때만 새로 수집한다.
    """
    try:
        if cached_only:
            cached = trend_scout.load_cached_music_briefs(region_code=region)
            if cached:
                return cached
            return {
                "status": "empty", "cached": False, "region_code": region, "analysis": None,
                "message": "저장된 브리프가 없습니다. [실시간 음악 트렌드 스카우팅 실행] 버튼으로 수집하세요.",
            }
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None, lambda: trend_scout.analyze_music_trends_for_luna(region_code=region, force_refresh=refresh)
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"음악 트렌드 분석 실패: {e}")

@app.post("/api/luna/generate")
async def generate_luna_track(req: LunaTrackGenerateRequest):
    """
    [루나 3단계 & 레오 4단계]
    레오의 트렌드 브리프와 장르 독립 스펙을 결합하여
    음원 콘셉트 기획, 가사 생성(필요시), Lyria 4 완곡 음원(실패 시 3.x), Imagen 앨범아트, 레오의 고정댓글 메타데이터까지 자동 생성
    """
    try:
        luna_engine.ensure_allowed_genre(req.genre)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # Lyria 작곡·마스터링·커버까지 수 분이 걸리는 동기 작업 — 이벤트 루프를 막지 않도록 스레드에서 실행
    def _run():
        concept = luna_engine.generate_music_concept(
            genre=req.genre,
            mood=req.mood,
            custom_topic=req.custom_topic or "",
            leo_brief=req.leo_brief,
            vocal_mode=req.vocal_mode or "auto",
            duration_seconds=req.duration_seconds or luna_engine.LUNA_SONG_SECONDS,
        )
        track_id = f"luna_{int(time.time())}"
        concept["track_id"] = track_id
        concept["created_at"] = time.time()
        if req.leo_brief:
            concept["leo_brief"] = req.leo_brief
        # 결정 기록 (정책 추천·선택 확률 → data/luna_music/decisions.jsonl, meta.json 에 decision_id)
        luna_engine.attach_track_decision(concept, req.leo_brief, genre=req.genre or "lofi", mood=req.mood)

        # 음원 생성 (Lyria 4 → 3.x → 오토 신스)
        track_with_audio = luna_engine.generate_luna_audio(
            concept,
            duration_seconds=req.duration_seconds or luna_engine.LUNA_SONG_SECONDS,
            master_audio=(req.master_audio if req.master_audio is not None else True),
            mastering_prompt=req.mastering_prompt or "",
        )

        # 앨범 커버 생성 (나노바나나)
        full_track = luna_engine.generate_luna_cover(track_with_audio)

        # 레오의 4단계 알고리즘 메타데이터 생성 (고정댓글 포함) 및 저장
        meta = luna_engine.build_luna_metadata(full_track)
        full_track["metadata"] = meta
        luna_engine.save_track(full_track)

        # [BGA 무결성 보장] 곡 생성 즉시 장르 1:1 시그니처 BGA 영상 자동 렌더링
        try:
            full_track = luna_engine.render_luna_video(full_track, quality="1080p")
        except Exception as vid_err:
            print(f"[LunaEngine] 곡 생성 시 BGA 비디오 자동 렌더링 지연: {vid_err}")

        return full_track

    try:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, _run)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"루나 트랙 생성 실패: {e}")

@app.get("/api/vega/status")
async def vega_status():
    """사운드 엔지니어 베가 가용성, 엔진 버전, 장르별 마스터링 프리셋 요약"""
    report = vega_engine.availability_report()
    report["auto_master_enabled"] = luna_engine._vega_auto_master_enabled()
    report["presets"] = vega_engine.describe_presets()
    return report

@app.post("/api/vega/feedback")
async def post_vega_feedback(req: VegaPreferenceFeedbackRequest):
    """[7.4] 베가 A/B 청취 선호도 피드백 수집 (choice: 'raw' | 'master')"""
    if req.choice not in ("raw", "master"):
        raise HTTPException(status_code=400, detail="choice 는 'raw' 또는 'master' 이어야 합니다.")
    track = luna_engine.load_track(req.track_id)
    if not track:
        raise HTTPException(status_code=404, detail="해당 트랙을 찾을 수 없습니다.")
    event = vega_feedback.build_feedback_event("preference", track, choice=req.choice)
    return vega_feedback.record_feedback(event)

@app.get("/api/vega/feedback/suggest")
async def get_vega_feedback_suggest(genre: str):
    """[7.4] 해당 장르의 최근 피드백 중앙값 기반 프리셋 보정 제안 (자동 적용 없음)"""
    if not genre:
        raise HTTPException(status_code=400, detail="genre 파라미터가 필요합니다.")
    return vega_feedback.suggest_preset_adjustment(genre)

@app.get("/api/vega/feedback")
async def get_vega_feedback(genre: Optional[str] = None, limit: Optional[int] = 200):
    """[7.4] 저장된 베가 피드백 이벤트 목록 조회 (최근순)"""
    return vega_feedback.load_feedback(genre=genre, limit=limit or 200)

@app.post("/api/luna/master")
async def master_luna_track(req: LunaMasterRequest):
    """
    [베가] 기존 루나 트랙을 (재)마스터링한다.
    원본(audio_raw.*)은 보존되며, 매 호출마다 원본에서 다시 처리하므로 여러 번 눌러도 열화가 누적되지 않는다.
    """
    track = luna_engine.load_track(req.track_id)
    if not track:
        raise HTTPException(status_code=404, detail="해당 트랙을 찾을 수 없습니다.")
    if not vega_engine.is_available():
        raise HTTPException(status_code=503, detail="베가 의존성이 설치되지 않았습니다: " + vega_engine.availability_report()["install_hint"])
    try:
        updated = vega_engine.master_track(
            track, prompt=req.prompt or "", use_llm=(req.use_llm if req.use_llm is not None else True),
            luna_dir=luna_engine.LUNA_DIR,
            genre_spec=luna_engine.GENRE_SPECS.get(vega_engine.resolve_genre_key(track.get("genre"))),
        )
        # 마스터 결과가 바뀌었으므로 이전 렌더 영상은 더 이상 최신이 아니다 → 재렌더 유도
        if updated.get("mastering", {}).get("status") == "done" and updated.get("video_url"):
            updated["video_stale"] = True
        luna_engine.save_track(updated)
        # 7.4 피드백 자동 기록 (재마스터) — 마스터링이 실제로 완료된 경우만
        try:
            if updated.get("mastering", {}).get("status") == "done":
                fb_ev = vega_feedback.build_feedback_event(
                    "remaster", updated, prompt=req.prompt or "", use_llm=(req.use_llm if req.use_llm is not None else True)
                )
                vega_feedback.record_feedback(fb_ev)
        except Exception as fb_err:
            print(f"[Vega Feedback] 재마스터 피드백 기록 건너뜀: {fb_err}")
        return updated
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"베가 마스터링 실패: {e}")

@app.post("/api/luna/render")
async def render_luna_music_video(req: LunaRenderVideoRequest):
    """앨범 커버 + 완곡 음원 기반 ffmpeg 켄번즈 감성 비디오 렌더링"""
    try:
        track = luna_engine.load_track(req.track_id)
        if not track:
            raise HTTPException(status_code=404, detail="해당 트랙을 찾을 수 없습니다.")
        rendered = luna_engine.render_luna_video(track, quality=req.quality or "1080p")
        # 7.4 피드백 자동 기록 (렌더 = 마스터 채택 신호)
        try:
            fb_ev = vega_feedback.build_feedback_event("render", rendered)
            vega_feedback.record_feedback(fb_ev)
        except Exception as fb_err:
            print(f"[Vega Feedback] 렌더 피드백 기록 건너뜀: {fb_err}")
        return rendered
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"루나 영상 렌더링 실패: {e}")

@app.post("/api/luna/upload")
async def upload_luna_music_video(req: LunaUploadRequest):
    """루나 유튜브 채널로 감성 음악 영상 원클릭/예약 업로드 & 재생목록 자동 배정"""
    try:
        res = luna_engine.upload_luna_to_youtube(
            req.track_id,
            privacy_status=req.privacy_status or "public",
            publish_at=req.publish_at,
            playlist_id=req.playlist_id,
            pinned_comment=req.pinned_comment,
            with_shorts=bool(req.with_shorts),
        )
        return res
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"루나 유튜브 업로드 실패: {e}")

@app.post("/api/luna/comments/retry")
async def retry_luna_pending_comments(req: LunaCommentRetryRequest):
    """예약 업로드라 등록하지 못한 롱폼·숏폼 댓글을 공개된 영상에 다시 등록 (고정은 Studio 에서 수동)"""
    try:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None, lambda: luna_engine.retry_pending_comments(max_age_days=req.max_age_days or 7, dry_run=bool(req.dry_run))
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"댓글 재등록 실패: {e}")

@app.post("/api/luna/shorts/extract")
async def extract_luna_shorts_highlight(req: LunaShortsExtractRequest):
    """완곡(베가 마스터본)에서 하이라이트 구간을 자동/수동으로 잘라 숏폼용 음원을 만든다 (ffmpeg 전용)"""
    track = luna_engine.load_track(req.track_id)
    if not track:
        raise HTTPException(status_code=404, detail="해당 트랙을 찾을 수 없습니다.")
    try:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None, lambda: luna_engine.extract_audio_highlight(track, duration=req.duration or 45, start_override=req.start_override)
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"하이라이트 추출 실패: {e}")

@app.post("/api/luna/shorts/render")
async def render_luna_shorts_video(req: LunaShortsRenderRequest):
    """하이라이트 음원 + 앨범 커버로 1080x1920 세로 숏폼 영상 렌더링"""
    track = luna_engine.load_track(req.track_id)
    if not track:
        raise HTTPException(status_code=404, detail="해당 트랙을 찾을 수 없습니다.")
    try:
        return luna_engine.render_luna_shorts_video(track)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"숏폼 렌더링 실패: {e}")

@app.post("/api/luna/shorts/upload")
async def upload_luna_shorts(req: LunaShortsUploadRequest):
    """하이라이트 숏폼 영상만 단독으로 유튜브에 업로드"""
    track = luna_engine.load_track(req.track_id)
    if not track:
        raise HTTPException(status_code=404, detail="해당 트랙을 찾을 수 없습니다.")
    try:
        return luna_engine.upload_luna_shorts_standalone(
            track_id=req.track_id,
            privacy_status=req.privacy_status or "public",
            publish_at=req.publish_at,
            playlist_id=req.playlist_id,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"숏폼 업로드 실패: {e}")

@app.post("/api/luna/bga/plan")
async def plan_luna_bga(req: LunaBgaPlanRequest):
    track = luna_engine.load_track(req.track_id)
    if not track:
        raise HTTPException(status_code=404, detail="해당 트랙을 찾을 수 없습니다.")
    try:
        shots = choonsik_bga.plan_bga_shots(track)
        return {
            "shots": shots,
            "estimate": choonsik_bga.estimate_bga_cost(len(shots)),
            "usage": {
                "today": choonsik_bga.get_today_usage(),
                "cap": choonsik_bga.daily_cap(),
            },
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"BGA 샷 기획 실패: {e}")

@app.post("/api/luna/bga/generate")
async def generate_luna_bga(req: LunaBgaGenerateRequest):
    if not req.confirm:
        raise HTTPException(status_code=400, detail="confirm=true 가 필요합니다 (Veo 과금)")
    track = luna_engine.load_track(req.track_id)
    if not track:
        raise HTTPException(status_code=404, detail="해당 트랙을 찾을 수 없습니다.")
    try:
        loop = asyncio.get_event_loop()
        updated = await loop.run_in_executor(None, lambda: choonsik_bga.generate_bga_clips(track, dry_run=bool(req.dry_run)))
        return updated
    except RuntimeError as e:
        if "상한" in str(e):
            raise HTTPException(status_code=429, detail=str(e))
        raise HTTPException(status_code=500, detail=f"BGA 생성 실패: {e}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"BGA 생성 실패: {e}")

@app.post("/api/luna/bga/render")
async def render_luna_bga(req: LunaBgaRenderRequest):
    if req.renderer is not None and req.renderer.strip().lower() not in ("ffmpeg", "remotion"):
        raise HTTPException(status_code=400, detail="지원하지 않는 렌더러입니다. ffmpeg 또는 remotion 을 지정하세요.")
    track = luna_engine.load_track(req.track_id)
    if not track:
        raise HTTPException(status_code=404, detail="해당 트랙을 찾을 수 없습니다.")
    try:
        loop = asyncio.get_event_loop()
        updated = await loop.run_in_executor(None, lambda: choonsik_bga.render_bga(
            track,
            renderer=req.renderer,
            with_waveform=bool(req.with_waveform),
            upscale=True if req.upscale is None else bool(req.upscale),
        ))
        return updated
    except RuntimeError as e:
        if "2개 미만" in str(e):
            raise HTTPException(status_code=400, detail=str(e))
        raise HTTPException(status_code=500, detail=f"BGA 렌더 실패: {e}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"BGA 렌더 실패: {e}")

@app.get("/api/luna/bga/usage")
async def get_luna_bga_usage():
    try:
        return {
            "today": choonsik_bga.get_today_usage(),
            "cap": choonsik_bga.daily_cap(),
            "rate_source": "secondary",
            "estimate_per_track": choonsik_bga.estimate_bga_cost(),
            "remotion_available": choonsik_bga.remotion_available(),
            "default_renderer": choonsik_bga.default_renderer(),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"BGA 사용량 조회 실패: {e}")

@app.post("/api/luna/bga/render-remotion")
async def render_luna_bga_remotion(req: LunaBgaRenderRemotionRequest):
    track = luna_engine.load_track(req.track_id)
    if not track:
        raise HTTPException(status_code=404, detail="해당 트랙을 찾을 수 없습니다.")
    try:
        loop = asyncio.get_event_loop()
        updated = await loop.run_in_executor(None, lambda: choonsik_bga.render_bga_remotion(track))
        return updated
    except RuntimeError as e:
        msg = str(e)
        if "미설치" in msg:
            raise HTTPException(status_code=503, detail=msg)
        if "loop_unit" in msg:
            raise HTTPException(status_code=400, detail=msg)
        raise HTTPException(status_code=500, detail=f"Remotion 렌더 실패: {msg}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Remotion 렌더 실패: {e}")


@app.get("/api/luna/history")
async def get_luna_history():
    """생성된 루나 음악 및 비디오 히스토리 목록"""
    return luna_engine.list_tracks()

@app.get("/api/youtube/playlists")
async def get_youtube_playlists(channel_id: Optional[str] = None):
    """현재 채널의 유튜브 재생목록(Playlist) 목록 조회"""
    try:
        return uploader.list_playlists(channel_id=channel_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"재생목록 조회 실패: {e}")

@app.post("/api/youtube/playlists")
async def create_youtube_playlist(req: CreatePlaylistRequest):
    """새 유튜브 재생목록 생성"""
    try:
        res = uploader.create_playlist(title=req.title, description=req.description, privacy=req.privacy_status)
        return {"status": "success", "playlist": res}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"재생목록 생성 실패: {e}")

@app.post("/api/youtube/playlists/add-item")
async def add_item_to_playlist(req: AddPlaylistItemRequest):
    """특정 동영상을 재생목록에 추가"""
    try:
        res = uploader.add_video_to_playlist(playlist_id=req.playlist_id, video_id=req.video_id)
        return res
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"재생목록 영상 추가 실패: {e}")

@app.get("/api/luna/playlist-recommendation")
async def get_playlist_recommendation(track_id: str):
    """특정 트랙에 대한 AI(Gemini) 기반 최적 플레이리스트 추천"""
    track = luna_engine.load_track(track_id)
    if not track:
        raise HTTPException(status_code=404, detail="트랙을 찾을 수 없습니다.")
    playlists = uploader.list_playlists()
    rec = luna_engine.recommend_playlist_for_track(track, playlists)
    return {
        "track_id": track_id,
        "track_title": track.get("title"),
        "genre": track.get("genre"),
        "mood": track.get("mood"),
        "recommendation": rec,
        "playlists": playlists
    }

@app.get("/api/luna/unassigned-playlist-tracks")
async def get_unassigned_playlist_tracks():
    """
    유튜브에 업로드되어 있으나 어떤 재생목록에도 포함되지 않은 트랙 목록 조회 및
    각 트랙에 대한 AI 추천 재생목록 자동 분석 반환
    """
    try:
        playlists = uploader.list_playlists()
        # 모든 플레이리스트에 담긴 비디오 ID 수집
        all_playlist_vids = set()
        for pl in playlists:
            vids = uploader.get_playlist_items(pl["id"])
            all_playlist_vids.update(vids)

        tracks = luna_engine.list_tracks()
        unassigned = []
        for t in tracks:
            vid = t.get("uploaded_video_id")
            if vid and vid not in all_playlist_vids:
                # AI 추천 플레이리스트 계산
                rec = luna_engine.recommend_playlist_for_track(t, playlists)
                unassigned.append({
                    "track_id": t.get("track_id"),
                    "title": t.get("title"),
                    "genre": t.get("genre"),
                    "mood": t.get("mood"),
                    "cover_url": t.get("cover_url"),
                    "video_id": vid,
                    "youtube_url": t.get("uploaded_url") or f"https://youtu.be/{vid}",
                    "ai_recommendation": rec
                })

        return {
            "unassigned_count": len(unassigned),
            "unassigned_tracks": unassigned,
            "playlists": playlists
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"미배정 트랙 조회 실패: {e}")

@app.post("/api/luna/batch-assign-playlists")
async def batch_assign_playlists(req: BatchAssignPlaylistsRequest):
    """미배정 곡들을 지정된 재생목록에 일괄 추가"""
    results = []
    errors = []
    for item in req.assignments:
        vid = item.get("video_id")
        pid = item.get("playlist_id")
        tid = item.get("track_id")
        if not vid or not pid:
            continue
        try:
            r = uploader.add_video_to_playlist(playlist_id=pid, video_id=vid)
            results.append({"video_id": vid, "playlist_id": pid, "status": r.get("status")})
            # 트랙 메타데이터에도 playlist_id 저장
            if tid:
                t = luna_engine.load_track(tid)
                if t:
                    t["playlist_id"] = pid
                    t["playlist_added"] = True
                    luna_engine.save_track(t)
        except Exception as err:
            errors.append({"video_id": vid, "playlist_id": pid, "error": str(err)})

    return {
        "status": "completed",
        "total": len(req.assignments),
        "success_count": len(results),
        "failed_count": len(errors),
        "results": results,
        "errors": errors
    }


# ==========================================
# Phase 7: API 키 및 환경설정 통합 관리 API
# ==========================================
class EnvSettingsUpdateRequest(BaseModel):
    gemini_api_key: Optional[str] = None

@app.get("/api/settings/env")
async def get_env_settings():
    """Gemini API 키, YouTube 인증, ffmpeg 등 시스템 통합 환경설정 상태 조회"""
    k = producer.gemini_key()
    has_key = bool(k)
    masked_key = (k[:8] + "..." + k[-4:]) if has_key and len(k) > 12 else ("등록됨" if has_key else "")
    
    yt_status = uploader.status()
    # 실제 인증에 사용되는 파일(data/youtube/client_secret.json)을 기준으로 판단한다
    has_client_secret = os.path.exists(uploader.CLIENT_SECRET)
    ffmpeg_ok = bool(shutil.which("ffmpeg"))

    return {
        "gemini_api_key_configured": has_key,
        "gemini_api_key_masked": masked_key,
        "has_client_secret": has_client_secret,
        "youtube_authorized": yt_status.get("authorized", False),
        "youtube_channel": yt_status.get("channel"),
        "youtube_channels": yt_status.get("channels", []),
        "youtube_active_channel_id": yt_status.get("active_channel_id"),
        "ffmpeg_installed": ffmpeg_ok,
        "llm_preference": llm_client.get_preference()
    }

@app.post("/api/settings/env")
async def update_env_settings(req: EnvSettingsUpdateRequest):
    """Gemini API 키를 .env 파일 및 settings.json, 시스템 메모리에 안전하게 동기화 저장"""
    try:
        if req.gemini_api_key is not None:
            producer.set_gemini_key(req.gemini_api_key.strip())
        return {"status": "success", "message": "API 키가 .env 파일과 시스템 설정에 성공적으로 저장되었습니다."}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"설정 저장 실패: {e}")

@app.post("/api/settings/import-luna-keys")
async def import_luna_keys():
    """기존 루나 프로젝트(음악생성에이전트루나)에서 키와 인증 파일을 자동으로 동기화"""
    try:
        luna_dir = "/Users/leeseungjun/coding/음악생성에이전트루나"
        imported = []
        
        # 1. .env 복사
        luna_env = os.path.join(luna_dir, ".env")
        if os.path.exists(luna_env):
            shutil.copy2(luna_env, os.path.join(BASE_DIR, ".env"))
            imported.append(".env (Gemini API 키)")
            k = producer.gemini_key()
            if k:
                os.environ["GEMINI_API_KEY"] = k

        # 2. client_secret.json 복사
        luna_secret = os.path.join(luna_dir, "client_secret.json")
        if os.path.exists(luna_secret):
            shutil.copy2(luna_secret, os.path.join(BASE_DIR, "client_secret.json"))
            imported.append("client_secret.json (유튜브 OAuth 클라이언트)")

        return {"status": "success", "imported": imported}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"루나 키 연동 실패: {e}")


# ==========================================
# Phase 8: Meta Threads API 연동 & 자동 발행
# ==========================================
class ThreadsSettingsRequest(BaseModel):
    access_token: Optional[str] = None
    user_id: Optional[str] = None
    app_id: Optional[str] = None
    app_secret: Optional[str] = None

class ThreadsPublishRequest(BaseModel):
    posts: List[str]
    delay_seconds: Optional[float] = 2.0

class EngagementTargetRequest(BaseModel):
    platform: str
    post_id: str
    account_id: str
    post_url: Optional[str] = ""
    profile_url: Optional[str] = ""
    label: Optional[str] = ""

class EngagementRunRequest(BaseModel):
    targets: List[EngagementTargetRequest]
    actions: Optional[List[str]] = None
    dry_run: bool = True
    use_web_fallback: bool = False
    confirm_live: bool = False
    exclude_existing_relationships: bool = True
    actor_account_id: Optional[str] = ""

@app.get("/api/threads/status")
async def get_threads_status():
    """Threads 연동 상태 및 계정 정보 확인"""
    return threads_client.get_status()

@app.post("/api/threads/settings")
async def update_threads_settings(req: ThreadsSettingsRequest):
    """Threads 액세스 토큰 또는 App 자격증명 저장"""
    updates = {}
    if req.access_token is not None:
        updates["access_token"] = req.access_token.strip()
    if req.user_id is not None:
        updates["user_id"] = req.user_id.strip()
    if req.app_id is not None:
        updates["app_id"] = req.app_id.strip()
    if req.app_secret is not None:
        updates["app_secret"] = req.app_secret.strip()

    threads_client.save_config(updates)
    return threads_client.get_status()

@app.get("/api/threads/auth/login")
async def threads_oauth_login():
    """Threads OAuth 웹 로그인 창으로 리다이렉트"""
    try:
        url = threads_client.get_oauth_authorization_url()
        return RedirectResponse(url=url)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"OAuth 로그인 URL 생성 실패: {e}")

@app.get("/api/threads/auth/callback")
async def threads_oauth_callback(code: str = Query(...)):
    """Threads OAuth 콜백 수신 및 60일 장기 토큰 저장"""
    try:
        threads_client.handle_oauth_callback(code)
        return RedirectResponse(url="/?threads_connected=1")
    except Exception as e:
        return PlainTextResponse(f"Threads 계정 연동 실패: {e}", status_code=400)

@app.post("/api/threads/publish")
async def publish_threads_series(req: ThreadsPublishRequest):
    """생성된 스레드 5개 타래를 Threads 실제 피드에 순차 연쇄 발행"""
    try:
        res = threads_client.publish_thread_sequence(req.posts, delay_seconds=req.delay_seconds or 2.0)
        return res
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Threads 발행 실패: {e}")

@app.post("/api/threads/auth/disconnect")
async def disconnect_threads():
    """Threads 계정 연동 해제"""
    return threads_client.disconnect()


# ==========================================
# X (Twitter) OAuth 2.0 PKCE 인증 및 계정 관리 API
# ==========================================
_x_oauth_states: Dict[str, Dict[str, Any]] = {}


class XSettingsRequest(BaseModel):
    access_token: Optional[str] = None
    user_id: Optional[str] = None
    client_id: Optional[str] = None
    client_secret: Optional[str] = None


@app.get("/api/x/status")
async def get_x_status():
    """X 계정 연동 상태, 스코프 및 만료 정보 조회"""
    return x_client.get_status()


@app.post("/api/x/settings")
@app.post("/api/x/auth/token")
async def update_x_settings(req: XSettingsRequest):
    """X 액세스 토큰 또는 Client ID/Secret 저장"""
    updates = {}
    if req.access_token is not None:
        updates["access_token"] = req.access_token.strip()
    if req.user_id is not None:
        updates["user_id"] = req.user_id.strip()
    if req.client_id is not None:
        updates["client_id"] = req.client_id.strip()
    if req.client_secret is not None:
        updates["client_secret"] = req.client_secret.strip()

    x_client.save_config(updates)
    return x_client.get_status()


@app.get("/api/x/auth/login")
async def x_oauth_login(redirect_uri: Optional[str] = None):
    """X OAuth 2.0 PKCE 인증 창으로 리다이렉트"""
    try:
        data = x_client.get_oauth_authorization_url(redirect_uri=redirect_uri)
        # state와 code_verifier 캐싱 (최대 10분)
        state = data["state"]
        _x_oauth_states[state] = {
            "code_verifier": data["code_verifier"],
            "created_at": time.time(),
        }
        # 오래된 state 정리
        now = time.time()
        for s in list(_x_oauth_states.keys()):
            if now - _x_oauth_states[s]["created_at"] > 600:
                _x_oauth_states.pop(s, None)

        return RedirectResponse(url=data["url"])
    except x_client.XClientError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"X OAuth 로그인 URL 생성 실패: {e}")


@app.get("/api/x/auth/callback")
async def x_oauth_callback(
    code: str = Query(...),
    state: str = Query(...),
    redirect_uri: Optional[str] = None,
):
    """X OAuth 2.0 콜백 수신 및 PKCE 검증 후 토큰 발급"""
    try:
        saved_info = _x_oauth_states.pop(state, None)
        verifier = saved_info.get("code_verifier", "") if saved_info else ""
        if not verifier:
            return PlainTextResponse("X OAuth 상태 검증 실패: 유효하지 않거나 만료된 state입니다.", status_code=400)

        res = x_client.handle_oauth_callback(code=code, code_verifier=verifier, redirect_uri=redirect_uri)
        return RedirectResponse(url="/?x_connected=1")
    except x_client.XClientError as e:
        return PlainTextResponse(f"X 계정 연동 실패 ({e.code}): {e}", status_code=e.status_code)
    except Exception as e:
        return PlainTextResponse(f"X 계정 연동 실패: {e}", status_code=400)


@app.post("/api/x/auth/refresh")
async def refresh_x_token():
    """X 액세스 토큰 수동 갱신"""
    try:
        res = x_client.refresh_access_token()
        return res
    except x_client.XClientError as e:
        raise HTTPException(status_code=e.status_code, detail=f"[{e.code}] {e}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"토큰 갱신 실패: {e}")


@app.post("/api/x/auth/disconnect")
async def disconnect_x():
    """X 계정 연동 해제"""
    return x_client.disconnect()


@app.get("/api/social/accounts")
async def get_social_accounts():
    """공통 저장소에 등록된 Threads / X 계정 목록 및 상태 조회"""
    try:
        st = social_store.SocialStore()
        accounts = st.list_accounts()
        return {
            "status": "success",
            "accounts": accounts,
            "threads_status": threads_client.get_status(),
            "x_status": x_client.get_status(),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"계정 목록 조회 실패: {e}")


# ==========================================
# Phase 3: 콘텐츠 생성·검토 및 편집 가능 초안(Draft) API
# ==========================================
class DraftFromMarketingRequest(BaseModel):
    marketing_data: Dict[str, Any]
    actor_account_id: str
    dry_run: bool = True


class ManualDraftRequest(BaseModel):
    platform: str
    posts: Optional[List[str]] = None
    items: Optional[List[Dict[str, Any]]] = None
    actor_account_id: str = "default"
    dry_run: bool = True
    topic: str = ""


class UpdateDraftItemRequest(BaseModel):
    content: str


class GenerateReplyRequest(BaseModel):
    platform: str
    original_post: Optional[str] = None
    comment_text: Optional[str] = None
    author_name: Optional[str] = None
    post_context: Optional[str] = None
    tone: str = "friendly"
    audience: Optional[str] = None


@app.post("/api/social/drafts/from-marketing")
async def create_draft_from_marketing_api(req: DraftFromMarketingRequest):
    """marketing.generate_threads_x() 생성 결과를 통합 초안으로 변환 저장"""
    try:
        res = content_service.create_draft_from_marketing(
            marketing_data=req.marketing_data,
            actor_account_id=req.actor_account_id,
            dry_run=req.dry_run,
        )
        return {"status": "success", "draft": res}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"초안 생성 실패: {e}")


@app.post("/api/social/drafts/manual")
async def create_manual_draft_api(req: ManualDraftRequest):
    """사용자 직접 입력 단일/타래 초안 생성"""
    try:
        post_list = req.posts or []
        if not post_list and req.items:
            post_list = [it.get("content", "") if isinstance(it, dict) else str(it) for it in req.items]
        if not post_list:
            raise ValueError("게시글 내용(posts 또는 items)을 1개 이상 입력해주세요.")

        res = content_service.create_manual_draft(
            platform=req.platform,
            posts=post_list,
            actor_account_id=req.actor_account_id,
            dry_run=req.dry_run,
            topic=req.topic,
        )
        job_id = res.get("job_id", "") if isinstance(res, dict) else ""
        return {"status": "success", "draft": res, "job_id": job_id}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"수동 초안 생성 실패: {e}")


@app.put("/api/social/drafts/{job_id}/items/{item_index}")
async def update_draft_item_api(job_id: str, item_index: int, req: UpdateDraftItemRequest):
    """초안 항목 내용 편집"""
    try:
        res = content_service.update_draft_item(
            job_id=job_id,
            item_index=item_index,
            new_content=req.content,
        )
        return {"status": "success", "draft": res}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except social_store.InvalidStateTransitionError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"초안 항목 수정 실패: {e}")


@app.post("/api/social/reply/generate")
async def generate_reply_api(req: GenerateReplyRequest):
    """원문, 맥락, 선택 톤 기반 AI 댓글·답글 초안 생성"""
    try:
        orig = req.original_post or req.comment_text or ""
        if not orig.strip():
            raise ValueError("원문 또는 댓글 내용(original_post / comment_text)을 입력해주세요.")

        context = req.post_context
        if req.author_name and not context:
            context = f"작성자: {req.author_name}"

        res = content_service.generate_reply_draft(
            platform=req.platform,
            original_post=orig,
            post_context=context,
            tone=req.tone,
            audience=req.audience,
        )
        reply_str = res.get("reply", "") if isinstance(res, dict) else str(res)
        return {
            "status": "success",
            "reply": res,
            "reply_draft": reply_str,
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"답글 생성 실패: {e}")


@app.post("/api/social/drafts/{job_id}/convert-to-publish")
async def convert_draft_to_publish_api(job_id: str, approve: bool = True):
    """초안을 승인 및 손실 없는 발행 요청 페이로드로 변환"""
    try:
        payload = content_service.convert_draft_to_publish_request(job_id=job_id, approve=approve)
        return {"status": "success", "publish_request": payload}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"발행 요청 변환 실패: {e}")


# ==========================================
# Phase 4: Threads/X 게시물 통합 발행 API
class PublishJobRequest(BaseModel):
    dry_run: Optional[bool] = None
    worker_id: Optional[str] = "manual_api_worker"
    # 초안(draft)을 승인 단계 없이 바로 발행하려면 호출자가 명시적으로 True 를 보내야 한다.
    # 기본 True 로 두면 API 호출 한 번으로 승인 가드를 우회하게 되므로 기본값은 False.
    auto_approve: Optional[bool] = None


class ScheduleJobRequest(BaseModel):
    scheduled_at: int


@app.post("/api/social/publish/{job_id}")
async def execute_publish_job_api(
    job_id: str,
    req: Optional[PublishJobRequest] = None,
    dry_run: Optional[bool] = None,
    auto_approve: bool = False,
):
    """승인된 게시물/타래 발행 실행 (드라이런 또는 라이브).
    draft 상태 작업은 기본적으로 409 를 돌려준다. 화면에서 사용자가 직접 누른 경우에만 auto_approve=true 를 보내
    승인 → 실행을 한 번에 처리한다 (서버 기본값은 False — 승인 가드 유지)."""
    try:
        st = social_store.SocialStore()
        job = st.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="존재하지 않는 작업 ID입니다.")

        # req 와 query param 병합
        req_dry_run = req.dry_run if (req and req.dry_run is not None) else None
        effective_dry_run = dry_run if dry_run is not None else req_dry_run
        effective_worker_id = (req.worker_id if req and req.worker_id else "manual_api_worker")
        req_auto_approve = req.auto_approve if (req and req.auto_approve is not None) else auto_approve

        # draft 상태이고 호출자가 auto_approve 를 명시한 경우에만 승인 상태로 전이
        if job.get("status") == "draft":
            if not req_auto_approve:
                raise HTTPException(
                    status_code=409,
                    detail="초안(draft) 상태입니다. 먼저 승인하거나, 직접 확인한 경우 auto_approve=true 를 함께 보내세요.",
                )
            st.transition_job_status(job_id, "approved")

        service = publish_service.PublishService(store=st)
        res = service.execute_publish_job(
            job_id=job_id,
            worker_id=effective_worker_id,
            dry_run=effective_dry_run,
        )
        return res
    except HTTPException:
        raise
    except social_store.InvalidStateTransitionError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"발행 실행 실패: {e}")


@app.post("/api/social/jobs/{job_id}/schedule")
async def schedule_job_api(job_id: str, req: ScheduleJobRequest):
    """작업 예약 실행 시각 설정"""
    try:
        st = social_store.SocialStore()
        job = st.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="존재하지 않는 작업 ID입니다.")
        if job["approved_at"] <= 0:
            raise HTTPException(status_code=400, detail="승인되지 않은 작업은 예약할 수 없습니다.")
        updated = st.transition_job_status(job_id, "scheduled", scheduled_at=req.scheduled_at)
        return {"status": "success", "job": updated}
    except social_store.InvalidStateTransitionError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"작업 예약 실패: {e}")


@app.post("/api/social/jobs/{job_id}/cancel")
async def cancel_job_api(job_id: str):
    """예약 또는 대기 중인 작업 취소"""
    try:
        scheduler = scheduler_service.get_scheduler()
        cancelled = scheduler.cancel_job(job_id)
        return {"status": "success", "job": cancelled}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"작업 취소 실패: {e}")


@app.post("/api/social/jobs/{job_id}/retry")
async def retry_job_api(job_id: str, run_immediately: bool = True):
    """실패한 작업 수동 재시도"""
    try:
        scheduler = scheduler_service.get_scheduler()
        retried = scheduler.retry_job_manually(job_id, run_immediately=run_immediately)
        return {"status": "success", "job": retried}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"작업 재시도 실패: {e}")


@app.get("/api/social/scheduler/status")
async def get_scheduler_status_api():
    """로컬 예약 실행기 상태 및 실행 통계 조회"""
    scheduler = scheduler_service.get_scheduler()
    return {"status": "success", "scheduler": scheduler.get_status()}


@app.post("/api/social/scheduler/tick")
async def trigger_scheduler_tick_api():
    """로컬 예약 실행기 1회 즉시 실행 (관리자/테스트용)"""
    scheduler = scheduler_service.get_scheduler()
    result = scheduler.run_once()
    return {"status": "success", "result": result}


@app.on_event("startup")
async def startup_scheduler():
    scheduler = scheduler_service.get_scheduler()
    scheduler.start(interval_seconds=5.0)
    try:
        global_scheduler.start()
    except Exception as e:
        print(f"[app] 자율 오퍼레이터 스케줄러 시작 실패: {e}")


@app.on_event("shutdown")
async def shutdown_scheduler():
    scheduler = scheduler_service.get_scheduler()
    scheduler.stop(timeout=2.0)
    try:
        global_scheduler.shutdown()
    except Exception as e:
        print(f"[app] 자율 오퍼레이터 스케줄러 종료 경고: {e}")


# ==========================================
# Phase 5: 댓글·답글 자동화 API
# ==========================================
class CreateReplyDraftsRequest(BaseModel):
    platform: str
    comments: List[Dict[str, Any]]
    actor_account_id: str
    tone: str = "friendly"
    post_context: Optional[str] = None
    dry_run: bool = True


class BatchRepliesRequest(BaseModel):
    job_ids: List[str]
    worker_id: Optional[str] = "manual_reply_worker"
    dry_run: Optional[bool] = None


@app.get("/api/social/comments/{platform}")
async def get_social_comments_api(platform: str, post_id: Optional[str] = None):
    """내 계정에 연계된 최근 전체 댓글/답글 목록 조회 (post_id 지정 시 해당 글만 조회)"""
    try:
        service = reply_service.ReplyService()
        if post_id and post_id.strip() and post_id.strip().lower() != "all":
            res = service.fetch_post_replies(platform=platform, post_id=post_id.strip())
        else:
            res = service.fetch_account_replies(platform=platform)
        return res
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"댓글 조회 실패: {e}")


@app.get("/api/social/comments/{platform}/{post_id}")
async def get_post_comments_api(platform: str, post_id: str):
    """대상 게시물의 최근 댓글/답글 목록 조회 (권한 검증 포함)"""
    try:
        service = reply_service.ReplyService()
        if not post_id or post_id.strip().lower() == "all":
            res = service.fetch_account_replies(platform=platform)
        else:
            res = service.fetch_post_replies(platform=platform, post_id=post_id)
        return res
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"댓글 조회 실패: {e}")


@app.post("/api/social/replies/drafts-from-comments")
async def create_reply_drafts_api(req: CreateReplyDraftsRequest):
    """댓글 목록 기반 AI 답글 초안 생성"""
    try:
        service = reply_service.ReplyService()
        res = service.create_reply_drafts_from_comments(
            platform=req.platform,
            comments=req.comments,
            actor_account_id=req.actor_account_id,
            tone=req.tone,
            post_context=req.post_context,
            dry_run=req.dry_run,
        )
        return {"status": "success", "drafts": res}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"답글 초안 생성 실패: {e}")


@app.post("/api/social/replies/batch-preview")
async def preview_batch_replies_api(req: BatchRepliesRequest):
    """배치 답글 실행 전 승인 상태 및 대상 미리보기"""
    try:
        service = reply_service.ReplyService()
        res = service.preview_batch_replies(job_ids=req.job_ids)
        return {"status": "success", "preview": res}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"미리보기 실패: {e}")


@app.post("/api/social/replies/batch-execute")
async def execute_batch_replies_api(req: BatchRepliesRequest):
    """승인된 배치 답글 실행"""
    try:
        service = reply_service.ReplyService()
        res = service.execute_batch_replies(
            job_ids=req.job_ids,
            worker_id=req.worker_id or "manual_reply_worker",
            dry_run=req.dry_run,
        )
        return {"status": "success", "result": res}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"배치 답글 실행 실패: {e}")


class SingleReplyPublishRequest(BaseModel):
    platform: str
    target_comment_id: str
    reply_text: str
    dry_run: Optional[bool] = False
    actor_account_id: Optional[str] = ""


class BatchReplyItem(BaseModel):
    comment_id: str
    reply_text: str


class DirectBatchPublishRequest(BaseModel):
    platform: str
    items: List[BatchReplyItem]
    dry_run: Optional[bool] = False


@app.post("/api/social/replies/publish-single")
async def publish_single_reply_api(req: SingleReplyPublishRequest):
    """단일 댓글에 대해 즉시 답글을 발행"""
    try:
        service = reply_service.ReplyService()
        res = service.publish_single_reply(
            platform=req.platform,
            target_comment_id=req.target_comment_id,
            reply_text=req.reply_text,
            dry_run=bool(req.dry_run),
            actor_account_id=req.actor_account_id or "",
        )
        return {"status": "success", "result": res}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"답글 발행 실패: {e}")


@app.post("/api/social/replies/batch-publish")
async def publish_batch_replies_api(req: DirectBatchPublishRequest):
    """선택된 여러 답글을 즉시 일괄 발행"""
    try:
        service = reply_service.ReplyService()
        results = []
        for item in req.items:
            try:
                res = service.publish_single_reply(
                    platform=req.platform,
                    target_comment_id=item.comment_id,
                    reply_text=item.reply_text,
                    dry_run=bool(req.dry_run),
                )
                results.append(res)
            except Exception as e:
                results.append({
                    "status": "error",
                    "target_comment_id": item.comment_id,
                    "error": str(e),
                })
        return {"status": "success", "results": results}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"배치 답글 발행 실패: {e}")






# ==========================================
# Threads/X 스하리(팔로우·좋아요·리포스트) 자동화
# ==========================================
@app.get("/api/engagement/capabilities")
@app.get("/api/social/capabilities")
async def get_engagement_capabilities():
    return {
        "status": "success",
        "default_mode": "dry_run",
        "platforms": {
            "threads": {
                "publish": ["single", "thread"],
                "reply": ["single"],
                "engagement": {"api": ["repost"], "web_fallback": ["follow", "like", "repost"]},
            },
            "x": {
                "publish": ["single", "thread"],
                "reply": ["single"],
                "engagement": {"api": ["follow", "like", "repost"], "web_fallback": ["follow", "like", "repost"]},
            },
        },
        "limits": {
            "targets_per_request": 10,
            "daily_total": 30,
            "daily_follow": 10,
            "daily_like": 25,
            "daily_repost": 10,
        },
    }


@app.post("/api/engagement/run")
@app.post("/api/social/engagement/run")
async def run_engagement_automation(req: EngagementRunRequest):
    """대상 목록을 드라이런으로 검토하거나 명시적 승인 후 스하리를 실행한다."""
    if not req.dry_run and not req.confirm_live:
        raise HTTPException(status_code=400, detail="실제 실행에는 confirm_live=true가 필요합니다.")
    targets = [
        engagement_automation.EngagementTarget(
            platform=t.platform.strip().lower(),
            post_id=t.post_id.strip(),
            account_id=t.account_id.strip(),
            post_url=(t.post_url or "").strip(),
            profile_url=(t.profile_url or "").strip(),
            label=(t.label or "").strip(),
        )
        for t in req.targets
    ]

    skipped_results: List[Dict[str, Any]] = []
    actor = (req.actor_account_id or "").strip()
    if req.exclude_existing_relationships and targets:
        from services.social_relationship_service import SocialRelationshipService
        rel_service = SocialRelationshipService()
        plat = targets[0].platform if targets else "threads"
        if not actor:
            actor = rel_service.resolve_actor_identities(platform=plat, actor_account_id="")["primary_actor"]

        valid_targets = []
        for t in targets:
            eval_res = rel_service.evaluate_target(
                platform=t.platform,
                actor_account_id=actor,
                target_username=t.account_id if not t.account_id.isdigit() else (t.label or ""),
                target_user_id=t.account_id if t.account_id.isdigit() else "",
                target_post_id=t.post_id,
            )
            if eval_res.excluded:
                skipped_results.append({
                    "target": {"account_id": t.account_id, "post_id": t.post_id, "label": t.label},
                    "status": "skipped_existing_relationship",
                    "reason": eval_res.reason or "engaged_before",
                    "detail": f"기존 관계 계정으로 감지되어 실행 직전 자동 제외됨 ({eval_res.reason})",
                })
                continue
            valid_targets.append(t)
        targets = valid_targets

        if not targets:
            return {
                "status": "success",
                "message": "모든 대상이 기존 관계(팔로워/상호작용자)로 확인되어 안전하게 건너뛰었습니다.",
                "processed": 0,
                "skipped": len(skipped_results),
                "skipped_details": skipped_results,
                "summary": {"total_targets": len(req.targets), "executed": 0, "skipped": len(skipped_results)},
            }

    try:
        loop = asyncio.get_event_loop()
        service = engagement_automation.get_service()
        res = await loop.run_in_executor(
            None,
            lambda: service.execute(
                targets=targets,
                actions=req.actions,
                dry_run=req.dry_run,
                use_web_fallback=req.use_web_fallback,
                actor_account_id=actor,
            ),
        )
        if skipped_results:
            res["skipped_existing_relationships"] = skipped_results
            res["skipped_count"] = res.get("skipped_count", 0) + len(skipped_results)
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"참여 자동화 실패: {exc}")


@app.get("/api/engagement/history")
async def get_engagement_history(limit: int = Query(100, ge=1, le=500)):
    return {"status": "success", "data": engagement_automation.EngagementStore().history(limit)}


@app.get("/api/engagement/discover")
async def discover_engagement_targets_api(
    platform: str = Query("threads"),
    topic: str = Query("스하리"),
    limit: int = Query(10, ge=1, le=50),
    exclude_existing_relationships: bool = Query(True),
    actor_account_id: Optional[str] = Query(None),
    allow_demo_seeds: bool = Query(False),
    search_type: str = Query("RECENT"),
):
    """현재 스레드/X에서 활동 중인 불특정 다수의 활성 타겟 자동 발굴 (공식 키워드 검색 및 품질 점수 평가)"""
    try:
        from services.engagement_discovery import EngagementDiscoveryService
        service = EngagementDiscoveryService()
        result = service.discover_targets(
            platform=platform,
            topic=topic,
            limit=limit,
            exclude_existing_relationships=exclude_existing_relationships,
            actor_account_id=actor_account_id or "",
            allow_demo_seeds=allow_demo_seeds,
            search_type=search_type,
        )
        return {
            "status": "success",
            "platform": result["platform"],
            "topic": result["topic"],
            "count": result["count"],
            "targets": result["targets"],
            "summary": result["summary"],
            "api_status": result.get("api_status", "success"),
            "error_message": result.get("error_message"),
            "is_real_search": result.get("is_real_search", True),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"타겟 발굴 실패: {e}")


class AutoEngagementRunRequest(BaseModel):
    platform: str = "threads"
    topic: Optional[str] = "스하리"
    targets: Optional[List[Dict[str, Any]]] = None
    actions: List[str] = ["reply", "repost"]
    dry_run: bool = True
    confirm_live: bool = False
    use_web_fallback: bool = False
    limit: int = 10
    exclude_existing_relationships: bool = True
    actor_account_id: Optional[str] = ""
    campaign_id: Optional[str] = None


@app.post("/api/engagement/auto-run")
async def auto_run_engagement_api(req: AutoEngagementRunRequest):
    """불특정 다수 타겟을 자동 발굴하여 안전 지연과 함께 일괄 스하리 실행 (실행 직전 재검증 포함)"""
    if not req.dry_run and not req.confirm_live:
        raise HTTPException(status_code=400, detail="실제 실행에는 confirm_live=true 승인이 필요합니다.")

    try:
        from services.engagement_discovery import EngagementDiscoveryService
        from services.social_relationship_service import SocialRelationshipService

        disc_service = EngagementDiscoveryService()
        rel_service = SocialRelationshipService()

        plat = req.platform.strip().lower()
        actor = (req.actor_account_id or "").strip()
        resolved_actor = rel_service.resolve_actor_identities(platform=plat, actor_account_id=actor)
        effective_actor = resolved_actor["primary_actor"]

        target_dicts = req.targets
        if not target_dicts:
            disc_res = disc_service.discover_targets(
                platform=plat,
                topic=req.topic or "스하리",
                limit=req.limit,
                exclude_existing_relationships=req.exclude_existing_relationships,
                actor_account_id=effective_actor,
            )
            target_dicts = disc_res.get("targets", [])

        if not target_dicts:
            return {
                "status": "success",
                "message": "발굴된 타겟이 없습니다.",
                "processed": 0,
                "skipped": 0,
                "results": [],
            }

        # 실행 직전 서버단 재검증 (지시서 8.4)
        valid_targets: List[engagement_automation.EngagementTarget] = []
        skipped_results: List[Dict[str, Any]] = []

        for t in target_dicts:
            raw_uname = t.get("username") or t.get("account_id") or ""
            post_id = t.get("post_id", "").strip()

            if req.exclude_existing_relationships:
                eval_res = rel_service.evaluate_target(
                    platform=plat,
                    actor_account_id=effective_actor,
                    target_username=raw_uname,
                    target_user_id=t.get("account_id") or "",
                    target_post_id=post_id,
                )
                if eval_res.excluded:
                    skipped_results.append({
                        "target": t,
                        "status": "skipped_existing_relationship",
                        "reason": eval_res.reason or "engaged_before",
                        "detail": f"기존 관계 계정으로 감지되어 실행 직전 자동 제외됨 ({eval_res.reason})",
                    })
                    continue

            valid_targets.append(
                engagement_automation.EngagementTarget(
                    platform=plat,
                    post_id=post_id,
                    account_id=t.get("account_id", "").strip() or raw_uname.strip(),
                    post_url=(t.get("post_url") or "").strip(),
                    profile_url=(t.get("profile_url") or "").strip(),
                    label=(raw_uname or t.get("discovered_via") or "").strip(),
                    reply_text=(t.get("reply_text") or t.get("draft_reply") or "").strip(),
                )
            )

        # 만약 검증 후 모든 타겟이 제외된 경우 외부 호출 없이 즉시 반환
        if not valid_targets:
            return {
                "status": "success",
                "message": "모든 대상이 기존 관계(팔로워/상호작용자)로 확인되어 안전하게 건너뛰었습니다.",
                "processed": 0,
                "skipped": len(skipped_results),
                "skipped_details": skipped_results,
                "result": {"summary": {"total_targets": len(target_dicts), "executed": 0, "skipped": len(skipped_results)}},
            }

        service = engagement_automation.get_service()
        service.policy.delay_seconds = 3.0

        loop = asyncio.get_event_loop()
        res = await loop.run_in_executor(
            None,
            lambda: service.execute(
                targets=valid_targets,
                actions=req.actions,
                dry_run=req.dry_run,
                use_web_fallback=req.use_web_fallback,
                actor_account_id=effective_actor,
            ),
        )

        if skipped_results:
            res["skipped_existing_relationships"] = skipped_results
            res["skipped_count"] = res.get("skipped_count", 0) + len(skipped_results)

        # 실운영 실행 시 Threads 성장 터치포인트 기록
        if not req.dry_run and plat == "threads":
            try:
                camp_id = req.campaign_id
                if not camp_id:
                    active_camps = social_store.SocialStore().list_growth_campaigns(status="ACTIVE", limit=1)
                    if active_camps:
                        camp_id = active_camps[0]["campaign_id"]

                # 발굴 단계의 후보 점수는 실행 결과에 실리지 않으므로 요청 targets 에서 post_id 로 찾아 붙인다
                score_by_post = {
                    str(t.get("post_id") or "").strip(): int(t.get("candidate_score") or 0)
                    for t in (req.targets or []) if t.get("post_id")
                }
                from services.threads_growth_analytics import normalize_touchpoint_status

                for item in res.get("results", []):
                    action_type = item.get("action") or "reply"
                    # 실행 결과 상태("success"/"already_done"/...)를 집계용 표준 상태("executed"/...)로 통일
                    action_status = normalize_touchpoint_status(item.get("status"))
                    t_post = item.get("post_id") or ""
                    t_uname = item.get("target_label") or item.get("account_id") or ""
                    t_url = item.get("post_url") or f"https://www.threads.net/@{t_uname}/post/{t_post}"

                    social_store.SocialStore().record_growth_touchpoint(
                        campaign_id=camp_id,
                        target_username=t_uname,
                        target_post_id=t_post,
                        target_post_url=t_url,
                        search_query=req.topic or "",
                        candidate_score=int(item.get("candidate_score") or score_by_post.get(str(t_post), 0)),
                        action_type=action_type,
                        action_status=action_status,
                    )
            except Exception as tp_err:
                logger.warning(f"성장 터치포인트 기록 중 예외: {tp_err}")

        return {"status": "success", "result": res}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"자동 스하리 실행 실패: {exc}")


@app.get("/api/engagement/relationships/status")
async def get_engagement_relationships_status_api(
    platform: str = Query("threads"),
    actor_account_id: Optional[str] = Query(None),
):
    """소셜 관계 캐시 및 상호작용자 통계 조회"""
    try:
        from services.social_relationship_service import SocialRelationshipService
        svc = SocialRelationshipService()
        status = svc.get_status(platform=platform, actor_account_id=actor_account_id or "")
        return {"status": "success", "data": status}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"관계 통계 조회 실패: {e}")


class BatchFollowersRegisterRequest(BaseModel):
    platform: str = "threads"
    actor_account_id: Optional[str] = ""
    usernames: List[str]
    expires_in_days: Optional[int] = None


@app.post("/api/engagement/relationships/batch-register")
async def batch_register_known_followers_api(req: BatchFollowersRegisterRequest):
    """기존 팔로워/맞팔 사용자명을 일괄 등록하여 스하리 탐색/실행에서 영구 제외"""
    try:
        from services.social_relationship_service import SocialRelationshipService
        svc = SocialRelationshipService()
        actor = (req.actor_account_id or "").strip()

        count = svc.batch_register_known_followers(
            platform=req.platform,
            actor_account_id=actor,
            usernames=req.usernames,
            expires_in_days=req.expires_in_days,
        )
        return {
            "status": "success",
            "registered_count": count,
            "message": f"총 {count}명의 기존 팔로워가 성공적으로 등록되어 영구 제외 목록에 반영되었습니다.",
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"팔로워 일괄 등록 실패: {e}")


class RelationshipSuppressRequest(BaseModel):
    platform: str = "threads"
    actor_account_id: str = ""
    target_account_key: str
    reason: Optional[str] = ""
    target_username: Optional[str] = None


@app.post("/api/engagement/relationships/suppress")
async def suppress_relationship_account_api(req: RelationshipSuppressRequest):
    """특정 계정을 스하리 탐색/실행에서 영구 제외(차단/블랙리스트) 등록"""
    try:
        from services.social_relationship_service import SocialRelationshipService
        svc = SocialRelationshipService()
        svc.suppress_account(
            platform=req.platform,
            actor_account_id=req.actor_account_id,
            target_account_key=req.target_account_key,
            reason=req.reason or "",
            target_username=req.target_username,
        )
        return {"status": "success", "message": f"{req.target_account_key} 계정이 제외 목록에 등록되었습니다."}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"제외 등록 실패: {e}")


@app.delete("/api/engagement/relationships/suppress/{account_key}")
async def unsuppress_relationship_account_api(
    account_key: str,
    platform: str = Query("threads"),
    actor_account_id: str = Query(""),
):
    """특정 계정의 수동 제외 해제"""
    try:
        from services.social_relationship_service import SocialRelationshipService
        svc = SocialRelationshipService()
        res = svc.unsuppress_account(
            platform=platform,
            actor_account_id=actor_account_id,
            target_account_key=account_key,
        )
        return {"status": "success", "unsuppressed": res}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"제외 해제 실패: {e}")


# ==========================================
# Threads 팔로워 성장 루프 & 캠페인 분석 API
# ==========================================
class GrowthCampaignStartRequest(BaseModel):
    name: str
    topic: str
    search_queries: Optional[Union[List[str], str]] = None
    baseline_followers_count: Optional[int] = None


class GrowthCampaignEndRequest(BaseModel):
    campaign_id: str
    final_followers_count: Optional[int] = None


class DraftReplyRequest(BaseModel):
    post_text: str
    topic: Optional[str] = "일반"
    author: Optional[str] = ""


@app.post("/api/growth/campaigns/start")
async def start_growth_campaign_api(req: GrowthCampaignStartRequest):
    """새로운 Threads 성장 캠페인을 시작하고 baseline 팔로워 수를 스냅샷으로 기록."""
    try:
        from services.threads_growth_analytics import ThreadsGrowthAnalyticsService
        svc = ThreadsGrowthAnalyticsService()
        queries = req.search_queries
        if isinstance(queries, str):
            queries = [q.strip() for q in queries.split(",") if q.strip()]

        camp = svc.start_campaign(
            name=req.name,
            topic=req.topic,
            search_queries=queries,
            baseline_followers_count=req.baseline_followers_count,
        )
        return {"status": "success", "campaign": camp}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"캠페인 시작 실패: {e}")


@app.post("/api/growth/campaigns/end")
async def end_growth_campaign_api(req: GrowthCampaignEndRequest):
    """성장 캠페인을 종료하고 최종 팔로워 수 및 성과 확정."""
    try:
        from services.threads_growth_analytics import ThreadsGrowthAnalyticsService
        svc = ThreadsGrowthAnalyticsService()
        camp = svc.finish_campaign(
            campaign_id=req.campaign_id,
            final_followers_count=req.final_followers_count,
        )
        return {"status": "success", "campaign": camp}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"캠페인 종료 실패: {e}")


@app.get("/api/growth/campaigns")
async def list_growth_campaigns_api(status: Optional[str] = None, limit: int = Query(50, ge=1, le=100)):
    """성장 캠페인 목록 조회."""
    try:
        store = social_store.SocialStore()
        campaigns = store.list_growth_campaigns(status=status, limit=limit)
        return {"status": "success", "campaigns": campaigns}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"캠페인 목록 조회 실패: {e}")


@app.get("/api/growth/campaigns/{campaign_id}/summary")
async def get_growth_campaign_summary_api(campaign_id: str):
    """캠페인 진행 지표 및 팔로워 순증 요약 조회."""
    try:
        from services.threads_growth_analytics import ThreadsGrowthAnalyticsService
        svc = ThreadsGrowthAnalyticsService()
        summary = svc.get_campaign_summary(campaign_id)
        return summary
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"캠페인 요약 조회 실패: {e}")


@app.get("/api/growth/campaigns/{campaign_id}/compare")
async def compare_growth_campaign_api(campaign_id: str):
    """캠페인 실행 기간 vs 직전 미실행 기간의 팔로워 증가량 비교."""
    try:
        from services.threads_growth_analytics import ThreadsGrowthAnalyticsService
        svc = ThreadsGrowthAnalyticsService()
        res = svc.compare_campaign_periods(campaign_id)
        return res
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"캠페인 비교 실패: {e}")


@app.post("/api/growth/insights/snapshot")
async def capture_growth_insights_snapshot_api():
    """공식 Threads API를 통해 현재 계정 메트릭(팔로워, 뷰, 답글 등) 시계열 스냅샷 기록."""
    try:
        from services.threads_growth_analytics import ThreadsGrowthAnalyticsService
        svc = ThreadsGrowthAnalyticsService()
        res = svc.capture_account_snapshot()
        if res.get("status") == "error":
            raise HTTPException(status_code=400, detail=res.get("message") or "인사이트 수집 실패")
        snap = res.get("snapshot") or res
        return {"status": "success", "snapshot": snap, **res}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"인사이트 스냅샷 수집 실패: {e}")


@app.get("/api/growth/insights/latest")
async def get_latest_growth_insights_api():
    """가장 최근에 저장된 계정 인사이트 스냅샷 및 팔로워 수 조회."""
    try:
        store = social_store.SocialStore()
        latest = store.get_latest_insight_snapshot()
        return {"status": "success", "snapshot": latest}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"최신 인사이트 조회 실패: {e}")


@app.post("/api/growth/draft-reply")
async def draft_growth_reply_api(req: DraftReplyRequest):
    """대상 게시물 본문에 맞춘 답글 초안 생성.
    LLM(Gemini/로컬)이 상대 글의 구체적 내용을 언급하는 초안 3개를 쓰고, 실패 시에만 범용 템플릿으로 대체한다
    (source: "llm" | "template"). 같은 문장을 여러 계정에 반복해서 다는 것을 피하기 위함."""
    from services.threads_growth_analytics import draft_reply_candidates
    try:
        drafts, source, note = draft_reply_candidates(
            post_text=req.post_text, topic=req.topic or "일반", author=req.author or ""
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {
        "status": "success",
        "draft_reply": drafts[0],
        "alternatives": drafts,
        "source": source,
        "note": note,
    }


@app.get("/api/social/history")
@app.get("/api/social/jobs")
async def get_social_history_or_jobs(
    platform: Optional[str] = None,
    job_type: Optional[str] = None,
    status: Optional[str] = None,
    limit: int = Query(50, ge=1, le=200),
):
    """통합 소셜 작업 및 실행 이력을 조회한다."""
    try:
        store = social_store.SocialStore()
        jobs = store.list_jobs(platform=platform, job_type=job_type, status=status, limit=limit)
        return {"status": "success", "jobs": jobs}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"이력 조회 실패: {exc}")


# ==========================================
# Phase 9: 캡컷(CapCut) 타임라인 완전 자동화
# ==========================================
class CapCutExportRequest(BaseModel):
    plan_id: Optional[str] = None
    project_name: Optional[str] = None
    scenes: Optional[List[Dict[str, Any]]] = None
    transition_type: Optional[str] = "dissolve"
    aspect_ratio: Optional[str] = "16:9"
    bgm_path: Optional[str] = None

@app.get("/api/capcut/status")
async def get_capcut_status():
    """캡컷 앱 설치 여부 및 프로젝트 저장소 상태 조회"""
    return capcut_builder.get_capcut_status()

@app.post("/api/capcut/export")
async def export_to_capcut(req: CapCutExportRequest):
    """현재 씬 기획안/음성/자막을 캡컷 프로젝트로 즉시 자동 조립하여 내보내기"""
    try:
        scenes_data = []
        name = req.project_name or "TubeInsight_AI_Video"

        if req.plan_id:
            plan = _resolve_plan(req.plan_id)
            if not plan:
                raise HTTPException(status_code=404, detail="지정한 플랜을 찾을 수 없습니다.")
            name = req.project_name or plan.get("topic") or plan.get("title") or "TubeInsight_Project"
            for s in plan.get("scenes", []):
                m_path = s.get("video_file") or s.get("image_file") or s.get("media_file") or ""
                a_path = s.get("audio_file") or ""
                sub_txt = s.get("narration") or s.get("subtitle") or s.get("text") or ""
                scenes_data.append({
                    "scene_idx": s.get("scene_idx", 1),
                    "media_file": m_path,
                    "audio_file": a_path,
                    "subtitle": sub_txt
                })
        elif req.scenes:
            scenes_data = req.scenes

        if not scenes_data:
            raise HTTPException(status_code=400, detail="내보낼 씬 데이터가 없습니다.")

        res = capcut_builder.create_capcut_project(
            project_name=name,
            scenes=scenes_data,
            transition_type=req.transition_type or "dissolve",
            aspect_ratio=req.aspect_ratio or "16:9",
            bgm_path=req.bgm_path
        )
        return res
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"캡컷 프로젝트 생성 실패: {e}")

@app.post("/api/capcut/open")
async def open_capcut():
    """macOS 캡컷 앱 실행"""
    try:
        return capcut_builder.open_in_capcut()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"캡컷 실행 실패: {e}")


# ==========================================
# 정적 파일 서빙 및 렌더 디렉토리 마운트
# ==========================================
if os.path.exists(producer.RENDERS_DIR):
    app.mount("/data/renders", StaticFiles(directory=str(producer.RENDERS_DIR)), name="renders")
if os.path.exists(channel_builder.CHANNELS_DIR):
    app.mount("/data/channels", StaticFiles(directory=str(channel_builder.CHANNELS_DIR)), name="channels")
if os.path.exists(luna_engine.LUNA_DIR):
    app.mount("/data/luna_music", StaticFiles(directory=str(luna_engine.LUNA_DIR)), name="luna_music")
os.makedirs(shorts_engine.SHORTS_DIR, exist_ok=True)   # 쇼츠 미리보기(final_9x16.mp4) 서빙
app.mount("/data/shorts", StaticFiles(directory=str(shorts_engine.SHORTS_DIR)), name="shorts")


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

@app.get("/")
async def root():
    resp = FileResponse(STATIC_DIR / "index.html")
    resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["Expires"] = "0"
    return resp

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="127.0.0.1", port=8765, reload=True)
