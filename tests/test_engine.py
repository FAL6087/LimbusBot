"""r11 제어 계층: 코드 체계, 정체 감시, 일시 오류 재시도, 지도 복원, 합성 보호, 종료 보고서."""
import json
import logging
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import Mock, patch

os.environ["LIMBUS_OFFLINE"] = "1"
import numpy as np

import config
from bot import (codes, controls, diagnostics, fusion_ui, handlers, mapgraph, memory, ocr, profiles, report, runner,
                 screen, shop, theme, watchdog)
from bot.imgio import imread_unicode
from bot.screen import Screen
from bot.states import State
from tools import simulate_navigation

ROOT = Path(__file__).resolve().parents[1]


def bare_runner(s=None):
    r = runner.Runner.__new__(runner.Runner)
    r.reset_state()
    r.screen, r.running = s or Mock(), True
    r._stop_flag_exists = lambda: False
    return r


class CodeRegistry(unittest.TestCase):
    def test_every_code_is_used_and_registered(self):
        source = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "bot").glob("*.py") if p.name != "codes.py")
        used = set(re.findall(r'"([A-Z]{3}-\d{3})"', source))
        self.assertEqual(used - set(codes.CODES), set())
        self.assertEqual(set(codes.CODES) - used, set())

    def test_no_uncoded_problem(self):
        """경고·오류·중단은 코드로만 남긴다. OCR 엔진 내부 예외는 바깥에서 코드로 바뀐다."""
        for path in (ROOT / "bot").glob("*.py"):
            text = path.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"\blog\.(warning|error|critical)\(", path.name)
            if path.name != "ocr.py":
                self.assertNotIn("raise RuntimeError(", text, path.name)

    def test_grade_and_document(self):
        self.assertEqual(codes.CODES["MAP-103"].level, codes.NOTICE)
        self.assertEqual(codes.CODES["WCH-301"].level, logging.ERROR)
        self.assertEqual((ROOT / "docs/ERROR_CODES.md").read_text(encoding="utf-8"), codes.markdown())
        self.assertIn("[ENT-902]", str(codes.fail("ENT-902")))


class ProgressWatch(unittest.TestCase):
    def cycle(self, a, b, step=5, minutes=30):
        guard = watchdog.Watchdog(0)
        first = None
        for i in range(minutes * 60 // step):
            guard.observe((a, b)[i % 2], i * step)
            alarm = guard.check(i * step)
            if alarm and first is None:
                first = i * step
            if alarm and alarm.exhausted:
                return first, i * step
        return first, None

    def test_oscillation_is_caught(self):
        """r10에서는 네 경우 모두 30분이 지나도 복구가 0회였다."""
        for a, b in ((State.MAP, State.NODE_PANEL), (State.EVENT, State.UNKNOWN), (State.POPUP_CONFIRM, State.SHOP),
                     (State.THEME_PACK, State.THEME_OBSERVE), (State.MAP, State.EVENT)):
            first, stop = self.cycle(a, b)
            self.assertLessEqual(first, 160, (a, b))
            self.assertLessEqual(stop, 260, (a, b))

    def test_battle_turns_are_progress(self):
        guard = watchdog.Watchdog(0)
        for i in range(60):                             # 20분짜리 보스전
            guard.observe((State.BATTLE_PREP, State.BATTLE_RUNNING)[i % 2], i * 20)
            self.assertIsNone(guard.check(i * 20))

    def test_battle_freeze_and_pause(self):
        guard = watchdog.Watchdog(0)
        guard.observe(State.BATTLE_RUNNING, 0)
        self.assertIsNone(guard.check(299))
        guard.shift(100)
        self.assertIsNone(guard.check(399))
        self.assertEqual(guard.check(401).code, "WCH-204")

    def test_frozen_screen_speeds_up(self):
        guard = watchdog.Watchdog(0)
        guard.observe(State.EVENT, 0)
        self.assertIsNone(guard.check(50))
        guard.frozen = 45
        self.assertEqual(guard.check(50).code, "WCH-201")

    def test_every_state_has_a_limit(self):
        for state in State:
            self.assertTrue(state in watchdog.PASSING or watchdog.STAGE[state] in watchdog.STAGE_LIMIT, state)


class Resilience(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(controls, "refresh_rhythm"))
        self.enterContext(patch.object(memory, "save_if_changed"))
        self.enterContext(patch("time.sleep"))
        self.enterContext(patch.object(theme, "run", theme.RunState()))
        self.report = self.enterContext(patch.object(codes, "report"))

    def reported(self):
        return [c.args[0] for c in self.report.call_args_list]

    def test_transient_error_does_not_end_the_run(self):
        """r10은 OCR이나 캡처가 한 번 실패하면 실행이 끝났다."""
        r = bare_runner()
        lost = codes.transient("CAP-201", "잠금 화면")
        tick = Mock(side_effect=[lost, lost, True, codes.transient("OCR-201", "느림"), True, False])
        self.enterContext(patch.object(runner, "BACKOFF", (0, 0, 0)))
        with patch.object(r, "_tick", tick), patch.object(ocr._engine, "close") as close:
            r._loop()
        self.assertEqual(self.reported(), ["CAP-201", "CAP-201", "SYS-103", "OCR-201", "SYS-103"])
        self.assertEqual(r.screen.refresh_window.call_count, 2)
        close.assert_called_once()

    def test_repeated_failure_stops(self):
        r = bare_runner()
        self.enterContext(patch.object(runner, "BACKOFF", (0, 0, 0)))
        with patch.object(r, "_tick", side_effect=codes.transient("CAP-202")) as tick:
            with self.assertRaisesRegex(codes.BotError, "SYS-903"):
                r._loop()
        self.assertEqual(tick.call_count, 4)

    def test_capture_retries_before_giving_up(self):
        s = Screen.__new__(Screen)
        s._hwnd, s.region = None, dict(left=0, top=0, width=2, height=2)
        shot = np.zeros((2, 2, 4), np.uint8)
        s._sct = Mock()
        error = screen.mss.exception.ScreenShotError("denied")
        s._sct.grab.side_effect = [error, error, shot]
        self.assertEqual(s.grab().shape, (2, 2, 3))
        s._sct.grab.side_effect = error
        with self.assertRaises(codes.TransientError):
            s.grab()

    def test_ocr_retries_then_reports_transient(self):
        engine = ocr._Engine()
        frame = np.zeros((4, 4, 3), np.uint8)
        with patch.object(engine, "_read", side_effect=[TimeoutError("느림"), [(1, 2, 3, 4, "확인")]]):
            self.assertEqual(engine.raw(frame), [(1, 2, 3, 4, "확인")])
        with patch.object(engine, "_read", side_effect=TimeoutError("느림")) as read:
            with self.assertRaisesRegex(codes.TransientError, "OCR-201"):
                engine.raw(frame)
            self.assertEqual(read.call_count, ocr.ATTEMPTS)
        with patch.object(engine, "_read", side_effect=codes.fail("OCR-901")) as read:
            with self.assertRaisesRegex(codes.BotError, "OCR-901"):      # 설치 문제는 재시도하지 않는다
                engine.raw(frame)
            read.assert_called_once()

    def test_shop_is_not_repeated_after_errors(self):
        r = bare_runner()
        r._state = State.SHOP
        shop.run.paid = 2
        self.addCleanup(shop.new_visit)
        self.enterContext(patch.object(runner, "BACKOFF", (0, 0, 0)))
        for expected in (False, True):
            r._retry_later(codes.transient("CAP-201"))
            self.assertEqual(r._shop_done, expected)
        self.assertEqual(shop.run.paid, 2)
        r._transition(State.MAP, State.NODE_PANEL)
        self.assertEqual((shop.run.paid, r._shop_done), (0, False))

    def test_defeat_is_not_a_completed_run(self):
        r = bare_runner()
        self.enterContext(patch.object(config, "MAX_RUNS", 1))
        def play(*states):
            for prev, cur in zip(states, states[1:]):
                r._transition(prev, cur)
        lost = (State.BATTLE_RUNNING, State.DEFEAT, State.UNKNOWN, State.RUN_COMPLETE, State.LOBBY)
        play(*lost)
        self.assertEqual((r.runs_done, r.defeats, r.running), (0, 1, True))
        play(State.POPUP_STAR_CONFIRM, State.MAP, State.RUN_COMPLETE, State.LOADING, State.RUN_COMPLETE, State.LOBBY,
             State.DRIVER_SEAT)
        self.assertEqual((r.runs_done, r.defeats, r.running), (1, 1, False))
        play(*lost)
        play(*lost)
        with self.assertRaisesRegex(codes.BotError, "RUN-901"):
            play(*lost)


class MapRestore(unittest.TestCase):
    def setUp(self):
        profiles.use("normal")

    def test_walks_unknown_theme_by_lines(self):
        """칸 그림을 하나도 모르던 4층 지도 (저장 화면). r10은 매번 분석에 실패했다."""
        path = ROOT / "debug/000617_map_fail.png"
        if not path.exists():
            self.skipTest("local map capture not present")
        region = dict(left=0, top=0, width=1920, height=1080)
        with patch.object(Screen, "_find_window", return_value=region), patch.object(Screen, "_load_locs"), \
                patch("bot.screen.mss.mss"):
            s = Screen()
        g = mapgraph.analyze(s, imread_unicode(path))
        self.assertEqual([len(c) for c in g.columns], [1, 1, 2, 2, 1, 1, 1])
        self.assertEqual(len(g.path), 6)

    def test_dead_end_is_ignored(self):
        links = {((0, 0), (1, 0)), ((1, 0), (2, 0)), ((1, 0), (2, 1)), ((2, 0), (3, 0))}
        cell = lambda p: (round((p[0] - 199) / mapgraph.GRID_X), round((p[1] - 503) / mapgraph.GRID_Y))
        train = mapgraph.Node(200, 500, "train")
        fake = mapgraph.Node(199 + 2 * mapgraph.GRID_X, 503 + mapgraph.GRID_Y, "event")     # 막다른 '?'
        s = Mock(scale=1.0)
        s.has_template.return_value = False
        with patch.object(mapgraph, "detect_nodes", return_value=(train, [fake])), patch.object(
                mapgraph, "line_strength", side_effect=lambda img, a, b, sc: 40 if (cell(a), cell(b)) in links else 1):
            g = mapgraph.analyze(s, np.zeros((1080, 1920, 3), np.uint8))
        self.assertEqual([cell((g.nodes[i].x, g.nodes[i].y)) for i in g.path], [(1, 0), (2, 0), (3, 0)])
        self.assertEqual((g.inferred, g.complete), (3, False))

    def test_virtual_runs(self):
        for blind in (0.0, 0.5, 1.0):
            for seed in range(6):
                result = simulate_navigation.play(seed, blind)
                self.assertEqual((result["floors"], result["alarm"], result["wasted_click"], result["miss"]), (5, 0, 0, 0))
                if not blind:
                    self.assertEqual(result["got"], result["best"])


class FusionGuard(unittest.TestCase):
    def test_measured_row_replaces_clipped_one(self):
        """맨 아랫줄(715)은 한 칸 스크롤 뒤 646에 온다. 예전 상한 645는 1px 차이로 교체하지 못했다."""
        s = Mock(scale=1.0)
        clipped = fusion_ui.Item(-1, 1017, 715, 2, None, np.ones((8, 8), np.uint8))
        clear = fusion_ui.Item(0, 1017, 646, 2, "burn", np.full((8, 8), 2, np.uint8))
        with patch.object(fusion_ui, "_to_top"), patch.object(fusion_ui, "_scroll"), \
                patch.object(fusion_ui, "_calm_grab"), patch.object(fusion_ui, "at_bottom", side_effect=[False, True]), \
                patch.object(fusion_ui, "_list_diff", return_value=50), patch.object(fusion_ui, "_shift", return_value=69), \
                patch.object(fusion_ui, "_visible", side_effect=[[clipped], [clear]]):
            owned, _ = fusion_ui.read_inventory(s)
        self.assertEqual([(i.view, i.y, i.kw) for i in owned], [(0, 646, "burn")])

    def test_unreadable_badge_is_never_fodder(self):
        bag = [fusion_ui.Item(-1, 1017 + 144 * i, 715 if i == 0 else 440, 1, None, np.ones((8, 8), np.uint8)) for i in range(4)]
        used = []
        with patch.object(fusion_ui, "is_open", side_effect=[True, False]), patch.object(fusion_ui, "select_keyword"), \
                patch.object(shop, "run", shop.RunShop()), patch.object(theme, "run", theme.RunState()), \
                patch.object(fusion_ui, "read_inventory", return_value=(bag, [])), patch.object(
                fusion_ui, "run_plan", side_effect=lambda s, plan, *a: used.extend(g.slot for g in plan.parts)):
            shop.fuse_all(Mock(), last_floor=True)
        self.assertEqual(sorted(used), [1, 2, 3])


class SessionReport(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(config, "DEBUG_DIR", self.root))
        self.addCleanup(logging.getLogger().setLevel, logging.getLogger().level)
        logging.getLogger().setLevel(logging.INFO)
        self.addCleanup(diagnostics.finish)

    def test_code_life_and_report(self):
        diagnostics.start("normal")
        diagnostics.event("run", what="start")
        diagnostics.event("stage", stage="지도")
        diagnostics.event("run", what="floor", floor=1)
        codes.report("MAP-103", "(%d, %d)", 1, 2)
        codes.report("MAP-202", "첫 칸")
        diagnostics._current.stage_changed -= 60
        diagnostics.event("stage", stage="전투")
        codes.report("WCH-204")
        diagnostics.event("completed", runs_done=1)
        diagnostics.event("run", what="completed")
        self.assertEqual(diagnostics.status()["warnings"], 2)
        session = diagnostics._current
        diagnostics.event("stop", stop_reason="max_runs")
        self.assertEqual(diagnostics.finish(), "최근진단.zip")
        info = json.loads((session.folder / "summary.json").read_text(encoding="utf-8"))
        table = {r["code"]: (r["count"], r["solved"], r["open"]) for r in info["codes"]}
        self.assertEqual(table, {"MAP-103": (1, 1, 0), "MAP-202": (1, 1, 0), "WCH-204": (1, 0, 1)})
        self.assertEqual(info["counts"]["NOTICE"], 1)       # 안내도 숨기지 않고 센다
        text = (self.root / "최근보고서.md").read_text(encoding="utf-8")
        for expected in ("1판 완료", "목표 횟수를 채움", "`MAP-202` | 경고", "| 1 | 완료 |", "| 지도 | 1분 0초 | 100.0% |"):
            self.assertIn(expected, text)
        rows = [json.loads(v) for v in (session.folder / "trace.jsonl").read_text(encoding="utf-8").splitlines()]
        coded = next(r for r in rows if r.get("code") == "MAP-202")
        self.assertEqual((coded["level"], coded["stage"]), ("WARNING", "지도"))

    def test_fatal_report_tells_what_to_do(self):
        diagnostics.start("normal")
        diagnostics.failure(codes.fail("ENT-902"))
        self.assertEqual(diagnostics.finish(), "최근오류.zip")
        text = (self.root / "최근보고서.md").read_text(encoding="utf-8")
        self.assertIn("화상·진동 #1을 편성 목록 맨 위에", text)
        self.assertIn("오류로 중단", text)

    def test_one_problem_cannot_fill_the_photo_store(self):
        diagnostics.start("normal")
        watch = diagnostics._current.watch = Mock()
        for _ in range(40):
            codes.report("WCH-301", "15초째")
        codes.report("MAP-205", "열차가 보이지 않음")
        self.assertEqual(watch.request.call_count, diagnostics.INCIDENTS_PER_CODE + 1)

    def test_text_line(self):
        diagnostics.start("normal")
        diagnostics.event("progress", floor=3)
        diagnostics.event("stage", stage="지도")
        record = logging.makeLogRecord(dict(name="map", levelno=30, levelname="WARNING", msg="내용", code="MAP-202"))
        line = diagnostics.LineFormatter().format(record)
        self.assertRegex(line, r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3} \| 경고 \| MAP-202    \| 1판 3층 지도 \| 내용$")

    def test_old_summary_still_opens(self):
        old = dict(started="2026-12-24T13:32:52.581+09:00", updated="2026-12-24T15:22:33.506+09:00", seconds=6580,
                   mode="normal", build="r8", runs_done=3, session="x", stop_reason="stop_flag", error=None)
        self.assertIn("3판 완료", report.build(old))


if __name__ == "__main__":
    unittest.main()
