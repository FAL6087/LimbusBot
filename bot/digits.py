"""코스트 숫자 읽기 (상점·지도의 금색 숫자). 윈도우 OCR이 이 글꼴의 4·9를 못 읽어서(974 → 37) 모양 비교로 읽음.

밝기(가장 밝은 채널) > 120 으로 글자를 떼어낸 뒤 숫자마다 16x24로 맞춰 templates/cost_digits/ 표본과 비교.
표본에 없거나 애매한 숫자가 있으면 OCR 결과로 대신함.
"""
from __future__ import annotations

from pathlib import Path

import cv2
from cv2 import IMREAD_GRAYSCALE
import numpy as np

from bot.imgio import crop_box, imread_unicode
import config

MIN_SCORE = 0.55
_tpls: list[tuple[str, np.ndarray]] | None = None


def _load() -> list[tuple[str, np.ndarray]]:
    global _tpls
    if _tpls is None:
        _tpls = []
        for p in sorted(Path(config.TEMPLATE_DIR, "cost_digits").glob("*.png")):
            img = imread_unicode(str(p), IMREAD_GRAYSCALE)
            if img is not None:
                _tpls.append((p.name[0], img.astype(np.float32)))
    return _tpls


def _components(crop: np.ndarray, th: int | None = None) -> tuple[np.ndarray, np.ndarray]:
    """밝은 글자를 뗀 흑백 그림과 덩어리들의 (x, y, 폭, 높이, 넓이)."""
    g = crop.max(axis=2) if crop.ndim == 3 else crop
    if th is None:
        # 팝업이 떠서 화면이 어두워져도 읽히게: 가장 밝은 글자 밝기의 절반 정도를 기준으로 (최소 50)
        th = max(50, int(np.percentile(g, 99) * 0.55))
    b = (g > th).astype(np.uint8)
    return b, cv2.connectedComponentsWithStats(b)[2]


def left_icon_width(crop: np.ndarray, min_width: float, min_height: float) -> int:
    """왼쪽 끝에 잘려 걸린 그림(동전)의 폭. 없으면 0."""
    if not crop.size:
        return 0
    _, st = _components(crop)
    return max((int(w) for x, _, w, h, _ in st[1:] if x == 0 and w >= min_width and h > min_height), default=0)


def segment(crop: np.ndarray, th: int | None = None, scale: float = 1.0) -> list[np.ndarray]:
    if not crop.size:
        return []
    b, st = _components(crop, th)
    n = len(st)
    H = crop.shape[0]
    # 숫자는 세로로 긴 모양 (폭/높이 0.4~0.65). 동전 그림(동그라미, 폭≈높이)은 뺌
    comps = sorted((st[i, 0], st[i, 1], st[i, 2], st[i, 3]) for i in range(1, n)
                   if st[i, 3] >= H * 0.45 and st[i, 4] >= max(10, int(30 * scale * scale)) and st[i, 2] < 0.85 * st[i, 3])
    return [cv2.resize(b[y:y + h, x:x + w] * 255, (16, 24), interpolation=cv2.INTER_AREA) for x, y, w, h in comps]


def _classify(d: np.ndarray) -> tuple[str | None, float]:
    best, best_v = None, -1.0
    a = d.astype(np.float32)
    for ch, t in _load():
        v = float(cv2.matchTemplate(a, t, cv2.TM_CCOEFF_NORMED)[0, 0])
        if v > best_v:
            best, best_v = ch, v
    return (best if best_v >= MIN_SCORE else None), best_v


def read(frame: np.ndarray, box, scale: float = 1.0, *, shapes_only: bool = False) -> int | None:
    """box=(x1,y1,x2,y2) 프레임 픽셀. 못 읽으면 None. shapes_only: 느린 OCR로 다시 읽지 않는다."""
    from bot import ocr
    crop = crop_box(frame, box)
    if not crop.size:
        return None
    segs = segment(crop, scale=scale)
    chars = [_classify(d)[0] for d in segs]
    if segs and all(chars):
        return int("".join(chars))
    if shapes_only:
        return None
    # 모르는 숫자가 섞임 → OCR (자릿수가 맞으면 그 자리만 OCR 글자로 채움)
    t = "".join(ch for l in ocr.read(frame, box, upscale=2.0) for ch in l.text if ch.isdecimal())
    if segs and len(t) == len(segs):
        return int("".join(c or o for c, o in zip(chars, t)))
    if t:
        return int(t)
    bright = crop.max(axis=2) if crop.ndim == 3 else crop
    stretched = cv2.normalize(bright, None, 0, 255, cv2.NORM_MINMAX)
    digits = "".join(ch for line in ocr.read(stretched, upscale=3.0) for ch in line.text if ch.isdecimal())
    return int(digits) if digits else None
