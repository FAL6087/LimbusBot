"""템플릿 제작 도우미 (단축키 방식).

OpenCV 선택 창 없이, 게임 화면 위에서 바로 영역을 지정합니다.
  1) 잘라낼 UI의 '왼쪽 위' 모서리에 마우스를 올리고 F8
  2) '오른쪽 아래' 모서리에 마우스를 올리고 F8
  → templates/<이름>.png 저장. Esc = 이번 항목 건너뛰기

여러 개를 연달아 만들 수도 있습니다:
    python -m tools.capture battle/start_button map/node_battle
"""
import ctypes
import ctypes.wintypes as wt
import sys
import time

import keyboard

from bot.imgio import imwrite_unicode
import config
from bot.screen import Screen

KEY = "f8"
CANCEL = "esc"


def _cursor() -> tuple[int, int]:
    p = wt.POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def _wait_point() -> tuple[int, int] | None:
    """F8 → 현재 커서 좌표, Esc → None."""
    while True:
        ev = keyboard.read_event(suppress=False)
        if ev.event_type != keyboard.KEY_DOWN:
            continue
        if ev.name == KEY:
            pos = _cursor()
            time.sleep(0.2)  # 키 반복 입력 방지
            return pos
        if ev.name == CANCEL:
            return None


def capture_one(screen: Screen, name: str) -> bool:
    print(f"\n[{name}] 왼쪽 위 모서리에 마우스를 올리고 {KEY.upper()} (건너뛰기: Esc)")
    p1 = _wait_point()
    if p1 is None:
        print("  건너뜀")
        return False
    print(f"  시작점 {p1}. 이제 오른쪽 아래 모서리에서 {KEY.upper()}")
    p2 = _wait_point()
    if p2 is None:
        print("  건너뜀")
        return False
    print(f"  끝점 {p2}")

    screen.refresh_window()
    r = screen.region
    x1, x2 = sorted((p1[0], p2[0]))
    y1, y2 = sorted((p1[1], p2[1]))
    # 화면 절대 좌표 → 게임 창 기준 좌표
    x1, x2 = x1 - r["left"], x2 - r["left"]
    y1, y2 = y1 - r["top"], y2 - r["top"]
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(r["width"], x2), min(r["height"], y2)
    if x2 - x1 < 5 or y2 - y1 < 5:
        print("  영역이 너무 작거나 게임 창 밖입니다. 다시 시도하세요.")
        return capture_one(screen, name)
    if (x2 - x1) * (y2 - y1) > r["width"] * r["height"] * 0.25:
        print("  영역이 화면의 1/4보다 큽니다. 버튼/글자 부분만 작게 지정하세요.")
        return capture_one(screen, name)

    frame = screen.grab()  # mss 캡처에는 마우스 커서가 찍히지 않음
    out = config.TEMPLATE_DIR / f"{name}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    if not imwrite_unicode(out, frame[y1:y2, x1:x2]):
        print(f"  저장 실패: {out}")
        return False
    print(f"  저장: {out}  ({x2 - x1}x{y2 - y1})")
    return True


def main() -> None:
    names = sys.argv[1:]
    if not names:
        print("사용법: python -m tools.capture <템플릿이름> [<이름2> ...]")
        print("  예: python -m tools.capture battle/start_button")
        return
    screen = Screen()
    print(f"게임 창: {screen.region}")
    for n in names:
        capture_one(screen, n)
    print("\n완료")


if __name__ == "__main__":
    main()
