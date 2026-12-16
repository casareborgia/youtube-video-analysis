#!/usr/bin/env python3
"""루나 주간 컴필레이션 편성기 — 목적 중심 테마, 90분 (2026-12-17).

예전에는 강화학습시뮬레이터(own_channel/compilations.py)의 편성기를 실행해 후보를 받았다.
사용자가 시뮬레이터를 쓰지 않기로 하면서(학습 정책은 한 번도 쓰이지 않음) 편성 규칙을 이 저장소로 옮기고,
테마를 장르(도시의 밤·감성 보컬·연주곡)에서 듣는 목적(공부·집중 / 수면 / 독서·휴식 / 밤 드라이브)으로 바꿨다.

규칙 (시뮬레이터에서 그대로 가져옴)
- 곡당 컴필레이션 사용은 최대 2회(제목 단위). 이전 컴필레이션 설명란의 트랙리스트로 센다.
- 최근 recent_days(기본 28일) 안에 공개한 컴필레이션에 쓴 곡은 빼고, 모자라면 14일·0일로 줄여 다시 해 본다.
- 덜 쓴 곡 먼저, 순서는 앞 3곡 뒤로 같은 무드가 붙지 않게 번갈아 둔다.
바뀐 것
- 테마 = 목적. 한 곡이 여러 목적에 들어갈 수 있다(피아노 연주곡은 공부·집중에도 수면에도 맞는다). 장르는 채널 안의 것만.
- 길이: 목표 5400초(90분), 최소 4800초(80분).
- 이번 주 테마: 최신 '다음 편 카드'(SNS 2팀 트렌드 분석, _벤치마킹/카드/<날짜>-luna.json)의 목적 1위.
  카드가 없거나 14일보다 오래됐거나 그 목적의 후보가 없으면 None → 부르는 쪽이 같은 확률로 고른다.

사용:
  python luna_planner.py candidates --first-date 2026-12-26 --out-dir /tmp/x   → compilation_candidates_<날짜>.json (종료 코드 4 = 후보 없음)
  python luna_planner.py focus --first-date 2026-12-26                          → {"theme", "source", "card", ...} 한 줄 JSON
"""

import argparse
import dataclasses
import datetime as dt
import glob
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent
LUNA_DIR = BASE_DIR / "data" / "luna_music"
COMPILATIONS_DIR = BASE_DIR / "data" / "luna_compilations"
CARDS_DIR = Path(os.environ.get("LUNA_TREND_CARDS", "/Volumes/Archive/OPCT/SNS자동화2팀/_벤치마킹/카드"))

TARGET_S = 5400
MIN_S = 4800
OVERSHOOT_S = 300
MAX_USES = 2
RECENT_DAYS = 28
CARD_MAX_AGE_DAYS = 14

# 목적 테마 → 장르 낱말(meta.genre 소문자 일부), 보컬 조건(instrumental | any). 한 곡이 여러 테마에 들 수 있다.
THEMES: Dict[str, Dict[str, Any]] = {
    "study_focus": {"label": "공부·집중", "genres": ("piano", "lo-fi", "lofi", "chillhop", "jazz", "ambient"), "vocals": "instrumental"},
    "sleep": {"label": "수면", "genres": ("sleep", "meditation", "ambient", "piano"), "vocals": "instrumental"},
    "reading_rest": {"label": "독서·휴식", "genres": ("jazz", "acoustic", "folk", "piano", "lo-fi", "lofi", "chillhop"), "vocals": "any"},
    "night_drive": {"label": "밤 드라이브", "genres": ("city pop", "citypop", "synthwave", "cyberpunk", "r&b"), "vocals": "any"},
}
# 카드의 목적 낱말 → 테마
PURPOSE_THEME = {"공부·집중": "study_focus", "작업": "study_focus", "수면": "sleep", "명상": "sleep",
                 "독서": "reading_rest", "휴식": "reading_rest", "아침": "reading_rest", "카페": "reading_rest", "산책": "reading_rest",
                 "드라이브": "night_drive"}
_WS = re.compile(r"[^0-9a-z가-힣]+")


def norm_title(title: str) -> str:
    return _WS.sub("", (title or "").lower())


@dataclasses.dataclass
class Track:
    track_id: str
    title: str
    genre: str
    mood: str
    duration_s: int
    audio_path: Optional[str]
    video_id: Optional[str]
    vocal: bool
    prior_uses: int = 0


@dataclasses.dataclass
class Compilation:
    theme: str
    label: str
    tracks: List[Track]
    reused: int

    @property
    def duration_s(self) -> int:
        return sum(t.duration_s for t in self.tracks)


def _is_vocal(meta: dict) -> bool:
    if meta.get("audio_has_vocals") is True or str(meta.get("audio_has_vocals")) == "True":
        return True
    if meta.get("audio_has_vocals") in (False, "False"):
        return False
    lyrics = meta.get("lyrics")
    return str(meta.get("has_lyrics")) == "True" and bool(lyrics) and str(lyrics) != "None"


def load_tracks(luna_dir: Path = LUNA_DIR) -> List[Track]:
    tracks = []
    for f in sorted(glob.glob(str(Path(luna_dir) / "luna_*" / "meta.json"))):
        try:
            meta = json.loads(Path(f).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        folder = Path(f).parent
        audio = next((str(folder / n) for n in ("audio_mastered.wav", "audio.mp3", "audio_raw.mp3") if (folder / n).exists()), None)
        try:
            dur = int(float(meta.get("duration_seconds") or 0))
        except (TypeError, ValueError):
            dur = 0
        if not dur or not audio or not meta.get("track_id"):
            continue
        tracks.append(Track(track_id=meta["track_id"], title=meta.get("title") or meta["track_id"], genre=meta.get("genre") or "",
                            mood=meta.get("mood") or "", duration_s=dur, audio_path=audio,
                            video_id=meta.get("uploaded_video_id"), vocal=_is_vocal(meta)))
    return tracks


def themes_of(track: Track) -> List[str]:
    g = track.genre.lower()
    out = []
    for theme, spec in THEMES.items():
        if any(k in g for k in spec["genres"]) and (spec["vocals"] == "any" or not track.vocal):
            out.append(theme)
    return out


def tracklist_titles(text: str) -> List[str]:
    out = []
    for line in (text or "").splitlines():
        m = re.match(r"^\s*(?:\d{1,2}:)?\d{1,2}:\d{2}\s+(.+?)\s*★?\s*$", line)
        if m:
            out.append(m.group(1).rstrip("★ ").strip())
    return out


def _released_metadata(folder: Path) -> List[Path]:
    """실제로 나간 컴필레이션만: 주간 준비 폴더(decision.json 있음)는 upload_result.json 이 있을 때만 센다."""
    return [p for p in sorted(Path(folder).glob("*/youtube_metadata.json"))
            if not (p.parent / "decision.json").exists() or (p.parent / "upload_result.json").exists()]


def dated_descriptions(folder: Path = COMPILATIONS_DIR) -> List[Tuple[Optional[dt.date], str]]:
    if not folder or not Path(folder).exists():
        return []
    out = []
    for meta_path in _released_metadata(folder):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            result = meta_path.parent / "upload_result.json"
            raw = json.loads(result.read_text(encoding="utf-8")).get("publish_at") if result.exists() else None
        except (OSError, ValueError):
            continue
        raw = raw or meta.get("publish_date")
        try:
            day = dt.date.fromisoformat(str(raw)[:10]) if raw else None
        except ValueError:
            day = None
        out.append((day, meta.get("youtube_description", "")))
    for p in sorted(Path(folder).glob("youtube_metadata.txt")):
        out.append((None, p.read_text(encoding="utf-8")))
    return out


def count_uses(tracks: List[Track], descriptions: Iterable[str]) -> Dict[str, int]:
    by_title = {norm_title(t.title): t.track_id for t in tracks}
    uses: Dict[str, int] = defaultdict(int)
    for text in descriptions:
        seen = set()
        for title in tracklist_titles(text):
            tid = by_title.get(norm_title(title))
            if tid is not None and tid not in seen:
                seen.add(tid)
                uses[tid] += 1
    return dict(uses)


def _order(chosen: List[Track], head: int = 3) -> List[Track]:
    """새 곡(덜 쓴 곡)을 앞에, 그 뒤로 같은 무드가 붙지 않게 번갈아 둔다."""
    ranked = sorted(chosen, key=lambda t: (t.prior_uses, t.track_id))
    out, rest = ranked[:head], ranked[head:]
    while rest:
        prev = out[-1].mood if out else None
        pick = next((t for t in rest if t.mood != prev), rest[0])
        out.append(pick)
        rest.remove(pick)
    return out


def plan_theme(tracks: List[Track], theme: str, *, target_s: int = TARGET_S, min_s: int = MIN_S,
               max_uses: int = MAX_USES, exclude_titles: Iterable[str] = ()) -> Optional[Compilation]:
    """테마 하나의 후보. 채울 곡이 min_s 보다 모자라면 None."""
    excluded = set(exclude_titles)
    uses: Dict[str, int] = defaultdict(int)
    for t in tracks:
        uses[norm_title(t.title)] = max(uses[norm_title(t.title)], t.prior_uses)
    pool = [t for t in tracks if theme in themes_of(t) and uses[norm_title(t.title)] < max_uses
            and norm_title(t.title) not in excluded]
    pool.sort(key=lambda t: (uses[norm_title(t.title)], t.track_id))
    chosen, total, titles = [], 0, set()
    for t in pool:
        if total >= target_s:
            break
        if norm_title(t.title) in titles or total + t.duration_s > target_s + OVERSHOOT_S:
            continue
        chosen.append(t)
        titles.add(norm_title(t.title))
        total += t.duration_s
    if total < min_s:
        return None
    return Compilation(theme=theme, label=THEMES[theme]["label"], tracks=_order(chosen),
                       reused=sum(1 for t in chosen if t.prior_uses > 0))


def candidates(first_date: dt.date, *, luna_dir: Path = LUNA_DIR, comp_dir: Path = COMPILATIONS_DIR,
               recent_days: int = RECENT_DAYS, target_s: int = TARGET_S, min_s: int = MIN_S) -> List[Compilation]:
    """이번 공개일의 테마별 후보 1개씩. 최근 곡 빼기를 28→14→0일로 줄여 가며, 테마마다 처음 되는 기간으로 만든다."""
    tracks = load_tracks(luna_dir)
    dated = dated_descriptions(comp_dir)
    uses = count_uses(tracks, [text for _, text in dated])
    for t in tracks:
        t.prior_uses = uses.get(t.track_id, 0)
    out = []
    for theme in THEMES:
        for days in sorted({recent_days, min(recent_days, 14), 0}, reverse=True):
            since = first_date - dt.timedelta(days=days)
            recent = [text for day, text in dated if day is not None and since <= day <= first_date] if days else []
            plan = plan_theme(tracks, theme, target_s=target_s, min_s=min_s,
                              exclude_titles={norm_title(x) for text in recent for x in tracklist_titles(text)})
            if plan:
                out.append(plan)
                break
    return out


def fmt_time(seconds: int) -> str:
    h, rem = divmod(int(seconds), 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def payload(plans: List[Compilation], publish_date: str) -> List[Dict[str, Any]]:
    out = []
    for plan in plans:
        t0, items = 0, []
        for t in plan.tracks:
            items.append({"start": fmt_time(t0), "track_id": t.track_id, "title": t.title, "audio_path": t.audio_path,
                          "duration_s": t.duration_s, "first_release": not t.video_id})
            t0 += t.duration_s
        out.append({"week": 1, "publish_date": publish_date, "theme": plan.theme, "label": plan.label,
                    "duration_s": plan.duration_s, "reused": plan.reused, "tracks": items})
    return out


def latest_card(today: dt.date, cards_dir: Path = CARDS_DIR, max_age_days: int = CARD_MAX_AGE_DAYS) -> Optional[Path]:
    found = []
    for p in Path(cards_dir).glob("*-luna.json") if Path(cards_dir).is_dir() else []:
        try:
            day = dt.date.fromisoformat(p.name[:10])
        except ValueError:
            continue
        if 0 <= (today - day).days <= max_age_days:
            found.append((day, p))
    return max(found)[1] if found else None


def card_purposes(card: Dict[str, Any]) -> List[str]:
    top = (((card.get("axes") or {}).get("purpose") or {}).get("top")) or []
    return [str(t.get("value")) for t in top if t.get("value")]


# 카드의 계절 → 제목 앞 장면 말 (고정 표, 남의 문장을 쓰지 않는다). 2026-12-17 W2.
SEASON_PREFIX = {"겨울": "겨울밤", "크리스마스": "크리스마스 밤", "연말": "한 해를 보내는 연말 밤",
                 "봄": "봄밤", "여름": "여름밤", "가을": "가을밤", "비": "비 오는 밤"}
SEASON_MONTHS = {"겨울": (12, 1, 2), "크리스마스": (12,), "연말": (12,), "봄": (3, 4, 5), "여름": (6, 7, 8), "가을": (9, 10, 11)}
SCENE_MIN_SHARE = 0.25


def season_fits(season: str, day: dt.date) -> bool:
    if season == "크리스마스":
        return day.month == 12 and day.day <= 25
    months = SEASON_MONTHS.get(season)
    return months is None or day.month in months


def card_title_scene(publish_date: str, today: Optional[dt.date] = None, cards_dir: Path = CARDS_DIR) -> Optional[str]:
    """최신 카드의 계절(+눈)을 제목 앞 말로. 공개일과 계절이 안 맞거나 카드가 없으면 None."""
    path = latest_card(today or dt.date.today(), cards_dir)
    if path is None:
        return None
    try:
        axes = json.loads(path.read_text(encoding="utf-8")).get("axes") or {}
    except (OSError, ValueError, AttributeError):
        return None
    day = dt.date.fromisoformat(publish_date)
    for t in (axes.get("season_event") or {}).get("top") or []:
        season = str(t.get("value"))
        if season in ("없음", "none"):
            continue
        if float(t.get("share") or 0) < SCENE_MIN_SHARE or season not in SEASON_PREFIX or not season_fits(season, day):
            continue
        weather = " ".join(str(w.get("value")) for w in ((axes.get("time_weather") or {}).get("top") or [])[:1])
        if season == "겨울" and "눈" in weather:
            return "눈 내리는 겨울밤"
        return SEASON_PREFIX[season]
    return None


def card_theme(themes_available: Iterable[str], today: dt.date, cards_dir: Path = CARDS_DIR) -> Dict[str, Any]:
    """카드의 목적 순서대로, 후보가 있는 첫 테마. 없으면 theme=None 과 까닭."""
    available = list(themes_available)
    path = latest_card(today, cards_dir)
    if path is None:
        return {"theme": None, "source": "no_card", "card": None}
    try:
        card = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"theme": None, "source": "bad_card", "card": str(path)}
    purposes = card_purposes(card)
    for purpose in purposes:
        theme = PURPOSE_THEME.get(purpose)
        if theme and theme in available:
            return {"theme": theme, "source": "trend_card", "card": str(path), "purpose": purpose, "purposes": purposes}
    return {"theme": None, "source": "card_no_match", "card": str(path), "purposes": purposes}


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="루나 주간 컴필레이션 편성기 (목적 중심, 90분)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("candidates")
    c.add_argument("--first-date", type=dt.date.fromisoformat, required=True)
    c.add_argument("--out-dir", type=Path, required=True)
    c.add_argument("--luna-dir", type=Path, default=LUNA_DIR)
    c.add_argument("--past-compilations", type=Path, default=COMPILATIONS_DIR)
    f = sub.add_parser("focus")
    f.add_argument("--first-date", type=dt.date.fromisoformat, required=True)
    f.add_argument("--luna-dir", type=Path, default=LUNA_DIR)
    f.add_argument("--past-compilations", type=Path, default=COMPILATIONS_DIR)
    f.add_argument("--today", type=dt.date.fromisoformat, default=None)
    args = ap.parse_args(argv)
    plans = candidates(args.first_date, luna_dir=args.luna_dir, comp_dir=args.past_compilations)
    if args.cmd == "candidates":
        args.out_dir.mkdir(parents=True, exist_ok=True)
        js = args.out_dir / f"compilation_candidates_{args.first_date.isoformat()}.json"
        js.write_text(json.dumps(payload(plans, args.first_date.isoformat()), indent=2, ensure_ascii=False), encoding="utf-8")
        for plan in plans:
            print(f"  {plan.theme}: {len(plan.tracks)}곡 {fmt_time(plan.duration_s)}, 재사용 {plan.reused}")
        print(f"후보 {len(plans)}개: {js}")
        return 0 if plans else 4
    pick = card_theme([p.theme for p in plans], args.today or dt.date.today())
    pick["candidates"] = [{"theme": p.theme, "tracks": len(p.tracks), "reused": p.reused, "duration_s": p.duration_s} for p in plans]
    print(json.dumps(pick, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
