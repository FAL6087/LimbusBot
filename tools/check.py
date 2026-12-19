"""실행 중 점검: 지난 점검 이후의 로그·새 디버그 파일·지금 화면을 한 번에 요약.

    python tools/check.py            # 지난 점검 이후 새로 생긴 것만
    python tools/check.py --all      # 마지막 실행 전체

마우스·키보드는 건드리지 않음 (화면 캡처와 파일 읽기만).
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bot.imgio import imwrite_unicode
import config  # noqa: E402

MARK = Path(config.DEBUG_DIR) / "check_mark.json"
LOG = ROOT / "bot.log"
WARN = re.compile(r"실패|못 |안 뜸|없음 →|모름|모르는|오류|정체|대기\b|Traceback|Error|클릭 실패")


def launcher_alive() -> bool:
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-CimInstance Win32_Process -Filter \"Name = 'MirrorHelper.exe' OR Name = 'LimbusMacro.exe' OR Name like 'python%'\" | "
             "Where-Object { $_.Name -in @('MirrorHelper.exe','LimbusMacro.exe') -or $_.CommandLine -like '*launcher.py*' -or $_.CommandLine -like '*main.py*' } | Measure-Object).Count"],
            capture_output=True, text=True, timeout=20, creationflags=subprocess.CREATE_NO_WINDOW).stdout.strip()
        return out not in ("", "0")
    except Exception:  # noqa: BLE001
        return False


def main() -> None:
    show_all = "--all" in sys.argv
    mark = {}
    if MARK.exists() and not show_all:
        try:
            mark = json.loads(MARK.read_text(encoding="utf-8"))
        except ValueError:
            mark = {}
    now = time.time()
    print(f"[점검 {time.strftime('%H:%M:%S')}]  런처: {'실행 중' if launcher_alive() else '꺼짐'}")

    # ---- 세션 정보 ----
    screens = Path(config.DEBUG_DIR)
    pattern = "*.*"
    try:
        summary = json.loads((screens / "latest.json").read_text(encoding="utf-8"))
        session = summary["session"]
        if re.fullmatch(r"[0-9_]+", session):
            screens = screens / "sessions" / session / "screens"
            pattern = "**/*.*"
            print(f"세션 {session} | {summary['mode']} | {summary['status']} | {summary['state']} | "
                  f"{summary['runs_done']}회 완료 | 갱신 {summary['updated']}")
    except (OSError, ValueError, KeyError, TypeError):
        pass

    # ---- 로그 ----
    lines = LOG.read_text(encoding="utf-8", errors="replace").splitlines() if LOG.exists() else []
    start = mark.get("log_line", 0)
    if show_all or start > len(lines):
        starts = [i for i, l in enumerate(lines) if "매크로 시작" in l or ("[app]" in l and "시작" in l)]
        start = starts[-1] if starts else 0
    new = lines[start:]
    age = now - LOG.stat().st_mtime if LOG.exists() else None
    running = bool(lines) and "종료" not in lines[-1] and age is not None and age < 90
    print(f"로그: 새 줄 {len(new)}개, 마지막 기록 {age:.0f}초 전 → 매크로 {'돌아가는 중' if running else '멈춰 있음'}"
          if age is not None else "로그 없음")
    states = [l for l in new if "상태:" in l]
    warns = [l for l in new if WARN.search(l)]
    if states:
        print(f"  화면 전환 {len(states)}번. 마지막 5개:")
        for l in states[-5:]:
            print("    " + l)
    if warns:
        print(f"  주의할 줄 {len(warns)}개 (마지막 12개):")
        for l in warns[-12:]:
            print("    " + l)
    # 같은 줄 반복(막힘) 감지: 마지막 30줄에서 시각을 뺀 내용이 얼마나 반복되는지
    tail = [re.sub(r"^(?:\d{4}-\d{2}-\d{2} )?\d\d:\d\d:\d\d(?:\.\d+)? ", "", l) for l in new[-30:]]
    if tail:
        top = max(set(tail), key=tail.count)
        if tail.count(top) >= 4:
            print(f"  ※ 같은 줄이 {tail.count(top)}번 반복: {top}")
    print("  마지막 8줄:")
    for l in lines[-8:]:
        print("    " + l)

    # ---- 새 디버그 파일 ----
    since = 0 if show_all else mark.get("time", now - 600)
    files = sorted((p for p in screens.glob(pattern)
                    if p.stat().st_mtime > since and p.suffix in (".png", ".txt")
                    and not p.name.startswith(("report_", "check_"))), key=lambda p: p.stat().st_mtime)
    if files:
        print(f"새 디버그 파일 {len(files)}개 (최근 10개): " + ", ".join(p.name for p in files[-10:]))

    # ---- 지금 화면 ----
    try:
        import cv2
        from bot.screen import Screen
        from bot.states import detect_state_full
        s = Screen()
        f = s.grab()
        st = detect_state_full(s, f)
        shot = Path(config.DEBUG_DIR) / "check_now.png"
        imwrite_unicode(str(shot), cv2.resize(f, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA))
        print(f"지금 화면: {st.name}  (창 {s.region['width']}x{s.region['height']} @ {s.region['left']},{s.region['top']})  "
              f"축소 캡처: {shot}")
    except Exception as ex:  # noqa: BLE001
        print(f"지금 화면: 확인 못 함 ({ex})")

    if not show_all:
        MARK.write_text(json.dumps({"time": now, "log_line": len(lines)}), encoding="utf-8")


if __name__ == "__main__":
    main()
