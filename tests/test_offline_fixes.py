"""Regression cases for the offline audit. No desktop or game interaction."""
import os
import unittest
from unittest.mock import Mock, patch
from itertools import permutations

os.environ["LIMBUS_OFFLINE"] = "1"
import numpy as np

from bot import controls, events, handlers, hole_battle, mapgraph, navigator, ocr, profiles, shop, situation, states, theme
from bot.screen import Screen
from bot.states import State
from tools import simulate_audit


class OfflineFixes(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(profiles, "_active", profiles.NORMAL))
        self.enterContext(patch.object(theme, "run", theme.RunState()))
        self.enterContext(patch.object(mapgraph, "plan", None))
        self.enterContext(patch.object(mapgraph, "last_node_kind", None))
        self.click = self.enterContext(patch.object(controls, "click_at"))
        self.s = Mock(scale=1.0, region={})
        self.s.grab.return_value = np.zeros((1080, 1920, 3), np.uint8)
        self.enterContext(patch.object(handlers.time, "sleep"))

    def test_documented_choices_in_every_order(self):
        for mode in profiles.PROFILES:
            profiles.use(mode)
            for titles, expected in [
                (["동전만 가져간다.", "투입구에 동전을 넣는다."], "동전만 가져간다."),
                (["물을 준다.", "물을 주지 않는다.", "물을 마신다."], "물을 주지 않는다."),
                (["다가간다.", "나도 손짓한다.", "무시한다."], "무시한다."),
                (["검을 가져간다.", "가져가지 않는다."], "가져가지 않는다."),
                (["장치를 사용한다.", "장치를 사용하지 않는다."], "장치를 사용하지 않는다."),
                (["녹음 기록을 듣는다.", "자리를 떠난다."], "자리를 떠난다."),
                (["룰렛을 계속 돌린다.", "그만둔다."], "그만둔다."),
            ]:
                for order in permutations(titles):
                    options = [events.Choice(t) for t in order]
                    self.assertEqual(events.decide(options)[0].title, expected)

    def test_negation_is_not_duplicate(self):
        self.assertFalse(events._same_title("장치를 사용한다.", "장치를 사용하지 않는다."))

    def test_map_dialog(self):
        for words, point in [
            (["던전 진행도", "진행 현황", "포기", "계속"], (960, 695)),
            (["평행중접 모드", "다음 층으로", "》《취소"], (807, 706)),
            (["확인"], None),
        ]:
            self.click.reset_mock()
            x, y = point or (960, 700)
            lines = [ocr.Line(t, x-10, y-10, 20, 20) for t in words]
            with patch.object(ocr, "read", return_value=lines):
                self.assertEqual(navigator.close_dialog(self.s, self.s.grab()), bool(point))
            if point:
                self.assertEqual(self.click.call_args.args[1:3], point)
            else:
                self.click.assert_not_called()

    def test_map_probe_stops_when_screen_changes(self):
        with patch.object(mapgraph, "find_train_out", return_value=(600, 400, 1)), patch.object(
                navigator, "still_on_map", return_value=True), patch.object(
                navigator, "detect_state", return_value=State.TEAM_SELECT), patch.object(controls, "cursor", return_value=(0, 0)):
            self.s.wait_for.return_value = False
            navigator.Navigator()._adjacent(self.s)
        self.click.assert_called_once()

    def test_only_unsafe_choices(self):
        options = [events.Choice("A", bright="전 투 후 보상"), events.Choice("B", bright="저 주")]
        self.assertIsNone(events.decide(options)[0])

    def test_ocr_only_states(self):
        for a, b, state in [
            ("알림", "확인", State.POPUP_CONFIRM),
            ("3층 탐사 완료", "다음 층으로", State.FLOOR_CLEAR),
            ("보상 기프트 선택", "선택", State.REWARD_GIFT),
            ("패스 레벨 상승", "열확인", State.POPUP_CONFIRM),
        ]:
            lines = [(ocr.squash(a), 960, 380), (ocr.squash(b), 960, 705)]
            self.assertEqual(situation.infer(self.s, self.s.grab(), lines), state)
        self.assertIsNone(situation.safe_button(lines + [("광기구매", 0, 0)]))

    def test_real_moved_overlays(self):
        region = dict(left=0, top=0, width=1920, height=1080)
        with (patch.object(Screen, "_find_window", return_value=region), patch.object(Screen, "_load_locs"),
              patch.object(Screen, "_save_locs"), patch("bot.screen.mss.mss")):
            screen = Screen()
            self.addCleanup(screen.close)
            self.addCleanup(states.reset_scan_cache)
            for state in states.DETECT_ORDER:
                if state not in states._OVERLAYS:
                    continue
                name = states._names(state)[0]
                if not screen.has_template(name):
                    continue
                frame = np.zeros_like(self.s.grab())
                screen._locs = {name: [(900, 600)], "map/map_marker": [(80, 650)]}
                for key, x, y in [(name, 80, 60), ("map/map_marker", 80, 650)]:
                    tpl = screen._template(key)
                    h, w = tpl.shape[:2]
                    frame[y:y+h, x:x+w] = tpl
                self.assertFalse(screen.quick_exists(name, frame, fast=True))
                self.assertEqual(states.detect_state(screen, frame), state, name)

    def test_no_unconfirmed_card(self):
        with patch.object(handlers, "click_card", return_value=False):
            handlers.click_card_then_confirm(self.s, 1, 1, 1, 1, handlers.REWARD_OK)
        self.click.assert_not_called()

    def test_boss_without_cached_path(self):
        profiles.use("double_hole")
        with patch.object(navigator, "wait_gone", return_value=True), patch.object(
                ocr, "read", side_effect=[[ocr.Line("보스 전투", 0, 0, 20, 10)], []]):
            handlers.on_node_panel(self.s)
            self.assertEqual(mapgraph.last_node_kind, "boss")
            handlers.on_node_panel(self.s)
            self.assertIsNone(mapgraph.last_node_kind)

    def test_unknown_cost(self):
        with patch.object(shop, "_clean_frame"), patch.object(shop, "cost", return_value=None), patch.object(
                shop, "_buy") as buy, patch.object(shop, "_at") as at:
            shop.buy_priority(self.s)
            shop.buy_hole(self.s, 4)
            self.assertFalse(shop.heal_sp_hole(self.s, 4))
            buy.assert_not_called()
            at.assert_not_called()

    def test_retry_requires_transition(self):
        theme.run.floor = 2
        with patch.object(controls, "press"), patch.object(hole_battle, "is_state", return_value=False), patch.object(
                ocr, "read", return_value=[ocr.Line("스테이지 재도전", 700, 400, 130, 30)]):
            with self.assertRaisesRegex(RuntimeError, "화면 전환"):
                hole_battle.retry_stage(self.s, "test")
        self.click.assert_called_once()

    def test_transitions(self):
        simulate_audit.transitions()

    def test_retry(self):
        simulate_audit.retry()

    def test_saved_state(self):
        simulate_audit.saved_state()
