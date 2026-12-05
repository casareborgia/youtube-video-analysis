import json
import subprocess
import sys
from pathlib import Path

BASE = Path("/Users/leeseungjun/coding/모션그래픽실습/shiji-longform")
FPS = 30


def run(cmd):
    subprocess.run(cmd, check=True)


def probe_duration(path: Path) -> float:
    out = subprocess.check_output(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        text=True,
    ).strip()
    return float(out)


def make_flow_clip(src_mp4: Path, target_dur: float, out_mp4: Path, slow_factor: float = 1.15, fade_out: float = 0.35):
    """
    Upscale 720p Google Flow clip cleanly to 1920x1080 30fps with subtle cinematic slow-mo
    and seamless ping-pong / loop if target_dur exceeds slowed clip length.
    """
    vf = (
        f"setpts={slow_factor}*PTS,"
        f"scale=1920:1080:flags=lanczos:force_original_aspect_ratio=increase,"
        f"crop=1920:1080,setsar=1,fps={FPS},"
        f"trim=duration={target_dur:.3f},setpts=PTS-STARTPTS,"
        f"fade=t=in:st=0:d=0.35,"
        f"fade=t=out:st={max(0.0, target_dur - fade_out):.2f}:d={fade_out:.2f},"
        f"format=yuv420p"
    )
    run([
        "ffmpeg", "-y", "-v", "error",
        "-stream_loop", "-1", "-i", str(src_mp4),
        "-t", f"{target_dur:.3f}",
        "-vf", vf,
        "-c:v", "libx264", "-crf", "19", "-preset", "fast",
        "-an",
        str(out_mp4),
    ])


def make_ken_burns_clip(img_path: Path, dur: float, out_mp4: Path, zoom_in: bool = True, fade_out: float = 0.35):
    frames = max(1, int(round(dur * FPS)))
    z_expr = f"1+0.07*(on/{frames})" if zoom_in else f"1.07-0.07*(on/{frames})"
    vf = (
        f"scale=2400:1350:force_original_aspect_ratio=increase,"
        f"crop=2400:1350,"
        f"zoompan=z='{z_expr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=1920x1080:fps={FPS},"
        f"fade=t=in:st=0:d=0.35,"
        f"fade=t=out:st={max(0.0, dur - fade_out):.2f}:d={fade_out:.2f},"
        f"format=yuv420p"
    )
    run([
        "ffmpeg", "-y", "-v", "error",
        "-loop", "1", "-i", str(img_path),
        "-t", f"{dur:.3f}",
        "-vf", vf,
        "-c:v", "libx264", "-crf", "19", "-preset", "fast",
        "-an",
        str(out_mp4),
    ])


def make_infographic_clip(src_mp4: Path, dur: float, out_mp4: Path, fade_out: float = 0.35):
    vf = (
        f"scale=1920:1080:flags=lanczos:force_original_aspect_ratio=decrease,"
        f"pad=1920:1080:(ow-iw)/2:(oh-ih)/2:color=0x0b0a09,"
        f"setsar=1,fps={FPS},"
        f"tpad=stop_mode=clone:stop_duration=45,"
        f"trim=duration={dur:.3f},setpts=PTS-STARTPTS,"
        f"fade=t=in:st=0:d=0.35,"
        f"fade=t=out:st={max(0.0, dur - fade_out):.2f}:d={fade_out:.2f},"
        f"format=yuv420p"
    )
    run([
        "ffmpeg", "-y", "-v", "error",
        "-i", str(src_mp4),
        "-t", f"{dur:.3f}",
        "-vf", vf,
        "-c:v", "libx264", "-crf", "19", "-preset", "fast",
        "-an",
        str(out_mp4),
    ])


def distribute_shots(shots: list, total_dur: float) -> list:
    """Distribute total_dur cleanly across a list of shot specs with optional weight."""
    total_w = sum(s.get("w", 1.0) for s in shots)
    out = []
    used = 0.0
    for i, s in enumerate(shots):
        if i == len(shots) - 1:
            d = round(total_dur - used, 3)
        else:
            d = round(total_dur * (s.get("w", 1.0) / total_w), 3)
            used += d
        item = dict(s)
        item["dur"] = max(2.0, d)
        out.append(item)
    return out


def ep01_plan(ep_dir: Path, ch_id: str, dur: float):
    f = ep_dir / "flow_clips"
    s = ep_dir / "scenes"
    # Every chapter mixes real Google Flow video clips + our infographics + hero stills so visuals stay dynamic!
    if ch_id == "ch00_hook":
        return distribute_shots([
            {"type": "flow", "path": f / "01.mp4", "w": 1.3},  # Han army lining up by river
            {"type": "flow", "path": f / "02.mp4", "w": 1.3},  # Calm general gazing across river
            {"type": "flow", "path": f / "07.mp4", "w": 1.1},  # Fierce river battle teaser
            {"type": "img",  "path": s / "00_hook.jpg", "w": 1.0, "zoom_in": True},
            {"type": "flow", "path": f / "03.mp4", "w": 1.2},  # Marketplace teaser
        ], dur)
    if ch_id == "ch01_gwaha":
        return distribute_shots([
            {"type": "flow", "path": f / "03.mp4", "w": 1.5},  # Dusty marketplace humiliation
            {"type": "img",  "path": s / "01_gwaha.jpg", "w": 1.2, "zoom_in": True},
            {"type": "info", "path": ep_dir / "timeline" / "out" / "motion.mp4", "w": 1.4},  # Han Xin life timeline
            {"type": "flow", "path": f / "02.mp4", "w": 1.3},  # Resolve on riverbank
            {"type": "flow", "path": f / "03.mp4", "w": 1.2},  # Market crowd
        ], dur)
    if ch_id == "ch02_soha":
        return distribute_shots([
            {"type": "flow", "path": f / "01.mp4", "w": 1.1},  # Chaos of Chu-Han war
            {"type": "flow", "path": f / "04.mp4", "w": 1.5},  # Xiao He moonlit horseback chase
            {"type": "img",  "path": s / "02_soha.jpg", "w": 1.1, "zoom_in": False},
            {"type": "flow", "path": f / "05.mp4", "w": 1.6},  # Grand ceremonial stone altar
            {"type": "flow", "path": f / "02.mp4", "w": 1.1},  # Supreme general gaze
        ], dur)
    if ch_id == "ch03_baesujin":
        return distribute_shots([
            {"type": "info", "path": ep_dir / "flow" / "out" / "motion.mp4", "w": 1.5},  # 5-step Jingxing diagram
            {"type": "flow", "path": f / "06.mp4", "w": 1.3},  # 2,000 night cavalry
            {"type": "flow", "path": f / "01.mp4", "w": 1.2},  # River formation
            {"type": "flow", "path": f / "07.mp4", "w": 1.5},  # Desperate riverbank battle
            {"type": "flow", "path": f / "08.mp4", "w": 1.5},  # Crimson banners on fortress
            {"type": "img",  "path": s / "03_banners.jpg", "w": 1.0, "zoom_in": True},
        ], dur)
    if ch_id == "ch04_tosagupaeng":
        return distribute_shots([
            {"type": "flow", "path": f / "08.mp4", "w": 1.1},  # Undefeated victories
            {"type": "flow", "path": f / "05.mp4", "w": 1.1},  # Power tension
            {"type": "flow", "path": f / "09.mp4", "w": 1.7},  # Dark Changle Palace corridor
            {"type": "img",  "path": s / "04_palace.jpg", "w": 1.2, "zoom_in": True},
            {"type": "flow", "path": f / "09.mp4", "w": 1.3},  # Tragic walk to bronze door
        ], dur)
    return distribute_shots([
        {"type": "flow", "path": f / "10.mp4", "w": 1.4},  # Bamboo slips by candlelight
        {"type": "img",  "path": s / "05_outro.png", "w": 1.2, "zoom_in": True},
    ], dur)


def ep02_plan(ep_dir: Path, ch_id: str, dur: float):
    f = ep_dir / "flow_clips"
    s = ep_dir / "scenes"
    if ch_id == "ch00_hook":
        return distribute_shots([
            {"type": "flow", "path": f / "01.mp4", "w": 1.4},  # Obsidian Qin palace & Great Wall
            {"type": "flow", "path": f / "05.mp4", "w": 1.3},  # Black-armored Qin army marching
            {"type": "info", "path": ep_dir / "timeline" / "out" / "motion.mp4", "w": 1.5},  # Qin Empire timeline
            {"type": "flow", "path": f / "10.mp4", "w": 1.2},  # Burning palace teaser
        ], dur)
    if ch_id == "ch01_shangyang":
        return distribute_shots([
            {"type": "flow", "path": f / "02.mp4", "w": 1.5},  # Harsh law decrees in public square
            {"type": "flow", "path": f / "05.mp4", "w": 1.2},  # Qin military rise
            {"type": "img",  "path": s / "01_shangyang.png", "w": 1.1, "zoom_in": True},  # 작법자폐 card
            {"type": "flow", "path": f / "03.mp4", "w": 1.6},  # Rainy night border inn refusal
            {"type": "flow", "path": f / "02.mp4", "w": 1.0},
        ], dur)
    if ch_id == "ch02_lubuwei":
        return distribute_shots([
            {"type": "flow", "path": f / "04.mp4", "w": 1.6},  # Candlelit merchant gold & silk chamber
            {"type": "img",  "path": s / "02_lubuwei.png", "w": 1.1, "zoom_in": False},  # 기화가거 card
            {"type": "flow", "path": f / "01.mp4", "w": 1.2},  # Imperial palace
            {"type": "flow", "path": f / "04.mp4", "w": 1.4},  # Secret negotiation
            {"type": "flow", "path": f / "07.mp4", "w": 1.1},  # Shadowy palace fall
        ], dur)
    if ch_id == "ch03_zhaogao":
        return distribute_shots([
            {"type": "flow", "path": f / "01.mp4", "w": 1.0},  # Death of First Emperor
            {"type": "flow", "path": f / "06.mp4", "w": 1.7},  # Eunuch leading deer before emperor
            {"type": "img",  "path": s / "03_zhaogao.jpg", "w": 1.2, "zoom_in": True},  # Golden deer hero still
            {"type": "flow", "path": f / "07.mp4", "w": 1.5},  # Guards arresting honest ministers
            {"type": "flow", "path": f / "06.mp4", "w": 1.1},  # Court silence
        ], dur)
    if ch_id == "ch04_chensheng":
        return distribute_shots([
            {"type": "flow", "path": f / "08.mp4", "w": 1.5},  # Peasants trapped in torrential rain
            {"type": "img",  "path": s / "04_chensheng.png", "w": 1.1, "zoom_in": True},  # 왕후장상 card
            {"type": "flow", "path": f / "09.mp4", "w": 1.6},  # Peasant leader shouting on boulder
            {"type": "flow", "path": f / "10.mp4", "w": 1.3},  # Empire in flames
        ], dur)
    return distribute_shots([
        {"type": "flow", "path": f / "10.mp4", "w": 1.3},  # Burning palace embers
        {"type": "img",  "path": s / "05_outro.png", "w": 1.3, "zoom_in": True},
    ], dur)


def build_episode(ep_key: str, out_filename: str, plan_fn):
    ep_dir = BASE / ep_key
    audio_dir = ep_dir / "audio_full"
    tmp_dir = ep_dir / "_build_full"
    tmp_dir.mkdir(exist_ok=True)

    meta = json.loads((audio_dir / "durations.json").read_text(encoding="utf-8"))
    chapters = meta["chapters"]

    seg_files = []
    audio_inputs = []
    audio_filters = []

    for idx, ch in enumerate(chapters):
        ch_id = ch["id"]
        total_dur = ch["audio_dur"] + ch["pad"]
        audio_inputs.extend(["-i", str(audio_dir / f"{ch_id}.mp3")])
        audio_filters.append(f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,apad=pad_dur={ch['pad']}[a{idx}]")

        specs = plan_fn(ep_dir, ch_id, total_dur)
        for s_idx, spec in enumerate(specs):
            seg_mp4 = tmp_dir / f"{idx:02d}_{s_idx:02d}_{ch_id}.mp4"
            fade_out = 0.8 if (idx == len(chapters) - 1 and s_idx == len(specs) - 1) else 0.35
            if spec["type"] == "flow":
                make_flow_clip(spec["path"], spec["dur"], seg_mp4, slow_factor=1.18, fade_out=fade_out)
            elif spec["type"] == "info":
                make_infographic_clip(spec["path"], spec["dur"], seg_mp4, fade_out=fade_out)
            else:
                make_ken_burns_clip(spec["path"], spec["dur"], seg_mp4, zoom_in=spec.get("zoom_in", True), fade_out=fade_out)
            seg_files.append(seg_mp4)
            print(f"  [{ep_key}] Built {seg_mp4.name} ({spec['type']}, {spec['dur']:.2f}s)")

    concat_list = tmp_dir / "concat.txt"
    concat_list.write_text("\n".join(f"file '{p.as_posix()}'" for p in seg_files) + "\n", encoding="utf-8")
    video_only = tmp_dir / "video_only.mp4"
    run([
        "ffmpeg", "-y", "-v", "error",
        "-f", "concat", "-safe", "0", "-i", str(concat_list),
        "-c", "copy",
        str(video_only),
    ])

    # Concat full Korean Shorts-cadence narration
    n = len(chapters)
    concat_labels = "".join(f"[a{i}]" for i in range(n))
    voice_wav = tmp_dir / "voice_full.wav"
    run([
        "ffmpeg", "-y", "-v", "error",
        *audio_inputs,
        "-filter_complex", ";".join(audio_filters) + f";{concat_labels}concat=n={n}:v=0:a=1[vout]",
        "-map", "[vout]",
        str(voice_wav),
    ])

    total_sec = meta["total_sec"]
    bgm_wav = ep_dir / "bgm_epic.wav"
    mixed_m4a = tmp_dir / "mixed_full.m4a"
    # Shorts-level punchy BGM mix with smooth sidechain ducking under Korean voice!
    run([
        "ffmpeg", "-y", "-v", "error",
        "-i", str(voice_wav),
        "-stream_loop", "-1", "-i", str(bgm_wav),
        "-t", f"{total_sec:.2f}",
        "-filter_complex",
        f"[0:a]dynaudnorm=f=150:g=13,volume=1.12,asplit=2[v_main][v_sc];"
        f"[1:a]aresample=48000,aformat=channel_layouts=stereo,volume=0.34,afade=t=in:st=0:d=1.5,afade=t=out:st={max(0, total_sec-3.0):.2f}:d=3.0[bgm_raw];"
        f"[bgm_raw][v_sc]sidechaincompress=threshold=0.025:ratio=4.5:attack=25:release=320[bgm_ducked];"
        f"[v_main][bgm_ducked]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[out]",
        "-map", "[out]",
        "-c:a", "aac", "-b:a", "192k",
        str(mixed_m4a),
    ])

    out_mp4 = ep_dir / out_filename
    srt_path = ep_dir / "subtitles_en_full.srt"
    run([
        "ffmpeg", "-y", "-v", "error",
        "-i", str(video_only),
        "-i", str(mixed_m4a),
        "-i", str(srt_path),
        "-map", "0:v:0", "-map", "1:a:0", "-map", "2:s:0",
        "-c:v", "copy",
        "-c:a", "copy",
        "-c:s", "mov_text",
        "-metadata:s:a:0", "language=kor",
        "-metadata:s:s:0", "language=eng",
        "-metadata:s:s:0", "title=English",
        "-movflags", "+faststart",
        str(out_mp4),
    ])
    print(f"[{ep_key}] FULL MASTER COMPLETE -> {out_mp4} ({total_sec:.1f}s / {total_sec/60:.1f} min)")


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "all"
    if target in ("all", "ep01"):
        build_episode("ep01-hanshin", "EP01_한신_FULL_16x9.mp4", ep01_plan)
    if target in ("all", "ep02"):
        build_episode("ep02-qin-fall", "EP02_진제국멸망_FULL_16x9.mp4", ep02_plan)
