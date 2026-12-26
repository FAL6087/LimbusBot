"""지도 항법: 새 층 도착 확인 → 전체 경로 계산 → 한 칸씩 전진 → 어긋나면 다시 계산.

상태는 네 가지뿐이다.
  도착 대기   테마팩을 고른 뒤 'N층 탐사 중'이 새 층으로 바뀔 때까지 아무것도 누르지 않는다.
              (12월 24일 실측: 전환 12번 모두 이전 층 지도가 남아 있었고 그때 누른 클릭은 모두 무시됨)
  계획        축소해서 보스까지 가는 길을 한 번에 계산하고, 확대 지도에서도 같은 계획을 따라간다.
  입장 확인   '입장'을 누른 뒤 실제로 전투·이벤트·상점 화면이 떠야 계획을 한 칸 전진시킨다.
              화면이 넘어가는 동안 지도가 잠깐 다시 보여도 계획을 버리지 않는다.
  인접 탐색   계산이 안 될 때만 바로 옆 칸을 연결선 순서로 눌러 본다. 다음 칸에서는 다시 계획을 세운다.
"""
from __future__ import annotations

import logging
import time

import cv2

import config
from bot import codes, controls, diagnostics, mapgraph, ocr, profiles, situation, theme
from bot.screen import Screen, change
from bot.states import State, detect_state
from bot.waits import wait_gone, wait_still

log = logging.getLogger("map")

ARRIVE_LIMIT = 10.0         # 새 층 글자를 이만큼 기다려도 못 읽으면 고른 팩의 층을 믿는다
ARRIVE_BLIND = 4.0          # 층 글자가 아예 안 읽히는 테마: 이만큼 지나고 화면이 멈추면 도착으로 본다
ENTER_HOLD = 4.0            # 입장을 누른 뒤 지도가 보여도 이만큼은 전환 중으로 본다 (실측 최대 2.1초)
MAX_SCANS = 3               # 한 층에서 전체 경로를 계산하는 최대 횟수
FLOOR_CHECK_EVERY = 20.0
FOLLOW_RETRIES = 7          # 다음 칸을 못 찾을 때 0.2초 간격으로 다시 보는 횟수
MAP_CENTER = (960, 540, 600, 300)    # 지도 스크롤할 때 커서를 둘 영역
NODE_CLICK = (28, 24)                # 노드 클릭 범위
NODE_ENTER = (1705, 812, 250, 85)    # 노드 패널 '입장' 버튼
NODE_ENTER_BOX = (1580, 765, 1820, 856)


# ---------------- 화면 확인 ----------------
def enter_button(s: Screen, frame) -> bool:
    """지도 표식이 패널 아래에도 보이므로 '입장' 글자를 따로 확인한다."""
    return any(ocr.squash(line.text).endswith("입장")
               for line in ocr.read(frame, [v * s.scale for v in NODE_ENTER_BOX], upscale=2))


def close_dialog(s: Screen, frame) -> bool:
    """지도 위에 열린 메뉴를 닫는다. 어떤 창인지 불명확하면 누르지 않는다."""
    lines = [(ocr.squash(ln.text), ln.cx / s.scale, ln.cy / s.scale)
             for ln in ocr.read(frame, [v * s.scale for v in (540, 280, 1380, 790)])]
    text = "".join(t for t, _, _ in lines)
    if "던전진행도" in text and "진행현황" in text and "포기" in text:
        targets = [(x, y) for t, x, y in lines if t == "계속" and 910 < x < 1010 and 645 < y < 740]
    elif "평행중" in text and "다음층" in text and profiles.current().max_floor <= 5:
        targets = [(x, y) for t, x, y in lines if t.endswith("취소") and 700 < x < 900 and 640 < y < 770]
    else:
        return False
    if len(targets) != 1:
        return False
    controls.click_at(s.region, *targets[0], 80, 36, delay=0.6)
    return True


def still_on_map(s: Screen, frame) -> bool:
    state = detect_state(s, frame)
    return state == State.MAP or (state == State.UNKNOWN and situation.infer(s, frame) == State.MAP)


def may_be_map(s: Screen, frame) -> bool:
    """층 글자가 어두운 테마에서는 지도인데도 확인이 안 된다 (2026-12-25 20:31 '증오와 절망': 52초 정체).
    다른 화면이라는 증거가 없고 열차가 보이면 지도일 수 있다. 클릭하려면 same_route 로 한 번 더 확인해야 한다."""
    return (detect_state(s, frame) == State.UNKNOWN and situation.infer(s, frame) in (None, State.MAP)
            and find_train(s, mapgraph._bright(frame)) is not None)


def same_route(a, b) -> bool:
    """두 화면에서 계산한 경로의 칸 위치가 같은지. 움직이는 배경에서는 같은 칸도 종류가 unknown/event 로 오가서 보지 않는다."""
    if not (a and b and a.path and len(a.path) == len(b.path)):
        return False
    return all(abs(p.x - q.x) <= 6 and abs(p.y - q.y) <= 6
               for p, q in ((a.nodes[i], b.nodes[j]) for i, j in zip(a.path, b.path)))


def zoom_out(s: Screen, max_rounds: int = 8) -> None:
    """지도 위에서 휠을 내려 최대로 축소 (화면이 더 이상 안 바뀌면 끝)."""
    x, y = controls.to_screen(s.region, *MAP_CENTER[:2])
    controls.hover(x, y, MAP_CENTER[2] * s.scale, MAP_CENTER[3] * s.scale)
    prev = s.grab()
    for _ in range(max_rounds):
        controls.scroll(-3)
        time.sleep(0.35)
        cur = s.grab()
        if change(prev, cur) < 1.5:
            return
        prev = cur


def find_train(s: Screen, fb):
    """(열차, 배율, 칸 중심 보정). 확대·축소 어느 쪽이든. 없으면 None."""
    m = mapgraph.find_train_out(s, fb)
    if m:
        return m, 1.0, mapgraph.TRAIN_TO_NODE_OUT
    m = mapgraph.find_train_in(s, fb)
    if m:
        return m, mapgraph.ZOOM_IN_FACTOR, mapgraph.TRAIN_TO_NODE_IN
    return None


def neighbours(s: Screen, fb, origin, factor) -> list[tuple[float, float, float]]:
    """바로 다음 열의 격자점 세 곳 [(선 밝기, x, y)] — 밝은 순서."""
    x, y = origin
    out = []
    for row in (0, -1, 1):
        p = (x + mapgraph.GRID_X * factor, y + row * mapgraph.GRID_Y * factor)
        # 위쪽 HUD와 겹치는 자리는 실제 연결선이 확인될 때만 쓴다.
        if mapgraph.node_in_bounds(*p, connected=True):
            strength = mapgraph.line_strength(fb, origin, p, s.scale)
            if strength >= mapgraph.LINE_MIN or mapgraph.node_in_bounds(*p):
                out.append((strength, *p))
    return sorted(out, key=lambda v: -v[0])


class Navigator:
    def __init__(self) -> None:
        self.reset()

    # ---------------- 상태 ----------------
    def reset(self) -> None:
        """새 판이나 정체 복구: 이번 층을 처음부터 다시 본다."""
        self.scans = 0
        self.suspect = True             # 메뉴나 늦게 뜬 입장 패널이 있을 수 있음 → 글자로 확인
        self.pending = False            # 입장을 눌렀고 아직 화면이 넘어가지 않음
        self.pending_at = 0.0
        self.floor_seen: int | None = None
        self.floor_checked = 0.0
        self.saved_at = 0.0
        mapgraph.reset_plan()

    def commit(self) -> None:
        """지도 밖 화면이 실제로 떴다 → 입장 성공, 계획을 한 칸 전진."""
        if not self.pending:
            return
        self.pending = False
        self.suspect = False
        p = mapgraph.plan
        planned = bool(p and not p.done)
        diagnostics.event("node", node=mapgraph.last_node_kind, planned=planned)
        if planned:
            p.step += 1

    def _drop(self) -> None:
        mapgraph.reset_plan()
        self.suspect = True

    # ---------------- 한 번의 동작 ----------------
    def step(self, s: Screen) -> None:
        if self.pending:
            if time.monotonic() - self.pending_at < ENTER_HOLD:
                time.sleep(0.12)
                return
            self.pending, self.suspect = False, True
            codes.report("MAP-203", "%.0f초 경과", ENTER_HOLD)
        frame = s.grab()
        if theme.run.arriving is not None and not self._arrived(s, frame):
            return
        if self.suspect:
            if enter_button(s, frame):
                codes.report("MAP-105")
                self.enter(s, by_text=True)
                return
            if close_dialog(s, frame):
                mapgraph.reset_plan()
                return
            self.suspect = False
        self._check_floor(s, frame)

        floor = theme.run.floor - 1 if theme.run.floor else None
        if profiles.current().floor_difficulty(floor) == "hard":
            mapgraph.reset_plan()       # 하드는 다음 열만 보여서 전체 경로를 계산할 수 없다
            self._adjacent(s)
        elif mapgraph.plan is not None and not mapgraph.plan.done:
            self._follow(s, frame)
        elif self.scans < MAX_SCANS:
            self._scan(s, floor)
        else:
            self._adjacent(s)

    # ---------------- 도착 대기 · 층 확인 ----------------
    def _arrived(self, s: Screen, frame) -> bool:
        want, age = theme.run.arriving, time.monotonic() - theme.run.arrived_at
        seen = theme.ocr_floor(frame, theme.MAP_FLOOR_BOX, s.scale, quiet=True)
        if seen != want:
            settled = False
            if seen is None and age >= ARRIVE_BLIND:
                time.sleep(0.25)
                settled = change(frame, s.grab()) < 1.0
            if age < ARRIVE_LIMIT and not settled:
                time.sleep(0.15)
                return False
            codes.report("MAP-201", "%s층을 기다렸지만 화면은 %s층 (%.1f초)", want, seen or "?", age)
        theme.run.arriving = None
        self.reset()
        self.floor_checked = time.monotonic()
        diagnostics.event("arrive", floor=want, waited=round(age, 2), seen=seen)
        log.info("%s층 도착 (팩을 고른 뒤 %.1f초)", want, age)
        wait_still(s, max_wait=1.5)
        return False                    # 다음 바퀴에 새 화면으로 시작

    def _check_floor(self, s: Screen, frame) -> None:
        """판 중간에 켰거나 기록이 틀렸을 때만 고친다. 한 번 잘못 읽은 값으로는 바꾸지 않는다."""
        known = theme.run.floor
        now = time.monotonic()
        if known is not None and now - self.floor_checked < FLOOR_CHECK_EVERY:
            return
        self.floor_checked = now
        seen = theme.ocr_floor(frame, theme.MAP_FLOOR_BOX, s.scale, quiet=True)
        if seen is None or (known is not None and seen == known - 1):
            self.floor_seen = None
            return
        if known is not None and self.floor_seen != seen:
            self.floor_seen = seen      # 20초 뒤 다른 화면에서 한 번 더 같은 값이 나와야 고친다
            return
        self.floor_seen = None
        codes.report("MAP-104", "%s층 → %d층", known - 1 if known else "?", seen)
        theme.run.floor = seen + 1
        self.scans = 0
        mapgraph.reset_plan()

    # ---------------- 계획 ----------------
    def _follow(self, s: Screen, frame) -> None:
        p = mapgraph.plan
        spot = mapgraph.predict_next(s, frame)
        if spot is not None:
            # 전투에서 막 돌아왔으면 열차가 아직 움직이는 중일 수 있다.
            time.sleep(0.12)
            again = mapgraph.predict_next(s, s.grab())
            if again is None or abs(again[0] - spot[0]) > 6 or abs(again[1] - spot[1]) > 6:
                spot = None
        if spot is None:
            frame = wait_still(s, max_wait=1.5)
            if not still_on_map(s, frame):
                return                  # 넘어가는 중이었다. 계획은 그대로 둔다.
            spot = mapgraph.predict_next(s, frame)
            # 지도가 막 떠오르는 중이면 멈춘 것처럼 보여도 열차가 아직 안 보일 수 있다 (2026-12-26 3판에 3번).
            # 늦게 보인 자리는 움직이는 중일 수 있으므로 두 번 이어서 같을 때만 누른다.
            seen = None
            for _ in range(FOLLOW_RETRIES if spot is None else 0):
                time.sleep(0.2)
                frame = s.grab()
                if not still_on_map(s, frame):
                    return
                last, seen = seen, mapgraph.predict_next(s, frame)
                if last and seen and abs(seen[0] - last[0]) <= 6 and abs(seen[1] - last[1]) <= 6:
                    spot = seen
                    break
        if spot is not None:
            log.info("계획 %d/%d번째 칸 (%s)", p.step + 1, len(p.offsets), p.kinds[p.step])
            if self._click(s, *spot):
                return
            # 획득 창이 닫힌 직후처럼 지도가 천천히 움직이기 시작할 때 계산했으면, 멈춘 뒤의 자리는 다르다
            # (2026-12-26 15:35 4층: 세로로 약 640 차이). 자리가 달라졌을 때만 새 자리를 한 번 더 누른다.
            frame = wait_still(s, max_wait=1.5)
            if not still_on_map(s, frame):
                return
            moved = mapgraph.predict_next(s, frame)
            if moved and (abs(moved[0] - spot[0]) > 6 or abs(moved[1] - spot[1]) > 6):
                log.info("지도가 움직여 칸 자리가 바뀜 → 다시 누름")
                if self._click(s, *moved):
                    return
            codes.report("MAP-202", "%d/%d번째 칸", p.step + 1, len(p.offsets))
        else:
            codes.report("MAP-202", "%d/%d번째 칸의 위치를 화면에서 정할 수 없음 (%s)", p.step + 1, len(p.offsets),
                         mapgraph.explain_next(s, frame))
        self._drop()

    def _scan(self, s: Screen, floor: int | None) -> None:
        self.scans += 1
        frame = wait_still(s, max_wait=1.2)
        if not still_on_map(s, frame) and not may_be_map(s, frame):
            self.scans -= 1
            return
        graph = None
        for attempt in range(3):
            zoom_out(s)
            frame = wait_still(s, max_wait=1.2)
            sure = still_on_map(s, frame)
            if not sure and not may_be_map(s, frame):
                self.scans -= 1             # 계산하지 못했으므로 횟수에 넣지 않는다
                return
            graph = mapgraph.analyze(s, frame)
            if graph and graph.path and not sure:
                time.sleep(0.3)
                frame = s.grab()
                again = mapgraph.analyze(s, frame) if still_on_map(s, frame) or may_be_map(s, frame) else None
                if not same_route(graph, again):
                    graph = None
                    continue
                log.info("층 글자를 못 읽었지만 같은 경로가 두 번 나와 지도로 봄")
            if graph and graph.path:
                break
            if graph is None and mapgraph.find_train_in(s, mapgraph._bright(frame)):
                codes.report("MAP-102", "%d번째", attempt + 1)
            time.sleep(0.5)
        if not (graph and graph.path) and not sure:
            self.scans -= 1                 # 지도인지 확실하지 않고 경로도 매번 다름 → 넘어가는 중일 수 있어 누르지 않는다
            return
        if not (graph and graph.path):
            codes.report("MAP-204", "열차 %s", "보임" if graph else "안 보임")
            self._save(s, "map_fail")
            self._adjacent(s)
            return
        if graph.inferred:
            codes.report("MAP-101", "%d칸", graph.inferred)
        diagnostics.event("plan", floor=floor, nodes=len(graph.nodes) - 1, inferred=graph.inferred,
                          events=graph.events_on_path, complete=graph.complete, scan=self.scans,
                          path=[graph.nodes[i].kind for i in graph.path])
        log.info("전체 경로 (%d번째 계산)\n%s", self.scans, mapgraph.describe(graph))
        mapgraph.plan = mapgraph.make_plan(graph)
        first = graph.nodes[graph.path[0]]
        if not self._click(s, first.x, first.y, 1.0):
            codes.report("MAP-202", "첫 칸 (%.0f, %.0f)", first.x, first.y)
            self._drop()

    # ---------------- 인접 탐색 ----------------
    def _adjacent(self, s: Screen) -> None:
        frame = wait_still(s, max_wait=1.2)
        if not still_on_map(s, frame) and not may_be_map(s, frame):
            return
        fb = mapgraph._bright(frame)
        seen = find_train(s, fb)
        if seen is None:
            if not close_dialog(s, frame):
                self._lost(s, "열차가 보이지 않음")
            return
        train, factor, offset = seen
        origin = (train[0] + offset[0], train[1] + offset[1])
        ranked = neighbours(s, fb, origin, factor)
        linked = [(x, y) for strength, x, y in ranked if strength >= mapgraph.LINE_MIN]
        points = linked or [(x, y) for _, x, y in ranked]
        event = mapgraph.find_next_zoomed_in_event(s, frame) if factor > 1 else None
        if event and linked:            # 연결된 칸 가운데 '?'가 있으면 먼저
            points.sort(key=lambda p: abs(p[0] - event[0]) + abs(p[1] - event[1]) > 60)
        diagnostics.event("map_probe", train=[round(v) for v in train[:2]], zoom=factor,
                          connected=len(linked), candidates=[[round(x), round(y)] for x, y in points])
        for x, y in points:
            if self._click(s, x, y, factor):
                codes.report("MAP-103", "(%.0f, %.0f)", x, y)
                return
            after = mapgraph._bright(s.grab())
            now = find_train(s, after)
            if now is None or now[1] != factor or abs(now[0][0] - train[0]) > 15 or abs(now[0][1] - train[1]) > 15:
                self.suspect = True     # 지도가 움직였다. 이전 좌표는 더 쓰지 않는다.
                return
        self._lost(s, f"후보 {len(points)}곳을 눌러도 입장 창이 뜨지 않음")

    def _lost(self, s: Screen, why: str) -> None:
        codes.report("MAP-205", "%s", why)
        self.suspect = True
        self._save(s, "map_fail")
        time.sleep(0.4)

    # ---------------- 클릭 · 입장 ----------------
    def _click(self, s: Screen, x: float, y: float, factor: float) -> bool:
        """칸을 누르고 반응이 있으면 True. 입장 창이 안 뜬 이유가 화면 전환이어도 True (다음 바퀴가 판단)."""
        before = s.grab()
        y = max(y, mapgraph.TOP_CLICK)
        controls.click_at(s.region, x, y, *NODE_CLICK, delay=0.1)
        where = controls.cursor()
        if s.wait_for("map/node_enter", timeout=1.8):
            return True
        after = s.grab()
        state = detect_state(s, after)
        if state == State.UNKNOWN:
            state = situation.infer(s, after) or state
        if state != State.MAP:
            self.suspect = True
            return True
        if enter_button(s, after):
            self.suspect = True         # 다음 바퀴에 글자 위치로 입장
            return True
        self._save_miss(s, before, after, x, y, where)
        return False

    def enter(self, s: Screen, *, by_text: bool = False) -> None:
        """노드 패널 '입장'. 계획 전진은 화면이 실제로 넘어간 뒤 commit()에서 한다."""
        p = mapgraph.plan
        kind = p.kinds[p.step] if p and not p.done else None
        if kind in (None, "unknown") and profiles.current().uses_hole:
            # 하드에서는 전체 경로가 없어 입장 패널로 보스 여부를 확인한다.
            lines = ocr.read(s.grab(), [v * s.scale for v in (1250, 150, 1900, 750)])
            if any(ocr.squash(ln.text) in ("보스", "보스전", "보스전투", "보스전투노드") for ln in lines):
                kind = "boss"
        controls.click_at(s.region, *NODE_ENTER, delay=0.05)
        if by_text:
            time.sleep(0.45)
            if enter_button(s, s.grab()):
                return
        if wait_gone(s, State.NODE_PANEL, timeout=3.0):
            mapgraph.last_node_kind = kind
            self.pending, self.pending_at = True, time.monotonic()

    # ---------------- 기록 ----------------
    def _save(self, s: Screen, tag: str) -> None:
        if time.monotonic() - self.saved_at > 5.0:      # 실패 화면 저장은 5초에 한 장만
            self.saved_at = time.monotonic()
            s.save_debug(tag)

    def _save_miss(self, s: Screen, before, after, x, y, where) -> None:
        """노란 상자 = 노린 범위, 빨간 점 = 실제 커서."""
        sc = s.scale
        cx, cy = where[0] - s.region["left"], where[1] - s.region["top"]
        log.info("칸 클릭 무반응: 목표 (%.0f, %.0f), 실제 커서 (%.0f, %.0f)", x, y, cx / sc, cy / sc)
        if not config.DEBUG:
            return
        w, h = NODE_CLICK
        for tag, image in (("before", before), ("after", after)):
            image = image.copy()
            cv2.rectangle(image, (int((x - w / 2) * sc), int((y - h / 2) * sc)),
                          (int((x + w / 2) * sc), int((y + h / 2) * sc)), (0, 255, 255), 2)
            cv2.circle(image, (int(cx), int(cy)), 7, (0, 0, 255), -1)
            diagnostics.evidence(f"mapclick_{tag}", image)


nav = Navigator()
