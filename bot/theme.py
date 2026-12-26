"""테마팩 선택 (층별 원하는 팩 / 난이도).

흐름 (한 번 호출에 한 단계만 하고 반환 → Runner가 다시 화면을 보고 호출):
  1) 난이도가 다르면 NORMAL/HARD 전환
  2) 원하는 팩이 보이면 → 팩 중상단을 잡고 아래로 드래그 (선택)
  3) 없으면 새로고침 (최대 3번)
  4) 그래도 없으면 '테마팩 관측' → 맨 왼쪽 팩의 회전 화살표 → 관측 팝업에서 스크롤로 찾아 교체
"""
from __future__ import annotations

import difflib
import logging
import random
import re
import time
from dataclasses import dataclass, field

from bot.imgio import crop_box
import cv2

import config
from bot import codes, controls, diagnostics, mapgraph, pack_log, packs, profiles
from bot.screen import Match, Screen

log = logging.getLogger("theme")

# (중심 x, 중심 y, 너비, 높이) — 1920x1080 기준. 클릭은 이 범위 안의 랜덤 지점.
POS = {
    "to_hard":        (1415, 80, 100, 35),    # NORMAL 화면에서 누르면 HARD로
    "to_normal":      (1310, 80, 100, 35),    # HARD 화면에서 누르면 NORMAL로
    "refresh":        (1625, 80, 230, 50),    # 새로고침
    "observe":        (280, 80, 185, 50),     # 테마팩 관측
    "first_arrow":    (410, 330, 55, 55),     # (관측 모드) 맨 왼쪽 팩의 회전 화살표
    "popup_rack":     (1320, 560, 700, 350),  # 관측 팝업 - 팩이 걸린 영역 (스크롤할 때 커서 둘 곳)
    "popup_ok":       (1185, 870, 340, 55),   # 관측 팝업 '확인'
    "popup_cancel":   (765, 870, 340, 55),    # 관측 팝업 '취소'
}
PACK_GRAB_SIZE = (130, 90)   # 팩을 잡는 범위 (중상단 근처에서 랜덤)
PACK_TITLE_Y = (630, 735)    # 팩 이름 글자가 있는 높이 범위
PACK_GRAB_Y = 430            # 드래그 시작: 팩 중상단
PACK_DRAG_DY = 380           # 아래로 끌 거리
PACK_SAME_X = 100            # 이름 줄의 가로 위치 차이가 이보다 작으면 같은 팩
FLOOR_BOX = (805, 150, 872, 203)  # 'N층' 글자 위치 (x1, y1, x2, y2)
FLOOR_TITLE_BOX = (780, 140, 1140, 212)   # 'N층 테마팩 선택' 제목 전체 (OCR용)
MAP_FLOOR_BOX = (55, 125, 300, 190)       # 지도 왼쪽 위 'N층 탐사 중' (OCR용)


def ocr_floor(frame, box, scale: float, quiet: bool = False) -> int | None:
    """'N층 ...' 글자를 OCR로 읽어 N. 못 읽으면 None."""
    from bot import ocr
    from bot.screen import bright
    x1, y1, x2, y2 = (int(v * scale) for v in box)
    crop = crop_box(frame, (x1,y1,x2,y2))
    if not crop.size:
        return None
    # 어두운 배경의 어두운 글자(빨간 지도의 '2층 탐사 중')는 그대로는 안 읽힘
    # → 밝기만 뽑아 대비를 끝까지 늘리고 3배로 키워서 읽음. 안 되면 다른 방식으로 한 번씩 더.
    norm = cv2.cvtColor(cv2.normalize(bright(crop), None, 0, 255, cv2.NORM_MINMAX), cv2.COLOR_GRAY2BGR)
    m, text = None, ""
    for img, up in ((norm, 3.0), (crop, 1.5), (norm, 2.0)):
        text = " ".join(l.text for l in ocr.read(img, None, upscale=up))
        # 실측 오독: '층' → '증'/'충', 지도 글꼴의 '1' → 'II' (예: '1증래마택선택', 'II증람사중')
        m = re.search(r"([0-9Il|!]+)\s*[층증충총]", text)
        if m:
            break
    if not m:
        if not quiet:
            log.info("층 글자 못 읽음: %r", text)
        return None
    tok = m.group(1)
    if all(ch in "Il|!1" for ch in tok):        # 1의 변형만 있으면 1층 ('II' 포함)
        return 1
    digits = "".join(ch for ch in tok if ch.isdigit())
    if not digits:
        return None
    n = int(digits[-1])                           # 앞에 붙은 잡글자 무시, 층은 한 자리
    return n if 1 <= n <= profiles.current().max_floor else None


@dataclass
class RunState:
    floor: int | None = None          # 이번 판에서 지금 고르는 층 (입장 시 1로 시작)
    stage_retries: dict[int, int] = field(default_factory=dict)
    refreshes: dict[int, int] = field(default_factory=dict)
    observe_failed: set[int] = field(default_factory=set)
    packs: dict[int, str] = field(default_factory=dict)
    owned: set[str] = field(default_factory=set)   # 이번 판에 테마팩 보상으로 고른 필수 기프트

    choice: pack_log.Choice | None = None          # 방금 고른 팩. 층이 바뀔 때 시간 기록이 가져간다

    arriving: int | None = None    # 팩을 고른 뒤 도착을 기다리는 층. 새 지도가 뜰 때까지 이전 층 지도가 남아 있다.
    arrived_at: float = 0.0        # 팩을 고른 시각 (monotonic)

    def start_new_run(self) -> None:
        self.arriving = self.choice = None
        self.floor = 1
        self.stage_retries.clear()
        self.refreshes.clear()
        self.observe_failed.clear()
        self.owned.clear()
        self.packs.clear()
        mapgraph.reset_plan()
        log.info("새 판 시작 → 1층")


run = RunState()


# ---------------- 도우미 ----------------
def _to_base(s: Screen, m: Match) -> tuple[int, int]:
    return (int((m.x - s.region["left"]) / s.scale), int((m.y - s.region["top"]) / s.scale))


def _at(s: Screen, key: str, delay: float = 0.6) -> None:
    controls.click_at(s.region, *POS[key], delay=delay)


def _fresh_frame(s: Screen):
    """커서를 치우고 애니메이션(팩 기울어짐 등)이 멈출 때까지 잠깐 기다린 뒤 캡처."""
    # 팩 위에 커서가 있으면 팩이 기울어져 인식 실패 → 팩 영역만 피해 살짝 비킴
    controls.park(s.region, avoid=[(180, 260, 1740, 900)])
    time.sleep(0.45)
    return s.grab()


def _theme_gone(s: Screen, timeout: float) -> bool:
    """테마팩 화면이 사라질 때까지 짧은 간격으로 확인."""
    from bot.states import State, is_state  # 순환 import 방지
    end = time.time() + timeout
    while time.time() < end:
        if not is_state(s, State.THEME_PACK, fast=True):
            return True
        time.sleep(0.03)
    return False


def _learn(s: Screen, name: str, frame, box) -> None:
    crop = crop_box(frame, box)
    if not crop.size:
        return
    if abs(s.scale - 1) > 0.01:
        crop = cv2.resize(crop, None, fx=1/s.scale, fy=1/s.scale, interpolation=cv2.INTER_CUBIC)
    if s.learn(name, crop):
        log.info("이미지로 저장: %s", name)
    else:
        codes.report("THM-205", "%s", name)


def detect_floor(s: Screen, frame) -> int | None:
    """'N층' 글자로 층 판별 (색이 NORMAL=파랑/HARD=노랑으로 달라서 윤곽선 매칭).

    템플릿이 없는 층은 이번 판 진행 기록(run.floor)으로 대신하고, OCR로 확인한 층의 글자는 템플릿으로 저장(자동 학습).
    """
    # 1) 제목 'N층 테마팩 선택'을 OCR로 읽음 — 가장 믿을 만함
    #    (예전엔 숫자 그림 비교를 먼저 했는데, 5층 그림이 없을 때 비슷한 3층 그림이 0.75를 넘겨 3층으로 오판)
    n = ocr_floor(frame, FLOOR_TITLE_BOX, s.scale, quiet=True)
    if n is not None:
        if run.floor != n:
            log.info("테마팩: 화면 글자로 층 확인 → %d층 (기록: %s)", n, run.floor)
            run.floor = n
    else:
        # 2) 기록된 층의 숫자 그림이 있으면 그 그림과 비교, 없으면 다른 층 그림과 엄격하게 비교
        best, best_score = None, 0.0
        for k in range(1, profiles.current().max_floor + 1):
            name = f"theme/floor_{k}"
            if not s.has_template(name):
                continue
            m = s.find(name, frame, threshold=0.0, edge=True)
            if m and m.score > best_score:
                best, best_score = k, m.score
        expected_known = run.floor is not None and s.has_template(f"theme/floor_{run.floor}")
        if best is not None and best_score >= (0.75 if expected_known else 0.9):
            if run.floor is not None and best != run.floor:
                log.info("테마팩: 숫자 그림은 %d층 (%.2f), 기록은 %s층", best, best_score, run.floor)
            return best

    if run.floor is not None:
        name = f"theme/floor_{run.floor}"
        # 배운 이미지는 다음 실행에도 남으므로 글자로 층을 확인했을 때만 저장 (기록이 틀렸으면 잘못 배움)
        if n is not None and not s.has_template(name):
            _learn(s, name, frame, [int(v * s.scale) for v in FLOOR_BOX])
        return run.floor
    return None


# 팩 템플릿 → 화면에 쓰인 이름 (템플릿이 없을 때 OCR로 찾는 용도)
PACK_NAMES = {
    "theme/pack_casino_poor": "카지노 푸어",
    "theme/pack_factory_automation": "공장 자동화",
    "theme/pack_hell_chicken": "헬스치킨",
    "theme/pack_emotion_entranced": "감정에 홀리는 것",
    "theme/pack_pierce_through": "꿰뚫을 것",
    "theme/pack_hate_despair": "증오와 절망",
    "theme/pack_line2": "2호선",
    "theme/pack_line4_sec3": "4호선 제 3 구간",
    "theme/pack_line4_sec4": "4호선 제 4 구간",
    "theme/pack_umi_da": "우.미.다",
    "theme/pack_bokgak": "20번구의 기적 BokGak",
    "theme/pack_line1": "1호선",
    "theme/pack_wedge": "새벽 뒤 꿰뚫어 오는 쐐기",
}
PACK_ALIASES: dict[str, list[str]] = {
    "theme/pack_casino_poor": ["카지노푸어"],
    "theme/pack_hell_chicken": ["헬스치킨", "헬스키친"],
    "theme/pack_emotion_entranced": ["감정에홀리는것", "감정에홀리는"],
    "theme/pack_pierce_through": ["꿰뚫을것", "꿰뚫는것"],
    "theme/pack_hate_despair": ["증오와절망"],
    "theme/pack_line2": ["2호선", "이호선"],
    "theme/pack_line4_sec3": ["4호선3구간"],
    "theme/pack_line4_sec4": ["4호선4구간"],
    "theme/pack_bokgak": ["20번구의기적", "20번구복각"],
    "theme/pack_wedge": ["꿰뚫어오는쐐기"],
}
PACK_OCR_BAND = (150, 620, 1780, 745)   # 팩 이름 줄 전체 (x1, y1, x2, y2)
OBSERVE_RACK_BAND = (840, 290, 1790, 810)


def _pack_matches(p: str, sq: str) -> bool:
    from bot import ocr
    names = [ocr.squash(PACK_NAMES[p])] if p in PACK_NAMES else []
    names.extend(ocr.squash(a) for a in PACK_ALIASES.get(p, []))
    if any(w in sq for w in names):
        return True
    return any(len(w) >= 5 and len(sq) >= 4 and
               [c for c in w if c.isdigit()] == [c for c in sq if c.isdigit()] and
               difflib.SequenceMatcher(None, w, sq).ratio() >= 0.75 for w in names)


def _wanted_packs(s: Screen, floor: int) -> list[str]:
    """이 층에서 고를 팩 (템플릿이 없어도 PACK_NAMES/PACK_ALIASES에 이름이 있으면 OCR로 찾을 수 있으니 포함)."""
    packs = list(profiles.current().floor_packs.get(floor, []))
    missing = [p for p in packs if not s.has_template(p)]
    if missing:
        log.info("%d층 팩 템플릿 없음 → 이름 글자(OCR)로 찾음: %s", floor,
                 ", ".join(PACK_NAMES.get(p, p) for p in missing))
    return [p for p in packs if s.has_template(p) or p in PACK_NAMES or p in PACK_ALIASES]


def _find_pack_ocr(s: Screen, frame, packs: list[str]) -> Match | None:
    """템플릿 없는 팩: 팩 이름 줄을 OCR로 읽어 찾고, 찾으면 그 글자를 템플릿으로 저장(다음부터는 빠르게)."""
    import os
    from bot import ocr
    todo = [p for p in packs if not s.has_template(p) and (p in PACK_NAMES or p in PACK_ALIASES)]
    if not todo:
        return None
    lines = ocr.read(frame, [v * s.scale for v in PACK_OCR_BAND])
    for p in todo:
        for ln in lines:
            sq = ocr.squash(ln.text)
            if _pack_matches(p, sq):
                bx, by = ln.cx / s.scale, ln.cy / s.scale
                x1, y1 = int(ln.x - 8), int(ln.y - 6)
                x2, y2 = int(ln.x + ln.w + 8), int(ln.y + ln.h + 6)
                if os.environ.get("LIMBUS_OFFLINE") != "1":
                    log.info("팩 '%s'을 글자로 찾음", PACK_NAMES.get(p, p))
                    _learn(s, p, frame, (x1, y1, x2, y2))
                return Match(p, int(s.region["left"] + bx * s.scale), int(s.region["top"] + by * s.scale),
                             1.0, int(x2 - x1), int(y2 - y1))
    return None


def _find_pack(s: Screen, frame, packs: list[str]) -> Match | None:
    lo, hi = PACK_TITLE_Y
    for p in packs:
        if not s.has_template(p):
            continue
        for m in sorted(s.find_all(p, frame, threshold=0.8), key=lambda m: -m.score):
            if lo <= _to_base(s, m)[1] <= hi:
                return m
    return _find_pack_ocr(s, frame, packs)


def current_difficulty(s: Screen, frame) -> str | None:
    """지금 난이도 표시가 HARD인지 NORMAL인지 — 색(노랑/파랑)이 아니라 글자 모양으로.
    두 글자 그림을 각각 대조해서 더 잘 맞는 쪽 (둘 다 0.8 미만이면 모름)."""
    scores = {}
    for key, name in (("hard", "theme/diff_hard"), ("normal", "theme/diff_normal")):
        m = s.find(name, frame, threshold=0.0) if s.has_template(name) else None
        scores[key] = m.score if m else 0.0
    best = max(scores, key=scores.get)
    return best if scores[best] >= 0.8 else None


# ---------------- 테마팩 선택 화면 ----------------
def best_pack_x(s: Screen, frame, floor: int | None, fast: bool) -> tuple[float | None, float, pack_log.Choice | None]:
    """팩 이름 줄을 글자로 읽어 (고를 팩의 가로 위치(1920 기준), 예상 시간 점수, 고른 팩).
    fast면 가장 빠를 팩(같으면 왼쪽), 아니면 가장 왼쪽 팩."""
    from bot import ocr
    lines = [ln for ln in ocr.read(frame, [v * s.scale for v in PACK_OCR_BAND])
             if sum('가' <= ch <= '힣' for ch in ln.text) >= 2]   # 한글 2자 이상 = 팩 이름 (잡음 줄 제외)
    if not lines:
        return None, 0.0, None
    columns: list[list] = []                     # 두 줄로 나뉜 이름은 가로 위치가 같으므로 한 팩으로 묶음
    for ln in sorted(lines, key=lambda l: l.cx):
        if columns and ln.cx - columns[-1][0].cx < PACK_SAME_X * s.scale:
            columns[-1].append(ln)
        else:
            columns.append([ln])
    names = [" ".join(l.text for l in sorted(c, key=lambda l: l.cy)) for c in columns]
    known = [packs.lookup(ocr.squash(n), floor) for n in names]

    def choice(i: int, score: float | None) -> pack_log.Choice:
        return pack_log.Choice(known[i].name if known[i] else "", names[i], profiles.current().floor_difficulty(floor),
                               score, tuple(names))

    if not fast:
        log.info("테마팩: 팩 이름 %s → 가장 왼쪽 '%s'", names, names[0])
        return columns[0][0].cx / s.scale, 0.0, choice(0, None)
    scores = [p.score if p else 0.0 for p in known]
    i = scores.index(min(scores))
    log.info("테마팩: 팩 이름 %s → %s층에서 가장 빠를 '%s' (%s)", names, floor, known[i].name if known[i] else names[i],
             ", ".join(f"{p.name} {v:+.0f}초" if p else f"{n} 모름" for n, p, v in zip(names, known, scores)))
    return columns[i][0].cx / s.scale, scores[i], choice(i, scores[i])


def on_theme_pack(s: Screen) -> None:
    """테마팩: 난이도(층별 설정 포함)를 맞추고 → 지정 팩 우선(없으면 새로고침→관측), 지정 없으면 가장 빠를 팩(노말) 또는 가장 왼쪽."""
    profile = profiles.current()
    if profile.strategy == "double_hole" and run.floor is not None and run.floor > profile.max_floor:
        raise codes.fail("THM-901")
    frame = _fresh_frame(s)
    floor = detect_floor(s, frame)
    want = profile.floor_difficulty(floor)

    # 1) 난이도
    cur = current_difficulty(s, frame)
    if cur is None and profiles.current().strategy == "double_hole":
        return
    if cur and cur != want:
        log.info("테마팩: 난이도 %s → %s", cur.upper(), want.upper())
        _at(s, "to_hard" if want == "hard" else "to_normal", 0.7)
        return

    # 2) 층별 목표 팩이 있으면: 화면 탐색 → 새로고침(최대 3회) → 테마팩 관측
    wanted = _wanted_packs(s, floor) if floor else []
    bx: float | None = None
    chosen = choice = None
    if wanted:
        double = profiles.current().strategy == "double_hole"

        def match(frame):
            if not double:
                return _find_pack(s, frame, wanted), None
            for pack in wanted:
                found = _find_pack(s, frame, [pack])
                if found is not None:
                    return found, pack
            return None, None

        m, chosen = match(frame)
        for _ in range(2):
            if m is not None:
                break
            time.sleep(0.5)
            frame = s.grab()
            m, chosen = match(frame)
        if m is not None:
            bx = _to_base(s, m)[0]
            name = PACK_NAMES.get(m.name, m.name)
            choice = pack_log.Choice(name, name, want)
            log.info("테마팩: %s층 목표 팩 발견 (%.0f) → 드래그", floor, bx)
        elif floor is not None and run.refreshes.get(floor, 0) < 3:
            run.refreshes[floor] = run.refreshes.get(floor, 0) + 1
            log.info("테마팩: %d층 목표 팩 없음 → 새로고침 (%d/3)", floor, run.refreshes[floor])
            _at(s, "refresh", 1.2)
            return
        elif floor is not None and floor not in run.observe_failed:
            log.info("테마팩: %d층 새로고침 후에도 목표 팩 없음 → 테마팩 관측", floor)
            _at(s, "observe", 0.7)
            _at(s, "first_arrow", 0.8)
            return

    # 3) 지정 팩이 없거나 관측도 실패했으면 가장 빠를 팩 또는 가장 왼쪽 팩
    if bx is None:
        bx, score, choice = best_pack_x(s, frame, floor, profile.fast_packs)
        for i in range(4):
            if bx is not None and not (score > packs.SLOW_SCORE and i < 2):   # 느린 팩만 읽혔으면 놓친 이름이 있는지 확인
                break
            time.sleep(0.6)
            frame = s.grab()
            again, again_score, again_choice = best_pack_x(s, frame, floor, profile.fast_packs)
            if again is not None:
                bx, score, choice = again, again_score, again_choice
        diagnostics.evidence("theme_pack", frame, category="theme")
    if bx is None:
        if not (current_difficulty(s, frame) or ocr_floor(frame, FLOOR_TITLE_BOX, s.scale, quiet=True)):
            return
        codes.report("THM-201")
        bx = 350.0
    x1, y1 = controls.to_screen(s.region, bx, PACK_GRAB_Y)
    x2, y2 = controls.to_screen(s.region, bx, PACK_GRAB_Y + PACK_DRAG_DY)
    gw, gh = (v * s.scale for v in PACK_GRAB_SIZE)
    controls.drag(x1, y1, x2, y2, delay=0.05, grab_w=gw, grab_h=gh)
    if _theme_gone(s, timeout=3.0):
        run.choice = choice or pack_log.Choice("", "", want)
        if floor is not None:
            run.floor = floor + 1
            if chosen:
                run.packs[floor] = chosen
        elif run.floor is not None:
            run.floor += 1
        run.arriving, run.arrived_at = floor, time.monotonic()
        mapgraph.reset_plan()      # 새 층 = 새 지도 → 경로 다시 계산
        log.info("테마팩 선택 완료 (%s층)", floor if floor is not None else "?")
    else:
        codes.report("THM-202")


# ---------------- 테마팩 관측 팝업 ----------------
def _unavailable(s: Screen, frame, m: Match) -> bool:
    """팩 이름 위쪽(약 185px)에 빨간 '선택 불가' 표시가 붙어 있는지."""
    if not s.has_template("theme/observe_unavailable"):
        return False
    px, py = _to_base(s, m)
    for lab in s.find_all("theme/observe_unavailable", frame, threshold=0.8):
        lx, ly = _to_base(s, lab)
        if abs(lx - px) < 60 and 140 <= py - ly <= 230:
            return True
    return False


def on_theme_observe(s: Screen) -> None:
    from bot import ocr
    floor = run.floor
    packs = _wanted_packs(s, floor) if floor else []
    if not packs:
        codes.report("THM-203")
        _at(s, "popup_cancel", 1.0)
        return

    bx, by, bw, bh = POS["popup_rack"]
    rx, ry = controls.to_screen(s.region, bx, by)
    rw, rh = bw * s.scale, bh * s.scale
    controls.hover(rx, ry, rw, rh)
    time.sleep(0.4)
    for direction in (-1, +1):            # 아래로 훑고, 없으면 위로
        for _ in range(12):
            frame = s.grab()
            for p in packs:
                if not s.has_template(p):
                    continue
                m = s.find_scaled(p, frame)
                if m and _unavailable(s, frame, m):
                    log.info("관측 팝업: %s 있지만 '선택 불가' → 건너뜀", p)
                    m = None
                if m:
                    log.info("관측 팝업: %s 발견 (%.2f) → 교체", p, m.score)
                    controls.click_match(m, delay=0.3)
                    _at(s, "popup_ok", 0.8)
                    return
            # 템플릿 없는 팩도 관측 선반 OCR로 찾아 교체
            lines = ocr.read(frame, [v * s.scale for v in OBSERVE_RACK_BAND])
            unavail = ([_to_base(s, lab) for lab in s.find_all("theme/observe_unavailable", frame, threshold=0.8)]
                       if s.has_template("theme/observe_unavailable") else [])
            for p in packs:
                for ln in lines:
                    if not _pack_matches(p, ocr.squash(ln.text)):
                        continue
                    px, py = ln.cx / s.scale, ln.cy / s.scale
                    if any(abs(lx - px) < 70 and 40 <= py - ly <= 230 for lx, ly in unavail):
                        log.info("관측 팝업(OCR): %s '선택 불가' → 건너뜀", PACK_NAMES.get(p, p))
                        continue
                    log.info("관측 팝업(OCR): %s 발견 → 교체", PACK_NAMES.get(p, p))
                    controls.click_at(s.region, px, py - 60, 110, 160, delay=0.3)
                    _at(s, "popup_ok", 0.8)
                    return
            controls.scroll(direction * 2)
            time.sleep(0.5)
            if random.random() < 0.3:          # 가끔 커서를 살짝 옮김 (가만히 있는 손은 없음)
                controls.hover(rx, ry, rw, rh)

    codes.report("THM-204", "%s층", floor)
    run.observe_failed.add(floor)
    _at(s, "popup_cancel", 1.0)
