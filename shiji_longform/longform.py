"""Shiji Files 16:9 롱폼 — 편마다 episode.json 하나로 만든다.

2026-12-05 EP.01·02 를 만든 스크립트(gen_full_scripts_and_tts.py, assemble_full_videos.py)는 대본과
장면 배치가 코드에 박혀 있어 매주 쓸 수 없었다. 같은 처리를 편과 상관없이 하도록 옮겼다.
결과는 옛 스크립트와 같다(자막·길이 기록·장면 길이 배분을 시험으로 확인).

편 폴더(<ep_dir>) 구성:
  episode.json         대본·장면·카드·BGM·업로드 정보 (아래 load_episode 참고)
  flow_clips/NN.mp4    구글 플로우 웹에서 받은 8초 영상 (저장소에 올리지 않음)
  scenes/*             장면 그림·챕터 카드
  timeline/ flow/      인포그래픽 모션 (connect-ai-slides-web)
  audio_full/          챕터별 나레이션 mp3 (만들어짐, 올리지 않음)
  durations.json       챕터별 나레이션 길이 (만들어짐)
  subtitles_en_full.srt 영어 CC (만들어짐)
  bgm_epic.wav         BGM (만들어짐, 올리지 않음)

  python shiji_longform/longform.py check    <ep_dir>   # 빠진 파일·형식 문제 (바꾸지 않음)
  python shiji_longform/longform.py plan     <ep_dir>   # 장면 길이 배분 미리 보기 (durations.json 필요)
  python shiji_longform/longform.py tts      <ep_dir>   # 나레이션 + durations.json + 영어 SRT
  python shiji_longform/longform.py bgm      <ep_dir>
  python shiji_longform/longform.py cards    <ep_dir>   # 챕터 카드 PNG (Chrome)
  python shiji_longform/longform.py assemble <ep_dir>   # 1920x1080 완성본
  python shiji_longform/longform.py all      <ep_dir>   # tts → bgm → cards → assemble
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
FPS = 30
SHOT_TYPES = ("flow", "img", "info")
MIN_SHOT_SEC = 2.0
CARD_RENDERER = HERE / "render_cards.mjs"


class EpisodeError(ValueError):
    pass


# ---------- episode.json ----------

def load_episode(ep_dir: Path) -> dict:
    """episode.json 을 읽고 형식을 검사한다.

    필수: chapters[] 마다 id, title("MM:SS 제목"), ko(나레이션), en_lines[](영어 자막 줄), shots[]
    shots[] 마다 type(flow|img|info), src(편 폴더 기준 경로), w(비중, 기본 1), img 는 zoom_in(기본 True), note(설명)
    선택: voice{name,rate,pitch}, pad(챕터 뒤 쉼, 초), bgm{bpm,root_hz,mode}, cards[], output, youtube{}
    """
    path = Path(ep_dir) / "episode.json"
    try:
        ep = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise EpisodeError(f"episode.json 을 읽지 못했습니다: {exc}") from exc
    problems = validate(ep)
    if problems:
        raise EpisodeError("episode.json 형식 문제:\n- " + "\n- ".join(problems))
    return ep


def validate(ep: dict) -> list[str]:
    problems = []
    chapters = ep.get("chapters")
    if not isinstance(chapters, list) or not chapters:
        return ["chapters 가 비어 있습니다"]
    seen = set()
    for i, ch in enumerate(chapters):
        where = f"chapters[{i}]"
        for key in ("id", "title", "ko"):
            if not isinstance(ch.get(key), str) or not ch.get(key).strip():
                problems.append(f"{where}.{key} 가 없습니다")
        if ch.get("id") in seen:
            problems.append(f"{where}.id '{ch.get('id')}' 가 겹칩니다")
        seen.add(ch.get("id"))
        lines = ch.get("en_lines")
        if not isinstance(lines, list) or not lines or not all(isinstance(l, str) and l.strip() for l in lines):
            problems.append(f"{where}.en_lines 가 비었거나 빈 줄이 있습니다")
        shots = ch.get("shots")
        if not isinstance(shots, list) or not shots:
            problems.append(f"{where}.shots 가 비어 있습니다")
            continue
        for j, s in enumerate(shots):
            if s.get("type") not in SHOT_TYPES:
                problems.append(f"{where}.shots[{j}].type 은 {'/'.join(SHOT_TYPES)} 중 하나여야 합니다")
            if not isinstance(s.get("src"), str) or not s["src"] or s["src"].startswith("/") or ".." in Path(s["src"]).parts:
                problems.append(f"{where}.shots[{j}].src 는 편 폴더 안의 상대 경로여야 합니다")
            if not isinstance(s.get("w", 1.0), (int, float)) or s.get("w", 1.0) <= 0:
                problems.append(f"{where}.shots[{j}].w 는 0보다 커야 합니다")
    return problems


def missing_files(ep: dict, ep_dir: Path) -> list[str]:
    """장면에 쓰는데 아직 없는 파일(편 폴더 기준)."""
    need = []
    for ch in ep["chapters"]:
        for s in ch["shots"]:
            if s["src"] not in need:
                need.append(s["src"])
    return [p for p in need if not (Path(ep_dir) / p).is_file()]


# ---------- 길이·자막 (순수 계산) ----------

def distribute_shots(shots: list, total_dur: float) -> list:
    """챕터 길이를 비중(w)대로 장면에 나눈다. 마지막 장면이 나머지를 받는다. (옛 assemble_full_videos 와 같음)"""
    total_w = sum(s.get("w", 1.0) for s in shots)
    out, used = [], 0.0
    for i, s in enumerate(shots):
        if i == len(shots) - 1:
            d = round(total_dur - used, 3)
        else:
            d = round(total_dur * (s.get("w", 1.0) / total_w), 3)
            used += d
        item = dict(s)
        item["dur"] = max(MIN_SHOT_SEC, d)
        out.append(item)
    return out


def shot_plan(ep: dict, durations: dict) -> list[tuple[str, list]]:
    """[(챕터 id, 길이를 나눈 장면 목록)]. durations 는 durations.json 내용."""
    by_id = {c["id"]: c for c in durations["chapters"]}
    plan = []
    for ch in ep["chapters"]:
        d = by_id[ch["id"]]
        plan.append((ch["id"], distribute_shots(ch["shots"], d["audio_dur"] + d["pad"])))
    return plan


def fmt_ts(sec: float) -> str:
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    ms = int(round((sec - int(sec)) * 1000))
    if ms == 1000:
        ms = 0
        s += 1
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def timing(ep: dict, audio_durs: dict) -> tuple[dict, str]:
    """챕터별 나레이션 길이 → (durations.json 내용, 영어 SRT 글자). 영어 줄은 글자 수 비율로 나눈다."""
    pad = float(ep.get("pad", 0.7))
    durations, entries, cursor, idx = [], [], 0.0, 1
    for ch in ep["chapters"]:
        dur = audio_durs[ch["id"]]
        durations.append({"id": ch["id"], "title": ch["title"], "audio_dur": dur, "pad": pad})
        lines = ch["en_lines"]
        total_chars = sum(len(l) for l in lines)
        line_cursor = cursor
        for line in lines:
            span = dur * (len(line) / total_chars)
            entries.append((idx, line_cursor, line_cursor + span - 0.08, line))
            idx += 1
            line_cursor += span
        cursor += dur + pad
    srt = "\n".join(f"{i}\n{fmt_ts(st)} --> {fmt_ts(en)}\n{text}\n" for i, st, en, text in entries)
    return {"total_sec": round(cursor, 2), "chapters": durations}, srt


def chapter_marks(durations: dict) -> list[str]:
    """설명란 챕터 타임스탬프 ("MM:SS 제목"). 제목 앞의 옛 시각 표기는 실제 시작 시각으로 바꾼다."""
    marks, cursor = [], 0.0
    for ch in durations["chapters"]:
        title = ch["title"].split(" ", 1)[1] if ch["title"][:2].isdigit() and ":" in ch["title"][:6] else ch["title"]
        marks.append(f"{int(cursor // 60):02d}:{int(cursor % 60):02d} {title}")
        cursor += ch["audio_dur"] + ch["pad"]
    return marks


# ---------- 만들기 (ffmpeg·edge-tts) ----------

def run(cmd):
    subprocess.run([str(c) for c in cmd], check=True)


def probe_duration(path: Path) -> float:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        text=True).strip()
    return float(out)


def make_tts(ep: dict, ep_dir: Path) -> dict:
    """챕터별 나레이션 mp3 를 만들고(있으면 건너뜀) durations.json·subtitles_en_full.srt 를 쓴다."""
    voice = {"name": "ko-KR-InJoonNeural", "rate": "+6%", "pitch": "+1Hz"} | (ep.get("voice") or {})
    audio_dir = ep_dir / "audio_full"
    audio_dir.mkdir(parents=True, exist_ok=True)
    durs = {}
    for ch in ep["chapters"]:
        mp3 = audio_dir / f"{ch['id']}.mp3"
        if not (mp3.exists() and mp3.stat().st_size > 20000):
            for attempt in range(1, 4):
                try:
                    run([sys.executable, "-m", "edge_tts", "--voice", voice["name"], f"--rate={voice['rate']}",
                         f"--pitch={voice['pitch']}", "--text", ch["ko"], "--write-media", mp3])
                    break
                except Exception as exc:
                    print(f"  다시 시도 {attempt}: {mp3.name}: {exc}")
                    if attempt == 3:
                        raise
        durs[ch["id"]] = probe_duration(mp3)
    durations, srt = timing(ep, durs)
    (ep_dir / "durations.json").write_text(json.dumps(durations, ensure_ascii=False, indent=2), encoding="utf-8")
    (ep_dir / "subtitles_en_full.srt").write_text(srt, encoding="utf-8")
    print(f"[{ep_dir.name}] 나레이션 {durations['total_sec']:.1f}초 ({durations['total_sec'] / 60:.1f}분)")
    return durations


def make_bgm(ep: dict, ep_dir: Path) -> Path:
    sys.path.insert(0, str(HERE))
    from gen_cinematic_bgm import synth_loop
    b = {"bpm": 84.0, "root_hz": 130.81, "mode": "empire"} | (ep.get("bgm") or {})
    out = ep_dir / "bgm_epic.wav"
    synth_loop(out, bpm=float(b["bpm"]), root_hz=float(b["root_hz"]), mode=b["mode"])
    return out


def make_cards(ep: dict, ep_dir: Path) -> None:
    cards = [dict(c, out=str(ep_dir / c["out"])) for c in ep.get("cards") or []]
    if not cards:
        return
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump(cards, f, ensure_ascii=False)
    try:
        run(["node", CARD_RENDERER, f.name])
    finally:
        Path(f.name).unlink(missing_ok=True)


def _fades(dur: float, fade_out: float) -> str:
    return f"fade=t=in:st=0:d=0.35,fade=t=out:st={max(0.0, dur - fade_out):.2f}:d={fade_out:.2f},format=yuv420p"


def _encode(inputs: list, dur: float, vf: str, out: Path):
    run(["ffmpeg", "-y", "-v", "error", *inputs, "-t", f"{dur:.3f}", "-vf", vf,
         "-c:v", "libx264", "-crf", "19", "-preset", "fast", "-an", out])


def make_flow_clip(src: Path, dur: float, out: Path, slow_factor: float = 1.18, fade_out: float = 0.35):
    """720p 플로우 클립 → 1920x1080, 살짝 느리게, 짧으면 되풀이."""
    vf = (f"setpts={slow_factor}*PTS,scale=1920:1080:flags=lanczos:force_original_aspect_ratio=increase,"
          f"crop=1920:1080,setsar=1,fps={FPS},trim=duration={dur:.3f},setpts=PTS-STARTPTS," + _fades(dur, fade_out))
    _encode(["-stream_loop", "-1", "-i", src], dur, vf, out)


def make_ken_burns_clip(img: Path, dur: float, out: Path, zoom_in: bool = True, fade_out: float = 0.35):
    frames = max(1, int(round(dur * FPS)))
    z = f"1+0.07*(on/{frames})" if zoom_in else f"1.07-0.07*(on/{frames})"
    vf = (f"scale=2400:1350:force_original_aspect_ratio=increase,crop=2400:1350,"
          f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=1920x1080:fps={FPS}," + _fades(dur, fade_out))
    _encode(["-loop", "1", "-i", img], dur, vf, out)


def make_infographic_clip(src: Path, dur: float, out: Path, fade_out: float = 0.35):
    vf = (f"scale=1920:1080:flags=lanczos:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2:color=0x0b0a09,"
          f"setsar=1,fps={FPS},tpad=stop_mode=clone:stop_duration=45,trim=duration={dur:.3f},setpts=PTS-STARTPTS," + _fades(dur, fade_out))
    _encode(["-i", src], dur, vf, out)


def assemble(ep: dict, ep_dir: Path) -> Path:
    """장면 클립 → 이어 붙이기 → 나레이션 + BGM(음성 아래로 줄임) → 영어 자막 트랙을 넣은 완성본."""
    missing = missing_files(ep, ep_dir)
    if missing:
        raise EpisodeError("장면 파일이 없습니다: " + ", ".join(missing))
    durations = json.loads((ep_dir / "durations.json").read_text(encoding="utf-8"))
    audio_dir, tmp = ep_dir / "audio_full", ep_dir / "_build_full"
    tmp.mkdir(exist_ok=True)
    plan = shot_plan(ep, durations)
    segs, audio_inputs, audio_filters = [], [], []
    for idx, ((ch_id, specs), d) in enumerate(zip(plan, durations["chapters"])):
        audio_inputs += ["-i", audio_dir / f"{ch_id}.mp3"]
        audio_filters.append(f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,apad=pad_dur={d['pad']}[a{idx}]")
        for s_idx, spec in enumerate(specs):
            seg = tmp / f"{idx:02d}_{s_idx:02d}_{ch_id}.mp4"
            fade_out = 0.8 if (idx == len(plan) - 1 and s_idx == len(specs) - 1) else 0.35
            src = ep_dir / spec["src"]
            if spec["type"] == "flow":
                make_flow_clip(src, spec["dur"], seg, fade_out=fade_out)
            elif spec["type"] == "info":
                make_infographic_clip(src, spec["dur"], seg, fade_out=fade_out)
            else:
                make_ken_burns_clip(src, spec["dur"], seg, zoom_in=spec.get("zoom_in", True), fade_out=fade_out)
            segs.append(seg)
            print(f"  [{ep_dir.name}] {seg.name} ({spec['type']}, {spec['dur']:.2f}s)")

    concat = tmp / "concat.txt"
    concat.write_text("\n".join(f"file '{p.as_posix()}'" for p in segs) + "\n", encoding="utf-8")
    video_only = tmp / "video_only.mp4"
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", concat, "-c", "copy", video_only])

    n = len(plan)
    voice_wav = tmp / "voice_full.wav"
    run(["ffmpeg", "-y", "-v", "error", *audio_inputs, "-filter_complex",
         ";".join(audio_filters) + ";" + "".join(f"[a{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1[vout]",
         "-map", "[vout]", voice_wav])

    total = durations["total_sec"]
    mixed = tmp / "mixed_full.m4a"
    run(["ffmpeg", "-y", "-v", "error", "-i", voice_wav, "-stream_loop", "-1", "-i", ep_dir / "bgm_epic.wav",
         "-t", f"{total:.2f}", "-filter_complex",
         f"[0:a]dynaudnorm=f=150:g=13,volume=1.12,asplit=2[v_main][v_sc];"
         f"[1:a]aresample=48000,aformat=channel_layouts=stereo,volume=0.34,afade=t=in:st=0:d=1.5,afade=t=out:st={max(0, total - 3.0):.2f}:d=3.0[bgm_raw];"
         f"[bgm_raw][v_sc]sidechaincompress=threshold=0.025:ratio=4.5:attack=25:release=320[bgm_ducked];"
         f"[v_main][bgm_ducked]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[out]",
         "-map", "[out]", "-c:a", "aac", "-b:a", "192k", mixed])

    out = ep_dir / ep.get("output", f"{ep_dir.name}_FULL_16x9.mp4")
    run(["ffmpeg", "-y", "-v", "error", "-i", video_only, "-i", mixed, "-i", ep_dir / "subtitles_en_full.srt",
         "-map", "0:v:0", "-map", "1:a:0", "-map", "2:s:0", "-c:v", "copy", "-c:a", "copy", "-c:s", "mov_text",
         "-metadata:s:a:0", "language=kor", "-metadata:s:s:0", "language=eng", "-metadata:s:s:0", "title=English",
         "-movflags", "+faststart", out])
    print(f"[{ep_dir.name}] 완성 → {out} ({total:.1f}초 / {total / 60:.1f}분)")
    return out


# ---------- 명령 ----------

def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 2 or argv[0] not in ("check", "plan", "tts", "bgm", "cards", "assemble", "all"):
        print(__doc__)
        return 2
    cmd, ep_dir = argv[0], Path(argv[1]).resolve()
    try:
        ep = load_episode(ep_dir)
    except EpisodeError as exc:
        print(exc)
        return 1
    if cmd == "check":
        missing = missing_files(ep, ep_dir)
        print(f"[{ep_dir.name}] 형식 이상 없음 · 챕터 {len(ep['chapters'])} · 장면 {sum(len(c['shots']) for c in ep['chapters'])}"
              + (f" · 없는 파일 {len(missing)}: {', '.join(missing)}" if missing else " · 장면 파일 모두 있음"))
        return 1 if missing else 0
    if cmd == "plan":
        durations = json.loads((ep_dir / "durations.json").read_text(encoding="utf-8"))
        for ch_id, specs in shot_plan(ep, durations):
            print(ch_id + ": " + ", ".join(f"{s['type']}:{s['src']} {s['dur']:.2f}s" for s in specs))
        print("챕터 타임스탬프:\n" + "\n".join(chapter_marks(durations)))
        return 0
    if cmd in ("tts", "all"):
        make_tts(ep, ep_dir)
    if cmd in ("bgm", "all"):
        make_bgm(ep, ep_dir)
    if cmd in ("cards", "all"):
        make_cards(ep, ep_dir)
    if cmd in ("assemble", "all"):
        assemble(ep, ep_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
