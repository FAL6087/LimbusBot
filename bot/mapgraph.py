"""층 지도 분석: 축소된 지도를 격자로 보고 연결선을 따라가 '?'가 가장 많은 길을 계산한다.

  1) 열차를 찾는다. 열차가 격자의 원점이다.
  2) 오른쪽 열의 위·가운데·아래 격자점까지 선이 밝게 이어졌는지 재며 끝까지 따라간다.
  3) 닿은 격자점의 그림으로 '?'·전투·상점·보스를 구분한다. 그림을 몰라도 칸으로는 인정한다.
  4) 보스까지 가는 길 중 '?'가 가장 많은 길을 동적 계획법으로 고른다.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field

import cv2
import numpy as np

from bot.imgio import clamp_box
from bot.screen import Screen

log = logging.getLogger("mapgraph")

# 축소된 지도용 노드 템플릿 → 종류
# 같은 종류도 템플릿 2벌: 선명한 것(실제 1920 화면에서 자름) + _old(절반 해상도 화면에서 잘라 흐릿함).
# 지도에 원근감·배경 선이 있어서 칸마다 모양이 조금씩 달라, 한 벌만으로는 0.6대로 떨어지는 칸이 있음.
NODE_TEMPLATES = {
    "mapz/q_bright": "event",
    "mapz/q_bright_old": "event",
    "mapz/q_dark": "event",
    "mapz/q_dark_old": "event",
    "mapz/q_bright_2f": "event",           # 2층 '사랑할 수 없는' 지도 (배경이 달라 기존 그림 0.6대)
    "mapz/q_dark_2f": "event",
    "mapz/shop_2f": "shop",
    "mapz/boss_2f": "boss",                # 보상 아이콘이 위에 겹친 보스 칸
    "mapz/battle_bright": "battle",
    "mapz/battle_bright_old": "battle",
    "mapz/battle_bright_line": "battle",   # 열차에서 나온 밝은 선이 가운데를 지나가는 칸
    "mapz/battle_dark": "battle",
    "mapz/battle_dark_old": "battle",
    "mapz/shop": "shop",
    "mapz/shop_old": "shop",
    "mapz/boss": "boss",
    "mapz/boss_old": "boss",
    # 2층 헬스치킨(빨간 지도)에서 자른 것
    "mapz/battle_glow": "battle",          # 마우스가 올라가 주황색으로 빛나는 칸
    "mapz/elite_dark": "elite",            # 금색 점선 테두리 특수 전투
    "mapz/abno_dark": "abno",              # 괴물 얼굴 전투
}
# 지도 색이 테마팩마다 다름 (1층 카지노 푸어 = 하늘색, 2층 헬스치킨 = 빨간색)
# → 색을 버리고 '밝기'(BGR 중 가장 큰 값)만으로 비교. 템플릿 하나로 모든 색 지도에 맞음.
# 실측(밝기 기준): 하늘색 지도 맞는 칸 0.84~1.00 / 빨간 지도 0.74~0.92 / 가짜(배경) 최대 0.63
NODE_THRESHOLD = 0.7
TRAIN_THRESHOLD = 0.7
GRID_X, GRID_Y = 191.5, 160.0        # 칸 격자 간격 (축소 지도, 1920 기준. 연결 426개 실측 가로 189~193, 세로 0·±160)
SNAP = 20              # 그림으로 찾은 칸이 격자점에서 이만큼 안에 있어야 같은 칸
LINE_MIN = 15.0        # 연결선 판정: 선 밝기 - 주변 밝기 (실측 464쌍: 연결 15 이상 411개 / 미연결 5 이하 53개 / 그 사이 0개)
GUESS_MIN, GUESS_LEAD = 0.55, 0.12   # 연결선으로 찾은 칸의 종류를 추정할 최소 점수와 2위와의 차이
NODE_RADIUS = 34       # 선 밝기를 잴 때 노드 그림 부분은 제외


@dataclass
class Node:
    x: float            # 1920x1080 기준 좌표
    y: float
    kind: str           # event / battle / shop / boss / train
    score: float = 1.0
    next: list[int] = field(default_factory=list)   # 연결된 다음 열 노드 번호


@dataclass
class MapGraph:
    nodes: list[Node]
    columns: list[list[int]]        # columns[0] = [열차]
    path: list[int]                 # 열차 다음부터 보스까지 추천 경로 (노드 번호)
    events_on_path: int
    inferred: int = 0               # 그림 없이 연결선으로만 찾은 칸 수
    complete: bool = False          # 경로가 보스까지 이어졌는지


# ---------------- 1) 노드 ----------------
def _bright(img: np.ndarray) -> np.ndarray:
    from bot.screen import bright          # OpenCV 버전 (numpy max보다 약 30배 빠름)
    return bright(img) if img.dtype == np.uint8 else (img.max(axis=2) if img.ndim == 3 else img)


_bt_cache: dict[str, np.ndarray] = {}


def _bright_template(s: Screen, name: str) -> np.ndarray:
    key = f"{name}@{s.scale:.3f}"
    t = _bt_cache.get(key)
    if t is None:
        t = _bt_cache[key] = _bright(s._template(name))
    return t


def _bright_match(s: Screen, name: str, fb: np.ndarray) -> tuple[np.ndarray, int, int]:
    """밝기 영상끼리 매칭 → (결과, 템플릿 높이, 너비). fb = _bright(frame)."""
    t = _bright_template(s, name)
    return cv2.matchTemplate(fb, t, cv2.TM_CCOEFF_NORMED), t.shape[0], t.shape[1]


def find_bright(s: Screen, name: str, fb: np.ndarray, threshold: float) -> tuple[float, float, float] | None:
    """가장 잘 맞는 한 곳 → (x, y, 점수) 1920 기준. 없으면 None."""
    if not s.has_template(name):
        return None
    res, h, w = _bright_match(s, name, fb)
    _, score, _, (x, y) = cv2.minMaxLoc(res)
    if score < threshold:
        return None
    return (x + w / 2) / s.scale, (y + h / 2) / s.scale, float(score)


HALF_PRE = 0.6       # 절반 크기에서 후보로 볼 점수 (진짜 칸 0.76↑ / 가짜 최대 0.67)
_half_cache: dict = {"id": None, "img": None, "ref": None}


def clear_caches() -> None:
    _bt_cache.clear()
    _half_cache.update(id=None, img=None, ref=None)


def _half(img: np.ndarray) -> np.ndarray:
    if _half_cache["id"] != id(img) or _half_cache["ref"] is not img:
        _half_cache.update(id=id(img), ref=img,
                           img=cv2.resize(img, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA))
    return _half_cache["img"]


def find_all_bright(s: Screen, name: str, fb: np.ndarray, threshold: float) -> list[tuple[float, float, float]]:
    """빠른 2단계: ① 절반 크기 전체에서 후보 (약 4배 빠름) → ② 후보 자리만 원래 크기로 다시 재서 확정.
    절반 크기 점수만 쓰면 가짜 칸 점수도 올라가서 구분이 애매해지므로 확정은 원래 크기로."""
    t = _bright_template(s, name)
    h, w = t.shape
    th = cv2.resize(t, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    res = cv2.matchTemplate(_half(fb), th, cv2.TM_CCOEFF_NORMED)
    ys, xs = np.where(res >= HALF_PRE)
    if len(xs) == 0:
        return []
    boxes = [[int(x), int(y), th.shape[1], th.shape[0]] for x, y in zip(xs, ys)]
    idx = cv2.dnn.NMSBoxes(boxes, [float(res[y, x]) for x, y in zip(xs, ys)], HALF_PRE, 0.3)
    out = []
    H, W = fb.shape
    pad = 6
    for i in np.array(idx).flatten():
        x0, y0 = boxes[i][0] * 2 - pad, boxes[i][1] * 2 - pad
        x0, y0 = max(0, x0), max(0, y0)
        roi = fb[y0:min(H, y0 + h + 2 * pad), x0:min(W, x0 + w + 2 * pad)]
        if roi.shape[0] < h or roi.shape[1] < w:
            continue
        r = cv2.matchTemplate(roi, t, cv2.TM_CCOEFF_NORMED)
        _, sc, _, (dx, dy) = cv2.minMaxLoc(r)
        if sc >= threshold:
            out.append(((x0 + dx + w / 2) / s.scale, (y0 + dy + h / 2) / s.scale, float(sc)))
    return out


def detect_nodes(s: Screen, frame) -> tuple[Node | None, list[Node]]:
    fb = _bright(frame)
    found: list[Node] = []
    for name, kind in NODE_TEMPLATES.items():
        if not s.has_template(name):
            continue
        for x, y, sc in find_all_bright(s, name, fb, NODE_THRESHOLD):
            found.append(Node(x, y, kind, sc))
    # 같은 자리에서 여러 템플릿이 잡히면 점수 높은 것만
    found.sort(key=lambda n: -n.score)
    nodes: list[Node] = []
    for n in found:
        if all(math.hypot(n.x - k.x, n.y - k.y) > 40 for k in nodes):
            nodes.append(n)
    tm = find_train_out(s, fb)
    train = Node(tm[0], tm[1], "train", tm[2]) if tm else None
    return train, nodes


# 열차가 보상 아이콘(상자·코스트)이 있는 칸 위에 서 있으면 아이콘이 열차 윗부분을 가려 전체 그림 점수가 0.49로 떨어짐
# → 가려지지 않는 아랫부분(앞쪽 철망·바퀴) 그림으로 한 번 더 찾음. 실측: 진짜 열차 0.60~1.00 / 다른 화면 최대 0.36
TRAIN_LOW_THRESHOLD = 0.55
TRAIN_LOW_OFFSET = (0, 6.5)          # 열차 그림 중심 → 아랫부분 그림 중심
TRAIN_FACE_THRESHOLD = 0.57
TRAIN_FACE_OFFSET = (0, -20.5)       # 열차 그림 중심 → 앞면(얼굴) 그림 중심


def find_train_out(s: Screen, fb: np.ndarray) -> tuple[float, float, float] | None:
    """축소 지도에서 열차 (x, y, 점수) — 1920 기준, 전체 그림 기준 중심."""
    m = find_bright(s, "mapz/train", fb, TRAIN_THRESHOLD)
    if m:
        return m
    # 열차 앞면(노란 원형 얼굴)만: 칸 위 보상 아이콘·주황 고리·테마팩마다 다른 칸 그림에도 안 가려짐
    # 실측: 진짜 열차 0.61~1.00 / 열차 없는 화면 최대 0.50
    m = find_bright(s, "mapz/train_face", fb, TRAIN_FACE_THRESHOLD)
    if m:
        return m[0] - TRAIN_FACE_OFFSET[0], m[1] - TRAIN_FACE_OFFSET[1], m[2]
    m = find_bright(s, "mapz/train_low", fb, TRAIN_LOW_THRESHOLD)
    if m:
        return m[0] - TRAIN_LOW_OFFSET[0], m[1] - TRAIN_LOW_OFFSET[1], m[2]
    return None


# ---------------- 3) 연결선 ----------------
def line_strength(img: np.ndarray, p, q, scale: float = 1.0) -> float:
    """p→q 직선 근처(±10px)에서 가장 밝은 줄의 밝기 - 주변 밝기."""
    p = np.array(p, float) * scale
    q = np.array(q, float) * scale
    d = q - p
    length = float(np.linalg.norm(d))
    r = NODE_RADIUS * scale
    if length < 2 * r + 10:
        return 0.0
    u = d / length
    n = np.array([-u[1], u[0]])
    ts = np.linspace(r, length - r, 60)
    h, w = img.shape[:2]
    gray = _bright(img)          # 지도 색과 무관하게 선 밝기 (analyze는 미리 한 번만 계산해서 2차원으로 넘김)

    def med(off):
        pts = p + np.outer(ts, u) + n * off * scale
        xs = np.clip(pts[:, 0].astype(int), 0, w - 1)
        ys = np.clip(pts[:, 1].astype(int), 0, h - 1)
        return float(np.median(gray[ys, xs]))

    meds = {o: med(o) for o in range(-20, 21, 2)}
    peak = max(range(-10, 11, 2), key=lambda o: meds[o])
    base = float(np.median([v for o, v in meds.items() if abs(o - peak) >= 10]))
    return meds[peak] - base


# ---------------- 2~4) 격자 추적 + 경로 ----------------
def guess_kind(s: Screen, fb: np.ndarray, x: float, y: float) -> str:
    """연결선으로만 찾은 칸의 종류. 한 그림이 뚜렷하게 앞설 때만 인정하고 아니면 unknown."""
    best: dict[str, float] = {}
    for name, kind in NODE_TEMPLATES.items():
        if not s.has_template(name):
            continue
        t = _bright_template(s, name)
        h, w = t.shape
        cx, cy, pad = x * s.scale, y * s.scale, 10 * s.scale
        bounds = clamp_box(fb, (cx - w / 2 - pad, cy - h / 2 - pad, cx + w / 2 + pad, cy + h / 2 + pad))
        if not bounds:
            continue
        x1, y1, x2, y2 = bounds
        if y2 - y1 < h or x2 - x1 < w:
            continue
        score = float(cv2.matchTemplate(fb[y1:y2, x1:x2], t, cv2.TM_CCOEFF_NORMED).max())
        best[kind] = max(best.get(kind, 0.0), score)
    order = sorted(best.items(), key=lambda v: -v[1])
    if order and order[0][1] >= GUESS_MIN and (len(order) < 2 or order[0][1] - order[1][1] >= GUESS_LEAD):
        return order[0][0]
    return "unknown"


def route_gains() -> dict[str, int]:
    from bot import profiles
    if profiles.current().uses_hole:
        return {"event": 100, "battle": 10, "shop": 0, "boss": 0, "abno": -30, "elite": -200, "unknown": 0}
    # '?' 개수가 항상 먼저다. 개수가 같을 때만 전투가 적고 쉬운 길을 고른다.
    return {"event": 1000, "shop": 0, "boss": 0, "battle": -10, "unknown": -10, "abno": -15, "elite": -20}


def analyze(s: Screen, frame) -> MapGraph | None:
    """열차에서 연결선만 따라가며 지도를 복원한다.

    칸은 가로 191.5px, 세로 160px 격자에만 놓인다 (저장 화면 70장, 칸 362개 중 벗어난 칸 0개).
    그래서 처음 보는 테마팩이라 칸 그림을 몰라도 선이 이어진 격자점이면 칸으로 인정한다.
    그림은 칸의 종류('?'·전투·상점)를 알아내는 데만 쓴다.
    """
    train, found = detect_nodes(s, frame)
    if train is None:
        return None
    fb = _bright(frame)
    img = fb.astype(np.float32)
    ox, oy = train.x + TRAIN_TO_NODE_OUT[0], train.y + TRAIN_TO_NODE_OUT[1]
    cells: dict[tuple[int, int], Node] = {}
    for n in found:
        col, row = round((n.x - ox) / GRID_X), round((n.y - oy) / GRID_Y)
        if col >= 1 and abs(n.x - ox - col * GRID_X) <= SNAP and abs(n.y - oy - row * GRID_Y) <= SNAP:
            cells.setdefault((col, row), n)

    nodes, columns, index = [train], [[0]], {(0, 0): 0}
    inferred = 0
    while True:
        layer: dict[tuple[int, int], int] = {}
        for i in columns[-1]:
            if nodes[i].kind == "boss":
                continue
            col, row = next(cell for cell, k in index.items() if k == i)
            here = (ox + col * GRID_X, oy + row * GRID_Y)
            for step in (-1, 0, 1):
                cell = (col + 1, row + step)
                x, y = ox + cell[0] * GRID_X, oy + cell[1] * GRID_Y
                if not (90 <= y <= 910 and x <= 1860) or line_strength(img, here, (x, y), s.scale) < LINE_MIN:
                    continue
                if cell not in layer:
                    node = cells.get(cell)
                    if node is None:
                        node = Node(x, y, guess_kind(s, fb, x, y), 0.0)
                        inferred += 1
                    nodes.append(node)
                    layer[cell] = index[cell] = len(nodes) - 1
                nodes[i].next.append(layer[cell])
        if not layer:
            break
        columns.append(list(layer.values()))
    if len(columns) < 2:
        return MapGraph(nodes, columns, [], 0)

    # 보스가 보이면 보스까지, 아니면 보이는 마지막 열까지 이어지는 길만 인정한다. 막다른 가짜 칸은 여기서 빠진다.
    goals = {i for i, n in enumerate(nodes) if n.kind == "boss"} or set(columns[-1])
    gains = route_gains()
    best: dict[int, int] = {}
    follow: dict[int, int | None] = {}
    for column in reversed(columns):
        for i in column:
            gain = gains.get(nodes[i].kind, 0)
            options = [(best[j], j) for j in nodes[i].next if j in best]
            if i in goals:
                best[i], follow[i] = gain, None
            elif options:
                value, j = max(options, key=lambda v: (v[0], -nodes[v[1]].y))
                best[i], follow[i] = gain + value, j
    path, i = [], follow.get(0)
    while i is not None:
        path.append(i)
        i = follow.get(i)
    return MapGraph(nodes, columns, path, sum(nodes[i].kind == "event" for i in path), inferred,
                    any(nodes[i].kind == "boss" for i in path))


# ---------------- 경로 기억 (층마다 한 번만 축소·계산) ----------------
# 축소 지도에서 계산한 경로를 '앞 칸 → 다음 칸' 상대 위치로 기억해 두고,
# 다음부터는 확대된 기본 지도에서도 열차 위치 + (상대 위치 × 배율)로 다음 칸을 바로 찾음.
ZOOM_IN_FACTOR = 2.0                 # 기본 지도는 최대 축소 지도의 약 2배 크기 (실측 1.97~2.03)
TRAIN_TO_NODE_IN = (0, 38)           # 기본 지도: 열차 그림 중심 → 노드(육각형) 중심
TRAIN_TO_NODE_OUT = (-1, 3)          # 축소 지도: 열차 그림 중심 → 노드 중심


@dataclass
class Plan:
    offsets: list[tuple[float, float]]   # 축소 지도 기준, 이전 칸 → 다음 칸 상대 위치
    kinds: list[str]
    step: int = 0                        # 다음에 갈 칸 번호

    @property
    def done(self) -> bool:
        return self.step >= len(self.offsets)


plan: Plan | None = None
last_node_kind: str | None = None


def reset_plan() -> None:
    global plan
    plan = None


def make_plan(g: MapGraph) -> Plan:
    pts = [g.nodes[0]] + [g.nodes[i] for i in g.path]
    tx, ty = TRAIN_TO_NODE_OUT
    prev = (pts[0].x + tx, pts[0].y + ty)
    offsets = []
    for n in pts[1:]:
        offsets.append((n.x - prev[0], n.y - prev[1]))
        prev = (n.x, n.y)
    return Plan(offsets, [n.kind for n in pts[1:]])


def find_train_in(s: Screen, fb: np.ndarray) -> tuple[float, float, float] | None:
    """확대 지도. 몸체가 가려졌을 때만 같은 위치의 앞면을 추가로 검증한다."""
    match = find_bright(s, "map/train", fb, 0.64)
    if not match or match[2] >= 0.75:
        return match
    if not s.has_template("mapz/train_face"):
        return None
    x, y, _ = match
    sc = s.scale
    face = cv2.resize(_bright(s._template("mapz/train_face")), None,
                      fx=ZOOM_IN_FACTOR, fy=ZOOM_IN_FACTOR)
    h, w = face.shape
    # 저장 화면에서 앞면 중심은 확대 열차 중심보다 8~9px 위에 있다.
    cx, cy = round(x * sc), round((y - 8.5) * sc)
    pad = max(2, round(6 * sc))
    roi = fb[max(0, cy-h//2-pad):cy+h//2+pad+1, max(0, cx-w//2-pad):cx+w//2+pad+1]
    if roi.shape[0] < h or roi.shape[1] < w:
        return None
    score = cv2.minMaxLoc(cv2.matchTemplate(roi, face, cv2.TM_CCOEFF_NORMED))[1]
    return match if score >= 0.65 else None


def node_in_bounds(x: float, y: float, *, connected=False) -> bool:
    # 가장자리 UI와 겹치는 좌표는 실제 선이 확인된 경우에만 허용.
    return 60 <= x <= 1800 and (TOP_CONNECTED if connected else 140) <= y <= 880


TOP_CONNECTED = 85          # 한 줄 위 칸은 확대 지도에서 약 108. 간격이 몇 픽셀 어긋나게 재어질 수 있어 여유를 둔다
TOP_CLICK = 105             # 그보다 위로 계산돼도 이보다 위는 누르지 않는다 (위쪽 자원 표시)


def next_position(s: Screen, fb) -> tuple[tuple[float, float], float, float, float] | None:
    """(열차가 있는 칸, 다음 칸 x, y, 배율). 누를 수 있는 자리인지는 보지 않는다. 열차가 안 보이면 None."""
    if plan is None or plan.done:
        return None
    dx, dy = plan.offsets[plan.step]
    m = find_train_in(s, fb)
    if m:
        f, (ox, oy) = ZOOM_IN_FACTOR, TRAIN_TO_NODE_IN
    else:
        m = find_train_out(s, fb)
        if not m:
            return None
        f, (ox, oy) = 1.0, TRAIN_TO_NODE_OUT
    origin = (m[0] + ox, m[1] + oy)
    return origin, origin[0] + dx * f, origin[1] + dy * f, f


def predict_next(s: Screen, frame) -> tuple[float, float, float] | None:
    """기억한 경로의 다음 칸이 지금 화면 어디에 있는지 (x, y, 배율) — 1920 기준."""
    fb = _bright(frame)
    found = next_position(s, fb)
    if found is None:
        return None
    origin, x, y, f = found
    if not node_in_bounds(x, y):
        if not node_in_bounds(x, y, connected=True) or line_strength(fb, origin, (x, y), s.scale) < LINE_MIN:
            return None
    return x, y, f


def explain_next(s: Screen, frame) -> str:
    """다음 칸을 정하지 못한 이유를 로그에 남길 때 쓰는 값."""
    if plan is None or plan.done:
        return "계획 없음"
    gap = "간격 (%.0f, %.0f)" % plan.offsets[plan.step]
    fb = _bright(frame)
    found = next_position(s, fb)
    if found is None:
        return f"열차 안 보임, {gap}"
    origin, x, y, _ = found
    return f"{gap}, 계산한 자리 ({x:.0f}, {y:.0f}), 연결선 {line_strength(fb, origin, (x, y), s.scale):.0f}"


def find_next_zoomed_in_event(s: Screen, frame) -> tuple[float, float] | None:
    """확대 지도에서 열차 바로 다음 열의 '?' 이벤트 노드를 직접 찾음 (1920 기준)."""
    fb = _bright(frame)
    m = find_train_in(s, fb)
    if not m:
        return None
    sc = s.scale
    nx = m[0] + TRAIN_TO_NODE_IN[0] + GRID_X * ZOOM_IN_FACTOR
    bounds = clamp_box(fb, ((nx - 120) * sc, 140 * sc, (nx + 120) * sc, 880 * sc))
    if not bounds:
        return None
    x1, y1, x2, y2 = bounds
    roi = fb[y1:y2, x1:x2]
    best_sc, best_pt = 0.68, None
    for name in ("mapz/q_bright", "mapz/q_bright_2f"):
        if not s.has_template(name):
            continue
        t_zoom = cv2.resize(_bright(s._template(name)), None, fx=ZOOM_IN_FACTOR, fy=ZOOM_IN_FACTOR,
                            interpolation=cv2.INTER_CUBIC)
        th, tw = t_zoom.shape[:2]
        if roi.shape[0] < th or roi.shape[1] < tw:
            continue
        res = cv2.matchTemplate(roi, t_zoom, cv2.TM_CCOEFF_NORMED)
        _, score, _, (dx, dy) = cv2.minMaxLoc(res)
        if score >= best_sc:
            best_sc = float(score)
            best_pt = ((x1 + dx + tw / 2) / sc, (y1 + dy + th / 2) / sc)
    return best_pt


def describe(g: MapGraph) -> str:
    names = []
    for ci, col in enumerate(g.columns):
        for k, i in enumerate(sorted(col, key=lambda i: g.nodes[i].y)):
            names.append((i, "T" if ci == 0 else f"{chr(64 + ci)}{k + 1}"))
    label = dict(names)
    kinds = {"event": "?", "battle": "전투", "shop": "상점", "boss": "보스",
             "train": "열차", "abno": "환상체", "elite": "정예", "unknown": "미상"}
    lines = []
    for ci, col in enumerate(g.columns):
        cells = [f"{label[i]}({kinds.get(g.nodes[i].kind, g.nodes[i].kind)})→"
                 f"{','.join(label[j] for j in g.nodes[i].next) or '-'}"
                 for i in sorted(col, key=lambda i: g.nodes[i].y)]
        lines.append(f"  열{ci}: " + "  ".join(cells))
    lines.append("  추천 경로: T → " + " → ".join(label[i] for i in g.path)
                 + f"   ('?' {g.events_on_path}개)")
    return "\n".join(lines)
