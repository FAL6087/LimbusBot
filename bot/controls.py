"""마우스/키보드 입력 — 사람처럼.

참고한 사람 마우스 움직임 특성 (README의 '참고 자료' 참고):
- 조준 동작 = 빠른 '1차 이동'(목표 근처까지) + 느린 '보정 이동' 1~2번
  (Woodworth / Meyer 최적 서브무브먼트 모델)
- 이동 시간은 Fitts 법칙: T = a + b·log2(거리/버튼크기 + 1)
  → 멀수록, 버튼이 작을수록 오래 걸리고 보정도 길어짐
- 속도는 종 모양(천천히 출발 → 빠르게 → 감속), 끝쪽 감속이 더 김
- 경로는 한쪽으로 휜 곡선 (ghost-cursor: 제어점을 선의 한쪽에만)
- 먼 거리(500px+)에서만 가끔 목표를 지나쳤다가 되돌아옴, 보통은 살짝 못 미침
- 클릭 지점은 버튼 중심 근처의 정규분포, 퍼짐은 버튼 크기에 비례,
  이동 방향으로 더 길게 퍼짐
- 클릭 전 잠깐 멈칫, 버튼을 누르고 있는 시간도 매번 다름

커서 위치는 Win32 SetCursorPos (보조 모니터/음수 좌표 지원),
버튼/키 입력은 pydirectinput (SendInput).
"""
from __future__ import annotations

import atexit
import ctypes
import ctypes.wintypes as wt
import math
import random
import time

import pydirectinput as pdi

import config
from bot import diagnostics
from bot.screen import Match

pdi.PAUSE = 0.0          # 간격은 아래에서 직접 랜덤으로 줌
pdi.FAILSAFE = False     # 자체 이동을 쓰므로 비상정지는 F10 (config.STOP_HOTKEY) 핫키로

_user32 = ctypes.windll.user32
MOUSEEVENTF_WHEEL = 0x0800

# Windows 기본 타이머는 약 15ms 단위라 time.sleep(0.008)이 15ms가 됨 → 1ms로 올려서 부드럽게
try:
    if ctypes.windll.winmm.timeBeginPeriod(1) == 0:
        atexit.register(ctypes.windll.winmm.timeEndPeriod, 1)
except Exception:  # noqa: BLE001
    pass

DEFAULT_BTN = (40, 30)
_rhythm_speed = 1.0
_rhythm_delay = 1.0


def reset_rhythm() -> None:
    global _rhythm_speed, _rhythm_delay
    _rhythm_speed = 1.0
    _rhythm_delay = 1.0


def refresh_rhythm(run_index: int = 0) -> tuple[float, float]:
    """판마다 사람처럼 미세한 피로도·리듬 편차 갱신 (속도·지연 ±15~20%)."""
    global _rhythm_speed, _rhythm_delay
    bias = max(-0.08, -0.015 * run_index)
    _rhythm_speed = min(1.18, max(0.82, random.uniform(0.88, 1.15) + bias))
    _rhythm_delay = min(1.22, max(0.84, random.uniform(0.88, 1.16) - bias))
    return _rhythm_speed, _rhythm_delay


# ======================================================================
# 일시정지 / 정지 게이트: 모든 마우스·키 입력 직전에 확인
#   (예전엔 메인 루프 처음에서만 확인해서, 한 화면의 여러 동작 도중엔 안 멈췄음)
# ======================================================================
class StopBot(Exception):
    """정지 요청 → 진행 중이던 동작을 즉시 끊음."""


class _DragPaused(Exception):
    pass


class _Gate:
    def __init__(self) -> None:
        self.paused = False
        self.stopped = False

    def reset(self) -> None:
        self.paused = self.stopped = False

    def set_paused(self, v: bool) -> None:
        self.paused = v

    def stop(self) -> None:
        self.stopped = True

    def check(self) -> None:
        if self.paused and getattr(_drag_state, "held", False):
            raise _DragPaused()
        while self.paused and not self.stopped:
            time.sleep(0.1)
        if self.stopped:
            raise StopBot()


gate = _Gate()   # 버튼 크기를 모를 때 가정하는 크기(px)


# ======================================================================
# 입력 잠금: 의도한 동작(이동·클릭·드래그·키) 중에는 대기 중 미세 움직임이 끼어들지 않게
# ======================================================================
import contextlib  # noqa: E402
import functools  # noqa: E402
import threading  # noqa: E402

_drag_state = threading.local()
_input_lock = threading.RLock()
_want_input = threading.Event()      # 의도한 동작이 기다리는 중 → 미세 움직임은 즉시 멈춤
_last_action = [time.time()]


@contextlib.contextmanager
def held():
    """의도한 동작 구간: 미세 움직임을 즉시 멈추게 하고 입력을 독점."""
    _want_input.set()
    with _input_lock:
        _want_input.clear()
        try:
            yield
        finally:
            _last_action[0] = time.time()


def _busy(fn):
    @functools.wraps(fn)
    def wrapper(*a, **kw):
        with held():
            return fn(*a, **kw)
    return wrapper


# ======================================================================
# 기본 도우미
# ======================================================================
def _rand(a: float, b: float) -> float:
    return random.uniform(a, b)


def _sleep(a: float, b: float) -> None:
    time.sleep(_rand(a, b))


def _gauss_clip(sd: float, lim: float) -> float:
    """정규분포, 단 ±lim 밖은 다시 뽑음 (버튼 밖으로 안 나가게)."""
    for _ in range(20):
        v = random.gauss(0, sd)
        if abs(v) <= lim:
            return v
    return 0.0


def cursor() -> tuple[int, int]:
    p = wt.POINT()
    _user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def _set(x: float, y: float) -> None:
    gate.check()
    _user32.SetCursorPos(int(round(x)), int(round(y)))


def to_screen(region: dict, bx: float, by: float) -> tuple[int, int]:
    """게임 창 기준 좌표(1920x1080 기준) → 화면 절대 좌표."""
    s = region["width"] / config.BASE_RESOLUTION[0]
    return region["left"] + int(bx * s), region["top"] + int(by * s)


def _scale(region: dict) -> float:
    return region["width"] / config.BASE_RESOLUTION[0]


# ======================================================================
# 클릭 지점 고르기
# ======================================================================
def aim_point(x: float, y: float, w: float, h: float,
              from_xy: tuple[float, float] | None = None) -> tuple[int, int]:
    """버튼(중심 x,y / 크기 w,h) 안에서 사람처럼 클릭 지점을 고름.

    - 중심 근처가 가장 많고 가장자리로 갈수록 드묾 (정규분포, 표준편차 = 크기/6)
    - 가장자리 10%는 피함
    - 커서가 오는 방향으로 30% 더 길게 퍼짐 (사람은 진행 방향으로 더 많이 빗나감)
    """
    w, h = max(w, 4), max(h, 4)
    sx, sy = w / 6, h / 6
    ux, uy = 1.0, 0.0
    if from_xy is not None:
        dx, dy = x - from_xy[0], y - from_xy[1]
        d = math.hypot(dx, dy)
        if d > 1:
            ux, uy = dx / d, dy / d
    # 진행 방향(a)과 수직 방향(b)으로 따로 뽑아서 회전
    sd_a = math.hypot(sx * ux, sy * uy) * 1.3
    sd_b = math.hypot(sx * uy, sy * ux)
    for _ in range(30):
        a, b = random.gauss(0, sd_a), random.gauss(0, sd_b)
        ox, oy = a * ux - b * uy, a * uy + b * ux
        if abs(ox) <= w * 0.4 and abs(oy) <= h * 0.4:
            return int(round(x + ox)), int(round(y + oy))
    return int(x), int(y)


# ======================================================================
# 마우스 경로
# ======================================================================
def _ease(t: float, skew: float) -> float:
    """종 모양 속도 (minimum-jerk). skew > 1 이면 끝부분 감속이 더 김."""
    t = t ** (1 / skew)
    return t * t * t * (t * (6 * t - 15) + 10)


def _fitts_time(dist: float, width: float) -> float:
    """Fitts 법칙 이동 시간 (초) + 사람마다/매번 다른 편차."""
    # 큰 버튼 1700px ≈ 0.6초, 작은 버튼(40px) 1000px ≈ 0.85초, 가까운 버튼 ≈ 0.3초
    a, b = 0.18, 0.14
    idx = math.log2(dist / max(width, 8) + 1)
    return (a + b * idx) * random.lognormvariate(0, 0.12) / (config.MOUSE_SPEED * _rhythm_speed)


def _segment(sx, sy, ex, ey, dur, curve=(0.06, 0.2), tremor=1.0):
    """한 번의 서브무브먼트: 한쪽으로 휜 3차 베지어 + 종 모양 속도 + 속도 비례 신호 의존 노이즈 + 8~12Hz 떨림."""
    dx, dy = ex - sx, ey - sy
    dist = math.hypot(dx, dy)
    if dist < 1:
        return [(ex, ey, dur)]
    steps = max(4, int(dur * 125))                 # 약 125Hz (일반 마우스 폴링과 비슷)
    nx, ny = -dy / dist, dx / dist                  # 진행 방향 수직 벡터
    side = random.choice((-1, 1))                   # 휘는 쪽은 한쪽만
    mag = min(dist * _rand(*curve), 160)
    b1 = side * mag * _rand(0.7, 1.2)
    b2 = side * mag * _rand(0.3, 0.9)
    c1 = (sx + dx * _rand(0.2, 0.4) + nx * b1, sy + dy * _rand(0.2, 0.4) + ny * b1)
    c2 = (sx + dx * _rand(0.6, 0.8) + nx * b2, sy + dy * _rand(0.6, 0.8) + ny * b2)

    f1, f2 = _rand(1.2, 3.0), _rand(4, 8)
    f_phys = _rand(8.0, 12.0)                       # 8~12Hz 생리적 미세 손떨림
    p1, p2, p_phys = _rand(0, math.tau), _rand(0, math.tau), _rand(0, math.tau)
    amp = tremor * min(2.2, 0.4 + dist / 700)
    skew = _rand(1.1, 1.6)
    prev_t = 0.0
    sdn = 0.0

    pts = []
    for i in range(1, steps + 1):
        u = i / steps
        t = _ease(u, skew)
        spd = max(0.0, (t - prev_t) * steps)
        prev_t = t
        mt = 1 - t
        bx = mt**3 * sx + 3 * mt**2 * t * c1[0] + 3 * mt * t**2 * c2[0] + t**3 * ex
        by = mt**3 * sy + 3 * mt**2 * t * c1[1] + 3 * mt * t**2 * c2[1] + t**3 * ey
        env = math.sin(math.pi * u)
        # 속도에 비례하는 신호 의존 노이즈 (AR(1) 저역 통과로 급격한 튐 없이 자연스럽게)
        sdn_sigma = tremor * min(2.4, 0.35 + dist / 650.0) * min(1.8, spd) * env
        sdn = 0.72 * sdn + 0.28 * random.gauss(0.0, sdn_sigma)
        phys = tremor * 0.45 * env * math.sin(math.tau * f_phys * (u * dur) + p_phys)
        wob = amp * env * (math.sin(f1 * math.tau * u + p1) + 0.35 * math.sin(f2 * math.tau * u + p2))
        lat = wob + sdn + phys
        pts.append((bx + nx * lat, by + ny * lat, dur / steps * _rand(0.85, 1.15)))
    pts[-1] = (ex, ey, pts[-1][2])
    return pts


def _windmouse_segment(sx, sy, ex, ey, dur, tremor=1.0):
    """WindMouse 물리 궤적(중력 + 바람 + 관성) + 속도 비례 신호 의존 노이즈."""
    dx, dy = ex - sx, ey - sy
    dist = math.hypot(dx, dy)
    if dist < 1:
        return [(ex, ey, dur)]
    gravity = _rand(7.5, 10.5)
    wind = _rand(2.0, 4.2)
    max_step = max(8.0, min(22.0, dist / 22.0))
    target_area = max(8.0, min(18.0, dist * 0.12))
    sqrt3, sqrt5 = math.sqrt(3.0), math.sqrt(5.0)

    cx, cy = float(sx), float(sy)
    vx = vy = wx = wy = 0.0
    raw = []
    for _ in range(220):
        d = math.hypot(ex - cx, ey - cy)
        if d < 1.5:
            break
        w_mag = min(wind, d)
        if d >= target_area:
            wx = wx / sqrt3 + (random.random() * 2.0 - 1.0) * w_mag / sqrt5
            wy = wy / sqrt3 + (random.random() * 2.0 - 1.0) * w_mag / sqrt5
        else:
            wx /= sqrt3
            wy /= sqrt3
            max_step = max_step / 1.5 if max_step >= 3.0 else _rand(3.0, 6.0)
        vx += wx + gravity * (ex - cx) / d
        vy += wy + gravity * (ey - cy) / d
        v_mag = math.hypot(vx, vy)
        if v_mag > max_step:
            r_step = max_step * (0.5 + 0.5 * random.random())
            vx = (vx / v_mag) * r_step
            vy = (vy / v_mag) * r_step
        cx += vx
        cy += vy
        raw.append((cx, cy))
    raw.append((float(ex), float(ey)))
    if len(raw) < 5:
        return _segment(sx, sy, ex, ey, dur, tremor=tremor)

    n = len(raw)
    step_dists = []
    px0, py0 = float(sx), float(sy)
    for rx, ry in raw:
        step_dists.append(math.hypot(rx - px0, ry - py0))
        px0, py0 = rx, ry
    avg_step = max(1e-3, sum(step_dists) / n)
    raw_weights = [(0.55 + 0.45 * math.sin(math.pi * (i / n)) if i < n - 1 else 1.1) for i in range(n)]
    w_sum = sum(raw_weights)

    nx, ny = -dy / dist, dx / dist
    sdn = 0.0
    pts = []
    for i, (rx, ry) in enumerate(raw):
        u = (i + 1) / n
        env = math.sin(math.pi * u)
        spd = min(1.8, step_dists[i] / avg_step)
        sdn_sigma = tremor * min(2.2, 0.3 + dist / 700.0) * spd * env
        sdn = 0.72 * sdn + 0.28 * random.gauss(0.0, sdn_sigma)
        wt = dur * (raw_weights[i] / w_sum) * _rand(0.85, 1.15)
        pts.append((rx + nx * sdn, ry + ny * sdn, wt))
    pts[-1] = (ex, ey, pts[-1][2])
    return pts


def path(sx: float, sy: float, x: float, y: float,
         target_w: float = DEFAULT_BTN[0], speed: float = 1.0):
    """(sx,sy) → (x,y) 전체 경로 [(x, y, 다음 점까지 대기초), ...].

    1차 이동(빠름: WindMouse 50% / 3차 베지어 50%) → 짧은 멈칫 → 보정 이동 1~2번(느림)
    """
    dx, dy = x - sx, y - sy
    dist = math.hypot(dx, dy)
    if dist < 2:
        return [(x, y, 0.0)]
    ux, uy = dx / dist, dy / dist
    total = _fitts_time(dist, target_w) / speed

    # 짧은 거리: 보정 없이 한 번에
    if dist < 60:
        return _segment(sx, sy, x, y, total, curve=(0.02, 0.1), tremor=0.4)

    # --- 1차 이동의 도착점: 목표에서 진행방향으로 살짝 못 미치거나(대부분) 지나침(먼 거리일 때 가끔) ---
    if dist > 500 and random.random() < 0.35:
        along = dist * _rand(0.02, 0.06) + _rand(2, 6)          # 오버슛
    else:
        along = -abs(random.gauss(dist * 0.035, dist * 0.02))    # 언더슛
    along = max(-120, min(along, 60))
    perp = random.gauss(0, max(1.5, dist * 0.012))
    px = x + ux * along - uy * perp
    py = y + uy * along + ux * perp

    primary_dur = total * _rand(0.68, 0.8)
    if random.random() < config.WINDMOUSE_PROB:
        pts = _windmouse_segment(sx, sy, px, py, primary_dur)
    else:
        pts = _segment(sx, sy, px, py, primary_dur)

    # --- 보정 이동: 멈칫한 뒤 짧고 느리게. 오차가 크면 2번 ---
    err = math.hypot(x - px, y - py)
    n_corr = 2 if err > max(18, target_w * 0.6) and random.random() < 0.5 else 1
    cx, cy = px, py
    for k in range(n_corr):
        pts.append((cx, cy, _rand(0.03, 0.09)))                   # 반응 지연
        if k < n_corr - 1:                                        # 중간 보정은 또 살짝 빗나감
            nx_, ny_ = cx + (x - cx) * _rand(0.75, 0.92), cy + (y - cy) * _rand(0.75, 0.92)
        else:
            nx_, ny_ = x, y
        d = math.hypot(nx_ - cx, ny_ - cy)
        seg_t = max(0.05, total * _rand(0.18, 0.3) * min(1.0, d / 30 + 0.4))
        pts += _segment(cx, cy, nx_, ny_, seg_t, curve=(0.0, 0.25), tremor=0.3)
        cx, cy = nx_, ny_
    return pts


# ======================================================================
# 마우스 동작
# ======================================================================
@_busy
def move(x: int, y: int, target_w: float = DEFAULT_BTN[0], speed: float = 1.0) -> None:
    """현재 위치 → (x, y). target_w = 목표 버튼 너비(작을수록 조심스럽게 접근)."""
    sx, sy = cursor()
    for px, py, wait in path(sx, sy, x, y, target_w, speed):
        _set(px, py)
        if wait:
            time.sleep(wait)


def _press_release() -> None:
    if config.HESITATE_PROB > 0 and random.random() < config.HESITATE_PROB:
        time.sleep(random.uniform(*config.HESITATE_RANGE))
    _sleep(*config.CLICK_PAUSE)                     # 도착 후 클릭 전 멈칫
    gate.check()
    pdi.mouseDown()
    try:
        time.sleep(max(0.04, random.gauss(*config.CLICK_HOLD)))
    finally:
        pdi.mouseUp()


def click(x: int, y: int, delay: float = config.ACTION_DELAY,
          w: float | None = None, h: float | None = None) -> None:
    """(x, y)를 중심으로 크기 w×h 버튼 안의 랜덤한 지점을 클릭."""
    w = w or DEFAULT_BTN[0]
    h = h or DEFAULT_BTN[1]
    with held():
        tx, ty = aim_point(x, y, w, h, from_xy=cursor())
        move(tx, ty, target_w=min(w, h * 2), speed=config.CLICK_MOVE_SPEED)
        _press_release()
    diagnostics.event("input", action="click", x=int(tx), y=int(ty))
    time.sleep(delay * _rand(0.8, 1.3) * _rhythm_delay)      # 클릭 후 대기 (이 동안 미세 움직임 가능)


def click_match(m: Match, delay: float = config.ACTION_DELAY) -> None:
    """템플릿 매칭 결과를 클릭 (매칭된 영역 크기 안에서 랜덤)."""
    click(m.x, m.y, delay, w=m.w or None, h=m.h or None)


def click_at(region: dict, bx: float, by: float, w: float | None = None, h: float | None = None,
             delay: float = config.ACTION_DELAY) -> None:
    """게임 창 기준 좌표(1920x1080 기준) 버튼 클릭. w,h = 버튼 크기(1920 기준)."""
    s = _scale(region)
    x, y = to_screen(region, bx, by)
    click(x, y, delay, w=w * s if w else None, h=h * s if h else None)


def hold(x: int, y: int, duration: float = 0.85, delay: float = config.ACTION_DELAY,
         w: float | None = None, h: float | None = None) -> None:
    """(x, y) 주변을 일정 시간(duration) 길게 누른 뒤 뗌 (에고 창·오버클록용)."""
    w = w or DEFAULT_BTN[0]
    h = h or DEFAULT_BTN[1]
    with held():
        tx, ty = aim_point(x, y, w, h, from_xy=cursor())
        move(tx, ty, target_w=min(w, h * 2))
        _sleep(*config.CLICK_PAUSE)
        gate.check()
        pdi.mouseDown()
        try:
            end = time.time() + max(0.1, duration * _rand(0.92, 1.08))
            while time.time() < end:
                gate.check()
                time.sleep(min(0.05, max(0.005, end - time.time())))
        finally:
            pdi.mouseUp()
    time.sleep(delay * _rand(0.8, 1.3) * _rhythm_delay)


def hold_at(region: dict, bx: float, by: float, duration: float = 0.85,
            w: float | None = None, h: float | None = None,
            delay: float = config.ACTION_DELAY) -> None:
    """게임 창 기준 좌표(1920x1080 기준) 버튼을 길게 누름."""
    s = _scale(region)
    x, y = to_screen(region, bx, by)
    diagnostics.event("input", action="hold_target", x=x, y=y, duration=duration)
    hold(x, y, duration=duration, delay=delay, w=w * s if w else None, h=h * s if h else None)


@contextlib.contextmanager
def _drag_button():
    gate.check()
    pdi.mouseDown()
    try:
        _drag_state.held = True
        yield
        gate.check()
    except _DragPaused:
        pass
    finally:
        _drag_state.held = False
        pdi.mouseUp()
    gate.check()


@contextlib.contextmanager
def hold_button_at(region: dict, bx: float, by: float, *, verify=None):
    """프레임을 확인하면서 누르고, 일시정지나 중단 시 버튼을 놓는다."""
    with held():
        target = to_screen(region, bx, by)
        move(*target)
        if verify is not None and not verify():
            yield False
            return
        with _drag_button():
            diagnostics.event("input", action="hold_button", target=target)
            yield True


@_busy
def drag(x1: int, y1: int, x2: int, y2: int, delay: float = config.ACTION_DELAY,
         grab_w: float = 60, grab_h: float = 60) -> None:
    """(x1,y1) 주변을 잡고 (x2,y2) 근처까지 끌고 가서 놓기."""
    diagnostics.event("input", action="drag_target", start=[x1, y1], end=[x2, y2])
    gx, gy = aim_point(x1, y1, grab_w, grab_h, from_xy=cursor())
    move(gx, gy, target_w=grab_w)
    _sleep(0.08, 0.18)
    with _drag_button():
        _sleep(0.10, 0.22)
        # 끌 때는 더 느리고 덜 휘게, 놓는 지점도 조금씩 다름
        ex, ey = x2 + random.gauss(0, 6), y2 + random.gauss(0, 10)
        sx, sy = cursor()
        dur = _fitts_time(math.hypot(ex - sx, ey - sy), 80) * _rand(1.6, 2.2)
        for px, py, wait in _segment(sx, sy, ex, ey, dur, curve=(0.02, 0.08), tremor=0.6):
            _set(px, py)
            time.sleep(wait)
        _sleep(0.08, 0.2)
    time.sleep(delay * _rand(0.8, 1.3) * _rhythm_delay)


@_busy
def drag_path(points: list[tuple[int, int]], delay: float = config.ACTION_DELAY) -> None:
    """첫 점을 누른 채로 나머지 점들을 차례로 거쳐 마지막 점에서 놓기 (전투 스킬 잇기).

    점마다 살짝 흩뿌리고, 점 사이는 사람처럼 휜 경로로 조금 느리게.
    """
    if len(points) < 2:
        return
    diagnostics.event("input", action="drag_path", points=points)
    x0, y0 = points[0]
    move(*aim_point(x0, y0, 40, 40, from_xy=cursor()), target_w=60)
    _sleep(0.08, 0.18)
    with _drag_button():
        _sleep(0.10, 0.20)
        for px, py in points[1:]:
            tx, ty = int(px + random.gauss(0, 4)), int(py + random.gauss(0, 4))
            sx, sy = cursor()
            d = math.hypot(tx - sx, ty - sy)
            dur = _fitts_time(d, 50) * _rand(1.0, 1.4)
            for qx, qy, wait in _segment(sx, sy, tx, ty, dur, curve=(0.02, 0.1), tremor=0.5):
                _set(qx, qy)
                time.sleep(wait)
            _sleep(0.03, 0.09)                          # 스킬 위에서 잠깐 머묾
        _sleep(0.06, 0.15)
    time.sleep(delay * _rand(0.8, 1.3) * _rhythm_delay)


def hover(x: int, y: int, w: float = 200, h: float = 120) -> None:
    move(*aim_point(x, y, w, h, from_xy=cursor()), target_w=w)


@_busy
def scroll(notches: int) -> None:
    """마우스 휠. 양수 = 위로, 음수 = 아래로. 한 칸씩 랜덤 간격, 가끔 쉬었다가."""
    diagnostics.event("input", action="scroll", notches=notches)
    step = 120 if notches > 0 else -120
    for i in range(abs(notches)):
        gate.check()
        _user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, step, 0)
        _sleep(0.05, 0.14)
        if i and random.random() < 0.15:
            _sleep(0.15, 0.35)


def _inside(x: float, y: float, rects) -> bool:
    return any(x1 <= x <= x2 and y1 <= y <= y2 for x1, y1, x2, y2 in rects)


def park(region: dict, avoid: list[tuple[int, int, int, int]] | None = None) -> None:
    """화면을 보기 전에 커서를 '살짝 옆으로' 비킴 (예전: 매번 아래 가운데 한 곳으로 보냄).

    avoid = 이 화면에서 커서가 있으면 안 되는 영역 (x1,y1,x2,y2, 1920 기준) — 호버하면
    팩이 기울거나 설명창이 떠서 인식을 방해하는 곳. 지금 위치가 그 밖이면 거의 안 움직임.
    """
    sc = _scale(region)
    L, T = region["left"], region["top"]
    cx, cy = cursor()
    bx, by = (cx - L) / sc, (cy - T) / sc           # 1920 기준 현재 위치
    rects = list(avoid or [])
    # 목표는 경계에서 여유를 둠 (사람처럼 살짝 못 미치게 움직여서 경계에 붙으면 영역 안에 멈출 수 있음)
    m = 40
    wide = [(x1 - m, y1 - m, x2 + m, y2 + m) for x1, y1, x2, y2 in rects]
    in_window = 0 <= bx <= 1920 and 0 <= by <= 1080
    if in_window and not _inside(bx, by, rects):
        # 이미 괜찮은 자리 → 사람처럼 아주 조금만 움찔
        tx = min(1890, max(30, bx + random.gauss(0, 12)))
        ty = min(1050, max(30, by + random.gauss(0, 8)))
        if _inside(tx, ty, wide):
            tx, ty = bx, by
    else:
        # 피할 영역 밖, 창 안에서 가까운 곳 (가까운 거리부터 넓혀가며 무작위 방향)
        tx = ty = None
        for dist in (90, 140, 200, 280, 380, 520, 700):
            cands = []
            for _ in range(24):
                a = random.uniform(0, math.tau)
                d = dist * random.uniform(0.75, 1.15)
                px, py = bx + math.cos(a) * d, by + math.sin(a) * d
                if 30 <= px <= 1890 and 30 <= py <= 1050 and not _inside(px, py, wide):
                    cands.append((px, py))
            if cands:
                tx, ty = random.choice(cands)
                break
        if tx is None:                               # 그래도 없으면 예전처럼 아래쪽
            tx, ty = 960 + random.gauss(0, 120), 1030
    move(int(L + tx * sc), int(T + ty * sc), target_w=200)


# ======================================================================
# 대기 중 미세 움직임: 동작 사이에 손을 마우스에 올려둔 사람처럼 살짝씩
#   - 마지막으로 멈춘 자리(기준점) 반경 약 15px 안에서만, 느리고 짧게
#   - 의도한 동작이 시작되면 즉시 멈추고 양보 / 마우스 버튼이 눌린 동안·일시정지·정지 중엔 안 함
# ======================================================================
IDLE_RADIUS = 15


class _Idle:
    def __init__(self) -> None:
        self._on = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._on.set()
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._run, daemon=True, name="idle-mouse")
            self._thread.start()

    def stop(self) -> None:
        self._on.clear()

    def _run(self) -> None:
        anchor = cursor()
        seen_action = _last_action[0]
        while True:
            time.sleep(random.uniform(0.35, 1.6))      # 사람은 불규칙하게 움직임
            if not self._on.is_set() or gate.paused or gate.stopped:
                continue
            if _last_action[0] != seen_action:          # 새 동작이 있었으면 그 자리가 새 기준점
                seen_action = _last_action[0]
                anchor = cursor()
                continue
            if time.time() - _last_action[0] < 0.3:     # 동작 직후 아주 잠깐은 가만히
                continue
            if _user32.GetAsyncKeyState(0x01) & 0x8000:  # 왼쪽 버튼 누르는 중 (길게 누르기 등)
                continue
            if not _input_lock.acquire(blocking=False):
                continue
            try:
                self._drift(anchor)
            finally:
                _input_lock.release()

    @staticmethod
    def _drift(anchor: tuple[int, int]) -> None:
        sx, sy = cursor()
        if math.hypot(sx - anchor[0], sy - anchor[1]) > IDLE_RADIUS * 3:
            return                                      # 사용자가 직접 마우스를 옮겼으면 건드리지 않음
        tx = anchor[0] + max(-IDLE_RADIUS, min(IDLE_RADIUS, random.gauss(0, IDLE_RADIUS / 2.5)))
        ty = anchor[1] + max(-IDLE_RADIUS, min(IDLE_RADIUS, random.gauss(0, IDLE_RADIUS / 3.5)))
        dur = random.uniform(0.12, 0.4)
        for px, py, wait in _segment(sx, sy, tx, ty, dur, curve=(0.0, 0.3), tremor=0.3):
            if _want_input.is_set() or gate.paused or gate.stopped:
                return                                  # 진짜 동작에 바로 양보
            _user32.SetCursorPos(int(round(px)), int(round(py)))
            time.sleep(wait)


idle = _Idle()


# ======================================================================
# 키보드
# ======================================================================
def press(key: str, delay: float = config.ACTION_DELAY) -> None:
    with held():
        gate.check()
        pdi.keyDown(key)
        try:
            time.sleep(max(0.035, random.gauss(0.085, 0.02)))
        finally:
            pdi.keyUp(key)
    diagnostics.event("input", action="press", key=key)
    time.sleep(delay * _rand(0.8, 1.3) * _rhythm_delay)


def battle_auto() -> None:
    """전투: P(승률 기반 자동 배치) → 랜덤 간격 → Enter(전투 시작)."""
    keys = ("p", "enter")
    for i, k in enumerate(keys):
        press(k, delay=0)
        if i < len(keys) - 1:
            _sleep(*config.BATTLE_KEY_GAP)
    # 호출자가 즉시 전투 준비 화면의 소멸을 확인한다.
    _sleep(0.08, 0.12)
