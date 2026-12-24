"""한국어 글자 인식 (Windows 11 기본 OCR, 추가 설치 없음).

PowerShell 프로세스 하나를 계속 띄워두고(ocr_server.ps1) 이미지 경로를 보내서 결과를 받음.
한 번 읽는 데 약 0.2초.
"""
from __future__ import annotations

import atexit
from collections import OrderedDict
import logging
import subprocess
import os
import queue
import time
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

from bot import codes
from bot.imgio import clamp_box, imwrite_unicode
import cv2
import numpy as np

log = logging.getLogger("ocr")
_SERVER = Path(__file__).with_name("ocr_server.ps1")
ATTEMPTS = 3


@dataclass
class Line:
    text: str
    x: float          # 원본 프레임 좌표 (영역/확대 보정 후)
    y: float
    w: float
    h: float

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2

    def has(self, *words: str) -> bool:
        t = squash(self.text)
        return all(squash(w) in t for w in words)


def squash(t: str) -> str:
    """OCR이 띄어쓰기/마침표를 들쭉날쭉하게 읽으므로 비교할 때는 빼고 비교."""
    return "".join(ch for ch in t if ch.isalnum())


class _Engine:
    def __init__(self, timeout: float = 15.0) -> None:
        self.timeout = timeout
        self._atexit_registered = False
        self._p: subprocess.Popen | None = None
        self._lock = threading.RLock()
        self._tmpdir = Path(tempfile.gettempdir()) / "limbusbot_ocr"
        self._tmpdir.mkdir(exist_ok=True)
        self._n = 0
        # 작은 영역의 완전히 같은 픽셀만 재사용한다. 최대 32 × 256 KiB.
        self._cache = OrderedDict()

    def _start(self) -> None:
        self._p = subprocess.Popen(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(_SERVER)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW)
        self._lines = queue.Queue()
        def pump(stdout, lines):
            try:
                for line in stdout:
                    lines.put(line)
            finally:
                lines.put("")
        threading.Thread(target=pump, args=(self._p.stdout, self._lines), daemon=True).start()
        first = self._line(time.monotonic() + self.timeout).strip()
        if first != "READY":
            self.close()
            if "no-korean-ocr" in first:
                raise codes.fail("OCR-901", "%s", first)
            raise RuntimeError(f"OCR 시작 실패: {first}")
        if not self._atexit_registered:
            atexit.register(self.close)
            self._atexit_registered = True

    def _line(self, deadline):
        try:
            return self._lines.get(timeout=max(0, deadline - time.monotonic()))
        except queue.Empty:
            self.close()
            raise TimeoutError("OCR 응답 시간 초과") from None

    def close(self) -> None:
        with self._lock:
            p, self._p = self._p, None
            if p is None:
                return
            try:
                if p.poll() is None:
                    try:
                        p.stdin.write("exit\n")
                        p.stdin.flush()
                        p.wait(timeout=1.5)
                    except (OSError, subprocess.TimeoutExpired):
                        p.terminate()
                        try:
                            p.wait(timeout=1.5)
                        except subprocess.TimeoutExpired:
                            p.kill()
                            p.wait()
            finally:
                p.stdin.close()
                p.stdout.close()

    def raw(self, img: np.ndarray) -> list[tuple[int, int, int, int, str]]:
        """한 번 실패하면 인식 엔진을 새로 켜서 다시 읽는다. 세 번 모두 실패하면 실행 루프에 맡긴다."""
        for attempt in range(ATTEMPTS):
            try:
                return self._read(img)
            except codes.BotError:
                raise
            except (OSError, ValueError, RuntimeError, TimeoutError) as exc:
                self.close()
                if attempt == ATTEMPTS - 1:
                    code = "OCR-201" if isinstance(exc, TimeoutError) else "OCR-202"
                    raise codes.transient(code, "%s", exc) from exc
                log.info("글자 인식 재시도 %d/%d (%s)", attempt + 1, ATTEMPTS - 1, exc)
                time.sleep(0.2)

    def _read(self, img: np.ndarray) -> list[tuple[int, int, int, int, str]]:
        with self._lock:
            if self._p is None or self._p.poll() is not None:
                self.close()
                self._start()
            key = (img.shape, img.dtype, img.tobytes()) if img.nbytes <= 262144 else None
            if key in self._cache:
                self._cache.move_to_end(key)
                return list(self._cache[key])
            # 같은 파일을 덮어쓰면 이전 읽기가 아직 파일을 잡고 있을 수 있어서 매번 다른 이름 (8개 돌려씀)
            self._n = (self._n + 1) % 8
            # 프로세스 번호도 붙임: 매크로와 점검 도구가 동시에 돌면 같은 이름을 서로 덮어써서 OCR이 실패했음
            tmp = self._tmpdir / f"ocr_{os.getpid()}_{self._n}.png"
            if not imwrite_unicode(tmp, img):
                raise RuntimeError("OCR 임시 이미지를 저장할 수 없습니다.")
            self._p.stdin.write(str(tmp) + "\n")
            self._p.stdin.flush()
            out = []
            error = None
            deadline = time.monotonic() + self.timeout
            while True:
                ln = self._line(deadline)
                if not ln:
                    raise RuntimeError("OCR 프로세스가 종료됨")
                ln = ln.rstrip("\r\n")
                if ln == "##END##":
                    break
                parts = ln.split("\t")
                if parts[0] == "ERR":
                    error = " ".join(parts[1:]).strip() or "서버가 오류를 반환했습니다."
                    continue
                if len(parts) >= 5:
                    out.append((int(parts[0]), int(parts[1]), int(parts[2]), int(parts[3]),
                                "\t".join(parts[4:])))
            if error:
                raise RuntimeError(f"OCR 서버 오류: {error}")
            if key is not None and out:
                self._cache[key] = tuple(out)
                if len(self._cache) > 32:
                    self._cache.popitem(last=False)
            return out


_engine = _Engine()


def read(frame: np.ndarray, box: tuple[int, int, int, int] | None = None,
         upscale: float = 1.5) -> list[Line]:
    """frame(BGR)의 box=(x1,y1,x2,y2) 영역 글자를 줄 단위로 읽음. 좌표는 frame 기준으로 돌려줌."""
    x1, y1 = 0, 0
    img = frame
    if not frame.size:
        return []
    if box is not None:
        bounds = clamp_box(frame, box)
        if bounds is None:
            return []
        x1, y1, x2, y2 = bounds
        img = frame[y1:y2, x1:x2]
    if upscale != 1.0:
        img = cv2.resize(img, None, fx=upscale, fy=upscale, interpolation=cv2.INTER_CUBIC)
    return [Line(t, x1 + x / upscale, y1 + y / upscale, w / upscale, h / upscale)
            for x, y, w, h, t in _engine.raw(img)]


def read_bright(frame: np.ndarray, box: tuple[int, int, int, int]) -> list[Line]:
    """빨간·파란 키워드 글자('화상', '파열' 등)까지 읽기: 픽셀 밝기(가장 밝은 채널)로 바꿔 두 크기로 읽고 합침.

    흑백 변환은 빨간 글자를 어둡게 만들어 OCR이 놓침 → 밝기만 남김 (색 구분은 하지 않음).
    실측: 원본으로는 '파열'을 못 읽던 카드·목록에서 이 방법으로 읽힘.
    """
    bounds = clamp_box(frame, box)
    if bounds is None:
        return []
    x1, y1, x2, y2 = bounds
    from bot.screen import bright
    v = bright(frame[y1:y2, x1:x2])
    img = cv2.cvtColor(v, cv2.COLOR_GRAY2BGR)
    out: list[Line] = []
    for up in (1.5, 2.0):
        out += [Line(l.text, l.x + x1, l.y + y1, l.w, l.h) for l in read(img, None, upscale=up)]
    return out


def read_number(frame: np.ndarray, box: tuple[int, int, int, int]) -> int | None:
    digits = "".join(ch for ln in read(frame, box, upscale=2.0) for ch in ln.text if ch.isdigit())
    return int(digits) if digits else None
