"""상점 '기프트 합성' 창 조작 (판단은 bot/fusion.py).

합성 창 구조 (2026-11-30 실제 화면으로 확인, 1920x1080 기준):
  - 왼쪽: 재료 칸 3개 (위·왼쪽·오른쪽), 가운데 = 키워드 선택 칸, 아래 '예상 결과' (등급 + 키워드 확률)
  - 오른쪽 목록: 위쪽 '합성 가능' = 지금 만들 수 있는 조합식 결과 (누르면 재료가 저절로 채워짐)
                 아래 '보유 E.G.O 기프트' = 가진 기프트 (5칸씩, 스크롤). 이름은 없고 아이콘·등급·키워드 배지만
  - 목록 칸을 누르면 재료 칸에 들어감, 재료 칸을 누르면 빠짐
  - '합성' → 확인 창 '확인' → 'E.G.O 기프트를 획득했습니다' (결과 이름이 주황 칸에) → '확인'
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import cv2
import numpy as np

from bot.imgio import clamp_box, crop_box
import config
from bot import diagnostics
from bot import codes, controls, fusion, gifticon, ocr
from bot.screen import Screen

log = logging.getLogger("fusion")

BTN = {
    "open":      (441, 587, 150, 55),     # 상점 '기프트 합성'
    "kw_slot":   (550, 525, 110, 110),    # 가운데 키워드 칸 → 키워드 선택 창
    "kw_ok":     (1183, 850, 360, 60),    # 키워드 선택 창 '확인'
    "fuse":      (1183, 878, 360, 60),    # '합성'
    "confirm":   (1183, 875, 360, 60),    # '조합하시겠습니까?' 확인
    "result_ok": (960, 797, 300, 65),     # '획득했습니다' 확인
    "close":     (737, 878, 360, 60),     # 합성 창 '닫기'
}
KW_POS = {
    "burn": (499, 440), "bleed": (726, 440), "vibration": (953, 440), "rupture": (1180, 440), "sinking": (1406, 440),
    "poise": (500, 648), "charge": (731, 648), "slash": (962, 648), "pierce": (1192, 648), "blunt": (1424, 648),
}
MID_KEYWORD = "bleed"                     # 중간 단계(잡동사니 등급 올리기) 합성 키워드 — 어차피 다음 합성 재료로 씀
SLOTS = [(550, 320), (343, 528), (757, 528)]
LIST_BOX = (940, 300, 1680, 745)          # 목록에서 칸을 찾는 영역 (모서리가 이 안에 다 보이는 칸만)
CLEAR_Y = (360, 685)                      # 아이콘 중심이 이 안이면 오른쪽 아래 배지까지 다 보임 (아이콘 반높이 ≈62)
LIST_HOVER = (1300, 560, 500, 300)
ICON_SCALE = 1.32                         # 목록 아이콘 = 상점 아이콘의 약 1.32배 (등급·배지 읽기용)
KW_BURN_MIN, KW_VIB_MIN = 0.88, 0.82      # 실측: 화상 0.92~0.93 / 다른 키워드 최대 0.83, 진동 0.87 / 최대 0.73
# 합성 직후 새 기프트 둘레의 주황색 빛이 배지를 가려 화상도 '배지 없음'으로 읽힌다 (2026-12-25 14:04 업화 조각:
# 확인을 누르고 0.28초 뒤 점수 0.926 / 0.60초 뒤 0.632). 언제 사라지는지는 모르므로 시간이 아니라 밝기로 기다린다.
GLOW_EDGE = 60                            # 칸 위쪽 테두리 밝기. 실측: 보통 최대 50 (405칸) / 빛날 때 114. 모의 계산으로 70부터 오독
GLOW_START = 0.9                          # 확인을 누르고 이만큼은 지나야 빛이 시작됐는지 알 수 있음
GLOW_WAIT = 6.0                           # 한 화면에서 빛이 사라지기를 기다리는 최대 시간
EXPECT_TIER_BOX = (448, 680, 505, 727)    # '예상 결과' 등급 숫자
EXPECT_FLAME_BOX = (575, 678, 655, 728)   # '예상 결과' 화상 불꽃 아이콘 영역
RESULT_NAME_BOX = (490, 620, 745, 720)    # 획득 창 이름 칸
STALE_SLOT = "__STALE_SLOT__"
EXHAUSTED = "__EXHAUSTED__"               # 해당 등급 화상 기프트를 이미 전부 보유함 (소진)


@dataclass
class Item:
    view: int          # 맨 위에서 스크롤한 횟수
    x: int             # 그 상태에서 아이콘 중심 (1920 기준)
    y: int
    tier: int
    kw: str | None
    icon: np.ndarray   # 같은 칸인지 비교용
    recipe: bool = False   # '합성 가능' (조합식 결과)
    unsure: bool = False   # 합성 직후 빛 때문에 배지를 믿을 수 없음 → 재료로 쓰지 않음


def badge_visible(y: float) -> bool:
    """목록 맨 아랫줄(y≈715)은 배지가 잘려 화상 기프트도 '배지 없음'으로 읽힌다."""
    return CLEAR_Y[0] <= y <= CLEAR_Y[1]


# ---------------- 기본 동작 ----------------
def _at(s: Screen, key: str, delay: float = 0.4) -> None:
    controls.click_at(s.region, *BTN[key], delay=delay)


def is_open(s: Screen, frame=None) -> bool:
    return s.find("fuse/title", frame if frame is not None else s.grab(), threshold=0.8) is not None


def open_window(s: Screen) -> bool:
    global _fused_at
    _fused_at = None
    reset_view()
    for attempt in range(2):
        controls.click_at(s.region, *BTN["open"][:2], 54, 24, delay=0.5)
        if s.wait_for("fuse/title", timeout=2.5, threshold=0.8):
            return True
        frame = s.grab()
        if is_open(s, frame):
            return True
        if attempt or not any(s.find(t, frame) for t in ("shop/shop_title", "shop/shop_title_special")):
            break
        from bot import shop
        shop.close_popup(s)
        if is_open(s):
            return True
        log.info("합성: 상점 화면 확인 → 합성 버튼 중앙 재시도")
    if config.DEBUG:
        diagnostics.evidence("open_failed", frame, category="fusion")
    return False


def select_keyword(s: Screen, kw: str) -> None:
    global _cur_view
    _cur_view = None
    _at(s, "kw_slot", 0.6)
    controls.click_at(s.region, *KW_POS[kw], 150, 180, delay=0.3)
    _at(s, "kw_ok", 0.7)


def _scroll(s: Screen, n: int) -> None:
    hx, hy = controls.to_screen(s.region, *LIST_HOVER[:2])
    controls.hover(hx, hy, LIST_HOVER[2] * s.scale, LIST_HOVER[3] * s.scale)
    controls.scroll(n)
    time.sleep(0.20)


# 스크롤 위치 (사용자가 알려준 방식, 실제 화면 확인):
#   -1 = 맨 위 (제목 '보유 E.G.O 기프트'가 보이고 첫 줄이 y≈440)
#    0 = 맨 위에서 휠 1칸 → 제목이 사라지고 줄이 딱 맞음 (첫 줄 y≈375, 3줄이 다 보임)
#    k = 그 상태에서 휠 2칸씩 k번 → 정확히 한 줄씩 내려감
_cur_view: int | None = None
_fused_at: float | None = None            # 합성 결과 창을 닫은 시각. 목록을 한 번 다 읽으면 None
ALIGN_NOTCH = -1
ROW_NOTCH = -3


def reset_view() -> None:
    global _cur_view
    _cur_view = None


def _list_img(s: Screen, frame):
    sc = s.scale
    x1, y1, x2, y2 = (int(v * sc) for v in LIST_BOX)
    return frame[y1:y2, x1:x2]


def _list_diff(s: Screen, a, b) -> float:
    la, lb = _list_img(s, a), _list_img(s, b)
    if not la.size or la.shape != lb.shape:
        return 999.0
    return float(np.mean(cv2.absdiff(la, lb)))


THUMB_X = (1672, 1700)                    # 오른쪽 스크롤바 (손잡이가 밝음)
THUMB_TRACK = (300, 760)                  # 손잡이가 움직이는 세로 범위 (실측: 맨 위 331~386, 맨 아래 674~730)
THUMB_TOP_MAX = 345                       # 손잡이 윗끝이 이보다 위면 맨 위
THUMB_BOTTOM_MIN = 718                    # 손잡이 아랫끝이 이보다 아래면 맨 아래


def _thumb(s: Screen, frame) -> tuple[float, float] | None:
    """스크롤바 손잡이 (윗끝, 아랫끝) y — 1920 기준. 스크롤바가 없으면(목록이 한 화면) None."""
    sc = s.scale
    crop = crop_box(frame, (THUMB_X[0]*sc, THUMB_TRACK[0]*sc, THUMB_X[1]*sc, THUMB_TRACK[1]*sc))
    if not crop.size:
        return None
    col = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    prof = col.mean(axis=1)
    ys = np.where(prof > prof.mean() + 40)[0]
    if len(ys) < 10 * sc:
        return None
    return ys.min() / sc + THUMB_TRACK[0], ys.max() / sc + THUMB_TRACK[0]


def at_top(s: Screen, frame) -> bool:
    t = _thumb(s, frame)
    return t is None or t[0] <= THUMB_TOP_MAX


def at_bottom(s: Screen, frame) -> bool:
    t = _thumb(s, frame)
    return t is None or t[1] >= THUMB_BOTTOM_MIN


def _to_top(s: Screen) -> None:
    """맨 위로: 이미 맨 위면 한 번도 안 굴리고, 올라가는 중에도 변화가 없으면 즉시 멈춤."""
    global _cur_view
    if _cur_view == -1:
        return
    frame = _calm_grab(s)
    for _ in range(8):
        if at_top(s, frame):
            break
        _scroll(s, 6)
        nxt = _calm_grab(s)
        if at_top(s, nxt) or _list_diff(s, frame, nxt) < 1.5:
            break
        frame = nxt
    _cur_view = -1


def _down_to(s: Screen, view: int) -> None:
    """위치 view로 (지금보다 위면 맨 위로 올렸다가, 1칸 맞춘 뒤 ROW_NOTCH씩 내려옴)."""
    global _cur_view
    if _cur_view is None or _cur_view > view:
        _to_top(s)
    if _cur_view == -1 and view >= 0:
        _scroll(s, ALIGN_NOTCH)
        _cur_view = 0
    while _cur_view < view:
        _scroll(s, ROW_NOTCH)
        _cur_view += 1


def _dismiss(s: Screen) -> None:
    """목록 칸을 누르면 뜨는 설명창은 커서를 치워도 남아서 옆·아래 칸을 가림 → 창 제목(빈 곳)을 눌러 닫음."""
    controls.click_at(s.region, 960, 157, 60, 16, delay=0.3)


def _icon(frame, x, y, sc) -> np.ndarray:
    h = int(30 * sc)
    crop = crop_box(frame, (x*sc-h, y*sc-h, x*sc+h, y*sc+h))
    if not crop.size:
        return np.empty((0, 0), np.uint8)
    c = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    return cv2.resize(cv2.equalizeHist(c), (32, 32), interpolation=cv2.INTER_AREA)


def _same(a: np.ndarray, b: np.ndarray) -> bool:
    return (bool(a.size and b.size) and a.shape == b.shape and a.std() > 1 and b.std() > 1
            and float(cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED)[0, 0]) >= 0.9)


def _burn_red_pixels(frame, x1: float, y1: float, x2: float, y2: float) -> int:
    """지정 영역 내 화상 불꽃 고유의 밝은 주황·빨강 픽셀 수."""
    badge = crop_box(frame, (x1, y1, x2, y2))
    if not badge.size or badge.ndim < 3:
        return 0
    b, g, r = cv2.split(badge[:, :, :3])
    return int(((r.astype(int) - b.astype(int) > 90) & (r > 160) & (g < 110)).sum())


def _keyword(frame, x, y, sc) -> str | None:
    """배지 (아이콘 오른쪽 아래): 오츠 이진화 모양 + 화상 주황·빨강 픽셀 이중 판별."""
    cx, cy = int(x * sc), int(y * sc)
    crop = crop_box(frame, (cx+10*sc, cy+15*sc, cx+75*sc, cy+75*sc))
    if crop.size == 0:
        return None
    c = gifticon._shape(crop)
    best = {}
    for kw in ("burn", "vibration"):
        t = gifticon._kw_tpl(kw)
        v = 0.0
        if t is not None:
            for k in (1.2, 1.3, 1.4):
                tt = cv2.resize(t, None, fx=k * sc, fy=k * sc, interpolation=cv2.INTER_NEAREST)
                if tt.shape[0] <= c.shape[0] and tt.shape[1] <= c.shape[1]:
                    v = max(v, float(cv2.matchTemplate(c, tt, cv2.TM_CCOEFF_NORMED).max()))
        best[kw] = v
    red_px = _burn_red_pixels(frame, cx + 28 * sc, cy + 28 * sc, cx + 68 * sc, cy + 68 * sc)
    if best["burn"] >= KW_BURN_MIN or (best["burn"] >= 0.78 and red_px >= int(140 * sc * sc)):
        return "burn"
    if best["vibration"] >= KW_VIB_MIN and best["vibration"] > best["burn"]:
        return "vibration"
    return None


def _visible(s: Screen, frame, view: int) -> list[Item]:
    """지금 보이는 목록 칸들 (모서리 그림으로 위치 찾기) — 위→아래, 왼→오른쪽."""
    sc = s.scale
    x1, y1, x2, y2 = (int(v * sc) for v in LIST_BOX)
    g = cv2.cvtColor(frame[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY)
    corner = cv2.cvtColor(s._template("fuse/corner"), cv2.COLOR_BGR2GRAY)
    r = cv2.matchTemplate(g, corner, cv2.TM_CCOEFF_NORMED)
    pts: list[tuple[int, int]] = []
    ys, xs = np.where(r >= 0.6)
    for yy, xx in sorted(zip(ys, xs), key=lambda p: -r[p[0], p[1]]):
        # 모서리(오른쪽 위, 30x30) → 아이콘 중심: (-42, +42) 만큼
        cx = (xx + x1) / sc + 15 - 42
        cy = (yy + y1) / sc + 15 + 42
        if all(abs(cx - a) > 40 or abs(cy - b) > 40 for a, b in pts):
            pts.append((cx, cy))
    # '보유 E.G.O 기프트' 제목보다 위에 있는 칸 = '합성 가능' (조합식 결과)
    hdr = s.find("fuse/owned_header", frame, threshold=0.8)
    hdr_y = (hdr.y - s.region["top"]) / sc if hdr else None
    out = []
    for cx, cy in sorted(pts, key=lambda p: (round(p[1] / 40), p[0])):
        t = gifticon.tier(frame, int(cx * sc), int(cy * sc), ICON_SCALE * sc)
        if t == 0:
            continue
        out.append(Item(view, round(cx), round(cy), t, _keyword(frame, cx, cy, sc), _icon(frame, cx, cy, sc),
                        recipe=bool(hdr_y is not None and cy < hdr_y)))
    return out


def _glowing(frame, it: Item, sc: float) -> bool:
    crop = crop_box(frame, [int(v * sc) for v in (it.x - 30, it.y - 58, it.x + 45, it.y - 50)])
    return bool(crop.size) and float(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).mean(axis=1).max()) > GLOW_EDGE


def _visible_after_fuse(s: Screen, frame, view: int, skip_recipes: int = 0) -> tuple[np.ndarray, list[Item]]:
    """합성 직후의 (화면, 칸들). 재료 후보에 빛이 없고 연속 두 번 똑같이 읽힐 때까지 다시 본다.

    빛이 남아 있으면 두 번 다 똑같이 틀릴 수 있어 결과가 같은지만 봐서는 안 된다.
    끝까지 확인하지 못한 칸은 unsure 로 표시한다."""
    items = _visible(s, frame, view)
    if sum(it.recipe for it in items) > skip_recipes:      # 이미 실패한 조합식만 남았으면 재료를 직접 고르므로 확인해야 함
        return frame, items                    # 조합식은 재료를 게임이 채우므로 배지를 볼 필요 없음
    early = GLOW_START - (time.time() - _fused_at)
    if early > 0:
        time.sleep(early)
        frame = s.grab()
        items = _visible(s, frame, view)
    start, nudged = time.time(), False
    before: list[Item] = []
    while True:
        doubtful = [it for it in items if fusion.burn_fodder(it.tier, it.kw) and badge_visible(it.y)
                    and (_glowing(frame, it, s.scale) or not any(
                        abs(it.x - b.x) < 5 and abs(it.y - b.y) < 5 and (it.tier, it.kw) == (b.tier, b.kw)
                        for b in before))]
        waited = time.time() - start
        if not doubtful:
            if waited > 1:
                log.info("합성: 새 기프트 빛이 사라질 때까지 %.1f초 기다림", waited)
            return frame, items
        if waited >= GLOW_WAIT:
            break
        if waited >= GLOW_WAIT / 2 and not nudged:
            nudged = True
            _dismiss(s)                        # 시간이 아니라 클릭으로 사라지는 빛일 수도 있음
        before = items
        time.sleep(0.25)
        frame = s.grab()
        items = _visible(s, frame, view)
    for it in doubtful:
        it.unsure = True
    if doubtful:
        codes.report("FUS-103", "%s", [(it.view, it.x, it.y, it.tier) for it in doubtful], photo=True)
    return frame, items


def _calm_grab(s: Screen):
    """커서를 목록 밖으로 빼고(칸 위에 있으면 설명창이 떠서 칸을 가림) 잠깐 기다린 뒤 캡처."""
    controls.park(s.region, avoid=[(900, 280, 1720, 800), (250, 240, 860, 800)])
    # 스크롤은 부드럽게 움직이는 애니메이션이라 다 멈출 때까지 기다림 (중간에 찍으면 위치가 어긋남)
    sc = s.scale
    x1, y1, x2, y2 = (int(v * sc) for v in LIST_BOX)
    prev = s.grab()
    end = time.time() + 1.2
    while time.time() < end:
        time.sleep(0.08)
        cur = s.grab()
        d = float(np.mean(cv2.absdiff(prev[y1:y2, x1:x2], cur[y1:y2, x1:x2])))
        prev = cur
        if d < 1.0:
            break
    return prev


def _shift(s: Screen, prev, cur) -> float | None:
    """스크롤 전후 목록이 위로 얼마나 올라갔는지(px, 1920 기준). 이전 화면에서 지금 화면 윗부분을 찾아서 잼.
    0이면 더 안 내려감(끝). 못 맞추면 None."""
    sc = s.scale
    a, b = (_list_img(s, f) for f in (prev, cur))
    if not a.size or a.shape != b.shape:
        return None
    a, b = (cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) for img in (a, b))
    best, shift = 0.7, None
    for start in (0, 100, 180):
        y0 = int(start * sc)
        band = b[y0:int((start + 140) * sc)]
        if not band.size or band.min() == band.max():
            continue
        scores = cv2.matchTemplate(a[y0:], band, cv2.TM_CCOEFF_NORMED)
        _, score, _, (_, offset) = cv2.minMaxLoc(scores)
        if score >= best:
            best, shift = score, offset / sc
    return shift


def read_inventory(s: Screen, skip_recipes: int = 0) -> tuple[list[Item], list[Item]]:
    """(보유 기프트, 합성 가능 조합식 결과).

    맨 위에서 시작해 스크롤할 때마다 '실제로 몇 px 올라갔는지'를 화면끼리 맞춰서 재고,
    각 칸을 '맨 위 기준 절대 위치'로 기록 → 겹쳐 보인 칸은 한 번만 셈. 더 안 움직이면(끝) 바로 멈춤.
    skip_recipes: 이번 상점에서 이미 실패한 조합식 수. 앞에서부터 그만큼 빼고, 남은 것이 없으면 목록을 끝까지 읽는다.
    """
    global _cur_view, _fused_at
    _to_top(s)
    owned: list[Item] = []
    recipes: list[Item] = []
    seen: list[tuple[float, float]] = []    # (x, 절대 y)
    offset = 0.0
    prev = None
    view = -1
    reached_bottom = False
    for view in range(-1, 30):
        if view == -1:
            frame = _calm_grab(s)
            _cur_view = -1
        else:
            if reached_bottom:
                break
            _scroll(s, ALIGN_NOTCH if view == 0 else ROW_NOTCH)
            _cur_view = view
            frame = _calm_grab(s)
        if prev is not None:
            if _list_diff(s, prev, frame) < 1.5:
                break
            d = _shift(s, prev, frame)
            if d is None:
                codes.report("FUS-201", "%d번째 스크롤", view + 1)
                break
            if d < 5:
                break                          # 끝까지 내려옴 (더 스크롤해도 안 움직임) → 그만
            offset += d
        if _fused_at is None:
            seen_now = _visible(s, frame, view)
        else:
            frame, seen_now = _visible_after_fuse(s, frame, view, skip_recipes)
        for it in seen_now:
            if it.recipe:
                if view == -1:
                    recipes.append(it)         # '합성 가능' 칸은 맨 위 화면에서만
                continue
            ay = it.y + offset
            dup = next((k for k, (x, y) in enumerate(seen) if abs(it.x - x) < 40 and abs(ay - y) < 40), None)
            if dup is not None:
                prev_it = owned[dup]
                # 같은 칸을 다른 화면에서 또 봄: 한쪽에서라도 화상 배지가 읽히면 화상 (빛나는 테두리로 놓치는 경우)
                if it.tier == 4:
                    prev_it.tier = 4
                if it.kw == "burn" or (it.kw and not prev_it.kw):
                    prev_it.kw = it.kw
                if badge_visible(it.y) and not it.unsure:
                    prev_it.unsure = False
                # 잘려 있던 칸이 다음 화면에서 온전히 보이면 위치·아이콘 교체.
                # 한 칸 스크롤한 화면에서 이 줄은 y≈646에 온다. 예전 상한 645는 1px 차이로 늘 놓쳤다.
                if not badge_visible(prev_it.y) and badge_visible(it.y):
                    prev_it.view, prev_it.x, prev_it.y, prev_it.icon = it.view, it.x, it.y, it.icon
                continue
            seen.append((it.x, ay))
            owned.append(it)
        if view == -1:
            recipes = recipes[skip_recipes:]
        if view == -1 and recipes:
            _cur_view = -1
            _fused_at = None
            log.info("합성: 맨 위 조합식 %d개 발견 → 스크롤 없이 즉시 조합", len(recipes))
            return owned, recipes
        prev = frame
        reached_bottom = at_bottom(s, frame)
        if reached_bottom:
            break                              # 스크롤바가 맨 아래 → 더 굴리지 않음
    _cur_view = None if not reached_bottom else _cur_view
    _fused_at = None
    log.info("합성: 목록 %d줄 내려서 %d개 읽음 (조합식 %d개)", max(view, 0), len(owned), len(recipes))
    return owned, recipes


def _goto(s: Screen, it: Item) -> tuple[float, float] | None:
    """읽을 때와 똑같이 스크롤해서 칸을 보이게 하고 지금 위치를 돌려줌 (아이콘이 같은지 확인)."""
    _down_to(s, it.view)
    frame = _calm_grab(s)
    vis = _visible(s, frame, it.view)
    for attempt in range(2):
        matches = [v for v in vis if abs(v.x - it.x) < 25 and abs(v.y - it.y) < 175
                   and v.tier == it.tier and v.recipe == it.recipe
                   and not (v.kw == "burn" and it.kw != "burn")
                   and not (it.kw and v.kw and it.kw != v.kw)
                   and _same(v.icon, it.icon)]
        if len(matches) == 1:
            v = matches[0]
            if abs(v.y - it.y) >= 25:
                reset_view()
                log.info("합성: 동일 아이콘 위치 보정 y=%d → %d", it.y, v.y)
            return v.x, v.y
        if not attempt:
            reset_view()
            _down_to(s, it.view)
            frame = _calm_grab(s)
            vis = _visible(s, frame, it.view)
    reset_view()
    near = [(v.x, v.y, round(float(cv2.matchTemplate(v.icon, it.icon, cv2.TM_CCOEFF_NORMED)[0, 0]), 2))
            for v in vis if v.icon.size and it.icon.size and abs(v.x - it.x) < 60 and abs(v.y - it.y) < 200]
    codes.report("FUS-202", "스크롤 %d번, 목표 (%d, %d), 근처 %s", it.view, it.x, it.y, near)
    if config.DEBUG:
        diagnostics.evidence("goto_fail", frame, category="fusion")
    return None


def expected_tier(s: Screen) -> int:
    sc = s.scale
    x1, y1, x2, y2 = (int(v * sc) for v in EXPECT_TIER_BOX)
    crop = crop_box(s.grab(), (x1,y1,x2,y2))
    if not crop.size:
        return 0
    g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    n, _, st, _ = cv2.connectedComponentsWithStats((g > 170).astype(np.uint8))
    tall = [i for i in range(1, n) if st[i, 3] >= 18 * sc]
    bars = [i for i in tall if st[i, 3] >= 2.2 * st[i, 2]]
    wide = [i for i in tall if st[i, 2] > 12 * sc and st[i, 3] < 2.2 * st[i, 2]]   # 'V' (넓은 모양)
    if bars and wide:
        return 4                          # 'IV' = 막대 + V (실측: 막대만 세면 1로 읽혀 취소됐음)
    return min(len(bars), 4)


def tooltip_name(s: Screen, item: Item) -> str:
    pos = _goto(s, item)
    if pos is None:
        return ""
    controls.hover(*controls.to_screen(s.region, *pos))
    time.sleep(0.35)
    sc = s.scale
    frame = s.grab()
    lines = ocr.read_bright(frame, [v * sc for v in (450, 230, 1915, 1010)])
    anchors = [ln for ln in lines if "EGOGIFT" in ocr.squash(ln.text).upper()]
    for anchor in anchors:
        titles = [ln for ln in lines if 21 * sc < ln.cy - anchor.cy < 85 * sc
                  and abs(ln.cx - anchor.cx) < 160 * sc
                  and sum("가" <= ch <= "힣" for ch in ln.text) >= 2]
        if titles:
            return min(titles, key=lambda ln: ln.cy).text
    return ""


def expected_is_burn(s: Screen, frame=None) -> bool:
    """'예상 결과' 칸에 화상 불꽃 아이콘이 뜨는지 확인 (전부 보유 시 다른 키워드가 뜸)."""
    sc = s.scale
    f = s.grab() if frame is None else frame
    box = tuple(v * sc for v in EXPECT_FLAME_BOX)
    if _burn_red_pixels(f, *box) < int(120 * sc * sc):
        return False
    t = gifticon._kw_tpl("burn")
    if t is None:
        return True
    crop = crop_box(f, box)
    if not crop.size:
        return False
    cs = gifticon._shape(crop)
    best = 0.0
    for k in (1.0, 1.1, 1.2, 1.3, 1.4, 1.5):
        tt = cv2.resize(t, None, fx=k * sc, fy=k * sc, interpolation=cv2.INTER_NEAREST)
        if tt.shape[0] <= cs.shape[0] and tt.shape[1] <= cs.shape[1]:
            best = max(best, float(cv2.matchTemplate(cs, tt, cv2.TM_CCOEFF_NORMED).max()))
    return best >= 0.60


SLOT_FILLED_STD = 10      # 재료 칸 가운데 밝기의 흩어짐. 실측: 빈 칸 1 / 커서가 올라간 빈 칸 5 / 사라지는 중 14 / 재료 19 이상


def filled_slots(s: Screen) -> list[tuple[int, int]]:
    """재료가 실제로 놓여 있는 칸."""
    frame, sc = s.grab(), s.scale
    out = []
    for x, y in SLOTS:
        patch = crop_box(frame, [int(v * sc) for v in (x - 35, y - 35, x + 35, y + 35)])
        if patch.size and float(cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY).std()) > SLOT_FILLED_STD:
            out.append((x, y))
    return out


def clear_slots(s: Screen) -> None:
    """재료 칸에 남아 있는 기프트를 뺌 (합성 창을 유지한 채 재시도할 때만 사용; 닫을 때는 호출 불필요).

    '예상 결과'는 재료가 덜 찼을 때도 비어 있어서 칸 그림으로 확인한다. 하나를 빼면 나머지가 다른 칸으로
    옮겨 갈 수 있으므로 (2026-12-25 14:04: 왼쪽 재료가 오른쪽으로) 한 번에 하나씩 빼고 다시 본다."""
    empty = 0
    for _ in range(10):
        filled = filled_slots(s)
        if filled:
            empty = 0
            controls.click_at(s.region, *filled[0], 60, 60, delay=0.35)
            continue
        empty += 1
        if empty == 2:                     # 옮겨 가는 중에 잠깐 비어 보일 수 있어 두 번 확인
            return
        time.sleep(0.2)
    log.info("합성: 재료 칸을 비우지 못함 %s", filled_slots(s))


WISH_BOX = (396, 743, 424, 771)           # '소원 빌기' 체크칸 (밝기 실측: 꺼짐 ≈23 / 켜짐 ≈86)
WISH_POPUP_OK = (1115, 698, 220, 45)      # '별빛을 5 소모하여 합성 확률을 증가시키시겠습니까?' 확인


def wish_on(s: Screen, frame=None) -> bool:
    sc = s.scale
    x1, y1, x2, y2 = (int(v * sc) for v in WISH_BOX)
    f = frame if frame is not None else s.grab()
    crop = crop_box(f, (x1,y1,x2,y2))
    return bool(crop.size) and float(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).mean()) > 50


def set_wish(s: Screen, on: bool) -> None:
    """소원 빌기(별빛 5): 고른 키워드가 나올 확률 90% → 99%. 화상 4등급(편린) 합성에만 켬."""
    if wish_on(s) == on:
        return
    controls.click_at(s.region, 410, 757, 16, 16, delay=0.6)
    t = ocr.squash(" ".join(l.text for l in ocr.read(s.grab(), [v * s.scale for v in (560, 450, 1360, 520)])))
    if any(word in t for word in ("별빛", "소원", "확률")):
        controls.click_at(s.region, *WISH_POPUP_OK, delay=0.6)
    if wish_on(s) != on:
        codes.report("FUS-206", "별빛 부족 또는 팝업 미인식")
        return
    log.info("합성: 소원 빌기 %s", "켬 (별빛 5, 화상 확률 99%)" if on else "끔")


def _known_name(text: str) -> bool:
    text = text.rstrip("+ ")
    return bool(fusion.canonical_burn_name(text) or fusion.canonical_hole_name(text))


def _white_text(crop: np.ndarray) -> np.ndarray:
    c = crop.astype(int)
    return (((c.max(axis=2) - c.min(axis=2)) < 100) & (c.max(axis=2) > 150)).astype(np.uint8) * 255


def _read_short_name(crop: np.ndarray, sc: float) -> str:
    """두 글자 이름 읽기. Windows OCR은 짧은 단어 하나를 줄로 보지 않아 빈칸을 준다
    → 글자만 잘라 두 번 나란히 붙여 읽음 (저장 화면: 진혼 0 → 4/4, 편광 0 → 2/2).
    '진보'처럼 틀리게 읽을 수도 있어 아는 기프트 이름일 때만 돌려줌. 아니면 ""."""
    if abs(sc - 1) > 0.01:
        crop = cv2.resize(crop, None, fx=1 / sc, fy=1 / sc, interpolation=cv2.INTER_CUBIC)
    mask = cv2.morphologyEx(_white_text(crop), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    parts = cv2.connectedComponentsWithStats(mask)[2][1:]
    parts = [(x, y, x + w, y + h) for x, y, w, h, area in parts
             if area >= 12 and h >= 5 and y > 8 and y + h < mask.shape[0] - 8]     # 점과 칸 테두리 제외
    if not parts:
        return ""
    x1, y1 = (min(p[i] for p in parts) for i in (0, 1))
    x2, y2 = (max(p[i] for p in parts) for i in (2, 3))
    word = mask[y1:y2, x1:x2]
    img = np.hstack([word, np.zeros((y2 - y1, 16), np.uint8), word])
    img = cv2.copyMakeBorder(img, 14, 14, 14, 14, cv2.BORDER_CONSTANT, value=0)
    words = " ".join(l.text for l in ocr.read(cv2.cvtColor(255 - img, cv2.COLOR_GRAY2BGR), None, upscale=1.5)).split()
    return next((w for w in words if _known_name(w)), "")


def read_result_name(s: Screen, frame, box=RESULT_NAME_BOX) -> str:
    """획득 창 이름 칸. 노랑·연두 칸 위 흰 글자는 밝기가 배경과 거의 같아서(206 vs 195~200) 밝기로는 안 읽힘
    → 이 칸만 '흰색(채널 차이 작음)' 글자를 뽑아 읽음. 어두운 칸이면 원본 OCR이 잘 읽음 → 둘 중 한글이 많은 쪽."""
    sc = s.scale
    bounds = clamp_box(frame, [v * sc for v in box])
    if not bounds:
        return ""
    x1, y1, x2, y2 = bounds
    txt = _white_text(frame[y1:y2, x1:x2])
    img = cv2.copyMakeBorder(cv2.cvtColor(255 - txt, cv2.COLOR_GRAY2BGR), 10, 10, 10, 10,
                             cv2.BORDER_CONSTANT, value=(255, 255, 255))
    a = " ".join(l.text for l in ocr.read(img, None, upscale=2.0)).strip()
    b = " ".join(l.text for l in ocr.read(frame, [x1, y1, x2, y2])).strip()
    hangul = lambda t: sum('가' <= ch <= '힣' for ch in t)
    best = max((a, b), key=lambda t: (_known_name(t), hangul(t)))
    if not _known_name(best) and hangul(best) <= 2:
        short = _read_short_name(frame[y1:y2, x1:x2], sc)
        if short:
            log.info("짧은 이름 다시 읽기: '%s' → '%s'", best, short)
            return short
    return best


def _do_fuse(s: Screen, *, recipe: bool = False) -> str:
    """합성 → 확인 → 결과 이름 읽기 → 확인. 결과 이름 반환.

    recipe: 조합식은 결과가 정해져 있어, 이름이 비어 있으면 가진 재료로 알아낸다."""
    global _cur_view, _fused_at
    _cur_view = None
    _at(s, "fuse", 0.5)
    _at(s, "confirm", 0.15)
    if not s.wait_for("entry/popup_gift_acquired", timeout=2.2):
        time.sleep(0.4)
    frame = s.grab()
    raw = read_result_name(s, frame)
    name = fusion.canonical_burn_name(raw) or fusion.canonical_hole_name(raw) or raw
    if recipe and not name:
        from bot import theme
        name = fusion.only_completable_recipe(theme.run.owned)
        if name:
            log.info("합성: 결과 이름을 못 읽음 → 가진 재료로 '%s'(으)로 봄", name)
    if config.DEBUG:
        diagnostics.evidence("result", frame, category="fusion")
    if not _known_name(name):
        codes.report("FUS-104", "%s", raw or "빈 글자", photo=True)
    _fused_at = time.time()
    _at(s, "result_ok", 0.20)
    end = time.time() + 1.2
    while time.time() < end and s.exists("entry/popup_gift_acquired") is True:
        time.sleep(0.1)
    return name


def run_plan(s: Screen, plan: fusion.Plan, items: list[Item], recipes: list[Item]) -> str | None:
    """계획 하나 실행. 성공하면 결과 이름(못 읽으면 ""), 실패하면 None."""
    if plan.kind == "recipe":
        it = recipes[plan.parts[0].slot]
        _to_top(s)
        controls.click_at(s.region, it.x, it.y, 70, 70, delay=0.7)   # 재료가 저절로 채워짐
        _dismiss(s)
        want = None                       # 조합식 결과 등급은 칸 아이콘으로 정확히 안 읽힘 → 예상 결과가 뜨기만 하면 됨
    else:
        # 키워드는 합성 창을 열 때 화상으로 한 번만 고름 (사용자: 창을 나가지 않으면 다시 고를 필요 없음)
        picked = sorted((items[g.slot] for g in plan.parts), key=lambda it: (it.view, it.y, it.x))
        log.info("합성: 재료 칸 %s", [(it.view, it.x, it.y, it.tier) for it in picked])
        if plan.kind in ("burn", "mid") and any(
                not fusion.burn_fodder(it.tier, it.kw) or it.recipe or it.unsure
                or not badge_visible(it.y) for it in picked):
            codes.report("FUS-203")
            return None
        for it in picked:
            # 같은 화면에서도 선택 후 설명창·스크롤로 다음 칸 위치가 달라진다.
            pos = _goto(s, it)
            if pos is None:
                clear_slots(s)
                if plan.kind in ("burn", "mid"):
                    return STALE_SLOT
                return None
            log.info("합성: 재검증 재료 (%d,%d) 등급 %d 배지 %s", *pos, it.tier, it.kw)
            controls.click_at(s.region, pos[0], pos[1], 70, 70, delay=0.35)
            _dismiss(s)
        want = fusion.result_tier(plan.score)
    got = expected_tier(s)
    if (want is None and got == 0) or (want is not None and got != want):
        codes.report("FUS-204", "예상 %d, 계획 %s", got, want if want is not None else "조합식")
        if config.DEBUG:
            diagnostics.evidence("tier_mismatch", s.grab(), category="fusion")
        clear_slots(s)
        return None
    if want is not None and plan.kind == "burn" and not expected_is_burn(s):
        log.info("합성: 화상 %d등급 예상 결과에 화상 없음(전부 보유) → 취소 후 하위 등급으로", want)
        clear_slots(s)
        return EXHAUSTED
    # 별빛(소원 빌기)은 사용하지 않음
    return _do_fuse(s, recipe=plan.kind == "recipe")
