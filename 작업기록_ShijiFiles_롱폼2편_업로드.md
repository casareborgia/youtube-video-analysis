# 작업 기록: Shiji Files (`@shijifiles`) 16:9 롱폼 2편 제작 및 YouTube 공개 업로드

- **작업 일시**: 2026-12-05 ~ 2026-12-06 (KST)
- **대상 채널**: `Shiji Files` (`@shijifiles`, Channel ID `UC0o0PWB665I9q7ZTmLOcBwQ`)
- **언어 전략**: 한국어 메인 나레이션 + 영문 CC 자막(`.srt`)
- **제작 전략**: 옵션 1(단일 인물 심화) + 옵션 2(테마 챕터 합본) 2편 동시 업로드 후 리텐션·CTR 비교

---

## 1. YouTube 공개 업로드 완료 목록

### EP.01 (옵션 1 — 단일 인물 심화)
- **YouTube URL**: https://youtu.be/GuWSjrPlI2g
- **제목**: `가랑이 밑을 기던 거지가 20만 대군을 박살낸 미친 전술 | 사기 회음후열전 한신`
- **공개 상태**: `공개 (Public)` · `아동용이 아닙니다`
- **길이 / 해상도**: `11분 08초` (`667.8s`) · `1920×1080` 30fps H.264 / AAC 192kbps
- **썸네일**: `shiji_longform/ep01-hanshin/thumbnail.jpg`
- **자막 상태**:
  - 한국어 자동 자막: 게시됨
  - 영문 CC 자막 (`shiji_longform/ep01-hanshin/subtitles_en_full.srt`): **게시 완료**
- **챕터 타임스탬프**:
  ```text
  00:00 뒤에는 강, 앞에는 20만 대군
  01:25 굴욕의 날 — 불량배의 가랑이 밑을 기다 (과하지욕)
  03:45 밤길에 천재를 붙잡다 — 소하월하추한신
  05:03 병법의 금기를 깨다 — 정형 전투와 배수진
  07:55 토사구팽 — 너무 완벽했던 천재의 비극
  10:19 사마천이 남긴 마지막 문장
  ```

### EP.02 (옵션 2 — 테마 챕터 합본)
- **YouTube URL**: https://youtu.be/TiGzqEaDNYU
- **제목**: `천 년을 갈 줄 알았던 진나라가 15년 만에 무너진 진짜 이유 | 진 제국을 끝낸 4명의 남자`
- **공개 상태**: `공개 (Public)` · `아동용이 아닙니다`
- **길이 / 해상도**: `10분 02초` (`601.9s`) · `1920×1080` 30fps H.264 / AAC 192kbps
- **썸네일**: `shiji_longform/ep02-qin-fall/thumbnail.jpg`
- **자막 상태**:
  - 한국어 자동 자막: 게시됨
  - 영문 CC 자막 (`shiji_longform/ep02-qin-fall/subtitles_en_full.srt`): **게시 완료**
- **챕터 타임스탬프**:
  ```text
  00:00 천 년 제국이 15년 만에 무너진 진짜 이유
  01:08 1. 상앙 — 자신이 만든 법에 죽은 설계자 (작법자폐)
  03:19 2. 여불위 — 왕을 사서 제국을 설계한 상인 (기화가거)
  05:41 3. 조고 — 사슴을 말이라 우긴 환관 (지록위마)
  07:37 4. 진승 — 제국을 끝낸 농부의 한 마디
  09:08 사마천이 본 제국 멸망의 법칙
  ```

---

## 2. 제작 파이프라인 & 투입 에셋 요약

| 항목 | 적용 사양 |
| --- | --- |
| **동영상 클립** | Google Flow (`Omni 1.2 Flash` · `16:9` · `720p` · `8초` · `x1`) 총 **20컷** (EP.01 10컷 + EP.02 10컷) → `1920×1080` Lanczos 업스케일 및 시네마틱 슬로우(`1.18x`) 합성 |
| **모션그래픽 인포그래픽** | `connect-ai-slides-web` 기반 16:9 다크 테마 3종 (`한신 일생 연대기`, `정형 배수진 5단계 전술`, `진 제국 흥망 연대기`) — 전 항목 `check: PASS (0 error, 0 advice)` |
| **한국어 나레이션** | `edge-tts` (`ko-KR-InJoonNeural`, `--rate=+6%`, `--pitch=+1Hz`) 쇼츠 톤 속도감·전달력 |
| **사극 다큐 BGM** | `shiji_longform/gen_cinematic_bgm.py`로 합성한 저작권 무료 사극 BGM (EP.01: 96 BPM 전투 북·고쟁, EP.02: 84 BPM 제국 저음 현악·북) + `sidechaincompress` 음성 더킹 |
| **자막** | 풀 대본 발화 길이(`durations.json`) 기반 정밀 싱크 `subtitles_en_full.srt` 생성 + MP4 소프트 트랙(`mov_text`) 및 YouTube CC 게시 |

---

## 3. 저장소 내 포함 파일 (`shiji_longform/`)

> 최종 완성 MP4(`EP01_한신_FULL_16x9.mp4` 420MB, `EP02_진제국멸망_FULL_16x9.mp4` 392MB)와 Google Flow 원본 클립(`flow_clips/`), 임시 빌드 폴더(`_build*/`)는 GitHub 단일 파일 100MB 제한 및 용량 관리를 위해 `.gitignore`로 제외했으며, 아래 스크립트와 에셋으로 동일하게 재현 가능합니다.

- `shiji_longform/PLAN.md` — 경쟁 채널 분석 및 옵션 1·2 동시 제작 기획안
- `shiji_longform/gen_full_scripts_and_tts.py` — 10~11분 풀 대본 + 한국어 TTS + 영문 SRT 생성기
- `shiji_longform/gen_cinematic_bgm.py` — 사극 다큐 BGM 합성기
- `shiji_longform/render_cards.mjs` — 16:9 다크 옵시디언 한자·명언 챕터 카드 렌더러
- `shiji_longform/assemble_full_videos.py` — `ffmpeg` 16:9 풀버전 마스터 합성 스크립트
- `shiji_longform/ep01-hanshin/` — 대본 시트, 영문 SRT, 썸네일, 씬 일러스트, 인포그래픽 2종(`timeline/`, `flow/`), `durations.json`
- `shiji_longform/ep02-qin-fall/` — 대본 시트, 영문 SRT, 썸네일, 씬·챕터 카드, 인포그래픽 1종(`timeline/`), `durations.json`

---

## 4. 보류 사항 (추후 진행)
- **인기 쇼츠 → 롱폼 관련 동영상 연결**: YouTube 중급 기능 **전화번호 인증(SMS)** 미완료로 이번 작업에서는 스킵함. 추후 전화번호 인증 완료 시 아래 4편의 쇼츠에 관련 동영상을 연결 예정:
  - `사슴을 가리켜 말이라 하다` (`kCFvKjDI9YA`) → EP.02 (`TiGzqEaDNYU`)
  - `자기가 만든 법에 죽은 남자` (`eSfSHyYA4sA`) → EP.02 (`TiGzqEaDNYU`)
  - `강을 등지고 진을 친 장군` (`pcVVMkJSPHQ`) → EP.01 (`GuWSjrPlI2g`)
  - `불량배의 가랑이 밑을 긴 장군` (`rIBiAT_rmz0`) → EP.01 (`GuWSjrPlI2g`)
