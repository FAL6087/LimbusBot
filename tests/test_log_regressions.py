"""Offline replay of the December 19 failures. Never capture or send live input."""
import os
os.environ["LIMBUS_OFFLINE"] = "1"
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
import numpy as np

from bot import controls, diagnostics, events, fusion, fusion_ui, handlers, ocr, profiles, runner, situation
from bot.screen import Screen
from bot.states import State
from bot.imgio import imread_unicode
from tools import read_diagnostics


class LogRegression(unittest.TestCase):
    def setUp(self):
        profiles.use("normal")
        handlers.reset_session()
        self.addCleanup(handlers.reset_session)
        self.region = dict(left=-1920, top=0, width=1920, height=1080)
        self.s = Mock(scale=1.0, region=self.region)
        self.frame = np.zeros((1080, 1920, 3), np.uint8)
        self.s.grab.return_value = self.frame
        self.click = self.enterContext(patch.object(controls, "click_at"))
        self.enterContext(patch("time.sleep"))
        self.enterContext(patch.object(controls, "click", side_effect=AssertionError("live click")))
        self.enterContext(patch.object(controls, "scroll", side_effect=AssertionError("live scroll")))

    def test_saved_frames(self):
        folder = Path("debug/sessions")
        paths = sorted(folder.glob("20261219_*/screens/*.png"))
        if not paths:
            self.skipTest("local captures not present")
        self.enterContext(patch.object(Screen, "_find_window", return_value=self.region))
        self.enterContext(patch.object(Screen, "_load_locs"))
        self.enterContext(patch.object(Screen, "_save_locs"))
        self.enterContext(patch("bot.screen.mss.mss"))
        self.enterContext(patch.object(Screen, "grab", side_effect=AssertionError("live grab")))
        s = Screen()
        s.wait_for = Mock()
        s.save_debug = Mock()
        for p in paths:
            if not any(tag in p.name for tag in ("stuck_TEAM_SELECT", "generic_확인", "ocr_THEME_GIFT_CHOICE", "ocr_RUN_COMPLETE")):
                continue
            with self.subTest(p=p.name):
                frame = imread_unicode(p)
                s.grab = Mock(return_value=frame)
                handlers.reset_session()
                self.click.reset_mock()
                if "TEAM_SELECT" in p.name:
                    self.assertTrue(handlers.lobby_navigation(s, frame))
                elif "generic" in p.name:
                    self.assertEqual(situation.infer(s, frame), State.POPUP_CONFIRM)
                else:
                    if "GIFT" in p.name:
                        handlers.on_theme_gift_choice(s)
                        expected = handlers.GIFT_SELECT
                    else:
                        handlers.on_run_complete(s)
                        stamp = p.name.split("_")[1]
                        expected = (handlers.RUN_CLAIM if stamp == "111314" else
                                    handlers.END_REWARD_CONFIRM if stamp in
                                    {"111322", "111329", "111337", "111345", "111354"}
                                    else handlers.END_REWARD_CLAIM)
                    self.click.assert_called_once()
                    self.assertEqual(self.click.call_args.args[1:3], expected[:2])
        for p in Path("debug").glob("run*/06_TEAM_SELECT.png"):
            self.assertFalse(handlers.lobby_navigation(s, imread_unicode(p)))

    def test_offline_cache_isolation(self):
        screen = Screen.__new__(Screen)
        screen.region, screen._locs = self.region, {}
        with patch.dict(os.environ, LIMBUS_OFFLINE="1"), patch.object(Path, "write_text") as write:
            screen._save_locs()
            write.assert_not_called()

    def test_legacy_double_hole(self):
        from bot import hole_battle
        root = Path("debug")
        files = [root / f"live_double_hole_{tag}.png" for tag in
                 ("team", "first_ego", "start_gift", "observe_both", "first_prep", "turn_not_started")]
        if not all(p.exists() for p in files):
            self.skipTest("local double-hole captures not present")
        profiles.use("double_hole")
        self.addCleanup(profiles.use, "normal")
        self.enterContext(patch.object(Screen, "_find_window", return_value=self.region))
        self.enterContext(patch.object(Screen, "_load_locs"))
        self.enterContext(patch("bot.screen.mss.mss"))
        self.enterContext(patch.object(Screen, "grab", side_effect=AssertionError("live grab")))
        s = Screen()
        team, ego, gift, observed, ready, waiting = map(imread_unicode, files)
        self.assertTrue(handlers.team_ok(s, team))
        self.assertFalse(handlers.lobby_navigation(s, team))
        self.assertIsNotNone(hole_battle._named_ego(s, ego, "파우스트"))
        self.assertTrue(hole_battle._start_ready(s, ready))
        self.assertFalse(hole_battle._start_ready(s, waiting))
        s.grab, s.wait_for = Mock(return_value=gift), Mock(return_value=False)
        with patch.object(controls, "hover"):
            handlers.on_ego_keyword(s)
        self.click.assert_called_once()
        self.assertAlmostEqual(self.click.call_args.args[2], 706, delta=10)
        self.click.reset_mock()
        handlers._on_observe_grid(s, observed, profiles.current().observe_gifts)
        self.assertEqual(self.click.call_args.args[1:3], (1650, 862))

    def test_title_guard(self):
        for title, expected in [("화상·진동 #1", True), ("화상·진동 #12", False), ("진동 침잠", False)]:
            with patch.object(ocr, "read", return_value=[ocr.Line(title, 0, 0, 50, 30)]):
                self.assertEqual(handlers.team_ok(self.s, self.frame), expected)

    def test_unknown_bench_grade_ignored(self):
        with patch.object(handlers, "read_check_grades", return_value=[2]+[0]*11), \
                patch.object(handlers, "_bench_portraits", return_value=[2]):
            handlers.pick_check_personality(self.s, self.frame)
            self.assertEqual(self.click.call_args_list[0].args[1], handlers.PORTRAIT_X[0])

    def test_zoomed_grade(self):
        line = ocr.Line("매우 높음", handlers.PORTRAIT_X[5]-30, 910, 60, 25)
        with patch.object(ocr, "read", return_value=[line]):
            handlers.pick_check_personality(self.s, self.frame)
        self.assertEqual(self.click.call_args_list[0].args[1], handlers.PORTRAIT_X[5])

    def test_choice_instead_of_blind_pick(self):
        self.s.find.return_value = None
        with patch.object(handlers, "_check_zero_streak", 4), patch.object(events, "choose") as choose, \
                patch.object(ocr, "read", side_effect=[[], [ocr.Line("선택지", 0, 0, 50, 20)]]):
            handlers.pick_check_personality(self.s, self.frame)
            choose.assert_called_once()
            self.click.assert_not_called()

    def test_reward_cooldown_keeps_popup_active(self):
        self.s.has_template.return_value = False
        claim = [ocr.Line("수령포기", 0, 0, 50, 20)]
        ok = [ocr.Line("보상을 수령하시겠습니까", 0, 0, 50, 20)]
        with patch.object(ocr, "read", side_effect=[[], claim, [], ok]):
            for _ in range(3):
                handlers.on_run_complete(self.s)
        self.assertEqual([c.args[1:3] for c in self.click.call_args_list],
                         [handlers.END_REWARD_CLAIM[:2], handlers.END_REWARD_CONFIRM[:2]])

    def test_fusion_realign_and_ambiguity(self):
        icon = np.random.default_rng(2).integers(0, 256, (32, 32), dtype=np.uint8)
        def item(y, image=icon):
            return fusion_ui.Item(1, 1305, y, 2, "burn", image)
        for views, expected in [([[item(391)]], (1305, 391)),
                                ([[item(391, 255-icon)], [item(529)]], (1305, 529)),
                                ([[item(391), item(666)]]*2, None)]:
            with patch.object(fusion_ui, "_down_to"), patch.object(fusion_ui, "_calm_grab"), \
                    patch.object(fusion_ui, "_visible", side_effect=views), patch.object(diagnostics, "evidence"):
                self.assertEqual(fusion_ui._goto(self.s, item(528)), expected)

    def test_fusion_realign_rechecks_rest_of_view(self):
        icon = np.zeros((32, 32), np.uint8)
        items = [fusion_ui.Item(1, x, 528, 2, None, icon) for x in (1029, 1167, 1305)]
        plan = fusion.Plan("burn", [fusion.Gift(i, 2, None) for i in range(3)], "")
        for shift, lookups in ((-137, 3), (0, 1)):
            self.click.reset_mock()
            with patch.object(fusion_ui, "_goto", side_effect=lambda s, it: (it.x, it.y + shift)) as goto, \
                    patch.object(fusion_ui, "_dismiss"), patch.object(fusion_ui, "_do_fuse", return_value="잔불"), \
                    patch.object(fusion_ui, "expected_tier", return_value=3), \
                    patch.object(fusion_ui, "expected_is_burn", return_value=True):
                self.assertEqual(fusion_ui.run_plan(self.s, plan, items, []), "잔불")
            self.assertEqual([c.args[1:3] for c in self.click.call_args_list],
                             [(it.x, 528 + shift) for it in items])
            self.assertEqual(goto.call_count, lookups)

    def test_short_result_name_partial_reads(self):
        line = lambda t: [ocr.Line(t, 0, 0, 1, 1)] if t else []
        for reads, expected in [(("진", "", "진혼"), "진혼"), (("진훈", "", "진혼"), "진혼"),
                                (("진훈", "진혼"), "진혼"), (("진훈", "", "혼"), "진훈"),
                                (("진혼++", ""), "진혼++"), (("불꽃의 편린", ""), "불꽃의 편린")]:
            with self.subTest(reads=reads), patch.object(ocr, "read", side_effect=[line(t) for t in reads]) as read:
                self.assertEqual(fusion_ui.read_result_name(self.s, self.frame), expected)
                self.assertEqual(read.call_count, len(reads))

    def test_weekly_bonus_not_claimed_while_fading_in(self):
        def popup(value):
            frame = self.frame.copy()
            x1, y1, x2, y2 = handlers.WEEKLY_BONUS_SLOTS[0]
            frame[y1:y2, x1:x2] = value
            return frame
        self.s.has_template.return_value = False
        claim = [ocr.Line("수령포기", 0, 0, 50, 20)]
        # 켜진 칸(200)이 어둡게(80) 시작해 밝아진다. 첫 처리는 수령하지 않고, 다음 처리에서 끈 뒤 수령한다.
        self.s.grab.side_effect = [popup(80), popup(200), popup(200), popup(52), popup(52)]
        with patch.object(ocr, "read", side_effect=[[], claim, [], claim]):
            handlers.on_run_complete(self.s)
            self.click.assert_not_called()
            handlers.on_run_complete(self.s)
        self.assertEqual([c.args[1:3] for c in self.click.call_args_list],
                         [(837.5, 376.0), handlers.END_REWARD_CLAIM[:2]])

    def test_recovery_focuses_game_before_escape(self):
        r = runner.Runner.__new__(runner.Runner)
        r.screen, r._state, r._state_since, r._stuck_count = self.s, State.EVENT, 0, 1
        with patch.object(situation, "read_lines", return_value=[]), patch.object(controls, "press") as press:
            self.s.attach_mock(press, "press")
            self.assertTrue(r._check_stuck())
        names = [c[0] for c in self.s.mock_calls]
        self.assertLess(names.index("focus"), names.index("press"))

    def test_black_transition_and_ocr_map(self):
        self.assertEqual(situation.infer(self.s, self.frame, []), State.LOADING)
        with patch.object(handlers, "detect_state", return_value=State.UNKNOWN), \
                patch.object(situation, "infer", side_effect=[State.MAP, State.SHOP]):
            self.assertTrue(handlers._still_on_map(self.s, self.frame))
            self.assertFalse(handlers._still_on_map(self.s, self.frame))
        self.click.assert_not_called()

    def test_zoomed_enter_button(self):
        lines = [("2층탐사중", 160, 140)]
        with patch.object(ocr, "read", return_value=[ocr.Line("기입장", 1650, 800, 50, 25)]):
            self.assertEqual(situation.infer(self.s, self.frame, lines), State.NODE_PANEL)

    def test_unconnected_map_clicks(self):
        paths = sorted(Path("debug/sessions").glob("20261219_*/screens/*mapclick_before.png"))
        if not paths:
            self.skipTest("local map captures not present")
        self.enterContext(patch.object(Screen, "_find_window", return_value=self.region))
        self.enterContext(patch.object(Screen, "_load_locs"))
        self.enterContext(patch("bot.screen.mss.mss"))
        screen = Screen()
        for p in paths:
            frame = imread_unicode(p)
            screen.grab = Mock(return_value=frame)
            self.assertFalse(handlers._click_node(screen, 1087, 748, 2))
            self.click.assert_not_called()
            fb = handlers.mapgraph._bright(frame)
            points = handlers._connected_steps(screen, fb, (705, 428.5), 2)
            self.assertAlmostEqual(points[0][1], 428.5, delta=10)

    def test_map_delayed_panel(self):
        self.s.wait_for.return_value = False
        with patch.object(controls, "cursor", return_value=(0, 0)), \
                patch.object(handlers.mapgraph, "find_train_in", return_value=None), \
                patch.object(handlers, "detect_state", return_value=State.NODE_PANEL):
            self.assertTrue(handlers._click_node(self.s, 1087, 748, 2))
            self.click.assert_called_once()

    def test_hotkey_fallback_cleanup(self):
        with patch.object(runner, "keyboard") as kb, patch.object(runner, "Screen", return_value=self.s), \
                patch.object(runner, "validate_templates"), patch.object(controls, "refresh_rhythm"):
            kb.add_hotkey.side_effect = [AttributeError("blocking_hotkeys"), RuntimeError("registration failed")]
            with self.assertRaisesRegex(RuntimeError, "registration failed"):
                runner.Runner()
            kb.on_press_key.return_value.assert_called_once()
            self.s.close.assert_called_once()

    def test_interrupted_session_is_read_only(self):
        with TemporaryDirectory() as root, patch.object(read_diagnostics, "process_alive", return_value=False):
            folder = Path(root)
            path = folder / "summary.json"
            path.write_text(json.dumps(dict(status="running", pid=55)), encoding="utf8")
            (folder / "trace.jsonl").write_text('{"at":"t","runs_done":2}'+chr(10)+'{"seq":', encoding="utf8")
            summary, _ = read_diagnostics.load(folder)
            self.assertEqual(summary["status"], "interrupted")
            self.assertEqual(summary["runs_done"], 2)
            self.assertEqual(json.loads(path.read_text())["status"], "running")
