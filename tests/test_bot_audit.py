"""Offline regression tests. All game frames and input boundaries are substituted."""
import os
import queue
import subprocess
import shutil
import sys
import tempfile
import uuid
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import numpy as np

os.environ["LIMBUS_OFFLINE"] = "1"
import config
from bot import (controls, digits, events, fusion, fusion_ui, gifticon, handlers, hole_battle, imgio,
                 mapgraph, navigator, ocr, profiles, runner, scene, shop, situation, states, theme)
from bot.screen import Screen
from bot.states import State
from tools import check, watch


class Audit(unittest.TestCase):
    def mock(self, obj, name, **kwargs):
        return self.enterContext(patch.object(obj, name, **kwargs))

    def setUp(self):
        self.s = Mock(spec=Screen)
        self.s.scale = 1.0
        self.s.region = dict(left=0, top=0, width=1920, height=1080)
        self.frame = np.zeros((1080, 1920, 3), np.uint8)
        self.s.grab.return_value = self.frame
        self.s.find.return_value = None
        self.s.exists.return_value = False
        self.ocr = self.mock(ocr, "read", return_value=[])
        self.bright = self.mock(ocr, "read_bright", return_value=[])
        self.click = self.mock(controls, "click_at")
        self.mock(controls, "click_match")
        self.mock(controls, "hover")
        self.scroll = self.mock(controls, "scroll")
        self.mock(controls, "_user32")
        self.pdi = self.mock(controls, "pdi")
        self.mock(runner, "keyboard")
        self.mock(runner.time, "sleep")
        self.enterContext(patch.object(config, "DEBUG", False))
        self.enterContext(patch.object(theme.run, "owned", set()))
        self.enterContext(patch.object(theme.run, "packs", {}))
        self.enterContext(patch.object(theme.run, "floor", None))
        self.enterContext(patch.object(shop, "run", shop.RunShop()))
        self.enterContext(patch.object(mapgraph, "plan", None))
        handlers.reset_session()
        controls.gate.reset()
        controls.reset_rhythm()
        self.enterContext(patch.object(config, "HESITATE_PROB", 0.0))
        self.addCleanup(controls.gate.reset)
        self.addCleanup(controls.reset_rhythm)

    def temp_folder(self):
        folder = Path(__file__).parent / uuid.uuid4().hex
        folder.mkdir()
        self.addCleanup(shutil.rmtree, folder)
        return folder

    def launcher_window(self):
        """실행기 모듈과 숨긴 창. Windows에서는 건너뛰지 않으므로 창을 못 만들면 그대로 실패함."""
        if sys.platform != "win32":
            try:
                import tkinter
                tkinter.Tk().destroy()
            except ModuleNotFoundError:
                self.skipTest("tkinter가 설치되지 않아 실행기 창을 만들 수 없음")
            except tkinter.TclError as exc:
                self.skipTest(f"디스플레이가 없어 실행기 창을 만들 수 없음: {exc}")
        import launcher
        root = launcher.tk.Tk()
        root.withdraw()
        return launcher, root

    def test_unicode_io_and_bounds(self):
        root = self.temp_folder()
        path = Path(root, "한글폴더", "테스트이미지.png")
        self.assertTrue(imgio.imwrite_unicode(path, self.frame[:8, :16]))
        np.testing.assert_array_equal(imgio.imread_unicode(path), self.frame[:8, :16])
        self.assertFalse(imgio.imwrite_unicode(path, self.frame[:0]))
        path.write_bytes(b"")
        self.assertIsNone(imgio.imread_unicode(path))
        self.assertIsNone(imgio.imread_unicode(path.with_suffix(".missing")))
        self.assertEqual(imgio.clamp_box(self.frame, (-5, -8, 3000, 4000)), (0, 0, 1920, 1080))
        self.assertIsNone(imgio.clamp_box(self.frame, (-20, 0, -2, 7)))

    def test_double_hole_fast_forward_releases_before_next_turn(self):
        self.mock(profiles, "current", return_value=profiles.DOUBLE_HOLE)
        self.mock(controls, "move")
        self.mock(handlers, "_ego_overclock_visible", side_effect=[True, True, True, False])

        handlers.on_battle_running(self.s)

        self.assertEqual(self.pdi.mock_calls, [call.mouseDown(), call.mouseUp()])

    def test_double_hole_fast_forward_releases_on_stop(self):
        self.mock(profiles, "current", return_value=profiles.DOUBLE_HOLE)
        self.mock(controls, "move")
        self.mock(handlers, "_ego_overclock_visible", return_value=True)
        self.pdi.mouseDown.side_effect = controls.gate.stop

        with self.assertRaises(controls.StopBot):
            handlers.on_battle_running(self.s)

        self.pdi.mouseUp.assert_called_once_with()

    def test_no_hold_for_normal_attacks_or_expired_ego(self):
        self.mock(controls, "move")
        for mode in ("normal", "hard", "hole", "double_hole"):
            with patch.object(profiles, "current", return_value=profiles.PROFILES[mode]):
                handlers.on_battle_running(self.s)
        with patch.object(profiles, "current", return_value=profiles.DOUBLE_HOLE), \
                patch.object(handlers, "_ego_overclock_visible", side_effect=[True, False]):
            handlers.on_battle_running(self.s)
        self.pdi.mouseDown.assert_not_called()

    def test_overclock_visual_gate(self):
        frames = sorted(Path("debug").glob("live_double_hole_confirmed_ego_[0-9][0-9].png"))
        if not frames:
            self.skipTest("local E.G.O. frames unavailable")
        with patch.object(handlers, "is_state", return_value=True):
            for path in frames:
                self.s.grab.return_value = imgio.imread_unicode(path)
                self.assertEqual(handlers._ego_overclock_visible(self.s), int(path.stem[-2:]) >= 28)

    def test_empty_crops(self):
        f = self.frame[:0]
        self.assertFalse(fusion_ui._icon(f, -5, -5, 1).size)
        self.assertIsNone(fusion_ui._keyword(f, -5, -5, 1))
        self.assertEqual(gifticon.roman(f, (-50, -50, 6, 6)), 0)
        self.assertEqual(gifticon.tier(f, 0, 0), 0)
        self.assertFalse(gifticon.shop_icon(f, 0, 0).size)
        self.assertEqual(gifticon.match_upgrade_slot(f, f, 1, 1), 0)
        self.s.grab.return_value = f
        self.assertEqual(fusion_ui.expected_tier(self.s), 0)
        self.assertFalse(fusion_ui.wish_on(self.s))
        self.assertIsNone(fusion_ui._thumb(self.s, f))
        self.assertEqual(fusion_ui.read_result_name(self.s, f), "")
        self.assertEqual(handlers.read_check_grades(self.s, f), [0] * 12)
        self.assertEqual(handlers._card_change(self.s, f, f, (0, 0)), 0)
        self.assertIsNone(theme.ocr_floor(f, theme.FLOOR_TITLE_BOX, 1))
        self.assertIsNone(digits.read(f, (1, 1, 5, 5)))

    def test_fusion_open_and_recipe(self):
        for ok in (False, True):
            self.s.wait_for.return_value = ok
            self.assertIs(fusion_ui.open_window(self.s), ok)
        self.mock(fusion_ui, "_to_top")
        self.mock(fusion_ui, "clear_slots")
        plan = fusion.Plan("recipe", [fusion.Gift(0, 3, None)], "")
        with self.assertLogs(fusion_ui.log, "WARNING") as logged:
            result = fusion_ui.run_plan(self.s, plan, [], [SimpleNamespace(x=100, y=100)])
        self.assertIsNone(result)
        self.assertIn("조합식", logged.output[0])

    def test_fusion_shift_with_changed_header(self):
        x, y, end, bottom = fusion_ui.LIST_BOX
        prev = self.frame.copy()
        data = np.random.default_rng(37).integers(0, 255, prev[y:bottom, x:end].shape, np.uint8)
        prev[y:bottom, x:end] = data
        self.frame[y+140:bottom-75, x:end] = data[215:]
        self.assertEqual(fusion_ui._shift(self.s, prev, self.frame), 75)

    def test_result_name_and_wish(self):
        # 글자가 없는 칸은 두 번만 읽고, 짧은 이름은 글자를 두 번 붙인 그림으로 한 번 더 읽는다
        self.ocr.side_effect = [[], []]
        self.assertEqual(fusion_ui.read_result_name(self.s, self.frame), "")
        x, y = fusion_ui.RESULT_NAME_BOX[:2]
        self.frame[y+40:y+60, x+100:x+150] = 220
        line = lambda t: [ocr.Line(t, 0, 0, 1, 1)] if t else []
        for reads, expected in [(("", "", "지호 진혼"), "진혼"), (("진훈", "", "진혼 진혼"), "진혼"),
                                (("", "", "진보 진보"), ""), (("", "", "지호 진호"), ""),
                                (("진훈", "", ""), "진훈"), (("진혼++", ""), "진혼++"), (("불꽃의 편린", ""), "불꽃의 편린"),
                                (("프및가나다라", "편광"), "편광")]:
            with self.subTest(reads=reads):
                self.ocr.reset_mock()
                self.ocr.side_effect = [line(t) for t in reads]
                self.assertEqual(fusion_ui.read_result_name(self.s, self.frame), expected)
                self.assertEqual(self.ocr.call_count, len(reads))
        self.frame[:] = 0
        self.ocr.side_effect = None
        self.ocr.return_value = [ocr.Line("확률", 0, 0, 1, 1)]
        with self.assertLogs(fusion_ui.log, "WARNING"):
            fusion_ui.set_wish(self.s, True)
        self.assertEqual(self.click.call_count, 2)

    def test_purchase_evidence_and_ownership(self):
        cost = self.mock(shop, "cost")
        item = shop.Item(0, fusion.SHARD, "burn", 4, 935, 397)
        cost.side_effect = [None, None, None]
        self.assertFalse(shop._buy(self.s, item, self.frame))
        self.assertFalse(theme.run.owned)
        self.s.exists.return_value = True
        cost.side_effect = [None, None, None]
        self.assertTrue(shop._buy(self.s, item, self.frame))
        self.assertEqual(theme.run.owned, {fusion.SHARD})

    def test_buy_priority_recomputes_shard(self):
        items = [shop.Item(0, fusion.SHARD, "burn", 4, 935, 397), shop.Item(1, "재료", None, 3, 1167, 397)]
        self.mock(shop, "_clean_frame", return_value=self.frame)
        self.mock(shop, "read_items", return_value=items)
        self.mock(shop, "cost", side_effect=[600, 600, 330, 330])
        shop.buy_priority(self.s)
        self.assertEqual([b.name for b in shop.run.bought], [fusion.SHARD])

    def test_upgrade_skips_failed_candidate(self):
        self.mock(shop, "_upgrade_candidates", return_value=[(1025, 385, 4), (1163, 385, 3)])
        self.mock(shop, "cost", return_value=300)
        # 첫 후보: ++ 를 고를 수 없음 → 취소, 둘째 후보: 150 쓰고 성공
        self.mock(shop, "_upg_dialog", side_effect=[(True, False, 100)] * 2 + [(True, True, 150)])
        self.mock(shop, "_upg_cost", return_value=150)
        self.mock(shop, "_text", return_value="강화취소")
        self.mock(fusion_ui, "read_result_name", side_effect=["가상++", "다른+"])
        at = self.mock(shop, "_at")
        shop.upgrade_burn(self.s)
        self.assertIn(call(self.s, "upg_cancel", 0.5), at.call_args_list)
        self.assertEqual(sum(c.args[1] == "upg_ok" for c in at.call_args_list), 1)
        self.assertEqual(theme.run.owned, {"가상", "다른"})
        self.assertEqual(len(shop.run.upgraded), 1)
        self.scroll.assert_called_once()

    def test_leave_requires_dialog(self):
        for name in ("buy_priority", "close_popup", "fuse_all"):
            self.mock(shop, name)
        self.mock(shop, "cost", return_value=0)
        self.mock(controls, "park")
        at = self.mock(shop, "_at")
        title = self.mock(shop, "_text", side_effect=["", "", "", "상점에서"])
        for expected in (False, True):
            at.reset_mock()
            shop.on_shop(self.s)
            self.assertEqual(at.call_args_list.count(call(self.s, "leave", 0.6)), 2)
            self.assertEqual(call(self.s, "leave_ok", 0.05) in at.call_args_list, expected)
        self.assertEqual(title.call_count, 4)

    def test_gift_retry_and_ownership(self):
        self.mock(handlers, "wait_still", return_value=self.frame)
        self.mock(handlers, "read_gift_cards", return_value=[(300, handlers.FIRST_GIFT), (600, fusion.SHARD)])
        self.mock(handlers, "gift_count", side_effect=[(0,2),(0,2),(0,2),(1,2),(1,2),(2,2)])
        pick = self.mock(handlers, "click_card", side_effect=[False, False, True, False, True])
        handlers.on_theme_gift_choice(self.s)
        self.assertFalse(theme.run.owned)
        for _ in range(2):
            self.click.assert_not_called()
            handlers.on_theme_gift_choice(self.s)
        self.assertEqual(theme.run.owned, {handlers.FIRST_GIFT, fusion.SHARD})
        self.assertEqual(pick.call_count, 5)
        self.click.assert_called_once()

    def make_runner(self):
        self.mock(runner, "Screen", return_value=self.s)
        self.mock(runner.memory, "save_if_changed")
        self.mock(runner, "premove")
        return runner.Runner()

    def test_inferred_completion_limits(self):
        r = self.make_runner()
        detect = self.mock(runner, "detect_state", side_effect=[State.UNKNOWN, State.LOADING, State.UNKNOWN, State.LOBBY, State.UNKNOWN])
        self.mock(handlers, "resolve_unknown", return_value=State.RUN_COMPLETE)
        done = Mock()
        with patch.dict(runner.HANDLERS, {State.RUN_COMPLETE: done}), patch.object(config, "MAX_RUNS", 1):
            r._loop()
            self.assertEqual(r.runs_done, 1)
            self.assertEqual(done.call_args_list, [call(self.s), call(self.s)])
            r.running = True
            with patch.object(config, "STOP_AT", {"RUN_COMPLETE"}):
                r._loop()
            self.assertEqual(done.call_count, 2)
            self.assertEqual(detect.call_count, 5)

    def test_long_shop_transition(self):
        r = self.make_runner()
        self.mock(runner, "detect_state", side_effect=[State.SHOP, State.MAP])
        clock = self.mock(runner.time, "time", return_value=120)
        r.watchdog = runner.watchdog.Watchdog(120)
        def shopping(screen):
            clock.return_value += runner.watchdog.STAGE_LIMIT[runner.watchdog.SHOP] + 60
        with patch.dict(runner.HANDLERS, {State.SHOP: shopping, State.MAP: lambda s: r.stop()}):
            r._loop()
        self.s.save_debug.assert_not_called()

    def test_stuck_recovery_and_defeat(self):
        r = self.make_runner()
        mapgraph.plan = object()
        self.mock(situation, "read_lines", return_value=[("닫기", 600, 700)])
        r._state = State.MAP
        r.watchdog.observe(State.MAP, 0)
        steps = [r.watchdog.check(now) for now in (91, 100, 122)]
        self.assertIsNone(steps[1])                     # 복구 단계 사이에는 간격을 둔다
        self.assertFalse(r._recover(steps[0]))          # 1단계는 다시 인식하기만 한다
        self.assertIsNone(mapgraph.plan)
        self.click.assert_not_called()
        self.assertTrue(r._recover(steps[2]))           # 2단계는 안전 버튼
        self.click.assert_called_once()
        self.assertEqual(self.s.refresh_window.call_count, 2)
        self.assertIs(situation.infer(self.s, self.frame, [("탐사패배", 1, 1), ("보상수령", 2, 2)]), State.DEFEAT)

    def test_event_group_and_risk(self):
        lines = [ocr.Line("첫번째", 4, 10, 10, 8), ocr.Line("두번째", 5, 63, 10, 8)]
        self.assertEqual(len(events._group(lines, 0.667)), 2)
        rule = profiles.current().events
        for rate, expected in [("49%", 50), ("매우 낮음", 50), ("50%", 200), ("100%", 200)]:
            c = events.Choice("판정", [f"성공 확률 {rate} 코스트 획득 실패 피해"])
            self.assertEqual(events.score(c, rule)[0], expected)

    def test_event_fuzzy_read_and_click(self):
        titles = ["조용하게 지나간다", "조용하계 지나간다"]
        def line(i):
            return [ocr.Line(titles[i], 0, 400, 100, 20)]
        self.ocr.side_effect = [line(0), line(1)]
        self.assertEqual(len(events.read_choices(self.s)), 1)
        self.mock(events, "read_choices", return_value=[events.Choice(titles[0])])
        self.mock(events, "_log")
        click = self.mock(controls, "click")
        self.ocr.side_effect = [[], [], line(1), [], [], [], [], line(1)]
        self.assertTrue(events.choose(self.s))
        click.assert_called_once()

    def test_reward_card_scaled_noise(self):
        self.s.scale = 0.667
        self.mock(handlers, "wait_still", return_value=self.frame)
        self.mock(handlers, "wait_gone")
        pick = self.mock(handlers, "click_card_then_confirm")
        texts = [(310, "1"), (465, "12"), (620, "기프트"), (775, "화상")]
        self.bright.return_value = [ocr.Line(t, x*self.s.scale, 350, 0, 4) for x,t in texts]
        roman = self.mock(gifticon, "roman", return_value=2)
        handlers.on_reward_card(self.s)
        self.assertEqual(roman.call_count, 2)
        self.assertAlmostEqual(pick.call_args.args[1], 775)

    def test_node_step_bound_and_back_wait(self):
        mapgraph.plan = SimpleNamespace(step=2, done=True)
        self.mock(navigator, "wait_gone", return_value=True)
        handlers.on_node_panel(self.s)
        handlers.nav.commit()
        self.assertEqual(mapgraph.plan.step, 2)
        self.s.find.side_effect = [None, True]
        handlers._unknown_since = 1
        change = self.mock(handlers, "change", side_effect=[0, 2])
        self.mock(handlers, "detect_state", return_value=State.UNKNOWN)
        handlers.on_unknown(self.s)
        self.assertEqual(change.call_count, 2)

    def test_digits_scale_and_bright_retry(self):
        crop = np.zeros((12, 12, 3), np.uint8)
        crop[1:9, 1:3] = 255
        self.assertFalse(digits.segment(crop))
        self.assertEqual(len(digits.segment(crop, scale=0.667)), 1)
        self.ocr.side_effect = [[], [ocr.Line("49", 0, 0, 0, 0)]]
        self.assertEqual(digits.read(crop, (0, 0, 12, 12)), 49)
        self.assertEqual(self.ocr.call_args.kwargs["upscale"], 3)

    def test_theme_save_and_resize_caches(self):
        self.s.scale = 0.5
        self.s.has_template.return_value = False
        self.mock(theme, "ocr_floor", return_value=2)
        d = self.temp_folder()
        self.s.learn = lambda name, img: Screen.learn(self.s, name, img)
        self.s._templates, self.s._tcache = {}, {}
        with patch.object(config, "LEARNED_DIR", d):
            self.assertEqual(theme.detect_floor(self.s, self.frame), 2)
            tpl = imgio.imread_unicode(Path(d, "theme/floor_2.png"))
            x,y,x2,y2 = [int(v*.5) for v in theme.FLOOR_BOX]
            self.assertEqual(tpl.shape[:2], ((y2-y)*2, (x2-x)*2))
        self.s._find_window.return_value = dict(self.s.region, width=1280, height=720)
        self.s._tcache = {"test": 42}
        mapgraph._bt_cache["test"] = 42
        Screen.refresh_window(self.s)
        self.assertEqual(self.s._tcache, {})
        self.assertFalse(mapgraph._bt_cache)
        self.assertIsNone(self.s._fkey)
        self.s._load_locs.assert_called_once()

    def test_drag_pause_stop_and_key_release(self):
        self.mock(controls, "cursor", return_value=(100, 100))
        self.mock(controls, "move")
        self.mock(controls, "_segment", return_value=[(100, 100, 0)])
        def pause():
            controls.gate.paused = True
        self.pdi.mouseDown.side_effect = pause
        def resume(delay):
            if delay == 0.1 and not controls._drag_state.held:
                self.assertTrue(self.pdi.mouseUp.called)
                controls.gate.paused = False
        with patch.object(controls.time, "sleep", side_effect=resume):
            controls.drag(100, 100, 150, 150)
        self.pdi.mouseUp.assert_called_once()
        self.pdi.mouseDown.side_effect = controls.gate.stop
        with self.assertRaises(controls.StopBot):
            controls.drag_path([(100,100), (150,150)])
        self.assertEqual(self.pdi.mouseUp.call_count, 2)
        controls.gate.reset()
        with patch.object(controls.time, "sleep", side_effect=controls.StopBot), self.assertRaises(controls.StopBot):
            controls.press("p")
        self.pdi.keyUp.assert_called_once_with("p")

    def test_park_outside_avoid(self):
        self.mock(controls, "cursor", return_value=(90, 300))
        move = self.mock(controls, "move")
        self.mock(controls.random, "gauss", return_value=30)
        controls.park(self.s.region, [(100, 100, 400, 400)])
        self.assertEqual(move.call_args.args, (90, 300))

    def test_ocr_timeout_and_restart(self):
        engine = ocr._Engine(timeout=0.001)
        engine._lines = queue.Queue()
        proc = engine._p = Mock()
        proc.poll.return_value = None
        proc.wait.side_effect = [subprocess.TimeoutExpired("ocr", 1.5), 0]
        with self.assertRaises(TimeoutError):
            engine._line(0)
        self.assertIsNone(engine._p)
        proc.terminate.assert_called_once()
        with patch.object(engine, "_start", side_effect=RuntimeError("restart")) as start:
            with self.assertRaisesRegex(RuntimeError, "restart"):
                engine.raw(self.frame)
            self.assertEqual(start.call_count, ocr.ATTEMPTS)

    @unittest.skipUnless(hasattr(subprocess, "CREATE_NO_WINDOW"),
                         "Windows 전용: launcher_alive()가 쓰는 subprocess.CREATE_NO_WINDOW가 없음")
    def test_diagnostic_process_and_skips(self):
        self.assertTrue("cost_digits/0".startswith(scene.SKIP_GROUPS))
        proc = self.mock(check.subprocess, "run", return_value=SimpleNamespace(stdout="1"))
        self.assertTrue(check.launcher_alive())
        query = proc.call_args.args[0][-1]
        for word in ("MirrorHelper.exe", "LimbusMacro.exe", "python%", "launcher.py", "main.py"):
            self.assertIn(word, query)

    def test_lunacy_korean_deny_word(self):
        self.assertIn("광기", situation.DENY_WORDS)
        lines = [("광기100소모", 960, 500), ("확인", 960, 740)]
        self.assertIsNone(situation.safe_button(lines))

    def test_weekly_bonus_normal_vs_hard(self):
        self.assertFalse(profiles.NORMAL.use_weekly_bonus)
        self.assertTrue(profiles.HARD.use_weekly_bonus)

        def make_reward_frame(states_3):
            f = np.full((1080, 1920, 3), 15, np.uint8)
            val = {"on": (18, 174, 200), "off": (35, 44, 52), "disabled": (12, 15, 16)}
            for box, st in zip(handlers.WEEKLY_BONUS_SLOTS, states_3):
                x1, y1, x2, y2 = box
                f[y1:y2, x1:x2] = val[st]
            return f

        # Verify classification on real screenshots if present
        p_on = Path("debug/013220_ocr_RUN_COMPLETE.png")
        p_off = Path("debug/013316_ocr_RUN_COMPLETE.png")
        if p_on.exists() and p_off.exists():
            f_on = imgio.imread_unicode(p_on)
            f_off = imgio.imread_unicode(p_off)
            self.assertEqual([handlers._weekly_slot_state(f_on, b, 1.0) for b in handlers.WEEKLY_BONUS_SLOTS],
                             ["on", "disabled", "disabled"])
            self.assertEqual([handlers._weekly_slot_state(f_off, b, 1.0) for b in handlers.WEEKLY_BONUS_SLOTS],
                             ["off", "disabled", "disabled"])

        # Normal mode: turns ON slot OFF before clicking claim
        def popup(before, after):       # 첫 클릭(토글)에 바뀌는 창
            clicks = self.mock(controls, "click_at")
            self.s.grab = Mock(side_effect=lambda: make_reward_frame(after if clicks.called else before))
            return clicks

        profiles.use("normal")
        self.mock(ocr, "read", side_effect=[[], [ocr.Line("수령포기", 600, 810, 100, 30)]])
        clicks = popup(["on", "disabled", "disabled"], ["off", "disabled", "disabled"])
        handlers.on_run_complete(self.s)
        self.assertEqual(clicks.call_count, 2)
        self.assertAlmostEqual(clicks.call_args_list[0].args[1], 837.5, delta=1.0)
        self.assertEqual(clicks.call_args_list[1].args[1:3], handlers.END_REWARD_CLAIM[:2])

        # Normal mode confirmation popup: clicks CONFIRM
        self.mock(ocr, "read", side_effect=[[ocr.Line("주간 추가 보상 기회를 사용하지 않고 수령하시겠습니까?", 960, 500, 400, 40)]])
        clicks = self.mock(controls, "click_at")
        handlers.on_run_complete(self.s)
        self.assertEqual(clicks.call_args.args[1:3], handlers.END_REWARD_CONFIRM[:2])

        # Hard mode: turns clickable OFF slots ON, skips disabled slot, then claims
        profiles.use("hard")
        self.mock(ocr, "read", side_effect=[[], [ocr.Line("수령포기", 600, 810, 100, 30)]])
        clicks = popup(["on", "off", "disabled"], ["on", "on", "disabled"])
        handlers.on_run_complete(self.s)
        self.assertEqual(clicks.call_count, 2)
        self.assertAlmostEqual(clicks.call_args_list[0].args[1], 988.5, delta=1.0)
        self.assertEqual(clicks.call_args_list[1].args[1:3], handlers.END_REWARD_CLAIM[:2])

        # Hard mode confirmation popup: clicks CANCEL to go back and turn bonus ON
        self.mock(ocr, "read", side_effect=[[ocr.Line("주간 추가 보상 기회를 사용하지 않고 수령하시겠습니까?", 960, 500, 400, 40)]])
        clicks = self.mock(controls, "click_at")
        handlers.on_run_complete(self.s)
        self.assertEqual(clicks.call_args.args[1:3], handlers.END_REWARD_CANCEL[:2])
        profiles.use("normal")

    def test_shop_fusion_close_tier_and_dedup(self):
        # 1) fuse_all closes directly without clicking the 3 fusion slots
        self.mock(fusion_ui, "is_open", return_value=True)
        self.mock(fusion_ui, "select_keyword")
        self.mock(fusion_ui, "read_inventory", return_value=([], []))
        clear = self.mock(fusion_ui, "clear_slots")
        clicks = self.mock(controls, "click_at")
        shop.fuse_all(self.s)
        clear.assert_not_called()
        self.assertEqual(clicks.call_count, 1)
        self.assertEqual(clicks.call_args.args[1:3], fusion_ui.BTN["close"][:2])

        # 2) clear_slots performs zero clicks when slots are already empty
        self.mock(fusion_ui, "expected_tier", return_value=0)
        clicks = self.mock(controls, "click_at")
        fusion_ui.clear_slots(self.s)
        clicks.assert_not_called()

        # 3) IV tier on real shop screenshot (비밀 유지 서약서) is read as 4, not 2
        p_shop = Path("debug/shop_kw/162508_1_before.png")
        if p_shop.exists():
            img = imgio.imread_unicode(p_shop)
            self.assertEqual(gifticon.tier(img, 935, 627, 1.0), 4)

        # 4) 특별한 상점 screenshot is detected directly as State.SHOP
        p_special = Path("debug/160644_ocr_SHOP.png")
        if p_special.exists():
            real_s = Screen()
            self.assertEqual(states.detect_state_full(real_s, imgio.imread_unicode(p_special)), states.State.SHOP)

        # 5) on_shop skips upgrade_burn when cost < 50 on floor 4+
        theme.run.floor = 5
        self.mock(controls, "park")
        self.mock(shop, "close_popup", return_value=False)
        self.mock(shop, "buy_priority", return_value=set())
        self.mock(shop, "cost", return_value=30)
        self.mock(shop, "fuse_all")
        upg = self.mock(shop, "upgrade_burn")
        shop.on_shop(self.s, leave=False)
        upg.assert_not_called()

    def test_battle_prep_mouse_fallback(self):
        from bot.screen import Match
        ba = self.mock(controls, "battle_auto")
        self.mock(handlers.time, "sleep")
        wg = self.mock(handlers, "wait_gone", side_effect=[False, True])
        cm = self.mock(controls, "click_match")
        pk = self.mock(controls, "park")
        pr = self.mock(controls, "press")
        cl = self.mock(controls, "click")

        # 1) Fast keyboard retry succeeds without touching mouse
        handlers.on_battle_prep(self.s)
        self.assertEqual(ba.call_count, 2)
        cm.assert_not_called()

        # 2) Both keyboard attempts fail -> mouse fallback + park
        ba.reset_mock()
        wg.side_effect = [False, False, False, True]
        m = Match("battle/winrate_button_any", 1526, 819, 0.99, 108, 47)
        self.mock(handlers, "_find_winrate", return_value=m)
        handlers.on_battle_prep(self.s)
        self.assertEqual(ba.call_count, 2)
        cm.assert_called_once_with(m, delay=0.25)
        self.assertEqual(pk.call_count, 2)
        self.assertEqual(pk.call_args.kwargs.get("avoid"), [(1250, 740, 1850, 960)])
        pr.assert_called_once_with("enter", delay=0.2)
        cl.assert_called_once()
        self.assertEqual(cl.call_args.args[:2], (1384, 845))

        p_hover = Path("debug/163625_ocr_BATTLE_RUNNING.png")
        if p_hover.exists():
            real_s = Screen()
            img = imgio.imread_unicode(p_hover)
            self.assertEqual(states.detect_state_full(real_s, img), State.BATTLE_PREP)
            hm = handlers._find_winrate(real_s, img)
            self.assertIsNotNone(hm)
            self.assertAlmostEqual(hm.x, 1526, delta=5)
            self.assertAlmostEqual(hm.y, 819, delta=5)

    def test_runner_stops_on_stop_flag(self):
        with tempfile.TemporaryDirectory() as td:
            with patch.object(config, "DEBUG_DIR", Path(td)):
                Path(td, "stop.flag").write_text("1", encoding="utf-8")
                detect = self.mock(runner, "detect_state", return_value=State.LOBBY)
                for paused in (False, True):
                    r = self.make_runner()
                    r.paused = paused
                    r._loop()
                    self.assertFalse(r.running)
                    self.assertTrue(controls.gate.stopped)
                detect.assert_not_called()

    def test_watchdog_restart_idle_and_halt(self):
        with tempfile.TemporaryDirectory() as td:
            dbg = Path(td) / "debug"
            log_path = Path(td) / "bot.log"
            cmd = [sys.executable, "-c", "import time; time.sleep(30)"]
            w = watch.Watchdog(cmd, debug_dir=dbg, log_path=log_path, stop_timeout=0.2)
            w.start()
            try:
                old_pid = w.proc.pid
                self.assertIsNone(w.proc.poll())

                # 1) restart.flag restarts running child and clears flags
                w.restart_flag.write_text("1", encoding="utf-8")
                self.assertTrue(w.step())
                self.assertIsNotNone(w.proc)
                self.assertNotEqual(w.proc.pid, old_pid)
                self.assertIsNone(w.proc.poll())
                self.assertFalse(w.restart_flag.exists())
                self.assertFalse(w.stop_flag.exists())

                # 2) Unexpected/normal exit without restart.flag enters idle (no auto-restart)
                first_restarted = w.proc
                first_restarted.terminate()
                first_restarted.wait(timeout=5)
                self.assertTrue(w.step())
                self.assertIsNone(w.proc)
                self.assertIn("대기 중", log_path.read_text(encoding="utf-8"))

                # 3) restart.flag while idle launches a new child
                w.restart_flag.write_text("1", encoding="utf-8")
                self.assertTrue(w.step())
                self.assertIsNotNone(w.proc)
                self.assertIsNone(w.proc.poll())
                self.assertFalse(w.restart_flag.exists())

                # 4) halt.flag stops child, removes halt.flag, and returns False
                w.halt_flag.write_text("1", encoding="utf-8")
                self.assertFalse(w.step())
                self.assertIsNone(w.proc)
                self.assertFalse(w.halt_flag.exists())
                self.assertFalse(w.stop_flag.exists())
            finally:
                w.stop_child()

    def test_event_check_red_labels_and_fallback(self):
        self.enterContext(patch("bot.screen.mss.mss"))      # 템플릿만 쓰므로 실제 화면 캡처는 필요 없음
        real_s = Screen()
        p_stuck = Path("debug/162549_stuck_EVENT.png")
        if p_stuck.exists():
            img = imgio.imread_unicode(p_stuck)
            self.assertEqual(handlers.read_check_grades(real_s, img), [1, 1, 2, 1, 1, 1, 1, 1, 1, 1, 2, 1])

        # Synthetic pure-red tiles work even without debug/ screenshots
        tpl_low = real_s._template("check/label_low")
        tile_low = np.zeros((34, 92, 3), np.uint8)
        th, tw = tpl_low.shape[:2]
        mask = tpl_low.max(axis=2) > 155
        roi = tile_low[5:5 + th, 25:25 + tw]
        roi[mask] = (0, 0, 220)   # pure red: BGR gray < 70, V = 220
        self.assertEqual(handlers._label_grade(real_s, tile_low), 2)

        tile_vlow = np.zeros((34, 92, 3), np.uint8)
        tile_vlow[10:18, 6:84] = (0, 0, 200)  # wide (>52.5px) pure red label
        self.assertEqual(handlers._label_grade(real_s, tile_vlow), 1)

        # Unrecognized grades must not select a random portrait.
        self.mock(handlers, "read_check_grades", return_value=[0] * 12)
        self.mock(handlers, "event_choices_visible", return_value=False)
        self.mock(ocr, "read", return_value=[])
        self.mock(handlers.time, "sleep")
        self.s.wait_for.return_value = True
        clicks = self.mock(controls, "click_at")
        for _ in range(4):
            handlers.pick_check_personality(self.s, self.frame)
            clicks.assert_not_called()
        handlers.pick_check_personality(self.s, self.frame)
        clicks.assert_not_called()
        self.s.save_debug.assert_called_with("check_unreadable")

    def test_situation_turn_hud_battle_fallback(self):
        self.assertIsNone(situation.infer(self.s, self.frame, [("TURN", 42, 110)]))
        self.assertEqual(
            situation.infer(self.s, self.frame, [("TURN", 42, 110), ("승률", 1526, 819)]),
            State.BATTLE_PREP,
        )
        self.assertEqual(
            situation.infer(self.s, self.frame, [("TURN", 42, 110), ("기피매량", 1526, 870)]),
            State.BATTLE_PREP,
        )
        self.assertIsNone(situation.infer(self.s, self.frame, [("TURN", 42, 110), ("승률", 1526, 819), ("포기", 960, 500)]))
        self.assertIsNone(situation.infer(self.s, self.frame, [("TURN", 42, 110), ("승률", 1526, 819), ("설정", 960, 500)]))

    def test_fusion_burn_badge_no_starlight_and_tier_descent(self):
        p_fus = Path("debug/fusion/163342_tier_mismatch.png")
        if p_fus.exists():
            real_s = Screen()
            img = imgio.imread_unicode(p_fus)
            self.assertEqual(fusion_ui._keyword(img, 1593, 440, 1.0), "burn")
            self.assertIsNone(fusion_ui._keyword(img, 1593, 578, 1.0))
            self.assertTrue(fusion_ui.expected_is_burn(real_s, img))
            blank = np.zeros_like(img)
            self.assertFalse(fusion_ui.expected_is_burn(real_s, blank))

        # run_plan never uses Starlight (set_wish) and returns EXHAUSTED when expected result is not burn
        self.mock(fusion_ui, "_goto", side_effect=[(1017, 440), (1161, 440), (1305, 440)])
        self.mock(fusion_ui, "_dismiss")
        self.mock(fusion_ui, "expected_tier", return_value=4)
        self.mock(fusion_ui, "expected_is_burn", return_value=False)
        clr = self.mock(fusion_ui, "clear_slots")
        wish = self.mock(fusion_ui, "set_wish")
        items = [fusion_ui.Item(0, 1017, 440, 3, None, np.ones((8, 8), np.uint8)),
                 fusion_ui.Item(0, 1161, 440, 3, None, np.ones((8, 8), np.uint8)),
                 fusion_ui.Item(0, 1305, 440, 2, None, np.ones((8, 8), np.uint8))]
        plan_iv = fusion.Plan("burn", [fusion.Gift(0, 3, None), fusion.Gift(1, 3, None), fusion.Gift(2, 2, None)], "4성")
        self.assertEqual(fusion_ui.run_plan(self.s, plan_iv, items, []), fusion_ui.EXHAUSTED)
        clr.assert_called_once()
        wish.assert_not_called()

        # fuse_all descends 4 -> 3 without re-reading inventory on EXHAUSTED
        owned_items = items + [fusion_ui.Item(0, 1449, 440, 1, None, np.ones((8, 8), np.uint8))]
        self.mock(fusion_ui, "is_open", return_value=True)
        self.mock(fusion_ui, "select_keyword")
        ri = self.mock(fusion_ui, "read_inventory", side_effect=[(owned_items, []), ([], [])])
        rp = self.mock(fusion_ui, "run_plan", side_effect=[fusion_ui.EXHAUSTED, "지옥나비의 꿈"])
        shop.fuse_all(self.s)
        self.assertEqual(ri.call_count, 1)
        self.assertEqual(sorted(g.tier for g in rp.call_args_list[0].args[1].parts), [2, 3, 3])
        self.assertEqual(fusion.result_tier(rp.call_args_list[0].args[1].score), 4)
        self.assertEqual(fusion.result_tier(rp.call_args_list[1].args[1].score), 3)
        self.assertIn("지옥나비의 꿈", theme.run.owned)

    def test_shop_low_cost_burn_and_shard_priority(self):
        # Cost 159 (<200, >=100) still buys 1-tier burn gift
        burn1 = shop.Item(1, "편광", "burn", 1, 1167, 397)
        self.mock(shop, "_clean_frame", return_value=self.frame)
        self.mock(shop, "read_items", return_value=[burn1])
        self.mock(shop, "cost", side_effect=[159, 159, 1, 1])
        self.assertEqual(shop.buy_priority(self.s, allow_shard=False), set())
        self.assertEqual([b.name for b in shop.run.bought], ["편광"])

        # on_shop buys burn + refreshes (allow_shard=False) BEFORE shard fodder (allow_shard=True)
        shop.run.reset()
        self.mock(shop, "close_popup", return_value=False)
        self.mock(shop, "fuse_all")
        self.mock(shop, "cost", return_value=300)
        self.mock(shop, "_price", side_effect=[0, 45, 105])
        self.mock(shop, "keyword_refresh_burn", return_value=False)
        bp = self.mock(shop, "buy_priority", return_value=set())
        self.mock(shop, "_text", return_value="상점에서")
        shop.on_shop(self.s)
        self.assertTrue(all(c.kwargs.get("allow_shard") is False for c in bp.call_args_list[:-1]))
        self.assertEqual(bp.call_args_list[-1].kwargs.get("allow_shard"), True)

    def test_fusion_zero_extra_scroll_and_unclipped_dedup(self):
        # _to_top does 0 scrolls when already at top
        self.mock(fusion_ui, "_calm_grab", return_value=self.frame)
        self.mock(fusion_ui, "at_top", return_value=True)
        sc = self.mock(fusion_ui, "_scroll")
        fusion_ui.reset_view()
        fusion_ui._to_top(self.s)
        sc.assert_not_called()

        # read_inventory stops without extra scrolls when at_bottom on view=-1 and upgrades clipped row on dedup
        self.mock(fusion_ui, "at_bottom", side_effect=[False, True])
        self.mock(fusion_ui, "_list_diff", return_value=50.0)
        self.mock(fusion_ui, "_shift", return_value=140.0)
        clipped = fusion_ui.Item(-1, 1017, 715, 2, None, np.ones((8, 8), np.uint8))
        clean = fusion_ui.Item(0, 1017, 575, 2, "burn", np.full((8, 8), 2, np.uint8))
        self.mock(fusion_ui, "_visible", side_effect=[[clipped], [clean]])
        owned, _ = fusion_ui.read_inventory(self.s)
        self.assertEqual(sc.call_count, 1)
        self.assertEqual(len(owned), 1)
        self.assertEqual((owned[0].view, owned[0].y, owned[0].kw), (0, 575, "burn"))

    def test_reward_card_and_gift_state_guard(self):
        self.mock(handlers, "wait_still", return_value=self.frame)
        self.mock(handlers, "is_state", return_value=False)
        pick_card = self.mock(handlers, "click_card_then_confirm")
        click_card = self.mock(handlers, "click_card")
        handlers.on_reward_card(self.s)
        handlers.on_theme_gift_choice(self.s)
        pick_card.assert_not_called()
        click_card.assert_not_called()
        self.click.assert_not_called()

    def test_map_minimal_zoom_normal_and_hard(self):
        self.mock(navigator, "wait_still", return_value=self.frame)
        self.mock(navigator, "detect_state", return_value=State.MAP)
        self.mock(theme, "ocr_floor", return_value=1)
        zoom = self.mock(navigator, "zoom_out")
        nav = navigator.Navigator()
        near = self.mock(nav, "_adjacent")
        click = self.mock(nav, "_click", return_value=True)

        # 하드는 축소하지 않고 바로 옆 칸만 본다
        profiles.use("hard")
        self.addCleanup(profiles.use, "normal")
        theme.run.floor = 2
        nav.step(self.s)
        zoom.assert_not_called()
        near.assert_called_once()

        # 노말은 한 번 계산한 경로를 끝까지 쓰고, 한 층에서 계산 횟수에 상한이 있다
        profiles.use("normal")
        graph = mapgraph.MapGraph([mapgraph.Node(200, 500, "train"), mapgraph.Node(390, 500, "event")],
                                  [[0], [1]], [1], 1)
        self.mock(mapgraph, "analyze", return_value=graph)
        nav.step(self.s)
        self.assertEqual((zoom.call_count, click.call_count), (1, 1))
        self.mock(mapgraph, "predict_next", return_value=(390, 500, 1.0))
        nav.step(self.s)
        self.assertEqual((zoom.call_count, click.call_count), (1, 2))
        for _ in range(5):
            mapgraph.reset_plan()
            nav.step(self.s)
        self.assertEqual(zoom.call_count, navigator.MAX_SCANS)

    def test_event_check_decoy_reserve_sinner(self):
        p_stuck = Path("debug/162549_stuck_EVENT.png")
        if p_stuck.exists():
            real_s = Screen()
            img = imgio.imread_unicode(p_stuck)
            self.assertEqual(handlers._bench_portraits(real_s, img), [0, 2, 3, 5, 10])
            self.s.wait_for.return_value = True
            self.mock(handlers, "read_check_grades", return_value=[1, 1, 2, 1, 1, 1, 1, 1, 1, 1, 2, 1])
            self.mock(handlers, "_check_penalty_summary", return_value="체력")
            handlers.pick_check_personality(self.s, img)
            self.assertEqual(self.click.call_args_list[0].args[1:3], (handlers.PORTRAIT_X[2], handlers.PORTRAIT_Y))

        # Synthetic frame: deployed #1 has SP>0 & grade 2, bench #4 has SP=0 & grade 2 -> picks bench #4
        f = np.zeros((1080, 1920, 3), np.uint8)
        for k, x in enumerate(handlers.PORTRAIT_X):
            if k != 3:
                f[1010:1035, x + 12:x + 38] = (255, 255, 255)
        self.mock(handlers, "read_check_grades", return_value=[2, 1, 1, 2] + [1] * 8)
        self.mock(handlers, "_check_penalty_summary", return_value="정신력")
        self.s.wait_for.return_value = True
        self.click.reset_mock()
        handlers.pick_check_personality(self.s, f)
        self.assertEqual(self.click.call_args_list[0].args[1:3], (handlers.PORTRAIT_X[3], handlers.PORTRAIT_Y))

    def test_humanization_and_neutral_launcher(self):
        sp, dl = controls.refresh_rhythm(5)
        self.assertTrue(0.80 <= sp <= 1.25 and 0.80 <= dl <= 1.25)

        hov = self.mock(controls, "hover")
        with patch.object(config, "PREMOVE", True), patch.object(config, "PREMOVE_PROB", 0.0):
            handlers.premove(self.s, State.LOBBY)
            hov.assert_not_called()
        with patch.object(config, "PREMOVE", True), patch.object(config, "PREMOVE_PROB", 1.0):
            handlers.premove(self.s, State.LOBBY)
            hov.assert_called_once()

        with patch.object(config, "HESITATE_PROB", 1.0), patch.object(config, "HESITATE_RANGE", (0.25, 0.25)):
            slp = self.mock(controls.time, "sleep")
            controls._press_release()
            self.assertIn(call(0.25), slp.call_args_list)

        launcher, root = self.launcher_window()
        with patch.object(launcher.diagnostics, "text_log", return_value=launcher.logging.NullHandler()):
            app = launcher.App(root)
        self.addCleanup(app.on_close)
        self.assertEqual(root.title(), "Mirror Helper")
        self.assertIn("쌍구멍런", [c.cget("text") for c in app.mode_list.winfo_children()])
        app.select_mode("double_hole")
        self.assertEqual(app.heading.cget("text"), "쌍구멍런")
        app.search.set("하드")
        self.assertEqual([c.cget("text") for c in app.mode_list.winfo_children()], ["하드 거던"])
        self.assertTrue(app.start_button.enabled)
        self.assertFalse(app.pause_button.enabled)

    def test_launcher_worker_window_error_and_log_tags(self):
        launcher, root = self.launcher_window()
        self.enterContext(patch.object(config, "DEBUG_DIR", self.temp_folder()))
        try:
            with patch.object(launcher.diagnostics, "text_log", return_value=launcher.logging.NullHandler()):
                app = launcher.App(root)
            self.addCleanup(app.on_close)
            app.select_mode("double_hole")
            with patch.object(runner, "Runner", side_effect=RuntimeError("게임 창을 찾을 수 없습니다.")):
                app.start()
                app.thread.join(timeout=3)
                self.assertFalse(app.thread.is_alive())
            app.poll()
            self.assertEqual(app.phase, "error")
            self.assertTrue(app.start_button.enabled)
            self.assertFalse(app.stop_button.enabled)
            self.assertIn("게임 창을 찾을 수 없어", app.notice.cget("text"))
            self.assertIn("[오류]", app.logbox.get("1.0", "end"))
            self.assertTrue(app.logbox.tag_ranges("problem"))
            app._append(launcher.logging.WARNING, "00:00:00  OCR 응답 재시도")
            self.assertIn("problem", app.logbox.tag_names("end-2c"))
        finally:
            profiles.use("normal")

    def test_double_profile_route_and_hp_trials(self):
        self.addCleanup(profiles.use, "normal")
        p = profiles.use("double_hole")
        self.assertEqual([p.floor_difficulty(floor) for floor in range(1, 6)], ["hard"] * 5)
        self.assertEqual(p.star_cards, profiles.HOLE.star_cards)
        self.assertEqual(p.start_gift_name, fusion.BANDOLIER)
        self.assertEqual(p.floor_packs[3][0], "theme/pack_umi_da")
        self.assertEqual(p.floor_packs[5][0], "theme/pack_line2")
        self.assertFalse(theme._pack_matches("theme/pack_line4_sec3", "4호선제4구간"))
        self.assertFalse(theme._pack_matches("theme/pack_line2", "1호선"))
        self.assertTrue(theme._pack_matches("theme/pack_umi_da", "우미다"))
        star_frame = imgio.imread_unicode(Path("debug/ref/10.png"))
        if star_frame is None:
            star_frame = self.frame.copy()
            star_frame[535:553, 1115:1130] = 255
        self.assertTrue(handlers.star_conversion_on(self.s, star_frame))
        star_frame[529:561, 1108:1138] = 0
        self.assertFalse(handlers.star_conversion_on(self.s, star_frame))
        for mode in ("hole", "double_hole"):
            self.assertGreater(handlers._trial_penalty("최대 체력 +35%", mode),
                               handlers._trial_penalty("받는 피해량 감소", mode))
        self.assertEqual(handlers._trial_penalty("최대 체력의 10%만큼 체력 회복", "double_hole"), 0)
        self.mock(handlers, "wait_still", return_value=self.frame)
        self.mock(handlers, "is_state", return_value=True)
        read = self.mock(handlers, "read_gift_cards", return_value=[(620, "최대 체력 +50%")])
        self.mock(handlers, "gift_count", return_value=(0, 1))
        click = self.mock(handlers, "click_card", return_value=True)
        with self.assertRaisesRegex(RuntimeError, "체력 증가"):
            handlers.on_theme_gift_choice(self.s)
        click.assert_not_called()
        self.click.assert_not_called()
        read.return_value = [(620, "최대 체력 +50%"), (960, "방어 레벨 증가")]
        handlers.on_theme_gift_choice(self.s)
        self.assertEqual(click.call_args.args[1], 960)

    def test_double_shop_budget_and_stage(self):
        self.addCleanup(profiles.use, "normal")
        profiles.use("double_hole")
        self.assertEqual(shop.double_shop_groups(1, set()), ())
        self.assertEqual(shop.double_shop_groups(2, {"잠식 조각"}), ())
        self.assertEqual(shop.double_shop_groups(2, set())[0][0], "sinking")
        self.assertEqual(len(shop.double_shop_groups(4, set())), 2)
        sp = self.mock(hole_battle, "read_sp", return_value=-39)
        up = self.mock(shop, "upgrade_hole")
        buy = self.mock(shop, "buy_hole")
        fuse = self.mock(shop, "fuse_hole")
        heal = self.mock(shop, "heal_sp_hole")
        party = self.mock(shop, "double_party")
        self.mock(shop, "close_popup")
        self.mock(shop, "_price", return_value=0)
        self.mock(shop, "cost", return_value=250)
        shop.on_shop_double_hole(self.s, 1, leave=False)
        up.assert_called_once_with(self.s, 1, reserve=100, targets=(fusion.BANDOLIER,))
        heal.assert_called_once_with(self.s, 1, early=True, steps=1)
        buy.assert_not_called()
        fuse.assert_not_called()
        theme.run.packs[4] = "theme/pack_hate_despair"
        sp.return_value = 0
        shop.on_shop_double_hole(self.s, 4, leave=False)
        party.assert_called_once_with(self.s)
        self.assertEqual(fuse.call_args.kwargs["protect"], True)
        self.assertEqual(buy.call_args.kwargs["reserve"], 200)
        self.assertEqual(heal.call_args.kwargs["steps"], 2)

    def test_double_portraits_and_boss_turns(self):
        select = imgio.imread_unicode(Path("debug/ref/33.png"))
        frame = imgio.imread_unicode(Path("debug/051117_stuck_BATTLE_PREP.png"))
        if select is None or frame is None:
            # 배포본에는 개인 캡처가 없다. 서로 다른 패턴을 두 화면에 배치해 매칭 경로를 검사한다.
            select, frame = self.frame.copy(), self.frame.copy()
            rng = np.random.default_rng(20261219)
            for name, (x, y, px) in hole_battle.TEAM_CARDS.items():
                tx = {"파우스트": 787, "뫼르소": 543}[name]
                select[y+19:y+43, x-88:x+88, 2] = 255
                tile = rng.integers(0, 256, (28, 28, 1), dtype=np.uint8)
                select[964:992, px-14:px+14] = tile
                frame[972:1000, tx-14:tx+14] = tile
            self.bright.return_value = [ocr.Line("45", 0, 0, 18, 12)]
        self.assertEqual(hole_battle._selected_names(self.s, select), {"파우스트", "뫼르소"})
        portraits = {name: select[964:992, x-14:x+14].max(axis=2)
                     for name, (_, _, x) in hole_battle.TEAM_CARDS.items()}
        self.assertAlmostEqual(hole_battle.match_portrait(self.s, frame, portraits["파우스트"])[0], 787, delta=5)
        self.assertAlmostEqual(hole_battle.match_portrait(self.s, frame, portraits["뫼르소"])[0], 543, delta=5)
        self.assertEqual(hole_battle.read_sp(self.s, frame, 787, 986), 45)
        shop_frame = imgio.imread_unicode(Path("debug/ref/69.png"))
        if shop_frame is None:
            shop_frame = self.frame.copy()
            self.bright.return_value = [ocr.Line("45", 0, 0, 18, 12)]
        self.assertEqual(hole_battle.read_sp(self.s, shop_frame, 265, 965, shop_hud=True), 45)
        self.assertTrue(hole_battle.double_awakening(-34, boss=False, turn_one=True, duo=False))
        self.assertFalse(hole_battle.double_awakening(-33, boss=False, turn_one=True, duo=False))
        self.enterContext(patch.object(hole_battle, "_double_portraits", portraits))
        self.enterContext(patch.object(mapgraph, "last_node_kind", "boss"))
        self.s.grab.return_value = frame
        self.mock(shop, "current_floor", return_value=4)
        turn = self.mock(hole_battle, "is_turn_one", return_value=True)
        self.mock(hole_battle, "_named_ego", return_value=(1152, 518))
        self.mock(hole_battle, "find_enemy_target", return_value=(1200, 375))
        self.mock(hole_battle, "_wait_prep_gone", return_value=True)
        hold = self.mock(controls, "hold_at")
        drag = self.mock(controls, "drag")
        press = self.mock(controls, "press")
        hole_battle.run_double_turn(self.s)
        self.assertEqual((hold.call_count, drag.call_count), (2, 2))
        press.assert_called_once_with("enter", delay=0.2)
        turn.return_value = False
        hold.reset_mock()
        press.reset_mock()
        hole_battle.run_double_turn(self.s)
        self.assertEqual(hold.call_count, 1)
        self.assertEqual([entry.args[0] for entry in press.call_args_list], ["p", "enter"])

    def test_missing_template_and_exhausted_recovery(self):
        self.s.has_template.side_effect = lambda name: name != "map/map_marker"
        with self.assertRaisesRegex(RuntimeError, "템플릿 누락.*map/map_marker"):
            runner.validate_templates(self.s)
        r = runner.Runner.__new__(runner.Runner)
        r.reset_state()
        r.screen, r._state = self.s, State.EVENT
        r.watchdog.observe(State.EVENT, 0)
        self.mock(situation, "read_lines", return_value=[])
        alarms = [r.watchdog.check(now) for now in (151, 182, 213, 244)]
        press = self.mock(controls, "press")
        self.assertEqual([r._recover(a) for a in alarms[:3]], [False, False, True])
        press.assert_called_once_with("esc")
        with self.assertRaisesRegex(RuntimeError, "WCH-901.*EVENT"):
            r._recover(alarms[3])

    def test_windmouse_and_signal_dependent_noise(self):
        pts_w = controls._windmouse_segment(0, 0, 800, 400, 0.45)
        self.assertTrue(5 <= len(pts_w) <= 270)
        self.assertEqual(pts_w[-1][:2], (800, 400))
        tot = sum(w for _, _, w in pts_w)
        self.assertTrue(0.30 <= tot <= 0.65)
        # Organic non-linear deviation from straight line y = 0.5*x
        devs = [abs(y - 0.5 * x) for x, y, _ in pts_w[:-1]]
        self.assertTrue(max(devs) > 1.0)

        pts_b = controls._segment(0, 0, 600, 300, 0.4)
        self.assertEqual(pts_b[-1][:2], (600, 300))

        with patch.object(config, "WINDMOUSE_PROB", 1.0), \
             patch.object(controls, "_windmouse_segment", wraps=controls._windmouse_segment) as wm:
            res_w = controls.path(0, 0, 800, 400)
            wm.assert_called_once()
            self.assertEqual(res_w[-1][:2], (800, 400))

        with patch.object(config, "WINDMOUSE_PROB", 0.0), \
             patch.object(controls, "_windmouse_segment") as wm:
            res_b = controls.path(0, 0, 800, 400)
            wm.assert_not_called()
            self.assertEqual(res_b[-1][:2], (800, 400))

    def test_shop_v2_helpers_and_sold_pixel(self):
        self.assertEqual(fusion.canonical_burn_name("불꽃의편린"), "불꽃의 편린")
        self.assertEqual(fusion.canonical_burn_name("진혼"), "진혼")
        self.assertIsNone(fusion.canonical_burn_name("엉뚱한기프트"))

        self.assertIn("재에서 재로", fusion.active_recipe_ingredients(set()))
        self.assertNotIn("재에서 재로", fusion.active_recipe_ingredients({"진혼"}))

        missing = fusion.missing_recipe_ingredients({"재에서 재로", "편광"})
        self.assertNotIn("재에서 재로", missing)
        self.assertIn("먼지에서 먼지로", missing)
        self.assertIn("요리 비법 전서", missing)

        self.assertEqual(
            fusion.needed_iv_fodder_tiers([fusion.Gift(0, 3, None), fusion.Gift(1, 3, None)]),
            {2, 3},
        )
        self.assertEqual(fusion.needed_iv_fodder_tiers([fusion.Gift(0, 3, None)]), {3})

        ocr_spy = self.mock(ocr, "read", return_value=[])
        syn = np.zeros((1080, 1920, 3), np.uint8)
        x0, y0 = shop.SLOT_X[0], shop.SLOT_ICON_Y[0]
        syn[y0 - 70:y0 - 40, x0 - 40:x0 + 40] = (30, 180, 230)  # BGR yellow-orange banner
        self.assertTrue(shop._sold(self.s, syn, x0, y0))
        self.assertFalse(shop._sold(self.s, syn, shop.SLOT_X[1], y0))
        ocr_spy.assert_not_called()

        shot = config.DEBUG_DIR / "shop_kw" / "163321_4_after.png"
        if shot.exists():
            real_frame = imgio.imread_unicode(str(shot))
            self.assertIsNotNone(real_frame)
            results = [shop._sold(self.s, real_frame, x, y) for y in shop.SLOT_ICON_Y for x in shop.SLOT_X]
            self.assertEqual(results, [False, False, False, False, True, True, False, False])
            ocr_spy.assert_not_called()

    def test_shop_v2_buy_priority_and_top_recipe_fastpath(self):
        # 1) Shelf is read again after each purchase; puts missing recipe ingredient ahead of Tier 3 burn
        shop.run.reset()
        theme.run.owned.clear()
        ing1 = shop.Item(0, "재에서 재로", "burn", 1, 935, 397)
        burn3 = shop.Item(1, "불빛꽃", "burn", 3, 1167, 397)
        with (patch.object(shop, "_clean_frame", return_value=self.frame),
              patch.object(shop, "read_items", return_value=[burn3, ing1]) as ri,
              patch.object(shop, "cost", side_effect=[500, 500, 380, 380, 380, 180, 180])):
            self.assertEqual(shop.buy_priority(self.s, allow_shard=False), set())
            self.assertEqual(ri.call_count, 3)      # 살 때마다 자리가 바뀌므로 다시 읽음
            self.assertEqual([b.name for b in shop.run.bought], ["재에서 재로", "불빛꽃"])

        # 2) read_items skips 2.5x OCR when 1.5x cleanly recognizes burn gift, retries 2.5x on burn-badge miss
        self.mock(gifticon, "tier", side_effect=[3, 2, 0, 0, 0, 0, 0, 0])
        self.mock(gifticon, "keyword", return_value="burn")
        self.mock(ocr, "read", side_effect=[
            [SimpleNamespace(text="불꽃의편린")],
            [SimpleNamespace(text="물한통")],
            [SimpleNamespace(text="울화통")],
        ])
        parsed = shop.read_items(self.s, self.frame)
        self.assertEqual([(i.name, i.kw) for i in parsed], [("불꽃의 편린", "burn"), ("울화통", "burn")])

        # 3) fusion_ui.read_inventory exits immediately with 0 scrolls if view=-1 finds a recipe
        self.mock(fusion_ui, "_calm_grab", return_value=self.frame)
        sc = self.mock(fusion_ui, "_scroll")
        rec = fusion_ui.Item(-1, 1017, 360, 4, "burn", np.ones((8, 8), np.uint8), recipe=True)
        self.mock(fusion_ui, "_visible", return_value=[rec])
        owned, recipes = fusion_ui.read_inventory(self.s)
        sc.assert_not_called()
        self.assertEqual(len(recipes), 1)

    def test_hole_profile_theme_and_mapgraph(self):
        self.addCleanup(profiles.use, "normal")
        p = profiles.use("hole")
        self.assertEqual(p.strategy, "hole")
        self.assertEqual(len(p.star_cards), 2)
        self.assertEqual(p.ego_keyword_word, "호흡")
        self.assertEqual(p.observe_gifts, ["성대한 환대", "날카로운 실과 바늘"])
        self.assertEqual([p.floor_difficulty(f) for f in range(1, 6)], ["normal", "normal", "normal", "normal", "hard"])

        # 5층 NORMAL→HARD 전환 후 다음 판 1층 HARD→NORMAL 복귀 + 지정 팩 관측 OCR 선택
        self.mock(theme, "_fresh_frame", return_value=self.frame)
        self.mock(theme, "_theme_gone", return_value=True)
        at = self.mock(theme, "_at")
        self.mock(theme, "detect_floor", side_effect=[5, 1])
        self.mock(theme, "current_difficulty", side_effect=["normal", "hard"])
        theme.on_theme_pack(self.s)
        theme.on_theme_pack(self.s)
        self.assertEqual([c.args[1] for c in at.call_args_list], ["to_hard", "to_normal"])

        # on_theme_observe OCR 매칭(선택 불가 무시 후 유효 팩 클릭)
        theme.run.start_new_run()
        theme.run.floor = 5
        self.s.has_template.return_value = False
        self.mock(theme.controls, "hover")
        self.mock(theme.controls, "scroll")
        self.mock(theme.time, "sleep")
        ca = self.mock(theme.controls, "click_at")
        self.mock(ocr, "read", return_value=[SimpleNamespace(text="2호선", cx=1200.0, cy=450.0, x=1160.0, y=435.0, w=80.0, h=30.0)])
        theme.on_theme_observe(self.s)
        self.assertIn(call(self.s.region, 1200.0, 390.0, 110, 160, delay=0.3), ca.call_args_list)
        self.assertEqual(at.call_args_list[-1].args[1], "popup_ok")

        # mapgraph: 구멍런에서는 elite/abno 회피하고 event/battle 선택, burn에서는 동일 가중치 유지
        train = mapgraph.Node(100, 400, "train", 1.0)
        elite = mapgraph.Node(290, 243, "elite", 1.0)
        battle = mapgraph.Node(290, 563, "battle", 1.0)
        boss = mapgraph.Node(482, 403, "boss", 1.0)
        self.mock(mapgraph, "detect_nodes", return_value=(train, [elite, battle, boss]))
        rows = {243, 403, 563}
        self.mock(mapgraph, "line_strength", side_effect=lambda img, a, b, scale: 25.0 if (
            round(b[1]) in rows and (b[0] < 300) == (round(b[1]) != 403) and b[0] < 500) else 0.0)
        g_hole = mapgraph.analyze(self.s, self.frame)
        self.assertIsNotNone(g_hole)
        self.assertEqual(g_hole.nodes[g_hole.path[0]].kind, "battle")
        self.assertEqual(g_hole.events_on_path, 0)

    def test_hole_trials_and_ego_observe(self):
        self.addCleanup(profiles.use, "normal")
        profiles.use("hole")
        theme.run.start_new_run()

        # 고난 회피: 받는 피해량 -5% / 최대 체력 +5% 대신 안전 고난+호흡 기프트 선택
        with (patch.object(handlers, "wait_still", return_value=self.frame),
              patch.object(handlers, "is_state", return_value=True),
              patch.object(handlers, "read_gift_cards", return_value=[
                  (557.0, "닉시 다이버전스 받는 피해량 -5% 호흡"),
                  (960.0, "장식된 편자 최대 체력 +5% 침잠"),
                  (1363.0, "물부리 공격 레벨 +1 호흡"),
              ]),
              patch.object(handlers, "gift_count", side_effect=[(0, 1), (1, 1)]),
              patch.object(gifticon, "roman", side_effect=[3, 3, 2]),
              patch.object(handlers, "click_card", return_value=True) as cc,
              patch.object(handlers.controls, "click_at")):
            handlers.on_theme_gift_choice(self.s)
            cc.assert_called_once()
            self.assertEqual(cc.call_args.args[1], 1363.0)

        # on_ego_keyword: 기프트 관측 활성화 OFF -> ON 토글 & 1/1 물부리 선택
        with (patch.object(ocr, "read", side_effect=[
                  [], [SimpleNamespace(text="OFF")],
                  [], [SimpleNamespace(text="ON")],
                  [SimpleNamespace(text="0/1")],
              ]),
              patch.object(handlers, "ego_list_keyword_open", return_value=True),
              patch.object(handlers.controls, "click_at") as ca):
            handlers.on_ego_keyword(self.s)  # toggles ON
            self.assertEqual(ca.call_args_list[0].args[1:3], handlers.EGO_OBSERVE_TOGGLE[:2])
            ca.reset_mock()
            handlers.on_ego_keyword(self.s)  # picks 물부리 + 선택
            self.assertIn("물부리", theme.run.owned)

        # State.EGO_OBSERVE 추론 + on_ego_observe 성대한 환대/날카로운 실과 바늘 클릭
        lines = [("기프트관측", 300, 180), ("범용", 350, 200), ("0/3", 1700, 880)]
        with patch.object(theme, "ocr_floor", return_value=None):
            self.assertEqual(situation.infer(self.s, self.frame, lines), State.EGO_OBSERVE)
        handlers._observe_tab_done = False
        handlers._observe_picked.clear()
        with (patch.object(handlers.controls, "hover"),
              patch.object(handlers.controls, "scroll"),
              patch.object(handlers.time, "sleep"),
              patch.object(handlers.controls, "click_at"),
              patch.object(ocr, "read", side_effect=[
                  [SimpleNamespace(text="범용", cx=400.0, cy=180.0)],
                  [SimpleNamespace(text="성대한 환대", cx=520.0, cy=400.0),
                   SimpleNamespace(text="날카로운 실과 바늘", cx=760.0, cy=400.0)],
                  [SimpleNamespace(text="날카로운 실과 바늘", cx=760.0, cy=400.0)],
              ])):
            handlers.on_ego_observe(self.s)  # clicks 범용
            handlers.on_ego_observe(self.s)  # picks both observe gifts
            self.assertTrue({"성대한 환대", "날카로운 실과 바늘"}.issubset(theme.run.owned))

    def test_hole_fusion_shop_and_sp_heal(self):
        self.addCleanup(profiles.use, "normal")
        profiles.use("hole")
        theme.run.start_new_run()
        shop.run.reset()

        # 4층까지는 성대한 환대 보호 제거(재료 활용), 트라우마 방지장은 4층 보호·5층 해제
        self.assertNotIn("성대한 환대", fusion.hole_protected_names(4))
        self.assertIn("성대한 환대", fusion.hole_protected_names(3))
        self.assertIn("트라우마 방지장", fusion.hole_protected_names(4))
        self.assertNotIn("트라우마 방지장", fusion.hole_protected_names(5))

        # next_hole_plan: poise → sinking → charge 전환 및 기존 4등급 보호
        owned = [fusion.Gift(0, 4, "poise"), fusion.Gift(1, 3, None), fusion.Gift(2, 3, None), fusion.Gift(3, 2, None)]
        p1 = fusion.next_hole_plan(owned, {"명경지수", "교만 조각", "물부리"}, floor=4)
        self.assertIsNotNone(p1)
        self.assertEqual(p1.kind, "sinking")
        self.assertEqual(sorted(g.tier for g in p1.parts), [2, 3, 3])  # tier-4 명경지수/교만 조각 제외

        # 4~5층 상점 buy_hole은 회복비 100 보존, 1~3층은 SP 회복 스킵
        self.mock(shop, "close_popup", return_value=False)
        self.mock(shop, "_clean_frame", return_value=self.frame)
        self.mock(shop, "read_items", return_value=[shop.Item(0, "아무3성", None, 3, 935, 397)])
        self.mock(shop, "cost", return_value=150)  # < 100(회복비) + 100 → 4층에서 구매 안 함
        bp_spy = self.mock(shop, "_buy")
        shop.buy_hole(self.s, floor=4)
        bp_spy.assert_not_called()

        # heal_sp_hole: 1~3층 스킵, 4~5층 회복 후 나가기
        self.mock(shop.time, "sleep")
        ca = self.mock(shop.controls, "click_at")
        self.assertFalse(shop.heal_sp_hole(self.s, floor=3))
        self.mock(shop, "cost", return_value=300)
        self.mock(ocr, "read", return_value=[SimpleNamespace(text="2. 모든 수감자를 조금씩 회복시킨다.", cx=1400.0, cy=350.0)])
        self.mock(shop, "_text", return_value="")
        self.assertTrue(shop.heal_sp_hole(self.s, floor=4))
        self.assertEqual(ca.call_args_list[-1].args[1:3], shop.BTN["heal_leave"][:2])

    def test_hole_battle_overclock_and_boss_awakening(self):
        self.addCleanup(profiles.use, "normal")
        profiles.use("hole")
        theme.run.start_new_run()
        self.mock(hole_battle.time, "sleep")

        # 1) controls.hold_at는 mouseDown -> mouseUp 정상 수행
        with patch.object(controls, "move"), patch.object(controls.pdi, "mouseDown") as md, \
             patch.object(controls.pdi, "mouseUp") as mu, patch.object(controls.time, "sleep"):
            controls.hold_at(self.s.region, 960, 972, duration=0.5)
            md.assert_called_once()
            mu.assert_called_once()

        # 2) 2층 일반전 1턴: 오버클록(hold_at 2회: 초상화 + 구멍 카드)
        theme.run.floor = 3  # current_floor == 2
        mapgraph.last_node_kind = "battle"
        self.s.has_template.return_value = False
        self.mock(hole_battle, "is_turn_one", return_value=True)
        self.mock(hole_battle, "_overlay_open", return_value=(True, (1152.0, 518.0)))
        self.mock(hole_battle, "_wait_prep_gone", return_value=True)
        self.mock(hole_battle.controls, "park")
        ha = self.mock(hole_battle.controls, "hold_at")
        ca = self.mock(hole_battle.controls, "click_at")
        pr = self.mock(hole_battle.controls, "press")
        fb = Mock()
        hole_battle.run_turn(self.s, fb)
        self.assertEqual(ha.call_count, 2)
        fb.assert_not_called()
        pr.assert_called_with("enter", delay=0.2)

        # 3) 4층 보스전 2턴: P 먼저 누르고 각성(click_at 구멍) + 보스 타겟 드래그
        ha.reset_mock()
        ca.reset_mock()
        pr.reset_mock()
        theme.run.floor = 5  # current_floor == 4
        mapgraph.last_node_kind = "boss"
        self.mock(hole_battle, "is_turn_one", return_value=False)
        dr = self.mock(hole_battle.controls, "drag")
        self.mock(hole_battle, "find_enemy_target", return_value=(1220.0, 360.0))
        hole_battle.run_turn(self.s, fb)
        self.assertEqual([c.args[0] for c in pr.call_args_list], ["p", "enter"])
        self.assertEqual(ha.call_count, 1)   # 초상화만 hold, 구멍은 click_at(각성)
        ca.assert_called_once()
        dr.assert_called_once()

        # 4) E.G.O 창 미열림 시 P+Enter 폴백
        self.mock(hole_battle, "_overlay_open", return_value=(False, hole_battle.EGO_RIGHT_CARD))
        hole_battle.run_turn(self.s, fb)
        fb.assert_called_once_with(self.s)
