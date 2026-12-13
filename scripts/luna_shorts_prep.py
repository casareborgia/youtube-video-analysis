"""루나 쇼츠 한 편 준비 (월·수, 옵트 SNS 2팀에서 실행, LLM 미사용, 과금 없음).

컴필레이션 중심으로 바꾼 뒤(2026-11-14) 쇼츠가 멈췄다. 이미 공개된 컴필레이션에 실린 곡 가운데
쇼츠를 아직 올리지 않은 가장 최근 곡 하나를 골라, 하이라이트 구간을 잘라 세로 영상으로 렌더하고
'올릴 차례' 표시(shorts.queued_at)를 남긴다. 업로드는 하지 않는다 — SNS 봇이 텔레그램 승인 뒤
화·목 21:00 예약으로 올린다.

이미 승인을 기다리는 쇼츠가 있으면 아무것도 하지 않는다(한 번에 한 편만 쌓인다).

  python scripts/luna_shorts_prep.py            # 한 편 준비
  python scripts/luna_shorts_prep.py --dry-run  # 고를 곡만 보여 준다
"""
import argparse
import glob
import json
import os
import sys
import time

ROOT = os.getcwd() if os.path.exists(os.path.join(os.getcwd(), "luna_engine.py")) else \
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import luna_engine  # noqa: E402

SHORTS_SECONDS = 45


def all_tracks(luna_dir=None) -> list:
    found = []
    for path in glob.glob(os.path.join(luna_dir or luna_engine.LUNA_DIR, "*", "meta.json")):
        try:
            with open(path, encoding="utf-8") as f:
                found.append(json.load(f))
        except (OSError, ValueError):
            continue
    return found


def _shorts(track: dict) -> dict:
    return track.get("shorts") or {}


def uploaded(track: dict) -> bool:
    return bool((_shorts(track).get("youtube") or {}).get("video_id"))


def waiting(tracks: list) -> list:
    """준비해 두었고 아직 올리지 않은 쇼츠."""
    return [t for t in tracks if _shorts(t).get("queued_at") and not uploaded(t)]


def candidates(tracks: list, link=luna_engine.compilation_link) -> list:
    """쇼츠를 올린 적 없고, 음원이 있고, 공개된 컴필레이션에 실린 곡. 최근 곡부터."""
    out = []
    for t in tracks:
        audio = t.get("audio_file") or ""
        if uploaded(t) or t.get("uploaded_video_id") or not audio or not os.path.exists(audio):
            continue
        url = link(t.get("track_id"))
        if url:
            out.append((t, url))
    return sorted(out, key=lambda pair: float(pair[0].get("created_at") or 0), reverse=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    tracks = all_tracks()
    held = waiting(tracks)
    if held:
        t = held[0]
        print(f"이미 승인을 기다리는 쇼츠가 있어 새로 만들지 않습니다: {t.get('track_id')} {t.get('title')}")
        return 0
    picks = candidates(tracks)
    if not picks:
        print("쇼츠로 만들 곡이 없습니다(공개된 컴필레이션에 실린, 쇼츠를 올리지 않은 곡이 없음).")
        return 0
    track, url = picks[0]
    print(f"고른 곡: {track['track_id']} {track.get('title')} · 풀버전 링크 {url} · 남은 후보 {len(picks) - 1}곡")
    if args.dry_run:
        print("[시험] 자르기·렌더를 하지 않았습니다.")
        return 0
    track = luna_engine.extract_audio_highlight(track, duration=SHORTS_SECONDS)
    track = luna_engine.render_luna_shorts_video(track)
    video = _shorts(track).get("video_file") or ""
    if not video or not os.path.exists(video):
        print(f"렌더 결과 영상이 없습니다: {video}")
        return 1
    shorts = dict(_shorts(track))
    shorts["queued_at"] = time.time()
    track["shorts"] = shorts
    luna_engine.save_track(track)
    print(f"준비 끝: {video}. SNS 봇이 텔레그램 승인 카드를 보냅니다(화·목 21:00 예약).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
