"""OpenCV image I/O for Unicode paths and bounded frame regions."""
from pathlib import Path

import cv2
from cv2 import IMREAD_COLOR
import numpy as np


def imread_unicode(path: str | Path, flags: int = IMREAD_COLOR) -> np.ndarray | None:
    try:
        data = np.frombuffer(Path(path).read_bytes(), dtype=np.uint8)
        return cv2.imdecode(data, flags) if data.size else None
    except (OSError, ValueError, cv2.error):
        return None


def imwrite_unicode(path: str | Path, img: np.ndarray) -> bool:
    if img is None or not img.size:
        return False
    try:
        path = Path(path)
        ok, data = cv2.imencode(path.suffix or ".png", img)
        if ok:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data.tobytes())
        return ok
    except (OSError, ValueError, cv2.error):
        return False


def clamp_box(frame: np.ndarray, box: tuple[float, float, float, float]) -> tuple[int, int, int, int] | None:
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = (max(0, min(int(v), limit)) for v, limit in zip(box, (w, h, w, h)))
    return (x1, y1, x2, y2) if x1 < x2 and y1 < y2 else None


def crop_box(frame, box):
    bounds = clamp_box(frame, box)
    if bounds is None:
        return frame[:0, :0]
    x1, y1, x2, y2 = bounds
    return frame[y1:y2, x1:x2]
