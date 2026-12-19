"""기프트 아이콘 읽기 (상점 진열칸 / 강화 창 목록 공통): 키워드 배지, 등급, 아이콘 그림.

전부 밝기(흑백) 비교 — 색으로 판단하지 않음.
  - 키워드: 아이콘 오른쪽 아래 배지의 '밝은 모양'(오츠 이진화)을 배지 그림과 비교 (화상 / 진동)
  - 등급: 아이콘 왼쪽 위 노란 로마 숫자 — 가늘고 긴 밝은 막대 개수 (I, II, III), 막대 오른쪽 넓은 V면 IV
  - 아이콘 그림: 상점에서 살 때 잘라 둔 그림과 강화 창 아이콘을 비교해 '어떤 기프트인지' 알아냄
    (강화 창의 기프트 이름은 OCR로 안 읽혀서)
"""
from __future__ import annotations

import cv2
import numpy as np

from bot.imgio import crop_box, imread_unicode
import config

KW_THRESHOLD = {"burn": 0.92, "vibration": 0.9}
_kw_cache: dict[str, np.ndarray] = {}


def _shape(img: np.ndarray) -> np.ndarray:
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    g = cv2.GaussianBlur(g, (3, 3), 0)
    return cv2.threshold(g, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]


def _kw_tpl(kw: str) -> np.ndarray | None:
    if kw not in _kw_cache:
        img = imread_unicode(str(config.TEMPLATE_DIR / "shop" / f"kw_{kw}.png"))
        if img is None:
            return None
        _kw_cache[kw] = _shape(img)
    return _kw_cache[kw]


def keyword(frame: np.ndarray, cx: int, cy: int, scale: float = 1.0) -> str | None:
    """아이콘 중심 (cx, cy: 프레임 픽셀) → 'burn' / 'vibration' / None."""
    s = scale
    crop = crop_box(frame, (cx + 2*s, cy + 4*s, cx + 58*s, cy + 58*s))
    if crop.size == 0:
        return None
    c = _shape(crop)
    best, best_v = None, 0.0
    for kw in ("burn", "vibration"):
        t = _kw_tpl(kw)
        if t is None:
            continue
        for k in (0.85, 0.92, 1.0):                      # 강화 창 아이콘은 상점보다 조금 작음
            tt = cv2.resize(t, None, fx=k * s, fy=k * s, interpolation=cv2.INTER_NEAREST)
            if tt.shape[0] > c.shape[0] or tt.shape[1] > c.shape[1]:
                continue
            v = float(cv2.matchTemplate(c, tt, cv2.TM_CCOEFF_NORMED).max())
            if v >= KW_THRESHOLD[kw] and v > best_v:
                best, best_v = kw, v
    return best


def tier(frame: np.ndarray, cx: int, cy: int, scale: float = 1.0) -> int:
    """아이콘 중심 → 등급 1~4 (못 읽으면 0, 예: 구매 완료로 어두워진 칸)."""
    s = scale
    x0, y0 = int(cx - 62 * s), int(cy - 60 * s)
    c = crop_box(frame, (x0, y0, x0 + 50*s, y0 + 52*s))
    if c.size == 0:
        return 0
    g = cv2.cvtColor(c, cv2.COLOR_BGR2GRAY)
    n, _, st, _ = cv2.connectedComponentsWithStats((g > 170).astype(np.uint8))
    comps = sorted((st[i, 0], st[i, 2], st[i, 3], st[i, 1]) for i in range(1, n) if st[i, 3] >= 14 * s and st[i, 4] >= 20)
    if not comps:
        return 0
    # 로마 숫자 줄(가장 위쪽 무리)만 남김 — 아래쪽 아이콘 내부 흰 조각이 막대(I)로 잡혀 IV를 II로 오판하는 것 방지
    top = min(c_[3] for c_ in comps)
    comps = [c_ for c_ in comps if abs(c_[3] - top) <= 6 * s]
    bars = [c_ for c_ in comps if c_[2] >= 2.2 * c_[1]]            # 가늘고 긴 막대 = I
    if not bars:
        return 0
    right = bars[-1][0] + bars[-1][1]
    bar_h, bar_y = bars[-1][2], bars[-1][3]
    # I 바로 오른쪽(빈틈 8×배율 이내)에 붙은 넓은 V, 윗선이 I와 거의 같고 높이도 비슷 = IV
    # 실측(합성 목록, 배율 1.32): V 폭 15, I와 3~7px 떨어짐. 조건이 느슨하면 I 옆 아이콘 그림을 V로 착각함
    if any(right + 1 <= x <= right + 8 * s and w > 9 * s and h >= 0.8 * bar_h and abs(y - bar_y) <= 6 * s
           for x, w, h, y in comps):
        return 4
    return min(len(bars), 3)


def roman(frame: np.ndarray, box: tuple[int, int, int, int], scale: float = 1.0) -> int:
    """box(x1,y1,x2,y2, 프레임 픽셀) 안의 로마 숫자 I~V → 1~5 (못 읽으면 0).

    밝기만 씀. 팝업으로 화면이 어두워져도 되게 기준은 영역의 밝은 쪽 기준으로 정함.
    상자 위아래 끝에 닿는 조각(보상 카드 배지의 동그라미 테두리)은 뺌.
    I = 가늘고 긴 막대, V = 넓은 모양. 'IV'는 I와 V가 붙어 한 조각으로 잡히기도 함(폭 > 높이×1.1).
    """
    c = crop_box(frame, box)
    if c.size == 0:
        return 0
    g = c.max(axis=2)
    th = max(60, int(np.percentile(g, 97) * 0.7))
    n, _, st, _ = cv2.connectedComponentsWithStats((g > th).astype(np.uint8))
    H = c.shape[0]
    comps = [(st[i, 0], st[i, 1], st[i, 2], st[i, 3]) for i in range(1, n)
             if st[i, 3] >= 14 * scale and st[i, 4] >= 25 * scale * scale
             and st[i, 1] > 1 and st[i, 1] + st[i, 3] < H - 1]
    if not comps:
        return 0
    # 같은 높이에 나란히 있는 조각만 (가장 위쪽 무리)
    top = min(c_[1] for c_ in comps)
    row = [c_ for c_ in comps if abs(c_[1] - top) <= 6 * scale]
    bars = sorted([c_ for c_ in row if c_[3] >= 2.2 * c_[2]])
    wides = [c_ for c_ in row if c_[2] >= 0.6 * c_[3]]
    if bars:
        # I 바로 오른쪽에 붙은 V만 (실측: III 옆 17px 떨어진 아이콘 조각을 V로 착각했었음)
        right, bh = bars[-1][0] + bars[-1][2], bars[-1][3]
        if any(right <= w[0] <= right + 8 * scale and w[3] >= 0.8 * bh for w in wides):
            return 4
        return min(len(bars), 3)
    if wides:
        w = max(wides, key=lambda c_: c_[2])
        # I와 V가 붙어 한 조각이면 폭이 더 넓음 (실측: 'IV' 39×36 = 1.08 / 'V' 31×38 = 0.82)
        return 4 if w[2] > 0.95 * w[3] else 5
    return 0


SAME_ICON = 0.75            # 실측: 같은 기프트 0.90 / 다른 기프트 0.49 이하
SHOP_TO_UPG = (1.3, 1.35, 1.4)   # 상점 진열 아이콘 → 강화 창 아이콘 크기 비율 (실측 1.35)


def _eq(img: np.ndarray) -> np.ndarray:
    return cv2.equalizeHist(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))


def shop_icon(frame: np.ndarray, cx: int, cy: int, scale: float = 1.0) -> np.ndarray:
    """상점 진열칸 아이콘 그림 가운데 (흑백·밝기 평준화, 1920 기준 크기로)."""
    s = scale
    x, y, h = int(cx - 5 * s), int(cy - 5 * s), int(28 * s)
    crop = crop_box(frame, (x-h, y-h, x+h, y+h))
    if not crop.size:
        return np.empty((0, 0), np.uint8)
    g = _eq(crop)
    return cv2.resize(g, (56, 56), interpolation=cv2.INTER_AREA) if s != 1.0 else g


def match_upgrade_slot(saved: np.ndarray, frame: np.ndarray, cx: int, cy: int, scale: float = 1.0) -> float:
    """상점에서 저장한 아이콘이 강화 창 목록 칸 (cx, cy)의 기프트와 같은지 점수."""
    s = scale
    h = int(62 * s)
    crop = crop_box(frame, (cx-h, cy-h, cx+h, cy+h))
    if not crop.size or not saved.size:
        return 0.0
    c = _eq(crop)
    best = 0.0
    for k in SHOP_TO_UPG:
        t = cv2.resize(saved, None, fx=k * s, fy=k * s, interpolation=cv2.INTER_CUBIC)
        if t.shape[0] <= c.shape[0] and t.shape[1] <= c.shape[1]:
            best = max(best, float(cv2.matchTemplate(c, t, cv2.TM_CCOEFF_NORMED).max()))
    return best
