"""가상 지도에서 지도 항법을 끝까지 돌려 본다. 게임, 화면 캡처, 마우스를 쓰지 않는다.

    python -m tools.simulate_navigation [층 수]

가상 게임은 저장 로그에서 잰 현상을 흉내 낸다.
  - 팩을 고른 뒤 2.6~5.4초 동안 이전 층 지도가 남고, 그동안의 클릭과 휠은 무시된다.
  - '입장' 직후 지도가 0~2.1초 다시 보인 뒤에야 전투·이벤트·상점으로 넘어간다.
  - 테마에 따라 칸 그림을 일부 또는 전부 알아보지 못한다.
  - 칸을 마치고 돌아오면 지도는 다시 확대돼 있다.
"""
from __future__ import annotations

from collections import Counter
import logging
import os
import random
import sys
from contextlib import ExitStack
from unittest.mock import Mock, patch

os.environ["LIMBUS_OFFLINE"] = "1"
import numpy as np

STEP_X, STEP_Y = 191.5, 160.0
KIND_STATE = {"event": "EVENT", "battle": "BATTLE_RUNNING", "elite": "BATTLE_RUNNING", "abno": "BATTLE_RUNNING",
              "shop": "SHOP", "boss": "BATTLE_RUNNING"}
KIND_TIME = {"event": 21, "battle": 77, "elite": 95, "abno": 95, "shop": 49, "boss": 120}    # 로그 중앙값


class World:
    def __init__(self, seed: int, blind: float) -> None:
        self.rng = random.Random(seed)
        self.now = 1000.0
        self.blind = blind                      # 칸 그림을 못 알아볼 확률
        self.floor = 1
        self.stats = Counter()
        self.shots: dict[int, tuple] = {}
        self.keep: list = []
        self.build()

    # ---------------- 지도 ----------------
    def build(self) -> None:
        r = self.rng
        width = r.choice((3, 4))                # 전투·이벤트 열 수. 그 뒤로 상점과 보스가 하나씩
        self.kind = {(0, 0): "train"}
        self.links: set = set()
        prev = [0]
        for col in range(1, width + 1):
            rows = sorted(r.sample((-1, 0, 1), r.choice((2, 3))) if col > 1 or r.random() < .8 else [0])
            if not all(any(abs(a - b) <= 1 for b in rows) for a in prev):
                rows = [-1, 0, 1]
            for row in rows:
                self.kind[(col, row)] = r.choices(("event", "battle", "elite", "abno"), (35, 50, 8, 7))[0]
            for a in prev:
                near = [b for b in rows if abs(a - b) <= 1]
                for b in r.sample(near, r.randint(1, len(near))):
                    self.links.add(((col - 1, a), (col, b)))
            for b in rows:
                if not any(q == (col, b) for _, q in self.links):
                    a = min(prev, key=lambda v: abs(v - b))
                    if abs(a - b) <= 1:
                        self.links.add(((col - 1, a), (col, b)))
            prev = rows
        for col, kind in ((width + 1, "shop"), (width + 2, "boss")):
            self.kind[(col, 0)] = kind
            for a in prev:
                self.links.add(((col - 1, a), (col, 0)))
            prev = [0]
        self.known = {c for c in self.kind if r.random() >= self.blind}
        self.train = (0, 0)
        self.zoomed_out = False
        self.phase, self.until = "map", 0.0
        self.path: list = []

    def best_events(self) -> int:
        def walk(cell):
            return (self.kind[cell] == "event") + max((walk(b) for a, b in self.links if a == cell), default=0)
        return walk((0, 0))

    def spot(self, cell) -> tuple[float, float]:
        """격자 칸 → 지금 배율의 화면 좌표 (1920 기준)."""
        if self.zoomed_out:
            return 674 + cell[0] * STEP_X, 520 + cell[1] * STEP_Y
        return (705 + (cell[0] - self.train[0]) * STEP_X * 2, 428.5 + (cell[1] - self.train[1]) * STEP_Y * 2)

    def cell_at(self, x, y, reach=30):
        return next((c for c in self.kind
                     if abs(self.spot(c)[0] - x) <= reach and abs(self.spot(c)[1] - y) <= reach), None)

    # ---------------- 시간 ----------------
    def sleep(self, seconds=0.0) -> None:
        self.now += max(0.0, seconds)
        self.tick()

    def tick(self) -> None:
        while self.now >= self.until and self.phase not in ("map", "panel"):
            if self.phase == "stale":           # 새 지도 등장
                self.phase = "map"
            elif self.phase == "flicker":       # 입장 직후 다시 보이던 지도가 사라짐
                self.phase, self.until = "fade", self.until + 0.4
            elif self.phase == "fade":
                self.phase, self.until = "node", self.until + KIND_TIME[self.kind[self.target]] * self.rng.uniform(.8, 1.2)
            elif self.phase == "node":
                self.train, self.zoomed_out = self.target, False
                self.path.append(self.target)
                if self.kind[self.train] == "boss":
                    self.phase = "cleared"
                    return
                self.phase = "map"
            else:
                return

    def next_floor(self) -> None:
        self.floor += 1
        self.build()
        self.phase, self.until = "stale", self.now + self.rng.uniform(2.6, 5.4)

    # ---------------- 게임이 받는 입력 ----------------
    def click(self, region, x, y, w=None, h=None, delay=0.1) -> None:
        self.now += 0.45
        self.tick()
        self.stats["click"] += 1
        if self.phase == "stale":
            self.stats["wasted_click"] += 1
        elif self.phase == "panel" and abs(x - 1705) < 20 and abs(y - 812) < 20:
            self.phase, self.until = "flicker", self.now + self.rng.choice((0, 0.5, 1.1, 2.1))
        elif self.phase in ("map", "panel"):
            cell = self.cell_at(x, y)
            if (self.train, cell) in self.links:
                self.phase, self.target = "panel", cell
            else:
                self.stats["miss"] += 1
        self.sleep(delay)

    def scroll(self, notches) -> None:
        self.now += 0.3
        self.tick()
        self.stats["scroll"] += 1
        if self.phase == "stale":
            self.stats["wasted_scroll"] += 1
        elif self.phase == "map" and notches < 0:
            self.zoomed_out = True

    # ---------------- 매크로가 보는 것 ----------------
    def grab(self):
        self.now += 0.02
        self.tick()
        frame = np.zeros((1080, 1920, 3), np.uint8) if not self.keep else self.keep[0].copy()[:2, :2]
        self.keep = self.keep[-40:] or [np.zeros((4, 4, 3), np.uint8)]
        self.keep.append(frame)
        self.shots[id(frame)] = (self.phase, self.zoomed_out, self.train)
        return frame

    def change(self, a, b) -> float:
        return 0.0 if self.shots.get(id(a)) == self.shots.get(id(b)) else 20.0

    def state(self, *_, **__):
        from bot.states import State
        self.now += 0.01
        self.tick()
        if self.phase in ("map", "stale", "flicker"):
            return State.MAP
        if self.phase == "panel":
            return State.NODE_PANEL
        if self.phase == "node":
            return State[KIND_STATE[self.kind[self.target]]]
        return State.UNKNOWN

    def wait_for(self, name, timeout=1.0, **_) -> bool:
        end = self.now + timeout
        while self.now < end:
            if name == "map/node_enter" and self.phase == "panel":
                return True
            self.sleep(0.05)
        return False

    def wait_gone(self, s, st, timeout=3.0) -> bool:
        end = self.now + timeout
        while self.now < end:
            if self.state() != st:
                return True
            self.sleep(0.03)
        return False

    def floor_text(self, *_, **__) -> int:
        self.now += 0.08
        return self.floor - 1 if self.phase == "stale" else self.floor

    def read(self, frame, box=None, upscale=1.5):
        from bot import ocr
        self.now += 0.08
        if box is not None and self.phase == "panel" and box[0] > 1500:
            return [ocr.Line("입장", 1660, 806, 40, 16)]
        return []

    def _train(self, out: bool):
        if self.phase == "stale":               # 이전 층 지도의 열차. 오른쪽 칸이 더 없다
            return None if out else (705.0, 390.5, 0.9)
        if out != self.zoomed_out:
            return None
        x, y = self.spot(self.train)
        return (x + 1, y - 3, 0.9) if out else (x, y - 38, 0.9)

    def line(self, img, p, q, scale=1.0) -> float:
        if self.phase == "stale":
            return 20.0 if abs(q[1] - p[1]) < 5 else 0.0     # 실측: 이전 지도에서도 가운데 선이 하나 보였다
        a, b = self.cell_at(*p), self.cell_at(*q)
        return 40.0 if (a, b) in self.links else 2.0

    def nodes(self, *_):
        from bot import mapgraph as mg
        self.now += 0.25
        t = self._train(True)
        if not t:
            return None, []
        return mg.Node(t[0], t[1], "train", 0.9), [mg.Node(*self.spot(c), self.kind[c], 0.9)
                                                  for c in self.known if c[0] > self.train[0]]

    def near_event(self, *_):
        if self.phase != "map" or self.zoomed_out:
            return None
        for a, b in sorted(self.links):
            if a == self.train and self.kind[b] == "event" and b in self.known:
                return self.spot(b)
        return None


def patches(world: World, ctx: ExitStack) -> Mock:
    """매크로의 눈과 손을 가상 게임에 연결한다."""
    import time
    from bot import controls, diagnostics, mapgraph, navigator, ocr, situation, theme, waits
    from bot.states import State
    s = Mock(scale=1.0, region=dict(left=0, top=0, width=1920, height=1080))
    s.grab.side_effect = world.grab
    s.wait_for.side_effect = world.wait_for
    s.has_template.return_value = False

    def put(obj, name, value):
        ctx.enter_context(patch.object(obj, name, value))
    for module in (time,):
        put(module, "sleep", world.sleep)
        put(module, "time", lambda: world.now)
        put(module, "monotonic", lambda: world.now)
    put(controls, "click_at", world.click)
    put(controls, "scroll", world.scroll)
    put(controls, "hover", lambda *a, **k: world.sleep(0.25))
    put(controls, "cursor", lambda: (0, 0))
    put(ocr, "read", world.read)
    put(theme, "ocr_floor", world.floor_text)
    put(theme, "run", theme.RunState())
    put(diagnostics, "evidence", lambda *a, **k: None)
    put(situation, "infer", lambda *a, **k: State.UNKNOWN)
    put(mapgraph, "find_train_out", lambda *a: world._train(True))
    put(mapgraph, "find_train_in", lambda *a: world._train(False))
    put(mapgraph, "line_strength", world.line)
    put(mapgraph, "detect_nodes", world.nodes)
    put(mapgraph, "find_next_zoomed_in_event", world.near_event)
    for module in (navigator, waits):
        put(module, "change", world.change)
    put(navigator, "detect_state", world.state)
    put(navigator, "wait_gone", world.wait_gone)
    return s


def play(seed: int, blind: float, floors: int = 5) -> dict:
    """한 판(5층)을 실제 Runner의 단계 기록과 정체 감시까지 붙여 진행한다."""
    from bot import mapgraph, runner, theme
    from bot.navigator import nav
    from bot.states import State
    world = World(seed, blind)
    out = Counter()
    with ExitStack() as ctx:
        s = patches(world, ctx)
        bot = runner.Runner.__new__(runner.Runner)
        bot.reset_state()
        bot.screen = s
        nav.reset()
        mapgraph.last_node_kind = None
        for floor in range(1, floors + 1):
            if floor > 1:
                world.next_floor()
            theme.run.floor, theme.run.arriving, theme.run.arrived_at = floor + 1, floor, world.now
            bot.watchdog.milestone(world.now)
            started, best = world.now, world.best_events()
            while world.phase != "cleared":
                cur = world.state()
                if cur != bot._state:
                    previous, bot._state = bot._state, cur
                    bot._transition(previous, cur)
                bot.watchdog.observe(cur, world.now)
                alarm = bot.watchdog.check(world.now)
                if alarm:
                    out["alarm"] += 1
                    if alarm.exhausted:
                        raise AssertionError(f"정체 복구 실패 seed={seed} {alarm}")
                    nav.reset()
                if cur == State.MAP:
                    nav.step(s)
                elif cur == State.NODE_PANEL:
                    nav.enter(s)
                else:
                    world.sleep(0.25)
                if world.now - started > 3600:
                    raise AssertionError(f"층을 끝내지 못함 seed={seed} floor={floor}")
            got = sum(world.kind[c] == "event" for c in world.path)
            out.update(floors=1, best=best, got=got, optimal=got == best,
                       fights=sum(world.kind[c] in ("battle", "elite", "abno") for c in world.path))
            bot._transition(bot._state, State.REWARD_CARD)
            bot._state = State.REWARD_CARD
            bot.watchdog.observe(State.REWARD_CARD, world.now)
            world.sleep(8)
    out["seconds"] = round(world.now - 1000)
    out.update(world.stats)
    return out


def main(runs: int = 100) -> dict[float, Counter]:
    logging.disable(logging.CRITICAL)
    results = {}
    try:
        for blind in (0.0, 0.3, 1.0):
            total = Counter()
            for seed in range(runs):
                total.update(play(seed, blind))
            results[blind] = total
            print(f"그림 미인식 {blind:4.0%} | 층 {total['floors']} | '?' {total['got']}/{total['best']} "
                  f"| 최적 층 {total['optimal'] / total['floors']:.0%} | 층당 전투 {total['fights'] / total['floors']:.2f} "
                  f"| 무시된 클릭 {total['wasted_click']} | 빗나간 클릭 {total['miss']} | 정체 경보 {total['alarm']} "
                  f"| 판당 {total['seconds'] / runs / 60:.1f}분")
    finally:
        logging.disable(logging.NOTSET)
    return results


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 100)
