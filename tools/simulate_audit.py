"""Read-only offline diagnostic. Run python -m tools.simulate_audit from project root."""
import json
import logging
import os
import time
from collections import Counter
from contextlib import ExitStack
from itertools import product, combinations
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ["LIMBUS_OFFLINE"] = "1"
import numpy as np
import config
from bot import (controls, events, fusion, handlers, mapgraph as mg, memory, navigator,
                 ocr, profiles, runner, shop, situation, states, theme)
from bot.imgio import imread_unicode
from bot.screen import Screen
from bot.states import State


def replay():
    region = dict(left=0, top=0, width=1920, height=1080)
    with patch.object(Screen, "_find_window", return_value=region), patch.object(
            Screen, "_load_locs"), patch.object(Screen, "_save_locs"), patch("bot.screen.mss.mss"), patch.object(
            Screen, "grab", side_effect=AssertionError("Live capture disabled")):
        s = Screen()
        runner.validate_templates(s)
        print("templates", len(s._templates), "OCR fallback states",
              [st.name for st in states.DETECT_ORDER if not any(
                  s.has_template(n) for n in states._names(st))])
        counts = Counter()
        for p in sorted(Path("debug").glob("*.png")):
            frame = imread_unicode(p)
            if frame is None:
                counts["unreadable"] += 1
                continue
            counts["decoded"] += 1
            if not p.name.endswith("map_fail.png"):
                continue
            h, w = frame.shape[:2]
            region.update(width=w, height=h)
            s._tcache.clear()
            mg.clear_caches()
            g = mg.analyze(s, frame)
            if not g or not g.path:
                counts["no_path"] += 1
                if mg.find_next_zoomed_in_event(s, frame):
                    counts["zoom_event"] += 1
                elif mg.find_train_out(s, mg._bright(frame)) or mg.find_train_in(s, mg._bright(frame)):
                    counts["probe_anchor"] += 1
                else:
                    s.forget_locs()
                    st = states.detect_state_full(s, frame)
                    if st == State.UNKNOWN:
                        st = situation.infer(s, frame) or st
                    if st == State.TEAM_SELECT and handlers.lobby_navigation(s, frame):
                        st = State.LOBBY
                    if st == State.MAP:
                        with patch.object(controls, "click_at") as click:
                            handled = navigator.close_dialog(s, frame)
                            if handled:
                                assert click.call_count == 1
                            counts["dialog" if handled else "no_anchor"] += 1
                    else:
                        counts["other_" + st.name] += 1
                    if st == State.UNKNOWN or (st == State.MAP and not handled):
                        print("unresolved map", p.name, st.name)
            else:
                counts["to_boss" if g.complete else "to_last_column"] += 1
                counts["inferred_nodes"] += g.inferred
        print("debug", counts)
        s.close()

def replay_sessions():
    """저장된 전환을 그대로 새 실행 루프의 집계와 정체 감시에 넣어 본다. 핸들러와 입력은 쓰지 않는다."""
    from datetime import datetime
    from tools.read_diagnostics import load
    from bot import diagnostics
    folders = sorted(Path("debug/sessions").glob("*/summary.json"))
    total = transitions_seen = 0
    alarms = {}
    with patch.object(config, "MAX_RUNS", 0), patch.object(controls, "refresh_rhythm"), \
            patch.object(diagnostics, "event"), patch.object(handlers, "reset_gift_choice"):
        for path in folders:
            _, rows = load(path.parent)
            bot = runner.Runner.__new__(runner.Runner)
            bot.reset_state()
            clock = datetime.fromisoformat(rows[0]["at"]).timestamp()
            bot.watchdog = runner.watchdog.Watchdog(clock)
            previous = State.UNKNOWN
            for row in rows:
                clock = datetime.fromisoformat(row["at"]).timestamp()
                if row["kind"] == "progress" and row.get("floor"):
                    bot.watchdog.milestone(clock)
                if row["kind"] == "handler_duration" and row["state"] == "SHOP":
                    bot.watchdog.touch(clock)
                elif row["kind"] == "state":
                    current = State[row["state"]]
                    bot._transition(previous, current)
                    bot.watchdog.observe(current, clock)
                    previous = current
                    transitions_seen += 1
                elif row["state"] == "SHOP":
                    continue        # 상점 핸들러가 도는 동안에는 감시 차례가 오지 않는다
                alarm = bot.watchdog.check(clock)
                if alarm:
                    alarms.setdefault(path.parent.name[:15], []).append(
                        (row["at"][11:19], alarm.code, alarm.where, round(alarm.seconds), alarm.step))
            recorded = sum(row["kind"] == "completed" for row in rows)
            assert bot.runs_done == recorded, (path, bot.runs_done, recorded)
            total += bot.runs_done
    print("session replay", len(folders), "transitions", transitions_seen, "completed", total)
    for name, items in alarms.items():
        print("  alarm", name, items[:4])
    return alarms


def combinations_audit():
    from bot import hole_battle
    s = Mock(scale=1.0, region={})
    frame = np.zeros((1080, 1920, 3), np.uint8)
    s.grab.return_value = frame
    assert set(runner.HANDLERS) == set(State)
    print("handlers", len(State))
    for mode in profiles.PROFILES:
        profiles.use(mode)
        kw = profiles.current().gift_keywords[0]
        skip = events.Choice("무시한다")
        for title, hint, bright in [
            ("동전만 가져간다", "코스트 100 획득", ""),
            ("받는다", "코스트 100 감소", ""),
            ("받는다", f"{kw} 기프트 획득 성공 확률 20% 실패 시 피해", ""),
            ("받는다", "기프트 획득", f"전투 후 {kw} 기프트 획득"),
            ("받는다", "기프트 획득", f"저주 {kw} 기프트 획득"),
        ]:
            chosen, scores = events.decide([events.Choice(title, [hint], bright=bright), skip])
            assert (chosen is skip) == (title != "동전만 가져간다")
            print(mode, title, hint, bright, scores[0][:2], "->", chosen.title)
    profiles.use("normal")
    assert events.decide([events.Choice("A", ["전투"]), events.Choice("B", ["전투"])])[0] is None
    with patch.object(controls, "click_at") as click:
        for levels in product((0, 60, 180), repeat=3):
            for level, (x, y, u, v) in zip(levels, handlers.WEEKLY_BONUS_SLOTS):
                frame[y:v, x:u] = level
            for want in (True, False):
                click.reset_mock()
                ok = handlers._sync_weekly_bonus(s, frame, want)
                incorrect = levels.count(60 if want else 180)
                assert ok == (incorrect == 0) and click.call_count == incorrect
        print("weekly static frames 54 OK")
    for word, button in product(situation.DENY_WORDS, situation.SAFE_BUTTONS):
        assert situation.safe_button([(word, 100, 120), (button, 800, 720)]) is None
    print("deny checks", len(situation.DENY_WORDS)*len(situation.SAFE_BUTTONS))
    count = 0
    for inventory in product(range(5), repeat=4):
        bag = [fusion.Gift(i, t, None) for i, t in enumerate(
            t for t, n in enumerate(inventory, 1) for _ in range(n))]
        for allow in (False, True):
            scores = [sum((0, 3, 6, 10, 15)[g.tier] for g in triple)
                      for triple in combinations(bag, 3) if allow or max(g.tier for g in triple) < 4]
            for tier, (lo, hi) in enumerate([(0, 10), (11, 16), (17, 24), (25, 999)], 1):
                plan = fusion.plan_direct(bag, tier, "", allow)
                assert (plan.score if plan else None) == min((v for v in scores if lo <= v <= hi), default=None)
                count += 1
    print("direct fusion", count, "OK")
    with patch.object(theme, "run", theme.RunState()), patch.object(
            hole_battle, "_double_portraits", {}), patch.object(hole_battle, "is_turn_one", return_value=True):
        profiles.use("double_hole")
        try:
            handlers.on_battle_prep(s)
        except RuntimeError as e:
            assert "초상화" in str(e)
            print("unknown floor: original message retained")
        else:
            raise AssertionError("missing portrait not detected")
    profiles.use("normal")


def routes():
    # 열차 → 두 칸 → 두 칸 → 보스. 연결선 8개의 모든 조합을 격자 위에서 확인한다.
    cells = [(0, 0), (1, 0), (1, 1), (2, 0), (2, 1), (3, 0)]
    edges = [(0,1), (0,2), (1,3), (1,4), (2,3), (2,4), (3,5), (4,5)]
    kinds = ["train", "event", "battle", "elite", "event", "boss"]
    ox, oy = 200, 400
    at = lambda c: (ox + c[0]*mg.GRID_X, oy + c[1]*mg.GRID_Y)
    cell = lambda p: (round((p[0]-ox)/mg.GRID_X), round((p[1]-oy)/mg.GRID_Y))
    screen = SimpleNamespace(scale=1, has_template=lambda name: False)
    for mode in profiles.PROFILES:
        profiles.use(mode)
        counts = Counter()
        gains = mg.route_gains()
        for known in (True, False):         # 칸 그림을 하나도 모르는 테마에서도 같은 길이가 나와야 한다
            for bits in product((0,1), repeat=8):
                links = {(cells[a], cells[b]) for (a, b), on in zip(edges, bits) if on}
                nodes = [mg.Node(*at(c), k) for c, k in zip(cells, kinds)]
                nodes[0].x -= mg.TRAIN_TO_NODE_OUT[0]
                nodes[0].y -= mg.TRAIN_TO_NODE_OUT[1]
                seen = nodes[1:] if known else nodes[5:]
                with patch.object(mg, "detect_nodes", lambda *_: (nodes[0], seen)), patch.object(
                        mg, "line_strength", lambda img, a, b, scale: 255 if (cell(a), cell(b)) in links else 0):
                    g = mg.analyze(screen, np.zeros((2,2,3), np.uint8))
                got = [cell((g.nodes[i].x, g.nodes[i].y)) for i in g.path]
                valid = [[cells[a], cells[b], cells[5]] for a, b in product((1,2),(3,4))
                         if {(cells[0],cells[a]),(cells[a],cells[b]),(cells[b],cells[5])} <= links]
                if valid:
                    worth = lambda p: sum(gains[kinds[cells.index(c)]] for c in p)
                    assert got in valid and g.complete
                    assert not known or worth(got) == max(map(worth, valid))
                    counts["optimal" if known else "unknown_theme"] += 1
                else:
                    assert not g.complete
                    counts["no_way"] += 1
        print("routes", mode, counts)
    profiles.use("normal")


def transitions():
    s = Mock(scale=1.0, region={})
    s.grab.return_value = np.zeros((1080,1920,3), np.uint8)
    with ExitStack() as ctx:
        def mock(obj, name, **kw):
            return ctx.enter_context(patch.object(obj, name, **kw))
        mock(time, "sleep")
        mock(memory, "save_if_changed")
        mock(runner, "premove")
        mock(handlers, "wait_gone", return_value=False)
        mock(controls, "park")
        click = mock(controls, "click_at")
        mock(ocr, "read", return_value=[])
        for name in ("close_popup", "buy_priority", "fuse_all", "_at"):
            mock(shop, name)
        mock(shop, "_text", return_value="")
        mock(shop, "current_floor", return_value=1)
        balance = mock(shop, "cost", return_value=1000)
        price = mock(shop, "_price", return_value=100)
        paid = mock(shop, "keyword_refresh_burn", return_value=True)
        ctx.enter_context(patch.object(theme, "run", theme.RunState()))
        ctx.enter_context(patch.object(config, "STOP_AT", {"LOBBY"}))
        def play(sequence, limit=0):
            r = runner.Runner.__new__(runner.Runner)
            r.screen, r.running = s, True
            r.reset_state()
            shop.new_visit()
            r._stop_flag_exists = lambda: False
            with patch.object(config, "MAX_RUNS", limit), patch.object(
                    runner, "detect_state", side_effect=[*sequence, State.LOBBY]):
                r._loop()
            return r.runs_done
        play([State.SHOP] * 2)
        print("unchanged shop paid attempts", paid.call_count)
        assert paid.call_count == 2
        for value in [None, 0, -1, 210, 1000, 23, 24]:
            paid.reset_mock()
            balance.return_value = 223
            price.return_value = value
            paid.return_value = False
            play([State.SHOP])
            assert paid.call_count == int(value == 23)
            print("223 price", value, "attempts", paid.call_count)
        click.reset_mock()
        with patch.object(ocr, "read", side_effect=[
                [], [], [], [ocr.Line("수령포기", 600, 810, 100, 30)],
                [ocr.Line("주간 추가 보상을 사용하지 않고 수령하시겠습니까", 960, 500, 400, 40)]]):
            assert play([State.RUN_COMPLETE]*3, 1) == 1
        clicks = [c.args[1:3] for c in click.call_args_list]
        assert clicks == [handlers.RUN_CLAIM[:2], handlers.END_REWARD_CLAIM[:2], handlers.END_REWARD_CONFIRM[:2]]
        print("limit=1: full claim sequence", clicks)
        with patch.dict(runner.HANDLERS, {State.LOADING: Mock()}):
            assert play([State.RUN_COMPLETE, State.LOADING, State.RUN_COMPLETE]) == 1
            print("same result after loading counted once")


def overlays():
    # Simulate a popup moving outside its cached ROI above a stationary screen.
    supported = {st: next((n for n in states._names(st)
                         if (Path(config.TEMPLATE_DIR) / (n + ".png")).is_file()), None)
                 for st in states.DETECT_ORDER}
    count = missed = 0
    for top, bottom in combinations(states.DETECT_ORDER, 2):
        if top not in states._OVERLAYS or not supported[top] or not supported[bottom]:
            continue
        a, b = supported[top], supported[bottom]
        s = SimpleNamespace(has_template=lambda n: n in (a,b), has_loc=lambda n: True,
                            quick_exists=lambda n, f, fast=False, allow_moved=False: n == b or (n == a and not fast and allow_moved))
        states.reset_scan_cache()
        frame = np.zeros((2, 2, 3), np.uint8)
        assert states.detect_state_full(s, frame) == top
        missed += states.detect_state(s, frame) == bottom
        count += 1
    assert missed == 0 and count
    print("moved overlay missed / pairs", missed, count)


def retry():
    from bot import hole_battle as hb
    s = Mock(scale=1.0, region={})
    with (patch.object(theme, "run", theme.RunState()),
          patch.object(controls, "press"), patch.object(controls, "click_at") as click,
          patch.object(time, "sleep"), patch.object(ocr, "read", return_value=[]) as read,
          patch.object(ocr, "read_bright", return_value=[]), patch.object(hb, "is_state", return_value=True)):
        theme.run.floor = 2
        try:
            hb.retry_stage(s, "simulation")
        except RuntimeError as exc:
            assert "ESC" in str(exc)
        else:
            raise AssertionError("empty OCR accepted")
        click.assert_not_called()
        read.return_value = [ocr.Line("스테이지 재도전", 900, 500, 120, 30)]
        for _ in range(hb.MAX_STAGE_RETRIES):
            hb.retry_stage(s, "simulation")
        try:
            hb.retry_stage(s, "over limit")
        except RuntimeError as e:
            assert "한도" in str(e)
        else:
            raise AssertionError("exceeded retry limit")
        theme.run.start_new_run()
        theme.run.floor = 2
        hb.retry_stage(s, "new run")
        assert theme.run.stage_retries == {1: 1}
        print("empty OCR: no click, retry limit and reset OK")


def replay_ocr():
    result = Counter()
    region = dict(left=0, top=0, width=1920, height=1080)
    with (TemporaryDirectory() as folder, patch.object(ocr._engine, "_tmpdir", Path(folder)),
          patch.object(Screen, "_find_window", return_value=region), patch.object(Screen, "_load_locs"),
          patch.object(Screen, "_save_locs"), patch("bot.screen.mss.mss"),
          patch.object(Screen, "grab", side_effect=AssertionError("Live capture disabled"))):
        s = Screen()
        try:
            for path in sorted(Path("debug").glob("*_ocr_*.png")):
                frame = imread_unicode(path)
                region.update(width=frame.shape[1], height=frame.shape[0])
                s._tcache.clear()
                s.forget_locs()
                inferred = situation.infer(s, frame)
                if inferred is None:
                    inferred = states.detect_state_full(s, frame)
                result[path.stem.split("_ocr_")[1], getattr(inferred, "name", None)] += 1
        finally:
            ocr._engine.close()
            s.close()
    print("historic label -> OCR with template fallback", result)


def saved_state():
    with TemporaryDirectory() as folder, patch.object(config, "DEBUG_DIR", Path(folder)), patch.object(
            memory, "_last", None), patch.object(theme, "run", theme.RunState()):
        for payload in [[], None, {"time":"bad"}, {"time":time.time(),"floor":2,"owned":None}]:
            memory._path().write_text(json.dumps(payload), encoding="utf-8")
            memory.restore()
            assert theme.run.floor is None and not theme.run.owned
        theme.run.floor = 2
        theme.run.owned.add("물부리")
        theme.run.packs[1] = "theme/pack_casino_poor"
        with patch.object(Path, "write_text", side_effect=OSError) as write:
            memory.save_if_changed()
            memory.save_if_changed()
            assert write.call_count == 2
        memory.save_if_changed()
        before = memory._snapshot()
        with patch.object(theme, "run", theme.RunState()):
            memory.restore()
            assert memory._snapshot() == before
        print("malformed saves, retry and restore OK")


if __name__ == "__main__":
    import sys
    logging.disable(logging.CRITICAL)
    files = sorted(Path(".").rglob("*.py")) + sorted(Path(".").glob("*.spec"))
    for file in files:
        compile(file.read_bytes(), str(file), "exec")
    print("compiled", len(files))
    combinations_audit()
    routes()
    overlays()
    transitions()
    retry()
    saved_state()
    if '--ocr' in sys.argv:
        replay_ocr()
    if "--replay" in sys.argv:
        found = replay_sessions()
        assert set(found) == {"20261219_102802", "20261223_142025", "20261223_150630"}, found   # 실제로 멈춘 세 실행만
        replay()


