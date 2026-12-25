"""게임 영역만 따로 지켜본다: 15초 간격 동일 화면 감지, 경고·오류 전후 사진.

오래 걸리는 핸들러와 별개의 스레드라 매크로가 멈춰 있어도 기록이 남는다.
"""
from collections import deque
import ctypes
import ctypes.wintypes as wt
import json
import logging
import shutil
import threading
import time

import cv2
import mss
import numpy as np

from bot import codes, diagnostics

INTERVAL = 15
# 실측: 정상 진행 438쌍의 최솟값은 평균 7.3, 변화 비율 7.9%.
# 실제 지도 정체는 평균 0.27 이하, 0.46% 이하라 예전 기준(0.5%)에 거의 닿아 있었다.
SAME_MEAN, SAME_RATIO = 3.0, 0.02


def compare(a, b):
    delta = cv2.absdiff(a, b).max(axis=2)
    mean = float(delta.mean())
    changed = float((delta > 18).mean())
    return mean <= SAME_MEAN and changed <= SAME_RATIO, round(mean, 3), round(changed, 5)


class FrameWatch(threading.Thread):
    def __init__(self, runner, session=None):
        super().__init__(name="frame-watch", daemon=True)
        self.runner = runner
        self.session = session
        self.requests = deque()
        self.wake = threading.Event()
        self.recent = deque(maxlen=4)
        self.pending = []
        self.saved = deque()
        self.done = threading.Event()
        self.previous = None
        self.streak = 0

    def stop(self):
        self.done.set()
        self.wake.set()
        self.join()

    def sample(self, frame):
        prev = self.previous
        self.previous = frame
        if prev is None or prev.shape != frame.shape:
            self.streak = 0
            diagnostics.event("screen_sample", baseline=True)
            return
        same, mean, changed = compare(prev, frame)
        self.streak = self.streak + 1 if same else 0
        guard = getattr(self.runner, "watchdog", None)
        if guard is not None:
            guard.frozen = self.streak * INTERVAL
        diagnostics.event("screen_sample", same=same, mean_delta=mean,
                          changed_ratio=changed, streak=self.streak)
        if same:
            codes.report("WCH-301", "%d초째 (변화 %.2f%%, %s)",
                         INTERVAL * self.streak, changed * 100, self.runner._state.name)
            if self.streak == 1:
                diagnostics.evidence("before", prev, category="same_screen")
                diagnostics.evidence("after", frame, category="same_screen")

    def request(self, when, row):
        # Logging holds the handler lock. Do not encode images or wait here.
        self.requests.append((when, row))
        self.wake.set()

    def capture(self, camera):
        hwnd = self.runner.screen._hwnd
        user = ctypes.windll.user32
        rect, pt = wt.RECT(), wt.POINT()
        if (self.runner.paused or not user.IsWindowVisible(hwnd) or user.IsIconic(hwnd)
                or not user.GetClientRect(hwnd, ctypes.byref(rect))
                or not user.ClientToScreen(hwnd, ctypes.byref(pt))
                or rect.right <= 0 or rect.bottom <= 0):
            return None
        # 화면 캡처에 다른 창이 겹치면 해당 표본을 건너뛴다.
        for x in (8, rect.right // 2, rect.right - 8):
            for y in (8, rect.bottom // 2, rect.bottom - 8):
                hit = user.WindowFromPoint(wt.POINT(pt.x + x, pt.y + y))
                if hit != hwnd and not user.IsChild(hwnd, hit):
                    return None
        area = dict(left=pt.x, top=pt.y, width=rect.right, height=rect.bottom)
        return np.asarray(camera.grab(area))[:, :, :3].copy()

    def _save(self, row, name, frame, offset):
        from bot.imgio import imwrite_unicode
        folder = self.session.folder / row["incident"]
        try:
            folder.mkdir(parents=True, exist_ok=True)
            ok = frame is not None and imwrite_unicode(folder / (name + ".jpg"), frame)
            row.setdefault("frames", {})[name] = offset if ok else None
            (folder / "event.json").write_text(json.dumps(row, ensure_ascii=False, indent=2), "utf8")
            if not ok:
                self.session.record("incident_missing", incident=row["incident"], frame=name)
        except Exception as exc:
            self.session.record("image_failed", incident=row["incident"], reason=str(exc))

    def process(self, now, frame):
        while self.requests and self.requests[0][0] <= now:
            when, row = self.requests.popleft()
            before = min(((t, f) for t, f in self.recent if 0 < when-t <= 2.5),
                         key=lambda pair: abs(when - pair[0] - 1), default=(when, None))
            self._save(row, "before", before[1], before[0]-when)
            self._save(row, "at", frame, now-when)
            self.pending.append((when, row))
        if frame is None:
            self.recent.clear()
        else:
            self.recent.append((now, frame))
        while self.pending and now >= self.pending[0][0] + 2:
            when, row = self.pending.pop(0)
            self._save(row, "after", frame, now-when)
            self.saved.append(self.session.folder / row["incident"])
            self.session.record("incident_saved", incident=row["incident"], frames=row["frames"])
            logging.getLogger("watch").info("사진 저장: %s ← %s", row["incident"], row.get("code") or row.get("kind"))
            while len(self.saved) > 60:
                old = self.saved.popleft()
                if old.parent == self.session.folder / "incidents" and old.name.isdigit():
                    shutil.rmtree(old, ignore_errors=True)

    def run(self):
        tick = time.monotonic()
        camera = None
        try:
            while not self.done.is_set() or self.requests or self.pending:
                self.wake.clear()
                now = time.monotonic()
                try:
                    if camera is None:
                        camera = mss.mss()
                    frame = self.capture(camera)
                except Exception as exc:
                    frame = None
                    self.session.record("capture_failed", reason=str(exc))
                captured = time.monotonic()
                if now >= tick and not self.done.is_set():
                    if frame is None:
                        self.previous = None
                        self.session.record("screen_skip", reason="paused_or_unavailable")
                    else:
                        self.sample(frame)
                    tick = tick + INTERVAL if now - tick < INTERVAL else now + INTERVAL
                self.process(captured, frame)
                if self.done.is_set() and not self.requests and not self.pending:
                    break
                deadline = now + 1 if self.done.is_set() else min(now + 1, tick)
                if self.pending:
                    deadline = min(deadline, self.pending[0][0] + 2)
                self.wake.wait(max(0, deadline-time.monotonic()))
        finally:
            if camera is not None:
                camera.close()
