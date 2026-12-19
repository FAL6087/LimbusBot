"""구멍런 전용 전투 컨트롤러 (1~3층·일반전: '구멍' 오버클록 / 4~5층 보스: 1~2턴 '구멍' 각성 + 타겟 드래그)."""
from __future__ import annotations

import logging
import re

import cv2
import random
import time
from typing import Callable

import numpy as np

from bot import controls, digits, mapgraph, ocr, shop, theme
from bot.imgio import clamp_box, crop_box
from bot.screen import WAIT_POLL, Screen, change
from bot.states import State, is_state

log = logging.getLogger("hole_battle")

PORTRAIT_DEFAULT = (960.0, 972.0)     # 1인 편성 파우스트 초상화 기본 중심 (1920 기준)
SLOT_Y = 855.0                        # 초상화 바로 위 스킬/에고 슬롯 높이
LOWER_SKILL_Y = 886.0
SKILL_COLUMN_STEP = 110.0
EGO_RIGHT_CARD = (1152.0, 518.0)      # E.G.O 선택창 오른쪽 카드('구멍') 기본 위치
BOSS_SLOT_DEFAULT = (1250.0, 380.0)   # 보스 부위/스킬 슬롯 기본 위치
BATTLE_GEAR_OFFSET = (-142, 26)       # 승률 버튼 → 왼쪽 주황 'START' 톱니바퀴


def find_solo_portrait(s: Screen, frame: np.ndarray) -> tuple[float, float]:
    """하단 수감자 초상화 중심 (1920 기준 x, y) 탐색."""
    sc = s.scale
    if s.has_template("battle/p_myo_leader"):
        best = None
        for m in s.find_all("battle/p_myo_leader", frame, threshold=0.72):
            bx = (m.x - s.region["left"]) / sc
            by = (m.y - s.region["top"]) / sc
            if by >= 880 and (best is None or m.score > best[0]):
                best = (m.score, bx, by)
        if best is not None:
            return best[1], best[2]

    bounds = clamp_box(frame, (450 * sc, 920 * sc, 1470 * sc, 1030 * sc))
    if bounds:
        x1, y1, x2, y2 = bounds
        patch = frame[y1:y2, x1:x2]
        if patch.size:
            b, g, r = patch[:, :, 0], patch[:, :, 1], patch[:, :, 2]
            mask = (r > 130) & (g > 75) & (b < 110)
            ys, xs = np.where(mask)
            if len(xs) >= max(40, int(60 * sc * sc)):
                return (x1 + float(xs.mean())) / sc, (y1 + float(ys.mean())) / sc
    return PORTRAIT_DEFAULT


def find_hole_ego_card(s: Screen, frame: np.ndarray) -> tuple[float, float]:
    """열린 E.G.O 선택창에서 '구멍(le trou / 부셰)' 카드 중심 찾기 (기본: 오른쪽 카드)."""
    sc = s.scale
    box = [v * sc for v in (450, 260, 1480, 760)]
    for lines in (ocr.read(frame, box), ocr.read_bright(frame, box)):
        for ln in lines:
            sq = ocr.squash(ln.text).lower()
            if any(k in sq for k in ("구멍", "trou", "boucher", "부셰", "waw")):
                cx = ln.cx / sc
                cy = max(400.0, min(640.0, ln.cy / sc + 60.0))
                return cx, cy
    return EGO_RIGHT_CARD


def find_enemy_target(s: Screen, frame: np.ndarray) -> tuple[float, float]:
    """집중 전투(보스전)에서 가장 왼쪽(속도가 빠른) 적 슬롯 중심 (1920 기준)."""
    sc = s.scale
    cands: list[tuple[float, float]] = []
    if s.has_template("battle/enemy_slot"):
        for m in s.find_all("battle/enemy_slot", frame, threshold=0.72):
            bx = (m.x - s.region["left"]) / sc
            by = (m.y - s.region["top"]) / sc
            if 800 <= bx <= 1800 and 150 <= by <= 660:
                cands.append((bx, by))
    if cands:
        return min(cands, key=lambda pt: pt[0])
    return BOSS_SLOT_DEFAULT


def is_turn_one(s: Screen, frame: np.ndarray) -> bool:
    """현재 1턴인지 확인."""
    if s.has_template("battle/turn_1") and s.exists("battle/turn_1", frame) is True:
        return True
    sc = s.scale
    txt = ocr.squash(" ".join(ln.text for ln in ocr.read_bright(frame, [v * sc for v in (60, 70, 150, 165)])))
    return txt in ("1", "11", "I")


def is_focused_battle(s: Screen, frame: np.ndarray) -> bool:
    """집중 전투(보스전 등 부위 지정 가능) 여부."""
    if s.has_template("battle/focus_lens") and s.exists("battle/focus_lens", frame) is True:
        return True
    return mapgraph.last_node_kind == "boss"


def _overlay_open(s: Screen, before: np.ndarray, after: np.ndarray) -> tuple[bool, tuple[float, float]]:
    sc = s.scale
    box = [v * sc for v in (450, 260, 1480, 760)]
    for lines in (ocr.read(after, box),):
        for ln in lines:
            sq = ocr.squash(ln.text).lower()
            if any(k in sq for k in ("구멍", "trou", "boucher", "부셰", "waw", "표상", "침식")):
                card = find_hole_ego_card(s, after)
                return True, card
    if change(before, after) >= 3.0:
        return True, find_hole_ego_card(s, after)
    return False, EGO_RIGHT_CARD


def _wait_prep_gone(s: Screen, timeout: float) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if is_state(s, State.BATTLE_PREP, fast=True) is not True:
            return True
        time.sleep(WAIT_POLL)
    return False


def _start_gear(s: Screen, frame):
    for name in ("battle/winrate_button", "battle/winrate_button_any", "battle/winrate_button_hover"):
        if s.has_template(name):
            m = s.find(name, frame, threshold=0.82)
            if m:
                return (int(m.x + BATTLE_GEAR_OFFSET[0] * s.scale),
                        int(m.y + BATTLE_GEAR_OFFSET[1] * s.scale))
    return None


def _click_start_gear(s: Screen) -> bool:
    point = _start_gear(s, s.grab())
    if point is None:
        return False
    log.info("구멍런 전투: START 톱니 클릭 (%d, %d)", *point)
    controls.click(*point, delay=0.2, w=80 * s.scale, h=80 * s.scale)
    return True


def run_turn(s: Screen, fallback_auto: Callable[[Screen], None]) -> None:
    """구멍런 한 턴 실행. E.G.O 창 열기 실패 등 예외 시 P+Enter 폴백."""
    s.focus()
    time.sleep(random.uniform(0.18, 0.28))
    frame = s.grab()
    floor = shop.current_floor()
    focused = is_focused_battle(s, frame)
    turn1 = is_turn_one(s, frame)
    use_awakening = floor is not None and floor >= 4 and focused
    px, py = find_solo_portrait(s, frame)

    log.info("구멍런 전투: %s층 %s %s (%s)",
             floor if floor else "?",
             "집중전" if focused else "일반전",
             "1턴" if turn1 else "2턴+",
             "각성 구멍" if use_awakening else "오버클록 구멍")

    if use_awakening and not turn1:
        # 2턴 보스전: 먼저 P로 슬롯2~를 채운 뒤, 슬롯1을 각성 부셰로 교체해 1순위로 공격
        controls.press("p", delay=0.25)
        frame = s.grab()

    controls.hold_at(s.region, px, py, duration=0.65, w=70, h=70, delay=0.25)
    ov = s.grab()
    opened, (ex, ey) = _overlay_open(s, frame, ov)
    if not opened:
        log.info("구멍런 전투: E.G.O 선택창 미열림 → P+Enter 폴백")
        fallback_auto(s)
        return

    if use_awakening:
        controls.click_at(s.region, ex, ey, 180, 220, delay=0.35)
    else:
        controls.hold_at(s.region, ex, ey, duration=0.85, w=180, h=220, delay=0.35)

    controls.park(s.region, avoid=[(550, 720, 1380, 1060)])

    slot1_x = px if turn1 else (px - 65.0)
    if focused:
        tx, ty = find_enemy_target(s, s.grab())
        sx1, sy1 = controls.to_screen(s.region, slot1_x, SLOT_Y)
        sx2, sy2 = controls.to_screen(s.region, tx, ty)
        controls.drag(sx1, sy1, sx2, sy2, delay=0.25, grab_w=50, grab_h=50)
    elif not turn1:
        sx1, sy1 = controls.to_screen(s.region, px - 65.0, SLOT_Y)
        sx2, sy2 = controls.to_screen(s.region, px + 65.0, SLOT_Y)
        controls.drag(sx1, sy1, sx2, sy2, delay=0.20, grab_w=50, grab_h=50)
    else:
        controls.click_at(s.region, slot1_x, SLOT_Y, 55, 55, delay=0.15)

    controls.press("enter", delay=0.2)
    if _wait_prep_gone(s, 0.9):
        return
    if _click_start_gear(s) and _wait_prep_gone(s, 1.2):
        return
    if is_state(s, State.BATTLE_PREP, fast=True) is True:
        log.info("구멍런 전투: 턴 미실행 → P+Enter 최종 폴백")
        fallback_auto(s)


# 수감자 고정 순서: 파우스트 #2, 뫼르소 #5. ref/33.png의 편성 카드와 하단 얼굴.
TEAM_CARDS = {"파우스트": (644, 355, 279), "뫼르소": (1234, 355, 625)}
_double_portraits: dict[str, np.ndarray] = {}


def double_team(floor: int | None) -> tuple[str, ...]:
    if floor == 5 or (floor == 4 and theme.run.packs.get(4) == "theme/pack_hate_despair"):
        return "파우스트", "뫼르소"
    return ("파우스트",)


def _selected_names(s: Screen, frame) -> set[str]:
    selected = set()
    for name, (x, y, _) in TEAM_CARDS.items():
        strip = crop_box(frame, [v * s.scale for v in (x - 88, y + 19, x + 88, y + 43)]).astype(float)
        if strip.size:
            b, g, r = np.moveaxis(strip, -1, 0)
            if ((r > 125) & (r > 3 * g) & (r > 3 * b)).mean() > 0.45:
                selected.add(name)
    return selected


def _team_count(s: Screen, frame) -> int | None:
    box = [v * s.scale for v in (1690, 754, 1834, 818)]
    text = " ".join(l.text for l in ocr.read_bright(frame, box))
    hit = re.search(r"(\d{1,2})\s*/\s*\d{1,2}", text)
    return int(hit[1]) if hit else None


def prepare_double_team(s: Screen, frame, team: tuple[str, ...] | None = None) -> None:
    if team is None:
        team = (double_team(shop.current_floor()) if mapgraph.last_node_kind == "boss"
                else ("파우스트",))
    wanted = set(team)
    if _team_count(s, frame) != len(team) or _selected_names(s, frame) != wanted:
        reset = next((line for line in ocr.read_bright(frame, [v * s.scale for v in (1590, 685, 1845, 752)])
                      if "선택초기화" in ocr.squash(line.text)), None)
        if reset is None:
            raise RuntimeError("쌍구멍런 전투 편성에서 ‘선택 초기화’를 찾을 수 없습니다.")
        controls.click_at(s.region, reset.cx / s.scale, reset.cy / s.scale, 130, 36, delay=0.4)
        frame = s.grab()
        if _team_count(s, frame) != 0:
            raise RuntimeError("쌍구멍런 전투 편성을 초기화하지 못했습니다.")
        for name in team:
            x, y, _ = TEAM_CARDS[name]
            controls.click_at(s.region, x, y, 100, 100, delay=0.3)
        frame = s.grab()
        for _ in range(3):
            if _team_count(s, frame) == len(team) and _selected_names(s, frame) == wanted:
                break
            time.sleep(0.25)
            frame = s.grab()
        else:
            if _team_count(s, frame) != len(team) or _selected_names(s, frame) != wanted:
                raise RuntimeError("쌍구멍런 전투 편성의 수감자 선택을 확인할 수 없습니다.")
    _double_portraits.clear()
    for name in team:
        _, _, x = TEAM_CARDS[name]
        portrait = crop_box(frame, [v * s.scale for v in (x - 14, 964, x + 14, 992)])
        if not portrait.size or portrait.max(axis=2).std() < 1:
            _double_portraits.clear()
            raise RuntimeError("쌍구멍런 편성 초상화가 비어 있어 전투 시작을 중단했습니다.")
        _double_portraits[name] = portrait.max(axis=2)
    log.info("쌍구멍런 전투 편성: %s", ", ".join(team))


def match_portrait(s: Screen, frame, template) -> tuple[float, float] | None:
    sc = s.scale
    x1, y1 = int(460 * sc), int(953 * sc)
    frame_band = crop_box(frame, (x1, y1, 1390 * sc, 1028 * sc))
    if not frame_band.size:
        return None
    band = frame_band.max(axis=2)
    best = (0.81, None)
    for size in (0.9, 1.0, 1.12, 1.23):
        icon = cv2.resize(template, None, fx=size, fy=size)
        if any(a < b for a, b in zip(band.shape, icon.shape)):
            continue
        _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(band, icon, cv2.TM_CCOEFF_NORMED))
        if score > best[0]:
            best = (score, ((x1 + x + icon.shape[1] / 2) / sc, (y1 + y + icon.shape[0] / 2) / sc))
    return best[1]


def read_sp(s: Screen, frame, cx: float, cy: float, *, shop_hud=False) -> int | None:
    sc = s.scale
    dx, dy = (23, 35) if shop_hud else (29, 51)
    box = [v * sc for v in (cx + dx - 19, cy + dy - 13, cx + dx + 19, cy + dy + 12)]
    patch = crop_box(frame, box)
    if not patch.size:
        return None
    for threshold in (145, 106):
        mask = (patch.min(axis=2) > threshold).astype(np.uint8)
        glyphs = [digits._classify(glyph) for glyph in digits.segment(mask * 255, scale=sc)]
        if not 1 <= len(glyphs) <= 2 or any(char is None or score < 0.72 for char, score in glyphs):
            continue
        _, _, comps, _ = cv2.connectedComponentsWithStats(mask)
        digit_x = min((x for x, y, w, h, n in comps[1:] if h >= 12 * sc and w < h * .85), default=0)
        negative = any(
            x + w <= digit_x + 2 * sc and 4 * sc <= w <= 13 * sc and 1 * sc <= h <= 6 * sc
            and 7 * sc <= y <= 16 * sc for x, y, w, h, n in comps[1:]
        )
        sp = int("".join(char for char, _ in glyphs)) * (-1 if negative else 1)
        if -45 <= sp <= 45:
            return sp
    for line in ocr.read_bright(frame, box):
        raw = line.text.replace("−", "-").replace(" ", "").strip(".")
        if re.fullmatch(r"-?\d{1,2}", raw) and -45 <= int(raw) <= 45:
            return int(raw)
    return None


def double_awakening(sp: int | None, *, boss: bool, turn_one: bool, duo: bool) -> bool:
    return (boss and (duo or not turn_one)) or (sp is not None and sp <= -34)


def _named_ego(s: Screen, frame, name: str) -> tuple[float, float] | None:
    sc = s.scale
    terms = ("구멍", "trou", "boucher", "부셰") if name == "파우스트" else ("구멍",)
    if name == "파우스트" and s.has_template("battle/ego_hole_faust"):
        match = s.find("battle/ego_hole_faust", frame, threshold=0.83)
        if match is not None:
            return (match.x - s.region["left"]) / sc, (match.y - s.region["top"]) / sc - 120
    box = [v * sc for v in (450, 480, 1480, 550)]
    for read in (ocr.read, ocr.read_bright):
        for line in read(frame, box):
            if any(word in ocr.squash(line.text).casefold() for word in terms):
                return line.cx / sc, line.cy / sc - 120
    return None


def read_corrosion_chance(s: Screen, frame, card) -> int | None:
    """E.G.O. 선택창 카드 근처의 침식확률(0/25/75/100%)을 읽는다. 못 읽으면 None."""
    sc = s.scale
    cx, cy = card
    box = [v * sc for v in (cx - 130, cy - 175, cx + 130, cy - 95)]
    for read in (ocr.read, ocr.read_bright):
        for line in read(frame, box):
            m = re.search(r"(\d{1,3})\s*%", line.text.replace("％", "%"))
            if m and int(m.group(1)) in (0, 25, 75, 100):
                return int(m.group(1))
    return None


FOCUS_SLOT_Y = 985.0                  # 슬롯을 눌러 집중 화면이 됐을 때 E.G.O. 슬롯 높이


def _focus_enemy_slot(s: Screen, frame) -> tuple[float, float] | None:
    """집중 화면 위쪽에 줄지은 적 슬롯(육각형) 중 가장 왼쪽 중심 (1920 기준). 없으면 None."""
    sc = s.scale
    band = cv2.medianBlur(cv2.cvtColor(crop_box(frame, [v * sc for v in (560, 290, 1500, 450)]),
                                       cv2.COLOR_BGR2GRAY), 5)
    found = cv2.HoughCircles(band, cv2.HOUGH_GRADIENT, dp=1, minDist=60 * sc, param1=120, param2=22,
                             minRadius=int(28 * sc), maxRadius=int(42 * sc))
    if found is None or len(found[0]) < 2:
        return None
    x, y, _ = min(found[0], key=lambda c: c[0])
    return 560 + x / sc, 290 + y / sc


def _start_ready(s: Screen, frame) -> bool:
    """START 라벨이 켜져 있으면(=모든 행동이 연결됨) True. 연결 성공의 가장 확실한 증거."""
    if not s.has_template("battle/start_label"):
        return False
    region = crop_box(frame, [v * s.scale for v in (800, 600, 1300, 900)])
    return bool(region.size and s.find("battle/start_label", region, threshold=0.9))


def _connect_by_focus(s: Screen, px: float) -> bool:
    """집중 전투 방식: 슬롯을 눌러 집중 화면 → 아래 슬롯에서 위쪽 적 슬롯으로 드래그."""
    controls.park(s.region, avoid=[(550, 720, 1380, 1060)])
    controls.click_at(s.region, px, SLOT_Y, 55, 55, delay=0.7)
    target = _focus_enemy_slot(s, s.grab())
    if target is None:
        return False
    controls.drag(*controls.to_screen(s.region, px, FOCUS_SLOT_Y),
                  *controls.to_screen(s.region, *target), delay=0.25, grab_w=50, grab_h=50)
    time.sleep(0.5)
    return _start_ready(s, s.grab())


def _lower_slot_filled(s: Screen, frame, px: float) -> bool:
    """아래 스킬 칸에 'OVERCLOCK' 표시(구멍 E.G.O.가 들어간 상태)가 있는지."""
    if not s.has_template("battle/ego_slot_overclock"):
        return False
    region = crop_box(frame, [v * s.scale for v in (px - 70, 860, px + 70, 935)])
    return bool(region.size and s.find("battle/ego_slot_overclock", region, threshold=0.8))


MAX_STAGE_RETRIES = 3


def _click_menu_text(s: Screen, words: tuple[str, ...], box) -> bool:
    sc = s.scale
    frame = s.grab()
    for read in (ocr.read, ocr.read_bright):
        lines = read(frame, [v * sc for v in box])
        matches = [ln for ln in lines if ocr.squash(ln.text).lstrip("Vv") in words]
        if len(matches) == 1:
            ln = matches[0]
            controls.click_at(s.region, ln.cx / sc, ln.cy / sc, 120, 24, delay=0.4)
            return True
    return False


def retry_stage(s: Screen, reason: str) -> None:
    floor = shop.current_floor()
    if not floor or floor < 1:
        raise RuntimeError("층을 확인하지 못해 재도전을 중단합니다.")
    retries = theme.run.stage_retries
    count = retries.get(floor, 0) + 1
    if count > MAX_STAGE_RETRIES:
        raise RuntimeError(f"{floor}층 스테이지 재도전 한도 초과 ({reason}).")
    log.warning("쌍구멍런 전투: %s → 스테이지 재도전 (%d층 %d/%d회)", reason, floor, count, MAX_STAGE_RETRIES)
    s.focus()
    controls.press("esc", delay=0.8)
    if not _click_menu_text(s, ("스테이지재도전", "재도전"), (560, 300, 1360, 800)):
        raise RuntimeError("ESC 메뉴에서 ‘스테이지 재도전’을 찾을 수 없습니다.")
    retries[floor] = count
    confirmed = False
    for _ in range(12):
        time.sleep(0.4)
        frame = s.grab()
        if any(is_state(s, st, frame) for st in (State.LOADING, State.TEAM_SELECT)):
            return
        msg = "".join(ocr.squash(ln.text) for ln in ocr.read(frame, [v * s.scale for v in (540, 350, 1380, 620)]))
        if "재도전" in msg:
            if not confirmed and ("하시겠" in msg or "할까요" in msg):
                confirmed = _click_menu_text(s, ("확인", "재도전"), (640, 560, 1280, 860))
            continue
        if is_state(s, State.BATTLE_PREP, frame) and is_turn_one(s, frame):
            return
    raise RuntimeError("스테이지 재도전 후 화면 전환을 확인하지 못했습니다.")


def run_double_turn(s: Screen) -> None:
    try:
        _run_double_turn(s)
    except RuntimeError as exc:
        if not _double_portraits or "재도전" in str(exc) or (shop.current_floor() or 0) < 1:
            raise
        s.save_debug("double_turn_error")
        retry_stage(s, str(exc))


def _run_double_turn(s: Screen) -> None:
    s.focus()
    frame = s.grab()
    floor = shop.current_floor()
    boss = mapgraph.last_node_kind == "boss"
    turn_one = is_turn_one(s, frame)
    team = tuple(_double_portraits)
    if not team:
        raise RuntimeError("쌍구멍런 전투에서 편성 초상화 기준을 찾을 수 없습니다. 전투 편성 화면부터 시작해 주세요.")
    positions = {name: match_portrait(s, frame, _double_portraits[name]) for name in team}
    if any(point is None for point in positions.values()):
        controls.park(s.region)
        time.sleep(0.35)
        frame = s.grab()
        positions = {name: match_portrait(s, frame, _double_portraits[name]) for name in team}
    unmatched = {name for name, point in positions.items() if point is None}
    if team == ("파우스트",) and positions["파우스트"] is None:
        solo = find_solo_portrait(s, frame)
        if solo != PORTRAIT_DEFAULT:
            positions["파우스트"] = solo
    if any(point is None for point in positions.values()):
        raise RuntimeError("쌍구멍런 전투 화면에서 출전 수감자의 초상화를 확인할 수 없습니다.")
    if len(team) == 2 and abs(positions[team[0]][0] - positions[team[1]][0]) < 60:
        raise RuntimeError("쌍구멍런 전투에서 두 수감자의 초상화가 같은 위치로 인식되었습니다.")

    if not turn_one and not boss and floor is not None and 1 <= floor <= 3:
        retry_stage(s, "1~3층 전투가 1턴에 끝나지 않음")
        return
    if not turn_one:
        controls.press("p", delay=0.25)
    casts = team if turn_one or len(team) == 1 else ("파우스트",)
    for name in casts:
        px, py = positions[name]
        portrait_status = crop_box(frame, [v * s.scale for v in (px + 7, 987, px + 59, 1048)])
        warning_region = crop_box(frame, [v * s.scale for v in (px - 10, 970, px + 82, 1067)])
        corroded = bool(warning_region.size and s.has_template("battle/ego_corrosion_warning")
                        and s.find("battle/ego_corrosion_warning", warning_region, threshold=0.76))
        if name in unmatched and portrait_status.size and not corroded:
            b, g, r = np.moveaxis(portrait_status.astype(np.int16), -1, 0)
            corroded = ((r > 165) & (r > g + 45) & (r > b + 45)).mean() > 0.22
        if corroded:
            log.info("쌍구멍런 전투: %s 침식 상태, 아래 칸의 침식 E.G.O. 사용", name)
        else:
            sp = read_sp(s, frame, px, py)
            awake = double_awakening(sp, boss=boss and floor in (4, 5), turn_one=turn_one, duo=len(team) == 2)
            controls.hold_at(s.region, px, py + 8, duration=0.9, w=24, h=20, delay=0.35)
            for _ in range(5):
                card = _named_ego(s, s.grab(), name)
                if card is not None:
                    break
                time.sleep(0.2)
            if card is None:
                raise RuntimeError(f"쌍구멍런 전투에서 {name}의 ‘구멍’ E.G.O 카드를 찾을 수 없습니다.")
            chance = read_corrosion_chance(s, s.grab(), card)
            if chance is not None:          # 가이드: 침식확률 75~100%는 그냥 발동, 0~25%는 오버클록
                awake = chance >= 75
            log.info("쌍구멍런 전투: %s 구멍 %s (정신력 %s, 침식확률 %s)", name,
                     "각성" if awake else "오버클록", sp, chance)
            if not awake:
                controls.hold_at(s.region, *card, duration=1.05, w=36, h=36, delay=0.3)
            time.sleep(0.3)
            if awake or _named_ego(s, s.grab(), name) is not None:   # 선택창이 아직 열려 있을 때만 확정 클릭
                controls.click_at(s.region, *card, 36, 36, delay=0.35)
            if is_state(s, State.BATTLE_PREP, fast=True) is not True:
                controls.park(s.region)          # 스킬 설명창(마우스 올림)이 가려서 못 읽을 수 있음
                time.sleep(0.6)
            if not any(is_state(s, State.BATTLE_PREP, fast=fast) is True for fast in (True, False)):
                raise RuntimeError(f"{name}의 구멍을 고른 뒤 전투 준비 화면으로 돌아오지 못했습니다.")

        if corroded and len(team) == 1:
            controls.press("p", delay=0.3)
        elif is_focused_battle(s, frame):
            tx, ty = find_enemy_target(s, s.grab())
            controls.drag(*controls.to_screen(s.region, px, LOWER_SKILL_Y),
                          *controls.to_screen(s.region, tx, ty), delay=0.25, grab_w=24, grab_h=18)
        elif len(team) == 1:
            gear = _start_gear(s, s.grab())
            right_x = (gear[0] - s.region["left"]) / s.scale if gear else px + 134
            columns = max(1, round((right_x - px - 134) / SKILL_COLUMN_STEP) + 1)
            left_x = px - 145
            for lower_y in (943, 956, 929):
                points = [(left_x, SLOT_Y), (px - 98, 945), (px - 18, 945), (px, lower_y)]
                points.extend((px + i * SKILL_COLUMN_STEP, lower_y) for i in range(1, columns))
                points.append((right_x, SLOT_Y))              # 마지막은 START 톱니 위에서 놓기
                controls.drag_path([controls.to_screen(s.region, x, y) for x, y in points])
                frame = s.grab()
                badge = crop_box(frame, [v * s.scale for v in (px - 33, 720, px + 33, 1040)])
                if (badge.size and s.find("battle/ego_slot_queued", badge, threshold=0.78)) or _start_ready(s, frame):
                    log.info("쌍구멍런 전투: 아래 칸의 구멍 E.G.O. 연결 확인 (%d개 슬롯)", columns)
                    break
            else:
                s.save_debug("double_hole_ego_not_queued")
                log.warning("쌍구멍런 전투: 드래그 연결 실패 → 집중 전투 방식(슬롯 클릭 + 적 슬롯 드래그) 시도")
                if _connect_by_focus(s, px):
                    log.info("쌍구멍런 전투: 집중 전투 방식으로 연결 확인 (START 켜짐)")
                else:
                    s.save_debug("double_hole_connect_failed")
                    raise RuntimeError("구멍 E.G.O.를 연결하지 못했습니다 (START가 켜지지 않음).")

        else:
            controls.click_at(s.region, px, LOWER_SKILL_Y, 24, 18, delay=0.15)

    controls.press("enter", delay=0.2)
    if _wait_prep_gone(s, 1.5) or (_click_start_gear(s) and _wait_prep_gone(s, 2.5)):
        return
    raise RuntimeError("쌍구멍런 전투에서 구멍을 지정했지만 턴 시작을 확인할 수 없습니다.")
