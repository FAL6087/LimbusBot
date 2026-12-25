"""2026-12-25 전체 점검에서 찾은 결함의 회귀 테스트. 화면 캡처와 실제 입력은 쓰지 않는다."""
import os
os.environ["LIMBUS_OFFLINE"] = "1"
import unittest
from unittest.mock import Mock, patch

import numpy as np

from bot import controls, events, fusion, fusion_ui, ocr, profiles, shop, situation, theme
from bot.states import State
from test_engine import bare_runner

FRAME = np.full((1080, 1920, 3), 30, np.uint8)


def option(title, hint, y):
    return [ocr.Line(title, 1100, y, 300, 30), ocr.Line(hint, 1100, y + 40, 300, 25)]


class Base(unittest.TestCase):
    def setUp(self):
        profiles.use("normal")
        self.addCleanup(profiles.use, "normal")
        theme.run.owned.clear()
        self.addCleanup(theme.run.owned.clear)
        self.s = Mock(scale=1.0, region=dict(left=0, top=0, width=1920, height=1080))
        self.s.grab.return_value = FRAME


class SimilarChoices(Base):
    YES = option("있다고 한다.", "전투 승리 시, 화상 E.G.O GIFT 획득", 480)
    NO = option("없다고 한다.", "선택 시, 범용 E.G.O GIFT 획득", 300)

    def read(self, *pages):
        with patch.object(events.ocr, "read", side_effect=pages), patch.object(
                events.ocr, "read_bright", return_value=[]), patch.object(controls, "hover"), patch.object(
                controls, "scroll"), patch("time.sleep"):
            return events.read_choices(self.s)

    def test_same_page_choices_stay_apart(self):
        """12월 19일 13:34: 두 선택지가 하나로 합쳐졌다."""
        found = self.read(self.NO + self.YES, self.NO + self.YES)
        self.assertEqual([c.title for c in found], ["없다고 한다.", "있다고 한다."])
        self.assertEqual([len(c.hints) for c in found], [1, 1])
        self.assertEqual(events.decide(found)[0].title, "없다고 한다.")

    def test_ocr_variation_after_scroll_is_one_choice(self):
        again = option("없다고 힌다.", "선택 시, 범용 E.G.O GIFT 획득", 200)
        found = self.read(self.NO, again)
        self.assertEqual([c.title for c in found], ["없다고 한다."])

    def test_click_never_takes_the_lookalike(self):
        no = events.Choice("없다고 한다.", ["선택 시, 범용 E.G.O GIFT 획득"], 315)
        yes = events.Choice("있다고 한다.", ["선택 시, 코스트 획득"], 495)
        only_yes = option("있다고 한다.", "선택 시, 코스트 획득", 480)
        with patch.object(events, "read_choices", return_value=[no, yes]), patch.object(
                events.ocr, "read", return_value=only_yes), patch.object(
                events.ocr, "read_bright", return_value=[]), patch.object(controls, "hover"), patch.object(
                controls, "scroll"), patch.object(controls, "click") as click, patch("time.sleep"):
            self.assertFalse(events.choose(self.s))
        click.assert_not_called()


class DefeatScreen(Base):
    def test_descriptions_are_not_defeat(self):
        with patch.object(ocr, "read", return_value=[]):
            for text in ("합패배시정신력10감소", "전투패배시인격사망", "합에서패배한경우", "패배한기록"):
                lines = [(text, 900, 400), ("확인", 960, 800), ("보상", 900, 700)]
                self.assertIsNot(situation.infer(self.s, FRAME, lines), State.DEFEAT, text)

    def test_result_titles_are_defeat(self):
        for text in ("전투패배", "탐사실패", "탐사패배", "패배", "전투에서패배했습니다", "패배하였습니다"):
            lines = [(text, 900, 400), ("확인", 960, 800)]
            self.assertIs(situation.infer(self.s, FRAME, lines), State.DEFEAT, text)

    def test_false_defeat_is_cancelled_when_the_run_goes_on(self):
        def play(*states):
            r = bare_runner()
            for prev, cur in zip(states, states[1:]):
                r._transition(prev, cur)
            return r.runs_done, r.defeats
        self.assertEqual(play(State.EVENT, State.DEFEAT, State.MAP, State.BATTLE_PREP, State.RUN_COMPLETE,
                              State.LOBBY), (1, 0))
        # 결과 화면이 닫히며 지도가 잠깐 비쳐도 진짜 패배는 그대로 센다
        self.assertEqual(play(State.BATTLE_RUNNING, State.DEFEAT, State.MAP, State.RUN_COMPLETE, State.LOBBY), (0, 1))


class LongPress(Base):
    def setUp(self):
        super().setUp()
        controls.gate.reset()
        self.addCleanup(controls.gate.reset)
        self.pdi = self.enterContext(patch.object(controls, "pdi"))
        self.enterContext(patch.object(controls, "move"))
        self.enterContext(patch.object(controls, "cursor", return_value=(0, 0)))

    def test_pause_releases_the_button(self):
        released = []

        def sleep(_):
            if self.pdi.mouseDown.called and not controls.gate.paused and not released:
                controls.gate.set_paused(True)
            elif controls.gate.paused:                      # 일시정지 대기 중
                released.append(self.pdi.mouseUp.called)
                controls.gate.set_paused(False)
        with patch.object(controls.time, "sleep", side_effect=sleep):
            controls.hold(100, 100, duration=0.5)
        # 버튼을 놓은 뒤에 기다려야 한다
        self.assertEqual(released, [True])
        self.pdi.mouseDown.assert_called_once()
        self.pdi.mouseUp.assert_called_once()

    def test_stop_releases_the_button(self):
        def sleep(_):
            if self.pdi.mouseDown.called:
                controls.gate.stop()
        with patch.object(controls.time, "sleep", side_effect=sleep), self.assertRaises(controls.StopBot):
            controls.hold(100, 100, duration=0.5)
        self.pdi.mouseUp.assert_called_once()


def item(slot, tier, *, recipe=False):
    return fusion_ui.Item(-1, 1017 + 144 * slot, 440, tier, "burn" if recipe else None,
                          np.zeros((32, 32), np.uint8), recipe=recipe)


class Fusion(Base):
    def test_failed_recipe_does_not_end_fusion(self):
        junk = [item(i, t) for i, t in enumerate((3, 3, 2))]
        recipes = [item(0, 3, recipe=True)]
        plans = []

        def run_plan(s, plan, items, recs):
            plans.append(plan.kind)
            return None if plan.kind == "recipe" else "업화 조각"
        with patch.object(fusion_ui, "read_inventory", side_effect=lambda s, skip=0: (junk, recipes[skip:])), \
                patch.object(fusion_ui, "is_open", return_value=True), patch.object(fusion_ui, "select_keyword"), \
                patch.object(fusion_ui, "run_plan", side_effect=run_plan), patch.object(controls, "click_at"):
            shop.fuse_all(self.s)
        self.assertEqual(plans, ["recipe", "burn"])

    def test_skipped_recipe_reads_the_whole_list(self):
        found = [item(0, 3, recipe=True), item(1, 2)]
        with patch.object(fusion_ui, "_to_top"), patch.object(fusion_ui, "_calm_grab", return_value=FRAME), \
                patch.object(fusion_ui, "_visible", return_value=found), patch.object(
                fusion_ui, "at_bottom", return_value=False) as bottom, patch.object(fusion_ui, "_scroll"):
            self.assertEqual(len(fusion_ui.read_inventory(self.s)[1]), 1)
            bottom.assert_not_called()
            owned, recipes = fusion_ui.read_inventory(self.s, 1)
        self.assertEqual((len(owned), recipes), (1, []))
        bottom.assert_called()

    def test_hole_run_keeps_core_gifts(self):
        profiles.use("hole")
        bag = [item(i, t) for i, t in enumerate((3, 3, 2, 3))]
        names = {bag[0].x: "블러디 가젯", bag[1].x: "잡동사니", bag[2].x: "헌 신발", bag[3].x: "낡은 시계"}
        used = []

        def run_plan(s, plan, items, recs):
            used.extend(g.slot for g in plan.parts)
            return None
        with patch.object(fusion_ui, "read_inventory", return_value=(bag, [])), \
                patch.object(fusion_ui, "is_open", return_value=True), patch.object(fusion_ui, "select_keyword"), \
                patch.object(fusion_ui, "tooltip_name", side_effect=lambda s, it: names[it.x]), \
                patch.object(fusion_ui, "run_plan", side_effect=run_plan), patch.object(controls, "click_at"):
            shop.fuse_hole(self.s, 2, protect=True)
        self.assertEqual(sorted(used), [1, 2, 3])
        with patch.object(controls, "park"), patch.object(shop, "cost", return_value=0), patch.object(
                shop, "_price", return_value=None), patch.object(shop, "close_popup"), patch.object(
                shop, "buy_hole"), patch.object(shop, "upgrade_hole"), patch.object(shop, "heal_sp_hole"), patch.object(
                shop, "fuse_hole") as fuse, patch("time.sleep"):
            shop.on_shop_hole(self.s, leave=False)
        self.assertTrue(fuse.call_args.kwargs["protect"])


if __name__ == "__main__":
    unittest.main()
