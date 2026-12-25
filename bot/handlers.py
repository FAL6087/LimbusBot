"""상태별 행동.

각 핸들러는 '한 번의 행동'만 하고 반환합니다. 다음 상태 판별은 Runner가 다시 합니다.
TODO 표시된 곳은 실제 게임 화면을 보고 템플릿/우선순위를 채워야 하는 부분입니다.
"""
from __future__ import annotations

import logging
import random
import re
import time
from typing import Callable

import cv2
import numpy as np

from bot.imgio import clamp_box, crop_box
import config
from bot import diagnostics

from bot import (codes, controls, events, fusion, gifticon, hole_battle, mapgraph, ocr, profiles, shop, situation,
                 theme)
from bot.navigator import NODE_ENTER, nav
from bot.screen import WAIT_POLL, Screen, change, ncc
from bot.states import State, detect_state, is_state
from bot.waits import wait_gone, wait_still

log = logging.getLogger("handlers")


def _click_if(screen: Screen, name: str, **kw) -> bool:
    if not screen.has_template(name):
        log.debug("템플릿 없음: %s", name)
        return False
    m = screen.find(name, **kw)
    if m:
        log.debug("click %s (%.2f)", name, m.score)
        controls.click_match(m)
        return True
    return False


def _click_first(screen: Screen, names: list[str]) -> bool:
    """우선순위 목록에서 처음 발견되는 것을 클릭."""
    return any(_click_if(screen, n) for n in names)


# ---------------- 핸들러 ----------------

# ================= 입장 흐름 =================
# (중심 x, 중심 y, 버튼 너비, 버튼 높이) — 1920x1080 게임 창 기준.
# 클릭은 매번 이 버튼 크기 안의 랜덤한 지점 (중심 쪽이 더 자주). 창 크기가 다르면 자동 보정.
POS = {
    "lobby_driver_seat":   (1473, 960, 90, 80),     # 로비 하단 '운전석'
    "driver_md":           (675, 440, 230, 150),    # 운전석 '거울 던전'
    "md_chain_box":        (960, 560, 380, 480),    # 시지프의 거울 쇠사슬 상자
    "popup_enter_ok":      (1140, 725, 320, 55),    # 입장 팝업 '입장'
    "team_confirm":        (1718, 880, 215, 70),    # 편성 '확인'
    "popup_low_level_ok":  (1145, 742, 300, 55),    # 레벨 경고 팝업 '확인'
    "star_entry":          (1790, 995, 135, 60),    # 별의 가호 '입장'
    "popup_star_ok":       (1105, 800, 250, 55),    # 별의 가호 선택 팝업 '확인'
    "ego_select":          (1620, 880, 260, 80),    # '선택'
    "popup_gift_ok":       (960, 797, 300, 65),     # 기프트 획득 팝업 '확인'
    "team_list":           (195, 615, 150, 320),    # 편성 목록 (스크롤할 때 커서 둘 곳)
    "back_arrow":          (148, 77, 90, 45),       # 좌측 상단 ← (뒤로가기)
}
EGO_OBSERVE_TOGGLE = (1713, 237, 90, 35)          # 시작 기프트 창 우상단 '기프트 관측 활성화' 토글
EGO_OBSERVE_TOGGLE_BOX = (1640, 210, 1790, 265)   # ON/OFF 글자 읽기
EGO_COUNT_BOX = (1520, 845, 1775, 915)            # 시작·관측 창 '선택 N/M'
EGO_OBSERVE_TABS_BOX = (160, 140, 1400, 240)      # 기프트 관측 상단 탭 ('범용' 등)
EGO_OBSERVE_LIST_BOX = (180, 220, 1380, 820)      # 기프트 관측 기프트 목록
EGO_OBSERVE_LIST_HOVER = (800, 520, 600, 360)
EGO_OBSERVE_OK = (1620, 880, 240, 75)
# 매크로마다 다른 것(편성, 별의 가호 카드, 시작 기프트)은 bot/profiles.py
_star_done = False                     # 이번 판 별의 가호 카드를 이미 눌렀는지   # 별의 가호 '사용 가능' 별빛 숫자
_team_tried = False
_observe_tab_done = False
_observe_picked: set[str] = set()


def _at(s: Screen, key: str, delay: float = 0.25) -> None:
    controls.click_at(s.region, *POS[key], delay=delay)


def _go(s: Screen, key: str, st: State, timeout: float = 3.0) -> None:
    """버튼 클릭 → 화면이 넘어갈 때까지 대기."""
    _at(s, key, delay=0.05)
    wait_gone(s, st, timeout)


def on_lobby(s: Screen) -> None:
    _go(s, "lobby_driver_seat", State.LOBBY)


def on_driver_seat(s: Screen) -> None:
    """운전석: '거울 던전' 버튼 클릭. 이벤트 기간엔 버튼 위치가 바뀌므로 고정 좌표가 아니라
    글자 그림(평소/이벤트 두 가지)을 찾은 자리를 누름. 못 찾으면 평소 자리."""
    frame = s.grab()
    best = None
    for name in ("entry/driver_md_label", "entry/driver_md_label_event"):
        if not s.has_template(name):
            continue
        m = s.find(name, frame, threshold=0.8)
        if m and (best is None or m.score > best.score):
            best = m
    if best:
        bx = (best.x - s.region["left"]) / s.scale
        by = (best.y - s.region["top"]) / s.scale
        log.info("운전석: '거울 던전' (%s) 클릭 (%.0f, %.0f)", best.name.split("/")[-1], bx, by)
        controls.click_at(s.region, bx, by, 180, 50, delay=0.05)
        wait_gone(s, State.DRIVER_SEAT, 3.0)
        return
    _go(s, "driver_md", State.DRIVER_SEAT)


MD_IN_PROGRESS_WAIT = 5.0   # '탐사 중!' 화면에서 클릭 전에 기다릴 시간(초)
_md_in_progress_since: float | None = None
_md_last_seen: float = 0.0


def on_md_entry(s: Screen) -> None:
    """시지프의 거울 화면.

    - '탐사 전': 바로 쇠사슬 상자 클릭 → 입장 팝업
    - '탐사 중!': 입장 팝업에서 '입장'을 누른 직후에도 잠깐 이 화면이 보이고,
      게임이 알아서 편성 화면으로 넘어감. 이때 상자를 누르면 그 클릭이 편성 화면의
      캐릭터 카드에 떨어져 인격 화면이 열려버림 → 5초 동안 기다려보고,
      그래도 이 화면 그대로면 (진행 중인 판 이어하기) 그때 클릭.
    """
    global _md_in_progress_since, _md_last_seen
    if not s.exists("entry/md_in_progress", threshold=0.75):
        _md_in_progress_since = None
        if profiles.current().strategy == "double_hole":
            frame = s.grab()
            status = ocr.squash(" ".join(line.text for line in ocr.read_bright(
                frame, [v * s.scale for v in (1400, 490, 1770, 542)]))).upper()
            if "OFF" in status:
                controls.click_at(s.region, 1583, 564, 180, 40, delay=0.5)
                return
        _at(s, "md_chain_box", 0.05)
        s.wait_for("entry/popup_enter_text", timeout=2.5)   # 입장 팝업이 뜰 때까지
        return

    now = time.time()
    if now - _md_last_seen > 2.0:          # 한동안 안 보이다가 다시 나타남 → 새로 기다리기 시작
        _md_in_progress_since = None
    _md_last_seen = now
    if _md_in_progress_since is None:
        _md_in_progress_since = now
        log.info("시지프의 거울: '탐사 중' → 화면이 넘어가는지 %.0f초 기다림", MD_IN_PROGRESS_WAIT)
    if now - _md_in_progress_since < MD_IN_PROGRESS_WAIT:
        time.sleep(0.25)
        return
    log.info("시지프의 거울: '탐사 중' 그대로 → 진행 중인 판 이어하기")
    _md_in_progress_since = None
    _go(s, "md_chain_box", State.MD_ENTRY)


def on_popup_md_enter(s: Screen) -> None:
    _go(s, "popup_enter_ok", State.POPUP_MD_ENTER)


def lobby_navigation(s: Screen, frame) -> bool:
    # 수감자 탭과 던전 편성은 SIN/COST를 공유한다. 하단 탭 두 개가 함께 있을 때만 로비다.
    nav = ocr.read(frame, [v * s.scale for v in (1150, 900, 1920, 1080)], upscale=2)
    tabs = {ocr.squash(line.text) for line in nav}
    return len(tabs & {"유리창", "수감자", "운전석", "상영관", "추출", "자판기"}) >= 2


def on_team_select(s: Screen) -> None:
    """편성 화면.

    - 입장 때 편성 화면(왼쪽에 '편성' 목록 있음): 매크로의 편성이 선택돼 있으면 '확인',
      아니면 목록을 스크롤하며 찾아서 클릭
    - 전투 직전 편성 화면(목록 없음): '전투 시작' (같은 자리)
    """
    global _team_tried
    frame = s.grab()
    roster = s.exists("team/list_header", frame)
    if roster and not _team_tried and not team_ok(s, frame):
        ok = select_team(s)
        if not ok and profiles.current().strategy == "double_hole":
            raise codes.fail("ENT-901")
        if profiles.current().strategy == "hole" and not ok:
            _team_tried = True
        if not ok and not profiles.current().uses_hole:
            raise codes.fail("ENT-902")
        return
    if not roster and profiles.current().strategy == "double_hole":
        hole_battle.prepare_double_team(s, frame)
    if roster:
        diagnostics.event("team", strategy=profiles.current().strategy, verified=not _team_tried)
    _go(s, "team_confirm", State.TEAM_SELECT)


TEAM_TITLE_BOX = (320, 160, 700, 215)   # 편성 화면 위쪽 '지금 편성 이름'
TEAM_LIST_BOX = (60, 440, 340, 860)     # 왼쪽 편성 목록
TEAM_FIRST_DY = 73                      # 목록 머리('편성') → 맨 위 편성 칸 (실측: 머리 427 → 첫 칸 500)


def _hole_team_name(text: str, profile: profiles.Profile) -> bool:
    normalized = ocr.squash(text)
    return (bool(profile.team_title) and normalized == ocr.squash(profile.team_title)
            or any(ocr.squash(keyword) in normalized for keyword in profile.team_keywords))


def team_ok(s: Screen, frame) -> bool:
    """현재 선택된 편성이 활성 프로필과 맞는지 제목으로 확인한다."""
    prof = profiles.current()
    box = [v * s.scale for v in TEAM_TITLE_BOX]
    title = " ".join(line.text for line in ocr.read(frame, box))
    if prof.uses_hole:
        if _hole_team_name(title, prof):
            return True
        enlarged = " ".join(line.text for line in ocr.read(frame, box, upscale=2))
        return _hole_team_name(enlarged, prof)
    for scale in (None, 2):
        text = ocr.squash(title) if scale is None else ocr.squash(
            " ".join(line.text for line in ocr.read(frame, box, upscale=scale)))
        if text == "화상진동1":
            return True
    return False


def _team_row(s: Screen, frame) -> tuple[float, float] | None:
    """편성 목록에서 '화상·진동 #1' 줄의 중심 (1920x1080 기준). 번호까지 읽힌 한 줄만 인정한다.

    첫 칸 위치는 고정이 아니다 (실측: 머리 428 기준 503일 때도, 470일 때도 있음).
    """
    box = [v * s.scale for v in TEAM_LIST_BOX]
    for scale in ({}, {"upscale": 2}):
        rows = [ln for ln in ocr.read(frame, box, **scale)
                if re.search(r"화상.동1(?!\d)", ocr.squash(ln.text))]
        if len(rows) == 1:
            return rows[0].cx / s.scale, rows[0].cy / s.scale
    return None


def select_team(s: Screen) -> bool:
    """편성 선택 (화상·하드: 맨 위 '화상·진동 #1', 구멍런: 목록에서 키워드 검색)."""
    prof = profiles.current()
    x, y, w, h = POS["team_list"]
    sx, sy = controls.to_screen(s.region, x, y)
    if prof.uses_hole:
        controls.hover(sx, sy, w * s.scale, h * s.scale)
        controls.scroll(+8)
        time.sleep(0.4)
        for _ in range(4):
            frame = s.grab()
            box = [v * s.scale for v in TEAM_LIST_BOX]
            lines = ocr.read(frame, box)
            if prof.team_title and not any(_hole_team_name(line.text, prof) for line in lines):
                lines = ocr.read(frame, box, upscale=2)
            for ln in lines:
                if _hole_team_name(ln.text, prof):
                    controls.click_at(s.region, ln.cx / s.scale, ln.cy / s.scale, 140, 40, delay=0.6)
                    if team_ok(s, s.grab()):
                        log.info("편성: 구멍런 편성 '%s' 선택됨", ln.text)
                        return True
            controls.scroll(-4)
            time.sleep(0.35)
        if prof.strategy == "hole":
            codes.report("ENT-201")
        return False

    for attempt in range(2):
        controls.hover(sx, sy, w * s.scale, h * s.scale)
        controls.scroll(+6)                         # 목록 맨 위로
        time.sleep(0.4)
        frame = s.grab()
        row = _team_row(s, frame)
        if row:
            top_y = row[1]
            log.info("편성: '화상·진동 #1' 줄 클릭 (y=%.0f)", top_y)
        else:
            hdr = s.find("team/list_header", frame, threshold=0.8)
            top_y = ((hdr.y - s.region["top"]) / s.scale + TEAM_FIRST_DY) if hdr else 500
            log.info("편성: 이름을 못 읽음 → 맨 위 칸 클릭 (y=%.0f)", top_y)
        controls.click_at(s.region, 195, top_y, 140, 30 if row else 40, delay=0.6)
        if team_ok(s, s.grab()):
            log.info("편성: 화상·진동 #1 선택됨")
            return True
    codes.report("ENT-202")
    time.sleep(3)
    return False


def on_popup_low_level(s: Screen) -> None:
    _go(s, "popup_low_level_ok", State.POPUP_LOW_LEVEL)


# 카드 테두리 밝기 변화가 이 이상이면 '선택됨'. 실측: 선택된 카드 테두리 67~74 / 안 고른 카드 ≈50 (+20),
# 같은 화면에서 안 바뀐 카드는 0.6~0.8. 마우스를 올려도 밝아지므로 확인 전에 커서를 카드 밖으로 뺌
STAR_SELECTED_DIFF = 6.0


def _calm(s: Screen):
    time.sleep(0.4)          # 선택 표시 애니메이션이 끝날 때까지
    return s.grab()


def _card_change(s: Screen, a, b, card) -> float:
    """별의 가호 카드 하나의 영역(제목 줄 기준 카드 전체)에서 두 화면의 밝기 차이 평균."""
    x, y = card[0], card[1]
    sc = s.scale
    x1, x2 = int((x - 135) * sc), int((x + 135) * sc)
    y1, y2 = int((y - 70) * sc), int((y + 260) * sc)
    bounds = clamp_box(a, (x1, y1, x2, y2))
    if not bounds or a.shape != b.shape:
        return 0.0
    x1, y1, x2, y2 = bounds
    ga = cv2.cvtColor(a[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY)
    gb = cv2.cvtColor(b[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY)
    d = cv2.absdiff(ga, gb)
    # 테두리(바깥 16px)만 봄: 선택 표시는 테두리에 생기고, 안쪽 설명은 저절로 스크롤되는 카드(10번)가 있음
    m = np.ones_like(d, dtype=bool)
    k = int(16 * sc)
    m[k:-k, k:-k] = False
    return float(d[m].mean())


def on_star_blessing(s: Screen) -> None:
    """별의 가호: 카드 본체 클릭 = 기본 가호. 카드는 누를 때마다 선택/해제가 바뀌므로
    '사용 가능' 별빛이 편성의 별빛 보너스 그대로일 때(= 아무것도 안 고름)만 누름."""
    # 화면이 뜨면 바로 1·3·10 카드(기본 가호) 클릭 → 입장. 전체 강화 +/++ 버튼은 절대 안 누름.
    # 같은 화면에서 두 번 누르면 선택이 풀리므로 '이번 판에 이미 눌렀으면' 입장만.
    global _star_done
    prof = profiles.current()
    if not _star_done:
        # 화면이 뜨는 중에 누르면 첫 카드가 안 눌림 (실측: 화면 인식과 같은 순간 1번을 눌러 놓침) → 멈출 때까지 기다림
        wait_still(s)
        log.info("별의 가호: 카드 %d개 (기본) 선택", len(prof.star_cards))
        # 전부 누른 뒤 한 번에 확인 → 선택 표시가 안 생긴 카드만 다시 누름
        # (카드는 누를 때마다 선택/해제가 바뀌어서, 바뀐 카드는 다시 누르면 안 됨)
        controls.park(s.region, avoid=[(200, 220, 1680, 920)])
        base = _calm(s)
        todo = list(enumerate(prof.star_cards, 1))
        for rnd in range(3):
            for _, card in todo:
                controls.click_at(s.region, *card, delay=0.15)
            controls.park(s.region, avoid=[(200, 220, 1680, 920)])
            now = _calm(s)
            diffs = {n: _card_change(s, base, now, card) for n, card in todo}
            todo = [(n, card) for n, card in todo if diffs[n] < STAR_SELECTED_DIFF]
            log.info("별의 가호: 확인 %d번째 — 카드별 변화 %s → %s", rnd + 1,
                     {n: round(d, 1) for n, d in diffs.items()},
                     "모두 선택됨" if not todo else f"안 눌린 카드 {[n for n, _ in todo]} 다시 누름")
            if not todo:
                break
        _star_done = True
    else:
        log.info("별의 가호: 이미 선택함 → 입장만")
    _at(s, "star_entry", 0.05)
    s.wait_for("entry/popup_star_confirm", timeout=2.5)


def star_conversion_on(s: Screen, frame) -> bool:
    sc = s.scale
    check = crop_box(frame, [v * sc for v in (1108, 529, 1138, 561)])
    return bool(check.size and (check.max(axis=2) > 140).mean() > 0.12)


def on_popup_star_confirm(s: Screen) -> None:
    if profiles.current().strategy == "double_hole" and star_conversion_on(s, s.grab()):
        controls.click_at(s.region, 1122, 545, 28, 28, delay=0.45)
        if star_conversion_on(s, s.grab()):
            raise codes.fail("ENT-903")
    theme.run.start_new_run()   # 별의 가호 확정 = 새 판 시작 → 1층부터
    shop.reset()
    nav.reset()
    mapgraph.last_node_kind = None
    global _star_done, _team_tried, _observe_tab_done
    _star_done = False                      # 다음 판에서 다시 카드 선택
    _team_tried = False
    _observe_tab_done = False
    _observe_picked.clear()
    _go(s, "popup_star_ok", State.POPUP_STAR_CONFIRM)


EGO_FIRST_ROW = (1300, 330, 1750, 460)    # 오른쪽 목록 첫 기프트 (이름 + 설명), OCR용


def ego_list_keyword_open(s: Screen, frame, word: str) -> bool:
    """오른쪽 목록 첫 기프트 설명에 키워드 글자(예: '화상'/'호흡')가 보이면 그 키워드가 열린 것."""
    text = "".join(ln.text for ln in ocr.read_bright(frame, [v * s.scale for v in EGO_FIRST_ROW]))
    return word in ocr.squash(text)


def on_ego_keyword(s: Screen) -> None:
    prof = profiles.current()
    frame = s.grab()
    prompt = ocr.squash(" ".join(line.text for line in ocr.read(
        frame, [v * s.scale for v in (660, 410, 1260, 540)])))
    if "선택할기회가남" in prompt and "선택하지않고넘어" in prompt:
        log.info("시작 기프트: 선택 기회가 남아 확인 창 취소")
        controls.click_at(s.region, 803, 700, 140, 42, delay=0.5)
        return
    want_obs = bool(prof.observe_gifts)
    obs_txt = ocr.squash(" ".join(ln.text for ln in ocr.read(frame, [v * s.scale for v in EGO_OBSERVE_TOGGLE_BOX]))).upper()
    if want_obs and "OFF" in obs_txt and "ON" not in obs_txt:
        log.info("시작 기프트: '기프트 관측 활성화' ON")
        controls.click_at(s.region, *EGO_OBSERVE_TOGGLE, delay=0.5)
        return
    if (not want_obs) and "ON" in obs_txt and "OFF" not in obs_txt:
        log.info("시작 기프트: '기프트 관측 활성화' OFF")
        controls.click_at(s.region, *EGO_OBSERVE_TOGGLE, delay=0.5)
        return

    if prof.start_gift_name:
        select_named_start_gift(s, frame, prof.start_gift_name)
        return
    if not ego_list_keyword_open(s, frame, prof.ego_keyword_word):
        log.info("시작 기프트: '%s' 키워드 열기", prof.ego_keyword_word)
        controls.click_at(s.region, *prof.ego_keyword, delay=0.6)   # 키워드(화상/호흡) 열기
        return
    # 기프트도 누를 때마다 선택/해제 → 아직 안 골랐을 때만 고름
    if prof.strategy == "hole":
        picked, total = gift_count(s, frame, box=EGO_COUNT_BOX)
        if picked == 0:
            for g in prof.ego_gifts[:max(total, 1)]:
                controls.click_at(s.region, *g, delay=0.2)
            theme.run.owned.add("물부리")
    else:
        picked, total = gift_count(s, frame, box=EGO_COUNT_BOX)
        if picked == 0 and s.exists("entry/ego_zero_of_two", frame):
            total = 2
        if picked < total:
            selected = [start_gift_row_selected(s, frame, y) for _, y, _, _ in prof.ego_gifts]
            if sum(selected) == picked:
                for (x, y, _, _), active in zip(prof.ego_gifts, selected):
                    if not active:
                        controls.click_at(s.region, x, y, 160, 64, delay=0.35)
                        break
            return
    _at(s, "ego_select", 0.05)
    s.wait_for("entry/popup_gift_acquired", timeout=2.5)


def start_gift_row_selected(s: Screen, frame, y: float) -> bool:
    strip = crop_box(frame, [v * s.scale for v in (1752, y - 35, 1759, y + 35)])
    if not strip.size:
        return False
    b, g, r = cv2.split(strip[:, :, :3])
    return float(((r > 100) & (g > 48) & (b < 65)).mean()) > 0.60


def start_card_selected(s: Screen, frame, title_y: float) -> bool:
    strip = crop_box(frame, [v * s.scale for v in (1320, title_y - 32, 1690, title_y - 14)])
    if not strip.size:
        return False
    b, g, r = np.moveaxis(strip.astype(float), -1, 0)
    return ((r > 175) & (g > 95) & (g < 215) & (b < 115)).mean() > 0.10


def select_named_start_gift(s: Screen, frame, name: str) -> None:
    sc = s.scale
    names_box = [v * sc for v in (1295, 326, 1550, 730)]
    target = ocr.squash(name)
    # 게임의 청록색 제목에서 Windows OCR이 '밴'을 '벤'으로 읽을 때가 있다.
    labels = (target, "찢어진벤돌리어") if target == "찢어진밴돌리어" else (target,)

    def read_name(image):
        return next((line for line in ocr.read_bright(image, names_box)
                     if any(label in ocr.squash(line.text) for label in labels)), None)

    line = read_name(frame)
    if line is None:
        controls.hover(*controls.to_screen(s.region, 420, 755))
        controls.scroll(-4)
        time.sleep(0.35)
        keyword_box = [v * sc for v in (220, 485, 432, 850)]
        for step in range(3):
            current = s.grab()
            keyword = next((ln for ln in ocr.read_bright(current, keyword_box)
                            if ocr.squash(ln.text) == "관통"), None)
            if keyword is None:
                keyword = next((ln for ln in ocr.read(current, keyword_box, upscale=2)
                                if ocr.squash(ln.text) == "관통"), None)
            if keyword or step == 2:
                break
            controls.scroll(-2)
            time.sleep(0.35)
        if keyword is None:
            raise codes.fail("ENT-904", "관통 키워드")
        controls.click_at(s.region, keyword.cx / sc, keyword.cy / sc + 30, 110, 60, delay=0.65)
        frame = s.grab()
        line = read_name(frame)
    if line is None:
        frame = wait_still(s, max_wait=1.2)
        line = read_name(frame) or next((ln for ln in ocr.read(frame, names_box, upscale=2)
                                        if any(label in ocr.squash(ln.text) for label in labels)), None)
    if line is None:
        raise codes.fail("ENT-904", "%s", name)
    picked, _ = gift_count(s, frame, box=EGO_COUNT_BOX)
    if picked == 0:
        controls.click_at(s.region, 1440, line.cy / sc + 35, 190, 65, delay=0.4)
        if gift_count(s, s.grab(), box=EGO_COUNT_BOX)[0] != 1:
            return
    elif picked != 1 or not start_card_selected(s, frame, line.cy / sc):
        raise codes.fail("ENT-905", "찢어진 밴돌리어 1개만 골라야 함")
    _at(s, "ego_select", 0.05)
    if s.wait_for("entry/popup_gift_acquired", timeout=2.5):
        theme.run.owned.add(name)


OBSERVE_GRID_GIFTS = {
    "성대한 환대": "entry/ego_observe_welcome",
    "날카로운 실과 바늘": "entry/ego_observe_needle",
}


def _on_observe_grid(s: Screen, frame, targets: list[str]) -> None:
    sc = s.scale
    if not targets:
        if s.exists("entry/ego_observe_confirm", frame, threshold=0.80):
            log.info("기프트 관측 건너뛰기: 확인 클릭")
            controls.click_at(s.region, 1150, 743, 205, 45, delay=0.6)
            return
        log.info("기프트 관측 건너뛰기: '선택하지 않음' 클릭")
        controls.click_at(s.region, 1383, 862, 200, 60, delay=0.5)
        if s.wait_for("entry/ego_observe_confirm", timeout=2.0, threshold=0.80):
            controls.click_at(s.region, 1150, 743, 205, 45, delay=0.6)
        return

    names = [ocr.squash(line.text) for line in
             ocr.read_bright(frame, [v * sc for v in (1390, 310, 1775, 760)])]
    selected = {target for target in targets if any(ocr.squash(target) in name for name in names)}
    count, _ = gift_count(s, frame, box=EGO_COUNT_BOX)
    if count != len(selected):
        raise codes.fail("ENT-906", "선택한 이름과 개수가 다름")
    for target in targets:
        if target in selected:
            continue
        match = s.find(OBSERVE_GRID_GIFTS[target], frame, threshold=0.85)
        if match is None:
            controls.click_at(s.region, 1100, 282, 60, 50, delay=0.45)
            frame = wait_still(s, max_wait=1.2)
            match = s.find(OBSERVE_GRID_GIFTS[target], frame, threshold=0.85)
        if match is None:
            raise codes.fail("ENT-906", "%s", target)
        log.info("기프트 관측: '%s' 선택", target)
        controls.click_match(match, delay=0.45)
        return

    log.info("기프트 관측 확인: %s", ", ".join(targets))
    controls.click_at(s.region, 1650, 862, 210, 60, delay=0.6)
    if s.wait_for("entry/ego_observe_confirm", timeout=2.0):
        controls.click_at(s.region, 1150, 743, 205, 45, delay=0.6)
    if s.wait_for("entry/popup_gift_acquired", timeout=2.0):
        theme.run.owned.update(selected)


def on_ego_observe(s: Screen) -> None:
    """기프트 관측 화면: 범용 탭 이동 후 '성대한 환대'·'날카로운 실과 바늘' 선택."""
    import difflib
    global _observe_tab_done
    prof = profiles.current()
    frame = s.grab()
    if s.exists("entry/ego_observe_title", frame):
        _on_observe_grid(s, frame, prof.observe_gifts)
        return
    if not prof.observe_gifts:
        _at(s, "ego_select", 0.6)
        return
    sc = s.scale
    if not _observe_tab_done:
        tabs = ocr.read(frame, [v * sc for v in EGO_OBSERVE_TABS_BOX])
        gen = next((ln for ln in tabs if "범용" in ocr.squash(ln.text)), None)
        _observe_tab_done = True
        if gen is not None:
            controls.click_at(s.region, gen.cx / sc, gen.cy / sc, 90, 40, delay=0.5)
            return

    hx, hy = controls.to_screen(s.region, *EGO_OBSERVE_LIST_HOVER[:2])
    for target in prof.observe_gifts:
        if target in _observe_picked:
            continue
        want_sq = ocr.squash(target)
        controls.hover(hx, hy, EGO_OBSERVE_LIST_HOVER[2] * sc, EGO_OBSERVE_LIST_HOVER[3] * sc)
        controls.scroll(+6)
        time.sleep(0.3)
        found = False
        for page in range(4):
            cur = s.grab()
            lines = ocr.read(cur, [v * sc for v in EGO_OBSERVE_LIST_BOX])
            hit = next(
                (ln for ln in lines if want_sq in ocr.squash(ln.text)
                 or (len(ocr.squash(ln.text)) >= 3
                     and difflib.SequenceMatcher(None, want_sq, ocr.squash(ln.text)).ratio() >= 0.72)),
                None,
            )
            if hit is not None:
                log.info("기프트 관측: '%s' 선택", target)
                controls.click_at(s.region, hit.cx / sc, hit.cy / sc, 180, 75, delay=0.35)
                _observe_picked.add(target)
                theme.run.owned.add(target)
                found = True
                break
            if page < 3:
                controls.scroll(-3)
                time.sleep(0.35)
        if not found:
            codes.report("RWD-201", "%s", target)
            return

    controls.click_at(s.region, *EGO_OBSERVE_OK, delay=0.6)
    s.wait_for("entry/popup_gift_acquired", timeout=2.0)


def on_popup_gift_acquired(s: Screen) -> None:
    # 획득 팝업이 연달아 2번 뜨는 경우: 같은 화면이 유지되므로 '닫히는 순간'만 잠깐 기다림
    _at(s, "popup_gift_ok", 0.05)
    wait_gone(s, State.POPUP_GIFT_ACQUIRED, timeout=0.8)


GIFT_CARD_CENTER_Y = 540            # 기프트 카드 본체 중앙 높이 (1920x1080 기준)
GIFT_CARD_SIZE = (300, 420)         # 카드에서 클릭할 범위
GIFT_SELECT = (1708, 868, 240, 85)  # '선택' 버튼


GIFT_CARD_TEXT_BAND = (250, 255, 1700, 800)   # 카드 이름 + 설명 (OCR용)
LABEL_TO_CARD_DX = -95                        # '획득 E.G.O 기프트' 표시 → 카드 중심 (표시는 카드 오른쪽 위)


KW_OCR_ALIASES = {"화상": ["화상", "하상"], "진동": ["진동", "진둥"]}   # 실측 오인식 ('화상'→'하상')


def keyword_rank(text: str, keywords: list[str]) -> int:
    """설명 글자에 들어 있는 키워드 순위 (화상 0, 진동 1, 없으면 len)."""
    t = ocr.squash(text)
    for i, k in enumerate(keywords):
        if any(a in t for a in KW_OCR_ALIASES.get(k, [k])):
            return i
    return len(keywords)


def _gift_card_selected(s: Screen, frame, cx: float) -> bool:
    """기프트 카드 왼쪽 테두리에 주황색 선택 빛이 켜져 있는지."""
    if frame is None or not getattr(frame, "size", 0) or frame.ndim < 3:
        return False
    sc = s.scale
    # 삽화 한쪽의 주황색을 선택 테두리로 오인하면 빈 선택을 반복 확정한다.
    for x in (cx - 205, cx + 165):
        strip = crop_box(frame, [v * sc for v in (x, 240, x + 40, 840)])
        if not strip.size:
            return False
        b, g, r = np.moveaxis(strip[:, :, :3].astype(np.int16), -1, 0)
        lit = (r > 180) & (g > 60) & (r - b > 110)
        if (lit.sum(axis=1) >= max(1, round(3 * sc))).mean() < 0.65:
            return False
    return True


def read_gift_cards(s: Screen, frame) -> list[tuple[float, str]]:
    """기프트 카드들 → [(카드 중심 x 1920 기준, 이름+설명 글자)] 왼쪽부터."""
    labels = sorted(s.find_all("gift/choice_label", frame), key=lambda m: m.x)
    if not labels:
        # 이미 선택된 카드는 주황 빛 때문에 템플릿 점수가 0.73 안팎으로 내려간다.
        labels = sorted(s.find_all("gift/choice_label", frame, threshold=0.68), key=lambda m: m.x)
    centers = [(m.x - s.region["left"]) / s.scale + LABEL_TO_CARD_DX for m in labels]
    if not centers:
        # OCR로만 감지한 보상 화면도 동일한 우선순위와 선택 개수 검사를 사용한다.
        lines = situation.read_lines(s, frame)
        centers = sorted({x + LABEL_TO_CARD_DX for t, x, y in lines
                          if 250 < x < 1700 and 150 < y < 800
                          and (t.upper().replace("0", "O") in ("획득EGO기프트", "획득EGOGIFT", "획득기프트")
                               or t.upper().startswith("획득EG"))})
        if not centers:
            return []
    texts = ["" for _ in centers]
    for ln in ocr.read_bright(frame, [v * s.scale for v in GIFT_CARD_TEXT_BAND]):
        cx = ln.cx / s.scale
        i = min(range(len(centers)), key=lambda k: abs(centers[k] - cx))
        if abs(centers[i] - cx) < 200:
            texts[i] += " " + ln.text
    return list(zip(centers, texts))


FIRST_GIFT = "먼지에서 먼지로"          # 처음 보상으로 고를 기프트 (사용자 지정 2026-11-30)


def click_card(s: Screen, x: float, y: float, w: float, h: float) -> bool:
    """카드를 누르고 화면이 바뀌었는지(선택 표시) 확인. 안 바뀌면 한 번 더 (최대 3번)."""
    for attempt in range(3):
        before = s.grab()
        controls.click_at(s.region, x, y, w, h, delay=0.35)
        if _diff(before, s.grab()) >= 0.3:
            return True
        log.info("카드를 눌렀는데 선택 표시가 안 보임 → 다시 누름 (%d)", attempt + 1)
        time.sleep(0.4)
    return False


def click_card_then_confirm(s: Screen, x: float, y: float, w: float, h: float, confirm: tuple) -> None:
    """카드를 누르고 → 선택 표시를 확인한 뒤에만 확인/선택 버튼."""
    if click_card(s, x, y, w, h):
        controls.click_at(s.region, *confirm, delay=0.05)


GIFT_COUNT_BOX = (1600, 830, 1830, 905)   # '선택 N/M' 버튼 (하드 보스 보상은 M=2)
GIFT_WARN_BOX = (620, 420, 1300, 620)     # '선택 가능 횟수가 남았습니다' 경고 글자
GIFT_WARN_CANCEL = (773, 740, 280, 50)    # 경고 '취소' (돌아가서 더 고름)


def gift_count(s: Screen, frame, box: tuple[int, int, int, int] = GIFT_COUNT_BOX) -> tuple[int, int]:
    """'선택 N/M' → (고른 수, 고를 수). 못 읽으면 (0, 1)."""
    import re
    t = "".join(l.text for l in ocr.read(frame, [v * s.scale for v in box]))
    m = re.search(r"(\d)\s*/\s*(\d)", t)
    return (int(m.group(1)), int(m.group(2))) if m else (0, 1)


def _trial_penalty(text: str, strategy: str) -> int:
    """구멍런 고난 회피: 받는 피해량 감소 / 최대 체력 증가 / 방어 레벨 증가는 강한 감점."""
    if strategy not in ("hole", "double_hole"):
        return 0
    sq = ocr.squash(text)
    import re
    compact = re.sub(r"\s+", "", text).upper()
    hp = r"(?:최대)?(?:체력|HP)"
    if (re.search(hp + r"(?:(?:이|가|을)?증가|[+＋]|\d{1,3}%)", compact)
            or re.search(hp + r"(?:이|가)\d{1,3}%증가", compact)):
        return 1000
    return 300 * ("받는피해량" in sq) + 100 * ("방어레벨" in sq)


def on_theme_gift_choice(s: Screen) -> None:
    """기프트 카드 고르기 (테마팩 보상, 전투 보상 기프트 등): 프로필 규칙대로 카드 선택.
    카드 클릭 → (선택 표시 확인) → '선택' → (획득 팝업은 따로 처리)."""
    frame = wait_still(s)
    template_match = is_state(s, State.THEME_GIFT_CHOICE, frame)
    if not template_match and situation.infer(s, frame) not in (State.REWARD_GIFT, State.THEME_GIFT_CHOICE):
        return
    sc = s.scale
    prof = profiles.current()
    # '선택 가능 횟수가 남았습니다' 경고가 떠 있으면 → 취소하고 마저 고름
    warn = ocr.squash(" ".join(l.text for l in ocr.read(frame, [v * sc for v in GIFT_WARN_BOX])))
    if "횟수가남" in warn or "선택하지않고" in warn:
        log.info("기프트 선택: '선택 가능 횟수가 남음' 경고 → 취소하고 마저 고름")
        controls.click_at(s.region, *GIFT_WARN_CANCEL, delay=0.6)
        frame = wait_still(s)
    cards = read_gift_cards(s, frame)
    if not cards:
        return
    picked, total = gift_count(s, frame)   # 하드 보스 보상은 2개 ('선택 0/2')
    kws = prof.gift_keywords
    ranks = [keyword_rank(t, kws) for _, t in cards]
    tiers = [gifticon.roman(frame, [v * sc for v in (cx - 55, 295, cx + 45, 375)], sc) for cx, _ in cards]
    penalties = [_trial_penalty(t, prof.strategy) for _, t in cards]
    if prof.uses_hole:
        order = sorted((k for k, (_, text) in enumerate(cards) if penalties[k] < 1000 and text.strip()),
                       key=lambda k: (penalties[k], ranks[k], -tiers[k], k))
    else:
        # 높은 등급 먼저, 같은 등급이면 화상, 그래도 같으면 왼쪽
        order = sorted(range(len(cards)), key=lambda k: (-tiers[k], ranks[k], k))
    # 사용자 지정(화상 덱): 처음 보상(이번 판에 아직 없으면)은 '먼지에서 먼지로' 최우선
    global _gift_retry
    hit = None
    first = FIRST_GIFT
    if not prof.uses_hole and not fusion.has(set(theme.run.owned), first):
        hit = next((k for k, (_, t) in enumerate(cards) if "먼지에서" in ocr.squash(t) or "먼지로" in ocr.squash(t)), None)
        if hit is not None:
            order.remove(hit)
            order.insert(0, hit)
    # 1장짜리 전투 보상 화면은 '선택' 버튼에 N/M 표기가 없으므로 이미 선택된 카드의 주황 테두리도 확인한다.
    selected_xs = {cx for cx, _ in cards if _gift_card_selected(s, frame, cx)}
    if selected_xs and total == 1 and len(selected_xs) == 1:
        _gift_picks.update(selected_xs)
        if picked == 0:
            picked = len(selected_xs)
    elif picked and len(selected_xs) == picked:
        _gift_picks.update(selected_xs)
    # 이미 고른 만큼(앞 순위)은 건너뛰고 남은 수만큼 더 고름 (카드는 누를 때마다 선택/해제가 바뀜)
    need = max(total - picked, 0)
    candidates = [k for k in order if cards[k][0] not in _gift_picks]
    if prof.uses_hole and total > 1 and candidates and need > len(candidates):
        # 체력 증가 고난을 뺀 카드만으로는 모자람 → 감점이 낮은 카드부터 마저 채움 (읽을 수 없는 카드는 제외)
        rest = sorted((k for k, (_, text) in enumerate(cards)
                       if k not in candidates and text.strip() and cards[k][0] not in _gift_picks),
                      key=lambda k: (penalties[k], ranks[k], -tiers[k], k))
        codes.report("RWD-202", "감점 없는 카드 %d장", len(candidates))
        candidates += rest
        if need > len(candidates):
            raise codes.fail("RWD-902", "필요 %d장, 가능 %d장", need, len(candidates))
    if prof.uses_hole and need > len(candidates):
        raise codes.fail("RWD-902", "체력 증가 고난 제외, 필요 %d장, 가능 %d장", need, len(candidates))
    for i in candidates[:need]:
        bx, text = cards[i]
        log.info("기프트 선택 (%d/%d): %d번째 카드 %d등급%s (등급 %s, 고난감점 %d) | %s",
                 picked + 1, total, i + 1, tiers[i],
                 f" {kws[ranks[i]]}" if ranks[i] < len(kws) else "", tiers, penalties[i], text.strip()[:30])
        if click_card(s, bx, GIFT_CARD_CENTER_Y, *GIFT_CARD_SIZE):
            _gift_picks.add(bx)
            if i == hit:
                theme.run.owned.add(first)
            if prof.uses_hole:
                theme.run.owned.update(b for b in fusion.HOLE_KNOWN_GIFTS
                                       if fusion.has({text}, b) or ocr.squash(b) in ocr.squash(text))
            else:
                theme.run.owned.update(b for b in fusion.BURN_GIFTS
                                       if fusion.has({text}, b) or ocr.squash(b) in ocr.squash(text))
            picked += 1
    after = s.grab()
    now, _ = gift_count(s, after)
    if now == 0 and total == 1 and sum(_gift_card_selected(s, after, cx) for cx, _ in cards) == 1:
        now = 1
    if (now < total and (total > 1 or not template_match or not picked)):
        _gift_retry += 1
        if _gift_retry > 3:
            raise codes.fail("RWD-901", "%d/%d", now, total)
        if now == 0 or len(_gift_picks) > now:
            _gift_picks.clear()
        codes.report("RWD-203", "%d/%d", now, total)
        return
    reset_gift_choice()
    # 선택된 카드는 다시 누르면 해제된다. 확정 버튼 중앙만 누른다.
    controls.click_at(s.region, *GIFT_SELECT[:2], 100, 38, delay=0.15)
    if not s.wait_for("entry/popup_gift_acquired", timeout=1.4):
        diagnostics.event("gift_wait", selected=now, total=total, cards=len(cards))


def on_loading(s: Screen) -> None:
    time.sleep(0.1)


def on_map(s: Screen) -> None:
    nav.step(s)


def on_node_panel(s: Screen) -> None:
    nav.enter(s)


EVENT_BUTTON = (1700, 958, 220, 75)   # 이벤트 우하단 SKIP / 다음으로 / 돌아가기 / 판정 시작 (같은 자리)
EVENT_SETTLE = 2                      # SKIP을 눌러도 화면이 이만큼 연속으로 안 바뀌면 '다 넘김'
EVENT_RIGHT_X = 1000                  # 화면 변화는 이 x보다 오른쪽만 봄 (왼쪽은 이벤트 영상 칸)
_event_still = 0
_check_zero_streak = 0

# 판정 인격 선택: 하단 초상화 12칸 (1920 기준 x), 위에 예상 확률 표시(매우 높음/높음/보통/낮음/매우 낮음)
PORTRAIT_X = [round(122 + 104.4 * k) for k in range(12)]
LABEL_BAND = (906, 940)        # 예상 확률 글자 높이 범위 (y1, y2) — 아래 초상화 테두리(선택 시 금색)는 빼야 함
PORTRAIT_Y = 1000
CHECK_PANEL_BOX = (1100, 180, 1830, 520)   # '○○ 판정 / 판정을 진행할 인격을 선택하세요' 영역
LABEL_TEXT_W = 35              # '높음'/'보통' 글자 폭(px). '매우 높음'은 약 2배


def _diff(a, b) -> float:
    return change(a, b)


def event_choices_visible(s: Screen, frame) -> bool:
    if s.find("event/choice_header", frame, threshold=0.8):
        return True
    lines = ocr.read(frame, [v * s.scale for v in (980, 60, 1900, 410)], upscale=2)
    return any(ocr.squash(line.text) == "선택지" for line in lines)


def on_event(s: Screen) -> None:
    """이벤트 화면 (사용자 습관대로):

    1) 판정 인격 선택 화면이면 → 예상 확률이 가장 높은('매우 높음') 인격 클릭 → '판정 시작'
    2) 아니면 우하단 버튼(SKIP 등)을 계속 누름. 화면이 바뀌는 동안은 계속 누르기만 함
    3) 눌러도 화면이 더 이상 안 바뀌면 그때 판단:
       '선택지' 화면이면 bot/events.py 규칙(EVENT_RULES.md)대로 고름, 아니면 대기
    """
    global _event_still, _check_zero_streak
    before = s.grab()
    sc = s.scale

    # 1) '선택지' 제목이 보이면 판정 OCR보다 먼저 처리한다.
    #    (선택지 설명에 '판정 성공 시, 편성 인격 레벨 증가'처럼 '판정'+'인격'이 함께 들어가면
    #     판정 인격 선택 화면으로 오인해 무한 루프에 빠질 수 있음)
    if event_choices_visible(s, before):
        _event_still = 0
        _check_zero_streak = 0
        events.choose(s)
        time.sleep(0.4)
        return

    # 2) 판정 화면
    panel = " ".join(ln.text for ln in ocr.read(before, [v * sc for v in CHECK_PANEL_BOX]))
    if "판정" in panel and ("인격" in panel or "보내" in panel or "확률" in panel):
        _event_still = 0
        if s.exists("event/check_start_right", before):
            _check_zero_streak = 0
            log.info("판정: '판정 시작'")
            controls.click_at(s.region, *EVENT_BUTTON, delay=0.8)
        else:
            pick_check_personality(s, before)
        return

    _check_zero_streak = 0
    # 3) 화면이 바뀌는 동안은 계속 넘김 — 변화는 오른쪽(글·선택지) 영역만 봄 (왼쪽 영상은 늘 움직임)
    controls.click_at(s.region, *EVENT_BUTTON, delay=0.35)
    after = s.grab()
    x0 = int(EVENT_RIGHT_X * sc)
    if _diff(before[:, x0:], after[:, x0:]) >= 1.0:
        _event_still = 0
        return
    _event_still += 1
    if _event_still < EVENT_SETTLE:
        return

    # 3) 더 이상 변화 없음 → 판단
    if event_choices_visible(s, after):
        _event_still = 0
        events.choose(s)              # 선택지 → 규칙대로 (bot/events.py)
        time.sleep(0.4)
        return
    if _event_still >= 6:
        codes.report("EVT-203")
        s.save_debug("event_stuck")
        time.sleep(3.0)


def _label_grade(s: Screen, tile) -> int:
    """칸 하나의 예상 확률 글자 → 5 매우 높음 / 4 높음 / 3 보통 / 2 낮음 / 1 매우 낮음 / 0 없음.

    글자가 작아서 OCR이 잘 못 읽음('높음'→'노 으') → 글자 그림 비교 + 글자 폭으로 판단.
    빨간색('낮음'/'매우 낮음')은 흑백 변환(0.299*R) 시 어두워지므로 B/G/R 최댓값(HSV V)으로 획을 추출.
    """
    if not tile.size:
        return 0
    v = tile.max(axis=2)
    min_col_h = max(2, int(round(3 * s.scale)))
    cols = np.where((v > 155).sum(axis=0) >= min_col_h)[0]
    if len(cols) < 4:
        return 0
    width = (cols.max() - cols.min()) / s.scale
    wide = width > LABEL_TEXT_W * 1.5

    def sc_(name):
        if not s.has_template(name):
            return 0.0
        return ncc(tile, s._template(name))      # 글자 그림을 밝기로 비교 (색 무관)

    high, mid, low = sc_("check/label_high"), sc_("check/label_mid"), sc_("check/label_low")
    if high >= 0.7 and high >= mid and high >= low:
        return 5 if wide else 4
    if mid >= 0.7 and mid >= low:
        return 3
    return 1 if wide else 2


def read_check_grades(s: Screen, frame) -> list[int]:
    sc = s.scale
    y1, y2 = (int(v * sc) for v in LABEL_BAND)
    w = int(46 * sc)
    return [_label_grade(s, crop_box(frame, (x*sc-w, y1, x*sc+w, y2))) for x in PORTRAIT_X]


def _bench_portraits(s: Screen, frame) -> list[int]:
    """전투 미출전 대기 인격(SP=0) 인덱스. 출전·대기 구분이 확실할 때만 반환."""
    if frame is None or not getattr(frame, "size", 0) or frame.ndim < 3:
        return []
    sc = s.scale
    min_white = max(8, int(15 * sc * sc))
    bench = []
    for idx, x in enumerate(PORTRAIT_X):
        sp = crop_box(frame, ((x + 6) * sc, 1005 * sc, (x + 46) * sc, 1046 * sc))
        if not sp.size:
            continue
        if int((sp.min(axis=2) > 135).sum()) < min_white:
            bench.append(idx)
    return bench if 0 < len(bench) < len(PORTRAIT_X) else []


def _check_penalty_summary(s: Screen, frame) -> str:
    txt = " ".join(ln.text for ln in ocr.read(frame, [v * s.scale for v in CHECK_PANEL_BOX]))
    hits = [w for w in ("체력", "정신력", "피해", "감소", "사망", "출혈", "화상") if w in txt]
    return ", ".join(hits) if hits else "불명"


def pick_check_personality(s: Screen, frame) -> None:
    global _check_zero_streak
    grades = read_check_grades(s, frame)
    log.info("판정 예상 확률: %s", grades)
    if not any(grades):
        # 설명문 속 ‘판정’과 실제 인격 선택을 구분하고 작은 글자를 확대 판독한다.
        band = [v * s.scale for v in (60, 888, 1330, 948)]
        for line in ocr.read(frame, band, upscale=2):
            grade = {"매우높음": 5, "높음": 4, "보통": 3, "낮음": 2, "매우낮음": 1}.get(ocr.squash(line.text))
            if grade:
                x = line.cx / s.scale
                idx = min(range(len(grades)), key=lambda k: abs(PORTRAIT_X[k] - x))
                if abs(PORTRAIT_X[idx] - x) < 45:
                    grades[idx] = grade
        if any(grades):
            codes.report("EVT-101", "확대 판독 %s", grades)
    if not any(grades) and _check_zero_streak == 0:
        # 판정 패널 등장 애니메이션 중에는 확대해도 글자가 없다.
        time.sleep(0.35)
        frame = s.grab()
        grades = read_check_grades(s, frame)
        if any(grades):
            codes.report("EVT-101", "새 화면 %s", grades)
    best = max(grades)
    if best == 0:
        _check_zero_streak += 1
        if _check_zero_streak < 5:
            codes.report("EVT-204", "%d번째", _check_zero_streak)
            time.sleep(1.5)
            return
        _check_zero_streak = 0
        s.save_debug("check_unreadable")
        if event_choices_visible(s, frame):
            events.choose(s)
        else:
            codes.report("EVT-205")
        return
    else:
        _check_zero_streak = 0
        labels = {5: "매우 높음", 4: "높음", 3: "보통", 2: "낮음", 1: "매우 낮음"}
        label = labels[best]
        bench = [idx for idx in _bench_portraits(s, frame) if grades[idx]] if best <= 2 else []
        if best <= 2 and bench:
            i = max(bench, key=lambda idx: (grades[idx], -idx))
            label = labels[grades[i]]
            log.info("판정: 전원 불리 이하(최고 %s, 패널티: %s) → 전투 미출전 대기 인격(미끼) %d번째 (%s) 선택",
                     labels[best], _check_penalty_summary(s, frame), i + 1, label)
        else:
            i = grades.index(best)            # 같으면 왼쪽부터
    log.info("판정: %d번째 인격 (%s) 선택", i + 1, label)
    controls.click_at(s.region, PORTRAIT_X[i], PORTRAIT_Y, 70, 70, delay=0.3)
    if s.wait_for("event/check_start_right", timeout=2.0):
        controls.click_at(s.region, *EVENT_BUTTON, delay=0.8)


BATTLE_GEAR_OFFSET = (-142, 26)   # 승률 버튼 중심 → 왼쪽 '전투 시작' 톱니 중심 (1920 기준 실측)


def _find_winrate(s: Screen, frame=None):
    frame = s.grab() if frame is None else frame
    for name in ("battle/winrate_button", "battle/winrate_button_any", "battle/winrate_button_hover"):
        if s.has_template(name):
            m = s.find(name, frame, threshold=0.85)
            if m:
                return m
    return None


def _battle_prep_default(s: Screen) -> None:
    """모든 전투(보스 포함): 짧은 안정화 후 P + Enter, 미반응 시 키보드 1회 빠른 재시도, 그래도 안 되면 마우스 폴백."""
    s.focus()
    time.sleep(random.uniform(0.22, 0.35))
    controls.battle_auto()
    if wait_gone(s, State.BATTLE_PREP, timeout=1.2):
        return
    log.info("전투: P+Enter 미반응 → P+Enter 재시도")
    s.focus()
    controls.battle_auto()
    if wait_gone(s, State.BATTLE_PREP, timeout=1.2):
        return
    m = _find_winrate(s)
    if not m:
        return
    log.info("전투: P+Enter 재시도 미반응 → '승률' 버튼 클릭으로 포커스 확보 및 자동 배치")
    controls.click_match(m, delay=0.25)
    controls.park(s.region, avoid=[(1250, 740, 1850, 960)])
    controls.press("enter", delay=0.2)
    if wait_gone(s, State.BATTLE_PREP, timeout=1.2):
        return
    gx = int(m.x + BATTLE_GEAR_OFFSET[0] * s.scale)
    gy = int(m.y + BATTLE_GEAR_OFFSET[1] * s.scale)
    log.info("전투: Enter 미반응 → 전투 시작 톱니 클릭 (%d, %d)", gx, gy)
    controls.click(gx, gy, delay=0.2, w=80 * s.scale, h=80 * s.scale)
    controls.park(s.region, avoid=[(1250, 740, 1850, 960)])
    wait_gone(s, State.BATTLE_PREP, timeout=2.0)


def on_battle_prep(s: Screen) -> None:
    """전투 준비: 구멍런은 1인 구멍 오버클록/각성, 일반·하드는 P + Enter."""
    if profiles.current().strategy == "double_hole":
        hole_battle.run_double_turn(s)
        return
    if profiles.current().strategy == "hole":
        hole_battle.run_turn(s, _battle_prep_default)
        return
    _battle_prep_default(s)


def _ego_overclock_visible(s: Screen) -> bool:
    """전투 HUD와 화면 중앙 OVER / CLOCK 양쪽 글자 및 붉은 시계를 함께 확인한다."""
    frame = s.grab()
    if frame is None or frame.ndim != 3 or frame.shape[2] < 3:
        return False
    for left, top, right, bottom, white, red in (
        (365, 474, 705, 603, 0.50, 0.10),
        (1172, 474, 1594, 603, 0.50, 0.10),
        (740, 350, 1150, 750, 0.10, 0.20),
    ):
        tile = crop_box(frame, [v * s.scale for v in (left, top, right, bottom)])
        if not tile.size:
            return False
        b, g, r = cv2.split(tile[:, :, :3])
        if ((b > 210) & (g > 210) & (r > 220)).mean() < white:
            return False
        if ((r > 190) & (g < 155) & (b < 155)).mean() < red:
            return False
    return is_state(s, State.BATTLE_RUNNING, frame)


def on_battle_running(s: Screen) -> None:
    if profiles.current().strategy != "double_hole" or not _ego_overclock_visible(s):
        time.sleep(0.12)
        return

    # 커서 이동 중 연출이 끝났으면 버튼을 누르지 않는다.
    with controls.hold_button_at(s.region, 960, 540, verify=lambda: _ego_overclock_visible(s)) as active:
        if not active:
            return
        started = time.monotonic()
        log.info("E.G.O. 오버클록 연출 확인 → 빨리감기")
        while time.monotonic() - started < 3.0:
            controls.gate.check()
            if not _ego_overclock_visible(s):
                break
            time.sleep(0.05)
    log.info("E.G.O. 빨리감기 종료 (%.2f초)", time.monotonic() - started)


def on_shop(s: Screen) -> None:
    """상점: 화상→진동 구매, 새로고침, 화상 ++ 강화, 나가기 (bot/shop.py)."""
    shop.on_shop(s)
    wait_gone(s, State.SHOP, timeout=3.0)


def retry_shop_exit(s: Screen) -> None:
    shop._leave_shop(s)
    wait_gone(s, State.SHOP, timeout=3.0)


def on_reward_gift(s: Screen) -> None:
    on_theme_gift_choice(s)


REWARD_CARD_Y = 500                    # 전투 보상 카드 중심 높이
REWARD_OK = (1208, 792, 340, 55)


def on_reward_card(s: Screen) -> None:
    """전투 보상 카드 선택: 화상 > 진동 > 코스트 > 기프트 > 첫 카드 → 확인."""
    # 카드가 날아 들어오는 중에 누르면 선택이 안 됨 (실측: 0/1 그대로) → 화면이 멈출 때까지 기다림
    frame = wait_still(s)
    if not is_state(s, State.REWARD_CARD, frame):
        return
    lines = ocr.read_bright(frame, [v * s.scale for v in (300, 500, 1650, 680)])
    cards: dict[int, str] = {}
    xs: dict[int, list[float]] = {}
    for ln in lines:
        word = ocr.squash(ln.text)
        if len(word) < 2 or not any(ch.isalpha() for ch in word):
            continue
        k = int(round(ln.cx / s.scale / 155))
        cards[k] = cards.get(k, "") + " " + ln.text
        xs.setdefault(k, []).append(ln.cx / s.scale)
    if not cards:
        if not is_state(s, State.REWARD_CARD):
            return
        x = 840
    else:
        kws = profiles.current().gift_keywords
        sc = s.scale
        centers = {k: sum(v) / len(v) for k, v in xs.items()}   # 카드 설명 글자는 가운데 정렬 → 글자 중심 = 카드 중심
        tiers = {k: gifticon.roman(frame, [v * sc for v in (cx - 150, 314, cx - 60, 362)], sc)   # 왼쪽 위 동그라미 배지
                 for k, cx in centers.items()}

        def rank(kv):
            k, t = kv
            r = keyword_rank(t, kws)
            kind = r if r < len(kws) else len(kws) + (0 if "코스트" in t else 1 if "기프트" in t else 2)
            if profiles.current().strategy == "double_hole":
                sq = ocr.squash(t)
                resource = "자원" in sq and ("에고" in sq or "죄악" in sq or "EGO" in sq.upper())
                return (not resource, -tiers[k], kind, k)
            return (-tiers[k], kind, k)          # 높은 등급 먼저, 같은 등급이면 화상 → 코스트 → 기프트
        k, text = min(cards.items(), key=rank)
        log.info("보상 카드: %d등급 %s (등급 %s)", tiers[k], text.strip(), list(tiers.values()))
        x = centers[k]
    # 카드 먼저 고르고(선택 표시 확인) → 그다음에만 '확인' (아무것도 안 고르고 확인 → 경고 → 그제야 고르던 문제)
    click_card_then_confirm(s, x, REWARD_CARD_Y, 220, 260, confirm=REWARD_OK)
    wait_gone(s, State.REWARD_CARD, timeout=3.0)     # 다음 화면(기프트 선택 등)으로 넘어가기 전에 중복 클릭 차단


def on_floor_clear(s: Screen) -> None:
    frame = s.grab()
    lines = situation.read_lines(s, frame)
    if situation.infer(s, frame, lines) != State.FLOOR_CLEAR:
        return
    button = situation.safe_button(lines)
    if not button and not any(w in "".join(t for t, _, _ in lines) for w in situation.DENY_WORDS):
        matches = [b for b in lines if b[0] in ("다음층", "다음층으로") and b[2] > 400]
        button = matches[0] if len(matches) == 1 else None
    if button:
        controls.click_at(s.region, button[1], button[2], 160, 40)


RUN_CLAIM = (1690, 895, 250, 75)          # '탐사 완료' 화면 오른쪽 아래 '보상 수령'
END_REWARD_CLAIM = (1330, 817, 300, 55)   # '탐사 종료 보상' 팝업 '수령'
END_REWARD_CANCEL = (780, 733, 280, 50)   # '주간 추가 보상 미사용' 팝업 '취소'
END_REWARD_CONFIRM = (1145, 740, 280, 50) # '주간 추가 보상 미사용' 팝업 '확인'
# '탐사 종료 보상' 주간 추가 보상 토글 3칸 (x1, y1, x2, y2, 1920 기준)
# 실측 밝기(max-BGR 평균): ON(노랑) ≈200 / OFF(활성) ≈52 / 잠금·소진 ≈15
WEEKLY_BONUS_SLOTS = (
    (771, 356, 904, 396),
    (922, 356, 1055, 396),
    (1074, 356, 1207, 396),
)


def _weekly_slot_state(frame: np.ndarray, box: tuple[int, int, int, int], scale: float) -> str:
    """주간 추가 보상 토글 1칸 상태 → 'on' / 'off' / 'disabled'."""
    crop = crop_box(frame, [v * scale for v in box])
    if not crop.size:
        return "disabled"
    bright = float(crop.max(axis=2).mean()) if crop.ndim == 3 else float(crop.mean())
    if bright >= 120.0:
        return "on"
    if bright >= 30.0:
        return "off"
    return "disabled"


def _settled_weekly(s: Screen, frame: np.ndarray) -> np.ndarray | None:
    """토글 밝기가 멈춘 화면. 창이 서서히 밝아지는 동안에는 켜진 칸도 꺼진 밝기로 보인다.

    실측: 다 뜬 창은 켜짐 239, 꺼짐 52, 비활성 15로 늘 같다. 1.2초 안에 안 멈추면 None.
    """
    def levels(f):
        return [float(crop_box(f, [v * s.scale for v in box]).mean()) for box in WEEKLY_BONUS_SLOTS]
    before = levels(frame)
    for _ in range(4):
        time.sleep(0.3)
        frame = s.grab()
        now = levels(frame)
        if max(abs(a - b) for a, b in zip(before, now)) <= 3:
            return frame
        before = now
    return None


def _sync_weekly_bonus(s: Screen, frame: np.ndarray, want: bool) -> bool:
    """주간 추가 보상 토글을 want(True=전부 ON, False=전부 OFF)에 맞춤. 원하는 상태가 되면 True.

    수령은 되돌릴 수 없으므로 밝기가 멈춘 화면으로만 판단한다."""
    sc = s.scale
    frame = _settled_weekly(s, frame)
    if frame is None:
        return False
    clicked = False
    indices = range(len(WEEKLY_BONUS_SLOTS)) if want else range(len(WEEKLY_BONUS_SLOTS) - 1, -1, -1)
    for idx in indices:
        box = WEEKLY_BONUS_SLOTS[idx]
        st = _weekly_slot_state(frame, box, sc)
        if (want and st == "off") or (not want and st == "on"):
            cx = (box[0] + box[2]) / 2
            cy = (box[1] + box[3]) / 2
            log.info("탐사 종료 보상: 주간 추가 보상 %d번 %s (%s)",
                     idx + 1, "켬" if want else "끔", "하드" if want else "노말")
            controls.click_at(s.region, cx, cy, 100, 28, delay=0.35)
            frame = s.grab()
            clicked = True
    if clicked:
        frame = _settled_weekly(s, frame)
        if frame is None:
            return False
    states = [_weekly_slot_state(frame, box, sc) for box in WEEKLY_BONUS_SLOTS]
    log.info("탐사 종료 보상: 주간 추가 보상 칸 %s", states)
    if want:
        return "off" not in states
    return "on" not in states


_claim_at = None


def on_run_complete(s: Screen) -> None:
    """판 끝 '탐사 완료' → '보상 수령' → '탐사 종료 보상'(하드=주간 보너스 ON / 노말=OFF) → '수령'."""
    frame = s.grab()
    global _claim_at
    want_weekly = profiles.current().use_weekly_bonus
    msg = ocr.squash(" ".join(l.text for l in ocr.read(frame, [v * s.scale for v in (600, 450, 1320, 590)])))
    if "주간추가" in msg and ("사용하지" in msg or "수령하" in msg):   # 실측 '수령하人l겠습니까'
        if want_weekly:
            codes.report("RUN-201")
            controls.click_at(s.region, *END_REWARD_CANCEL, delay=0.8)
        else:
            log.info("탐사 종료 보상: 주간 추가 보상 안 쓰고 수령 → 확인")
            controls.click_at(s.region, *END_REWARD_CONFIRM, delay=1.5)
        return
    if ("보상을수령하" in msg or ("수령하시" in msg and "주간추가" not in msg)
            or (s.has_template("result/reward_confirm_popup") is True
                and s.exists("result/reward_confirm_popup", frame, threshold=0.80) is True)):
        log.info("탐사 종료 보상: 보상 수령 확인 창 → 확인")
        controls.click_at(s.region, *END_REWARD_CONFIRM, delay=1.5)
        return
    # 수령 후 배경이 다시 검출돼도 확인 창이 뜰 시간을 준다.
    if _claim_at is not None and _claim_at[0] == want_weekly and time.monotonic() - _claim_at[1] < 8:
        time.sleep(0.4)
        return
    t = ocr.squash(" ".join(l.text for l in ocr.read(frame, [v * s.scale for v in (420, 780, 1510, 860)])))
    if "수령포기" in t or "유리창" in t:
        if not _sync_weekly_bonus(s, frame, want_weekly):
            codes.report("RUN-202")
            return
        log.info("탐사 종료 보상 → 수령 (주간 추가 보상 %s)", "소모" if want_weekly else "미소모")
        _claim_at = (want_weekly, time.monotonic())
        controls.click_at(s.region, *END_REWARD_CLAIM[:2], 120, 30, delay=1.5)
    else:
        log.info("탐사 완료 → 보상 수령")
        controls.click_at(s.region, *RUN_CLAIM, delay=1.5)
    theme.run.floor = None
    theme.run.arriving = None
    nav.reset()
    mapgraph.last_node_kind = None


def on_defeat(s: Screen) -> None:
    if not _click_first(s, ["result/give_up", "common/confirm"]):
        for t, x, y in situation.read_lines(s, s.grab()):
            if y > 400 and t in ("확인", "보상수령", "탐사종료", "포기"):
                controls.click_at(s.region, x, y, 160, 40)
                break
    theme.run.floor = None
    theme.run.arriving = None
    nav.reset()
    mapgraph.last_node_kind = None


def _safe_button(s):
    button = situation.safe_button(situation.read_lines(s, s.grab()))
    if button:
        controls.click_at(s.region, button[1], button[2], 160, 40)


def on_popup_confirm(s: Screen) -> None:
    if not _click_if(s, "common/confirm_popup_ok"):
        _safe_button(s)


PERSONALITY_BACK = (98, 100, 85, 38)   # 인격 화면 좌측 상단 ← 버튼
UNKNOWN_BACK_AFTER = 4.0     # 모르는 화면이 이 시간(초) 넘게 계속되면 ← 뒤로가기 시도
_unknown_since: float | None = None
_unknown_last: float = 0.0
SITUATION_AFTER = 1.2        # 모르는 화면이 이만큼 이어지면 글자로 상황 파악 시작
SITUATION_EVERY = 1.5        # 글자 읽기 간격 (한 번에 0.3~0.5초 걸림)
GENERIC_AFTER = 5.0          # 이만큼 지나도 모르면 취소/닫기/확인 버튼 시도
_sit_last = 0.0
_sit_saved = 0


_gift_retry = 0
_gift_picks = set()
_unknown_lines = None


def reset_gift_choice():
    global _gift_retry
    _gift_retry = 0
    _gift_picks.clear()


def reset_unknown():
    global _unknown_since, _unknown_last, _unknown_lines, _sit_last
    _unknown_since, _unknown_last, _unknown_lines, _sit_last = None, 0.0, None, 0.0


def reset_session():
    global _claim_at
    _claim_at = None
    hole_battle._double_portraits.clear()
    theme.run.stage_retries.clear()
    global _star_done, _event_still, _check_zero_streak, _md_in_progress_since, _md_last_seen
    global _sit_saved
    global _team_tried, _observe_tab_done
    reset_unknown()
    reset_gift_choice()
    _star_done = False
    _team_tried = False
    _observe_tab_done = False
    _observe_picked.clear()
    nav.reset()
    mapgraph.last_node_kind = None
    _event_still = _check_zero_streak = _sit_saved = 0
    _md_in_progress_since = None
    _md_last_seen = 0.0


def relearn() -> None:
    """정체 복구 1단계: 화면을 처음 보는 것처럼 다시 판단하게 만든다. 판의 진행 기록은 건드리지 않는다."""
    global _event_still, _check_zero_streak, _observe_tab_done
    reset_unknown()
    reset_gift_choice()
    nav.reset()
    _event_still = _check_zero_streak = 0
    _observe_tab_done = False


def resolve_unknown(s: Screen, force=False) -> State | None:
    global _unknown_since, _unknown_last, _sit_last, _sit_saved, _unknown_lines
    now = time.time()
    _unknown_lines = None
    if _unknown_since is None:
        _unknown_since = now
    _unknown_last = now
    if not force and (now - _unknown_since < SITUATION_AFTER or now - _sit_last < SITUATION_EVERY):
        return None
    _sit_last = now
    frame = s.grab()
    if s.find("event/choice_header", frame, threshold=0.8):
        return State.EVENT
    _unknown_lines = situation.read_lines(s, frame)
    st = situation.infer(s, frame, _unknown_lines)
    if st in (None, State.UNKNOWN):
        if event_choices_visible(s, frame):
            return State.EVENT
        panel = " ".join(l.text for l in ocr.read(frame, [v * s.scale for v in CHECK_PANEL_BOX]))
        if "판정" in panel and any(w in panel for w in ("인격", "보내", "확률")):
            return State.EVENT
    if st not in (None, State.UNKNOWN, State.LOADING) and _sit_saved < 20:
        _sit_saved += 1
        # 같은 프레임을 다시 캡처하고 모든 템플릿과 OCR을 재실행하지 않는다.
        if config.DEBUG:
            summary = f"글자로 추론: {st.name}\n[화면 글자]\n" + " / ".join(t for t, _, _ in _unknown_lines)
            diagnostics.evidence(f"ocr_{st.name}", frame, report=(
                lambda path: path.write_text(summary, encoding="utf8")) if config.DEBUG_REPORT else None)
    return st


def on_unknown(s: Screen) -> None:
    """모르는 화면 (로딩·연출 중이거나 템플릿 없는 화면).

    [예외] 잘못 눌러서 들어간 화면 (예: 편성에서 캐릭터를 눌러 열린 인격 화면):
    4초 넘게 모르는 화면이고 좌측 상단에 ← 가 보이면 눌러서 원래 화면으로 돌아감.
    """
    global _unknown_since, _unknown_last
    # [예외] 인격 화면(← 인격: 이름) → 바로 ← (템플릿이 절반 해상도 화면에서 잘라서 기준을 낮춤)
    if s.find("common/personality_back", threshold=0.65):
        log.info("인격 화면에 잘못 들어옴 → ← 뒤로가기")
        controls.click_at(s.region, *PERSONALITY_BACK, delay=0.6)
        return
    now = time.time()
    if _unknown_since is None:
        _unknown_since = now
    lines = _unknown_lines
    if now - _unknown_since < UNKNOWN_BACK_AFTER:
        time.sleep(0.1)
        return
    if s.find("common/back_arrow", threshold=0.8):
        log.info("모르는 화면 %.0f초 + 좌측 상단 ← 보임 → 뒤로가기", now - _unknown_since)
        before = s.grab()
        _at(s, "back_arrow")
        end = time.monotonic() + 2.0
        while time.monotonic() < end:
            frame = s.grab()
            if change(before, frame) >= 1.5 or detect_state(s, frame) != State.UNKNOWN:
                break
            time.sleep(WAIT_POLL)
        _unknown_since = time.time()
        return
    # 그래도 모르는 창: '취소/닫기'로 빠져나오거나, 위험한 낱말이 없는 '확인' 하나짜리 안내 창이면 확인
    if config.GENERIC_BUTTONS and lines is not None and now - _unknown_since > GENERIC_AFTER:
        b = situation.safe_button(lines)
        if b:
            codes.report("SIT-201", "%.0f초 뒤 '%s' (보이는 글자: %s)",
                         now - _unknown_since, b[0], situation.describe(lines, 8))
            s.save_debug(f"generic_{b[0]}")
            controls.click_at(s.region, b[1], b[2], 160, 40, delay=0.5)
            _unknown_since = time.time()
            return
        log.info("모르는 화면 %.0f초, 누를 만한 버튼 없음 (보이는 글자: %s)",
                 now - _unknown_since, situation.describe(lines, 8))
    time.sleep(0.1)


# ======================================================================
# 다음 화면 미리 대비: 방금 처리한 화면 → 다음에 나올 화면에서 누를 버튼 (중심 x, y, 너비, 높이)
#   핸들러가 끝나면 커서를 그 버튼 근처로 미리 옮겨 둠 → 화면이 바뀌자마자 짧게 움직여 클릭.
#   다음 화면이 매번 다르거나(지도 노드, 테마팩, 보상 카드) 키보드만 쓰는 곳(전투)은 안 옮김.
# ======================================================================
def _next_targets() -> dict[State, tuple[int, int, int, int]]:
    prof = profiles.current()
    return {
        State.LOBBY: POS["driver_md"],                  # 로비 → 운전석의 '거울 던전'
        State.DRIVER_SEAT: POS["md_chain_box"],         # 운전석 → 시지프의 거울 상자
        State.MD_ENTRY: POS["popup_enter_ok"],          # 상자 → 입장 팝업 '입장'
        State.POPUP_MD_ENTER: POS["team_confirm"],      # 입장 → 편성 '확인'
        State.TEAM_SELECT: POS["popup_low_level_ok"],   # 편성 → 레벨 경고 '확인'
        State.POPUP_LOW_LEVEL: prof.star_cards[0][:2] + (120, 40),   # 경고 → 별의 가호 첫 카드
        State.STAR_BLESSING: POS["popup_star_ok"],      # 가호 입장 → 가호 확인 팝업
        State.POPUP_STAR_CONFIRM: prof.ego_keyword[:2] + (120, 120),  # 가호 확인 → 시작 기프트 키워드
        State.EGO_KEYWORD: POS["ego_select"],
        State.EGO_OBSERVE: POS["popup_gift_ok"],        # 관측 선택 → 획득 팝업 '확인'
        State.THEME_GIFT_CHOICE: POS["popup_gift_ok"],  # 테마팩 보상 선택 → 획득 팝업 '확인'
        State.MAP: NODE_ENTER,                          # 노드 클릭 → 노드 패널 '입장'
        State.NODE_PANEL: EVENT_BUTTON,                 # 입장 → 이벤트 SKIP (전투면 편성 '전투 시작' 바로 위)
        State.EVENT: EVENT_BUTTON,                      # 이벤트는 계속 같은 자리
        State.THEME_PACK: (958, GIFT_CARD_CENTER_Y, 300, 300),   # 팩 선택 → 보상 기프트 카드 (가운데)
        State.REWARD_CARD: POS["popup_gift_ok"],        # 보상 카드 확인 → 획득 팝업 '확인'
        State.RUN_COMPLETE: END_REWARD_CLAIM,           # 보상 수령 → '탐사 종료 보상' 팝업 '수령'
    }


def premove(s: Screen, handled: State) -> None:
    """방금 처리한 화면(handled) 다음에 누를 버튼 근처로 커서를 미리 옮김."""
    if not config.PREMOVE or random.random() >= config.PREMOVE_PROB:
        return
    t = _next_targets().get(handled)
    if t is None:
        return
    x, y, w, h = t
    cx, cy = controls.cursor()
    bx = (cx - s.region["left"]) / s.scale
    by = (cy - s.region["top"]) / s.scale
    if abs(bx - x) <= w / 2 and abs(by - y) <= h / 2:
        return                                          # 이미 그 버튼 위
    sx, sy = controls.to_screen(s.region, x, y)
    # 버튼 안쪽(가운데 60%)에 멈춤 → 실제 클릭 때는 그 안에서 조금만 움직임
    controls.hover(sx, sy, w * 0.6 * s.scale, h * 0.6 * s.scale)


HANDLERS: dict[State, Callable[[Screen], None]] = {
    State.LOADING: on_loading,
    State.LOBBY: on_lobby,
    State.DRIVER_SEAT: on_driver_seat,
    State.MD_ENTRY: on_md_entry,
    State.POPUP_MD_ENTER: on_popup_md_enter,
    State.TEAM_SELECT: on_team_select,
    State.POPUP_LOW_LEVEL: on_popup_low_level,
    State.STAR_BLESSING: on_star_blessing,
    State.POPUP_STAR_CONFIRM: on_popup_star_confirm,
    State.EGO_KEYWORD: on_ego_keyword,
    State.EGO_OBSERVE: on_ego_observe,
    State.POPUP_GIFT_ACQUIRED: on_popup_gift_acquired,
    State.THEME_PACK: theme.on_theme_pack,
    State.THEME_OBSERVE: theme.on_theme_observe,
    State.THEME_GIFT_CHOICE: on_theme_gift_choice,
    State.NODE_PANEL: on_node_panel,
    State.MAP: on_map,
    State.BATTLE_PREP: on_battle_prep,
    State.BATTLE_RUNNING: on_battle_running,
    State.EVENT: on_event,
    State.SHOP: on_shop,
    State.REWARD_GIFT: on_reward_gift,
    State.REWARD_CARD: on_reward_card,
    State.FLOOR_CLEAR: on_floor_clear,
    State.RUN_COMPLETE: on_run_complete,
    State.DEFEAT: on_defeat,
    State.POPUP_CONFIRM: on_popup_confirm,
    State.UNKNOWN: on_unknown,
}
