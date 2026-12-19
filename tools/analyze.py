"""화면 분석 보고서 보기.

    python tools/analyze.py                      # 지금 게임 화면
    python tools/analyze.py debug/ref/69.png     # 저장된 스크린샷 (여러 개 가능)

요소 목록과 대조한 결과(확실/애매/빠진 요소, 화면 글자)를 출력하고,
요소 위치를 표시한 그림을 debug/report_<이름>.png 로 저장.
"""
from __future__ import annotations

import sys
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bot.imgio import imread_unicode, imwrite_unicode
import config  # noqa: E402
from bot import scene  # noqa: E402
from bot.screen import Screen  # noqa: E402


def main() -> None:
    import os
    if sys.argv[1:]:
        os.environ.setdefault("LIMBUS_OFFLINE", "1")     # 저장된 화면 분석은 게임이 꺼져 있어도 됨
    s = Screen()
    targets = sys.argv[1:] or [None]
    for t in targets:
        if t is None:
            frame, label = s.grab(), "live"
        else:
            frame, label = imread_unicode(t), Path(t).stem
            if frame is None:
                print(f"못 읽음: {t}")
                continue
        sc = scene.analyze(s, frame)
        print(f"===== {t or '지금 게임 화면'} =====")
        print(sc.text())
        print()
        img = frame.copy()
        for f, color in [(f, (0, 255, 0)) for f in sc.sure] + [(f, (0, 200, 255)) for f in sc.maybe]:
            e = s.element(f.name) or {}
            w, h = e.get("size", (40, 20))
            x, y = int(f.x * s.scale), int(f.y * s.scale)
            cv2.rectangle(img, (x - w // 2, y - h // 2), (x + w // 2, y + h // 2), color, 2)
            cv2.putText(img, f"{f.name.split('/')[-1]} {f.score:.2f}", (x - w // 2, max(12, y - h // 2 - 4)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.45, color, 1)
        out = Path(config.DEBUG_DIR) / f"report_{label}.png"
        imwrite_unicode(str(out), img)
        print(f"요소 위치 그림: {out}  (초록 = 확실, 주황 = 애매)\n")


if __name__ == "__main__":
    main()
