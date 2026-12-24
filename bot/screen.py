"""화면 캡처 + 템플릿 매칭 (인식 엔진).

원칙
1) 색 무관: 테마팩마다 배경·지도 색이 바뀌므로(하늘색/빨간색 …) 색을 버리고
   '밝기'(B·G·R 중 가장 큰 값)로만 비교. 같은 모양이면 무슨 색이든 맞음.
   색으로만 구분되는 극소수 템플릿만 COLOR_TEMPLATES에 적어 예전처럼 색까지 비교.
2) 빠르게: UI는 늘 같은 자리에 뜨므로, 한 번 찾은 템플릿은 그 위치를 기억해 두고
   다음부터는 그 자리의 작은 영역만 확인 (화면 전체 검색 약 5ms → 약 0.2ms).
   기억한 위치는 파일에 저장해서 다음 실행 때도 처음부터 빠름.
"""
from __future__ import annotations

import ctypes
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path

from bot.imgio import imread_unicode, imwrite_unicode
import cv2
import mss
import numpy as np
import pygetwindow as gw

import logging

import config
from bot import codes, diagnostics

log = logging.getLogger("screen")

# Windows 배율(125%, 150% 등) 때문에 좌표가 어긋나지 않도록 DPI 인식 활성화
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:  # noqa: BLE001
    ctypes.windll.user32.SetProcessDPIAware()

# 색으로 판단하는 것은 전투 스킬 속성(bot/skillcolor.py)뿐. 여기 있는 비교는 전부 밝기(흑백 계열).
#   실험(진짜 430쌍 / 가짜 6679쌍): 밝기 비교는 진짜 최소 0.90, 가짜 99%가 0.78 이하.
#   윤곽(기울기) 비교는 진짜 44건 놓침, 푸리에 위상 상관은 가짜 115건 통과 → 쓰지 않음.
# 색으로 구분해야 하는 극소수 템플릿 (예: 비선택 갈색 운전석 탭 vs 선택 빨간 운전석 탭)
COLOR_TEMPLATES: set[str] = {"lobby/driver_seat_tab"}
WAIT_POLL = 0.03          # 화면이 바뀌길 기다릴 때 확인 간격(초)


def ncc(img: np.ndarray, tpl: np.ndarray) -> float:
    """작은 영상 조각 안에서 템플릿과 가장 잘 맞는 점수 (밝기 비교, 색 무관). 크기가 안 맞으면 0."""
    a, b = bright(img), bright(tpl)
    if b.shape[0] > a.shape[0] or b.shape[1] > a.shape[1]:
        return 0.0
    return float(cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED).max())


def change(a: np.ndarray, b: np.ndarray) -> float:
    """두 화면이 얼마나 다른가 (밝기 평균 차이, 0 = 같음). 화면이 바뀌었는지 볼 때."""
    sa = cv2.resize(bright(a), (480, 270), interpolation=cv2.INTER_AREA)
    sb = cv2.resize(bright(b), (480, 270), interpolation=cv2.INTER_AREA)
    return float(np.mean(cv2.absdiff(sa, sb)))


def bright(img: np.ndarray) -> np.ndarray:
    """밝기 영상 = 각 점의 B·G·R 중 가장 큰 값 (OpenCV 연산이라 1920x1080에 약 1~2ms)."""
    if img.ndim == 2:
        return img
    b, g, r = cv2.split(img[:, :, :3])
    return cv2.max(cv2.max(b, g), r)


@dataclass
class Match:
    name: str
    x: int          # 화면 절대 좌표 (매칭 영역 중심)
    y: int
    score: float
    w: int = 0      # 매칭 영역 크기 (클릭 지점을 이 안에서 랜덤으로 고름)
    h: int = 0


class Screen:
    QUICK_SCALE = 0.5
    MAX_LOCS = 4            # 템플릿 하나당 기억할 위치 수 (카드처럼 몇 군데에 뜨는 것)

    def __init__(self) -> None:
        self._window_checked = 0.0
        self._hwnd = None
        self._templates: dict[str, np.ndarray] = {}
        self._tcache: dict[str, tuple] = {}          # 이름 → (비교용 원본 크기, 밝기 절반 크기)
        self._fkey = None                            # 프레임별 밝기/절반 캐시
        self._locs: dict[str, list[tuple[int, int]]] = {}
        self._locs_dirty = 0.0
        self.region = self._find_window()
        self._load_templates()
        self._elements: dict[str, dict] = self._load_elements()
        self._load_locs()
        self._sct = mss.mss()

    def close(self) -> None:
        self._sct.close()

    # ---------- 창 ----------
    def _find_window(self) -> dict:
        wins = gw.getWindowsWithTitle(config.WINDOW_TITLE)
        if not wins:
            # 저장된 스크린샷만 분석하는 도구(tools/*.py)는 게임이 꺼져 있어도 돌아가야 함
            if os.environ.get("LIMBUS_OFFLINE") == "1":
                w0, h0 = config.BASE_RESOLUTION
                return {"left": 0, "top": 0, "width": w0, "height": h0}
            raise codes.fail("SYS-901", "'%s' 창이 없음", config.WINDOW_TITLE)
        w = wins[0]
        self._hwnd = w._hWnd
        # 창 모드면 제목 표시줄·테두리가 있으므로 '게임 화면 부분(클라이언트 영역)'만 씀
        # (전체 화면/테두리 없는 창이면 창 전체와 같음)
        try:
            import ctypes.wintypes as wt
            hwnd = w._hWnd
            rc = wt.RECT()
            ctypes.windll.user32.GetClientRect(hwnd, ctypes.byref(rc))
            pt = wt.POINT(0, 0)
            ctypes.windll.user32.ClientToScreen(hwnd, ctypes.byref(pt))
            if rc.right > 0 and rc.bottom > 0:
                region = {"left": pt.x, "top": pt.y, "width": rc.right, "height": rc.bottom}
                ratio = rc.right / rc.bottom
                if abs(ratio - 16 / 9) > 0.03:
                    codes.report("SYS-203", "%dx%d", rc.right, rc.bottom)
                return region
        except Exception:  # noqa: BLE001
            pass
        return {"left": w.left, "top": w.top, "width": w.width, "height": w.height}

    def focus(self) -> None:
        """키 입력은 '활성 창'으로 가므로, 누르기 전에 게임 창을 앞으로 가져옴."""
        wins = gw.getWindowsWithTitle(config.WINDOW_TITLE)
        if wins and not wins[0].isActive:
            try:
                wins[0].activate()
                time.sleep(0.3)
            except Exception:  # noqa: BLE001  (Windows가 포커스 전환을 거부하는 경우)
                pass

    def refresh_window(self) -> None:
        from bot import mapgraph
        old = self.region
        self.region = self._find_window()
        if any(old[k] != self.region[k] for k in ("width", "height")):
            self._tcache.clear()
            self._fkey = None
            self._load_locs()
            mapgraph.clear_caches()

    @property
    def scale(self) -> float:
        return self.region["width"] / config.BASE_RESOLUTION[0]

    # ---------- 템플릿 ----------
    def reload_templates(self) -> None:
        self._templates.clear()
        self._tcache.clear()
        self._load_templates()

    def _load_templates(self) -> None:
        # 배운 이미지를 먼저 읽어, 이름이 같으면 기본 템플릿이 이긴다
        for root in (config.LEARNED_DIR, config.TEMPLATE_DIR):
            for p in Path(root).rglob("*.png") if root else ():
                img = imread_unicode(p)
                if img is not None:
                    self._templates[p.relative_to(root).with_suffix("").as_posix()] = img

    def learn(self, name: str, img: np.ndarray) -> bool:
        """화면 조각을 템플릿으로 추가. 파일로 못 남겨도 이번 실행에서는 쓴다. 저장했으면 True."""
        self._templates[name] = img.copy()
        self._tcache.pop(name, None)
        return imwrite_unicode(Path(config.LEARNED_DIR or config.TEMPLATE_DIR) / f"{name}.png", img)

    def _template(self, name: str) -> np.ndarray:
        tpl = self._templates.get(name)
        if tpl is None:
            raise KeyError(f"템플릿 없음: {name}.png")
        if abs(self.scale - 1.0) > 0.01:
            tpl = cv2.resize(tpl, None, fx=self.scale, fy=self.scale)
        return tpl

    def has_template(self, name: str) -> bool:
        return name in self._templates

    def _tpl(self, name: str) -> tuple[np.ndarray, np.ndarray]:
        """(비교용 템플릿: 밝기 또는 색, 빠른 검색용: 밝기 절반 크기)"""
        c = self._tcache.get(name)
        if c is None:
            t = self._template(name)
            tb = bright(t)
            th = cv2.resize(tb, None, fx=self.QUICK_SCALE, fy=self.QUICK_SCALE, interpolation=cv2.INTER_AREA)
            c = self._tcache[name] = (t if name in COLOR_TEMPLATES else tb, th)
        return c

    # ---------- 캡처 ----------
    def grab(self) -> np.ndarray:
        if self._hwnd is not None and time.monotonic() - self._window_checked > 1.0:
            self._window_checked = time.monotonic()
            if not ctypes.windll.user32.IsWindow(self._hwnd):
                raise codes.transient("CAP-202")
        for wait in (0.1, 0.4, None):
            try:
                shot = np.array(self._sct.grab(self.region))
                break
            except mss.exception.ScreenShotError as exc:
                # 화면 잠금, 권한 확인 창, 디스플레이 전환 중에는 잠깐 실패한다.
                if wait is None:
                    raise codes.transient("CAP-201", "%s", exc) from exc
                time.sleep(wait)
        frame = cv2.cvtColor(shot, cv2.COLOR_BGRA2BGR)
        if config.DEBUG:
            self._last_frame = frame
        return frame

    def _views(self, frame: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """프레임의 (밝기, 밝기 절반 크기). 같은 프레임이면 한 번만 계산."""
        if self._fkey is None or self._fkey[0] is not frame:
            fb = bright(frame)
            fh = cv2.resize(fb, None, fx=self.QUICK_SCALE, fy=self.QUICK_SCALE, interpolation=cv2.INTER_AREA)
            self._fkey = (frame, fb, fh)
        return self._fkey[1], self._fkey[2]

    def _img_for(self, name: str, frame: np.ndarray) -> np.ndarray:
        """이 템플릿과 비교할 프레임 (색 템플릿이면 색 그대로, 아니면 밝기)."""
        if frame.ndim == 2 or name in COLOR_TEMPLATES:
            return frame
        return self._views(frame)[0]

    # ---------- 화면 요소 목록 (templates/elements.json, tools/build_elements.py가 만듦) ----------
    #   요소(템플릿)마다: 어느 화면에서 보이는지, 화면 어느 자리에 나오는지, 고정 위치인지.
    #   고정 요소는 그 자리에서만 대조 → 빠르고, 화면의 다른 곳에 있는 비슷한 모양에 속지 않음.
    def _load_elements(self) -> dict[str, dict]:
        try:
            d = json.loads((Path(config.TEMPLATE_DIR) / "elements.json").read_text(encoding="utf-8"))
            return {k: v for k, v in d.get("elements", {}).items() if k in self._templates}
        except (OSError, ValueError):
            return {}

    def element(self, name: str) -> dict | None:
        return self._elements.get(name)

    def _area(self, name: str, frame: np.ndarray) -> tuple[int, int, int, int] | None:
        """이 요소를 찾을 영역 (프레임 좌표 x1,y1,x2,y2). 고정 요소가 아니거나 전체 화면이 아니면 None."""
        e = self._elements.get(name)
        if not e or not e.get("fixed") or frame.shape[:2] != (self.region["height"], self.region["width"]):
            return None
        sc = self.scale
        x1, y1, x2, y2 = (int(v * sc) for v in e["box"])
        return x1, y1, x2, y2

    # ---------- 위치 기억 ----------
    def _locs_path(self) -> Path:
        return Path(config.DEBUG_DIR) / "loc_cache.json"

    def _load_locs(self) -> None:
        self._locs = {}
        sc = self.scale
        for name, e in self._elements.items():          # 요소 목록에 적힌 자리부터
            if e.get("spots"):
                self._locs[name] = [(int(x * sc), int(y * sc)) for x, y in e["spots"]][:self.MAX_LOCS]
        try:
            d = json.loads(self._locs_path().read_text(encoding="utf-8"))
            if isinstance(d, dict) and d.get("width") == self.region["width"] and isinstance(d.get("locs"), dict):
                for k, v in d["locs"].items():           # 실행 중에 새로 배운 자리를 더함
                    if k in self._templates and isinstance(v, list):
                        for p in v:
                            if not (isinstance(p, list) and len(p) == 2
                                    and all(type(n) is int for n in p)
                                    and 0 <= p[0] < self.region["width"] and 0 <= p[1] < self.region["height"]):
                                continue
                            cur = self._locs.setdefault(k, [])
                            if not any(abs(p[0] - a) <= 6 and abs(p[1] - b) <= 6 for a, b in cur):
                                cur.append(tuple(p))
                            if len(cur) >= self.MAX_LOCS:
                                del cur[self.MAX_LOCS:]
                                break
        except (OSError, ValueError, KeyError):
            pass

    def _save_locs(self) -> None:
        if os.environ.get("LIMBUS_OFFLINE") == "1":
            return
        try:
            Path(config.DEBUG_DIR).mkdir(exist_ok=True)
            self._locs_path().write_text(json.dumps(
                {"width": self.region["width"], "locs": {k: list(v) for k, v in self._locs.items()}}),
                encoding="utf-8")
        except OSError:
            pass

    def has_loc(self, name: str) -> bool:
        return name in self._locs

    def forget_locs(self) -> None:
        self._locs.clear()

    def _remember(self, name: str, x: int, y: int) -> None:
        locs = self._locs.setdefault(name, [])
        if any(abs(x - a) <= 6 and abs(y - b) <= 6 for a, b in locs):
            return
        locs.insert(0, (int(x), int(y)))
        del locs[self.MAX_LOCS:]
        if time.time() - self._locs_dirty > 3.0:
            self._locs_dirty = time.time()
            self._save_locs()

    def _roi_score(self, name: str, frame: np.ndarray, x0: int, y0: int, pad: int = 6):
        """(x0,y0) 근처 ±pad 안에서만 비교 → (점수, 찾은 좌상단)."""
        tpl = self._tpl(name)[0]
        img = self._img_for(name, frame)
        h, w = tpl.shape[:2]
        x0, y0 = max(0, int(x0) - pad), max(0, int(y0) - pad)
        roi = img[y0:y0 + h + 2 * pad, x0:x0 + w + 2 * pad]
        if roi.shape[0] < h or roi.shape[1] < w:
            return 0.0, (x0, y0)
        _, sc, _, (dx, dy) = cv2.minMaxLoc(cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED))
        return float(sc), (x0 + dx, y0 + dy)

    # ---------- 빠른 매칭 (화면 판별용) ----------
    def quick_score(self, name: str, frame: np.ndarray) -> float:
        res = cv2.matchTemplate(self._views(frame)[1], self._tpl(name)[1], cv2.TM_CCOEFF_NORMED)
        return float(res.max())

    def quick_exists(self, name: str, frame: np.ndarray, threshold: float = config.MATCH_THRESHOLD,
                     pre: float = 0.65, fast: bool = False, allow_moved: bool = False) -> bool:
        """이 템플릿이 화면에 있나.

        ① 기억한 위치의 작은 영역만 확인 (대부분 여기서 끝, 약 0.2ms)
        ② fast=True 이고 기억한 위치가 있으면 여기서 '없음' (UI는 자리가 안 바뀜)
        ③ 아니면 화면 전체를 절반 크기 밝기로 훑어 후보를 찾고, 그 자리만 원래 크기로 확정
        """
        for x0, y0 in self._locs.get(name, ()):
            if self._roi_score(name, frame, x0, y0)[0] >= threshold:
                return True
        if fast and name in self._locs:
            return False
        tpl, th = self._tpl(name)
        if frame.ndim == 2:
            fh = cv2.resize(frame, None, fx=self.QUICK_SCALE, fy=self.QUICK_SCALE, interpolation=cv2.INTER_AREA)
        else:
            fh = self._views(frame)[1]
        if fh.shape[0] < th.shape[0] or fh.shape[1] < th.shape[1]:
            return False
        _, q, _, (qx, qy) = cv2.minMaxLoc(cv2.matchTemplate(fh, th, cv2.TM_CCOEFF_NORMED))
        if q < pre:
            return False
        sc, (x, y) = self._roi_score(name, frame, qx / self.QUICK_SCALE, qy / self.QUICK_SCALE, pad=8)
        area = None if allow_moved else self._area(name, frame)
        if area and not (area[0] - 60 <= x <= area[2] + 60 and area[1] - 60 <= y <= area[3] + 60):
            return False      # 고정 요소인데 제자리가 아닌 곳에서 맞음 → 모양만 닮은 다른 것
        if sc >= threshold:
            if frame.shape[:2] == (self.region["height"], self.region["width"]):
                self._remember(name, x, y)        # 잘라낸 일부 영상에서 찾은 위치는 기억하지 않음
            return True
        return False

    # ---------- 매칭 ----------
    @staticmethod
    def _edges(img: np.ndarray) -> np.ndarray:
        """윤곽선만 남김. 밝기/빛번짐이 달라도 모양이 같으면 매칭되도록."""
        g = bright(img)
        e = cv2.Canny(g, 60, 160)
        return cv2.dilate(e, np.ones((3, 3), np.uint8))

    def _match(self, name: str, frame: np.ndarray, edge: bool):
        """→ (점수 지도, (템플릿 높이, 너비), (지도의 원점 x, y)).
        고정 요소는 요소 목록에 적힌 영역 안에서만 대조하므로 원점이 (0,0)이 아닐 수 있음."""
        area = self._area(name, frame)
        ox = oy = 0
        if edge:
            ft, tt = self._edges(frame), self._edges(self._template(name))
        else:
            ft, tt = self._img_for(name, frame), self._tpl(name)[0]
        if area:
            x1, y1, x2, y2 = area
            sub = ft[y1:y2, x1:x2]
            if sub.shape[0] >= tt.shape[0] and sub.shape[1] >= tt.shape[1]:
                ft, ox, oy = sub, x1, y1
        return cv2.matchTemplate(ft, tt, cv2.TM_CCOEFF_NORMED), tt.shape[:2], (ox, oy)

    def find(self, name: str, frame: np.ndarray | None = None,
             threshold: float = config.MATCH_THRESHOLD, edge: bool = False) -> Match | None:
        frame = self.grab() if frame is None else frame
        res, (h, w), (ox, oy) = self._match(name, frame, edge)
        _, score, _, loc = cv2.minMaxLoc(res)
        if score < threshold:
            return None
        return Match(name,
                     self.region["left"] + ox + loc[0] + w // 2,
                     self.region["top"] + oy + loc[1] + h // 2,
                     float(score), w, h)

    def find_all(self, name: str, frame: np.ndarray | None = None,
                 threshold: float = config.MATCH_THRESHOLD, edge: bool = False) -> list[Match]:
        """같은 아이콘이 여러 개 있을 때 (보상 카드 등)."""
        frame = self.grab() if frame is None else frame
        res, (h, w), (ox, oy) = self._match(name, frame, edge)
        ys, xs = np.where(res >= threshold)
        if len(xs) == 0:
            return []
        boxes = [[int(x), int(y), w, h] for x, y in zip(xs, ys)]
        scores = [float(res[y, x]) for x, y in zip(xs, ys)]
        idx = cv2.dnn.NMSBoxes(boxes, scores, threshold, 0.3)
        out = []
        for i in np.array(idx).flatten():
            x, y, _, _ = boxes[i]
            out.append(Match(name, self.region["left"] + ox + x + w // 2,
                             self.region["top"] + oy + y + h // 2, scores[i], w, h))
        return out

    def find_scaled(self, name: str, frame: np.ndarray | None = None,
                    scales: tuple[float, ...] = (0.53, 0.55, 0.57, 0.59),
                    threshold: float = 0.8) -> Match | None:
        """템플릿을 여러 크기로 줄여가며 검색 (테마팩 관측 팝업처럼 같은 그림이 작게 나올 때)."""
        frame = self.grab() if frame is None else frame
        img, base = self._img_for(name, frame), self._tpl(name)[0]
        best = None
        for sc in scales:
            tpl = cv2.resize(base, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA)
            res = cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED)
            _, score, _, loc = cv2.minMaxLoc(res)
            if score >= threshold and (best is None or score > best.score):
                h, w = tpl.shape[:2]
                best = Match(name, self.region["left"] + loc[0] + w // 2,
                             self.region["top"] + loc[1] + h // 2, float(score), w, h)
        return best

    def exists(self, name: str, frame: np.ndarray | None = None, **kw) -> bool:
        return self.find(name, frame, **kw) is not None

    def wait_for(self, name: str, timeout: float = 10, **kw) -> bool:
        """템플릿이 화면에 나타날 때까지 짧은 간격으로 확인. 나타나면 바로 True.
        평소엔 기억한 위치만 보고(빠름), 8번에 한 번은 화면 전체를 봄(자리가 바뀐 경우 대비)."""
        end = time.time() + timeout
        i = 0
        while time.time() < end:
            try:
                if self.quick_exists(name, self.grab(), fast=(i % 8 != 0), **kw):
                    return True
            except KeyError:
                return False
            i += 1
            time.sleep(WAIT_POLL)
        return False

    def save_debug(self, tag: str) -> None:
        if not config.DEBUG:
            return
        frame = self.grab()
        def report(path):
            from bot import scene
            scene.save_report(self, frame, path)
        diagnostics.evidence(tag, frame, report=report if config.DEBUG_REPORT else None)
